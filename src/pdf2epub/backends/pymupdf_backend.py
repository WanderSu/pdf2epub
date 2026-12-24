"""PyMuPDF4LLM 后端:电子版 PDF → 统一 Markdown + images/。

输入:具有可靠文字层的电子版 PDF
输出:work_dir/book.md + work_dir/images/(引用路径规范为相对 images/xxx.png)
     + work_dir/evidence.json(段落级证据层,带页号)

关键参数(实测):
- write_images=True 必须显式开启,默认不提取图片
- image_path 指定图片输出目录;markdown 引用前缀需后处理为相对路径
- page_chunks=True 必须开启:整本一次提取时页边界**整段消失**,产物里既没有页码
  注释、也没有证据层 → 跨页断行永远拼不上、页眉页脚无从判定(实测 4 页的电子书
  三处句中页界原样留在正文里)。逐页提取才拿得到 1-indexed 页号。

证据层的来源:PyMuPDF 没有 ``content_list``,这里按**同一份逐页 Markdown** 切出
段落级条目(每块一个 ``page_idx``)。它不提供版面坐标与标题层级 —— 只回答「这段
文字属于第几页」,而这正是页归属、页眉页脚与跨页拼接唯一缺的那一条事实。
故意**不**把 ``#`` 行标成标题:标题裁决层一旦介入,会把 h1/h2 一并归一成同一级
(书名变章),电子书本来就有后端给的标题层级,不需要它重排。
"""
from __future__ import annotations

import re
import statistics
from pathlib import Path

import pymupdf
import pymupdf4llm

from pdf2epub.detector.columns import multi_column_pages
from pdf2epub.detector.images import image_risk_pages
from pdf2epub.markdown.bold import annotate_bold
from pdf2epub.page_result import PageResult, merge_page_results

from .base import Backend, ConversionResult, normalize_image_refs, write_local_evidence

IMAGES_DIR = "images"

#: 段落切分:空行(允许行内有空白)
_BLOCK_SPLIT_RE = re.compile(r"\n[ \t]*\n")
#: 独占一段的图片引用
_IMAGE_LINE_RE = re.compile(r"^!\[[^\]]*\]\((?P<ref>[^)]+)\)[ \t]*$")
#: 独占一段的 Markdown 标题行(证据里只存文字,见模块文档)
_HEADING_LINE_RE = re.compile(r"^(?P<hashes>#{1,6})[ \t]+(?P<text>.*\S)[ \t]*$")
_SUB_SUP_TAG_RE = re.compile(r"</?(?:sub|sup)\b[^>]*>", re.I)


def _restore_sub_superscript(md: str, pdf_path: Path) -> str:
    """用 PDF 的字号与基线修正 PyMuPDF4LLM 错位的上下标标签。

    PyMuPDF4LLM 会把一部分「小字号 + 基线偏移」的真实上下标错误地包到其后的
    正文中，例如 ``H2<sup>O</sup>``。这里不猜测文本内容，而是只依照同一页的
    原始 span：小字号 span 位于正文基线下方为 ``sub``，上方为 ``sup``。
    """
    if "<sup" not in md and "<sub" not in md:
        return md

    # 这些标签均由当前提取器产生；先移除错误标记，再从 PDF 的版面事实重建。
    repaired = _SUB_SUP_TAG_RE.sub("", md)
    with pymupdf.open(pdf_path) as doc:
        for page in doc:
            for block in page.get_text("dict").get("blocks", []):
                if block.get("type") != 0:
                    continue
                # 基线上下错开的 span 会被 PyMuPDF 拆进相邻的 ``line``；按垂直
                # 包围盒重组成视觉行，不能直接相信 ``line`` 的边界。
                visual_lines: list[tuple[float, float, list[dict]]] = []
                for line in block.get("lines", []):
                    bbox = line.get("bbox", (0, 0, 0, 0))
                    line_spans = [span for span in line.get("spans", []) if span.get("text")]
                    if not line_spans:
                        continue
                    for index, (top, bottom, grouped) in enumerate(visual_lines):
                        if float(bbox[1]) <= bottom and float(bbox[3]) >= top:
                            grouped.extend(line_spans)
                            visual_lines[index] = (min(top, float(bbox[1])),
                                                   max(bottom, float(bbox[3])), grouped)
                            break
                    else:
                        visual_lines.append((float(bbox[1]), float(bbox[3]), line_spans))
                for _top, _bottom, spans in visual_lines:
                    spans.sort(key=lambda span: float(span["origin"][0]))
                    if len(spans) < 2:
                        continue
                    base_size = max(float(span["size"]) for span in spans)
                    small = [span for span in spans
                             if float(span["size"]) < base_size * 0.85]
                    if not small:
                        continue
                    base_origins = [float(span["origin"][1]) for span in spans
                                    if float(span["size"]) >= base_size * 0.95]
                    if not base_origins:
                        continue
                    baseline = statistics.median(base_origins)
                    parts: list[str] = []
                    has_positioned_small = False
                    for span in spans:
                        text = str(span["text"])
                        size = float(span["size"])
                        offset = float(span["origin"][1]) - baseline
                        if size < base_size * 0.85 and offset > 1.0:
                            parts.append(f"<sub>{text}</sub>")
                            has_positioned_small = True
                        elif size < base_size * 0.85 and offset < -1.0:
                            parts.append(f"<sup>{text}</sup>")
                            has_positioned_small = True
                        else:
                            parts.append(text)
                    if not has_positioned_small:
                        continue

                    plain = "".join(str(span["text"]) for span in spans)
                    # 提取器可能在字符间插入换行或空格，故以可见字符逐个匹配。
                    visible = "".join(plain.split())
                    pattern = r"[ \t\r\n]*".join(re.escape(char) for char in visible)
                    match = re.search(pattern, repaired)
                    if match:
                        repaired = repaired[:match.start()] + "".join(parts) + repaired[match.end():]
    return repaired


def page_evidence(md: str, page_idx: int) -> list[dict]:
    """一页 Markdown → 证据层条目(``page_idx`` 为 0-indexed)。

    粒度是**段落**:对齐拿块的前 24 字当锚点,证据切得比块细(逐行)时短首句就配
    不上;切成同一份段落则锚点必然相等。
    """
    items: list[dict] = []
    for raw in _BLOCK_SPLIT_RE.split(md or ""):
        block = raw.strip()
        if not block:
            continue
        lines = [ln.strip() for ln in block.split("\n") if ln.strip()]
        if len(lines) == 1:
            image = _IMAGE_LINE_RE.match(lines[0])
            if image:
                items.append({"type": "image", "img_path": image.group("ref"),
                              "page_idx": page_idx})
                continue
            heading = _HEADING_LINE_RE.match(lines[0])
            if heading:
                items.append({"type": "text", "text": heading.group("text"),
                              "page_idx": page_idx})
                continue
        items.append({"type": "text", "text": block, "page_idx": page_idx})
    return items


class PyMuPDFBackend(Backend):
    name = "pymupdf"

    def __init__(self, write_images: bool = True, bold_fonts: list[str] | None = None) -> None:
        self.write_images = write_images
        self.bold_fonts = bold_fonts or []

    def _extract_chunks(self, pdf_path: str | Path, images_abs: Path,
                        pages: list[int] | None = None):
        """按页提取 Markdown 块;有「版面缺陷」页时切栏感知(rag)路径,否则默认路径。

        pymupdf4llm 默认走 ``pymupdf.layout`` 版式模型,对两类排版会静默损坏内容,
        而它的 rag 路径(基于 ``column_boxes`` / ``output_images``)都能正确处理:

        - 双栏正文 → 版式模型退化成「行主序交替 + 同高行并块致残」(tasks.md T4);
        - 页底孤立图/纯图页 → 版式模型整张漏图、双层校验抓不到(tasks.md T5)。

        这里在**干净检出**这两类版面缺陷时切到 rag 路径,其余文档零变更;判据的
        保守性见 detector/columns.py 与 detector/images.py 的模块说明。

        返回 ``(chunks, reasons)``:``reasons`` 是触发切 rag 的原因元组(可能含
        ``multi_column`` / ``image_orphan``,空元组 = 未切换),供 stats 留痕。
        """
        multi = multi_column_pages(pdf_path)
        orphan = image_risk_pages(pdf_path)
        if pages is not None:
            pset = set(pages)
            reasons = [r for r, idxs in (("multi_column", multi),
                                         ("image_orphan", orphan))
                       if pset & set(idxs)]
        else:
            reasons = [r for r, idxs in (("multi_column", multi),
                                         ("image_orphan", orphan)) if idxs]

        kwargs = {
            "write_images": self.write_images,
            "image_path": str(images_abs),
            "page_chunks": True,
        }
        if pages is not None:
            kwargs["pages"] = list(pages)

        if not reasons:
            return pymupdf4llm.to_markdown(str(pdf_path), **kwargs), ()

        # 切换到 rag 路径,用完还原(单线程批处理,保存/还原全局状态即可)。
        saved = getattr(pymupdf4llm, "_use_layout", True)
        pymupdf4llm.use_layout(False)
        try:
            chunks = pymupdf4llm.to_markdown(str(pdf_path), **kwargs)
        finally:
            pymupdf4llm.use_layout(saved)

        # rag 路径的 chunk metadata 不含 page_number(pymupdf_rag 的 get_metadata
        # 只拷贝文档元数据),而默认布局路径会带。下游靠 meta["page_number"] 定页号,
        # 这里按 rag 返回顺序补上(顺序 == 传入 pages 的顺序;pages 缺省时为 0..N-1),
        # 保证两条路径的页归属一致 —— 否则 hybrid 流程对多栏文本页会拿错页号。
        order = list(pages) if pages is not None else list(range(len(chunks)))
        for chunk, pno in zip(chunks, order, strict=False):
            meta = chunk.setdefault("metadata", {})
            meta["page_number"] = pno + 1
        return chunks, tuple(reasons)

    def convert(self, pdf_path: str | Path, work_dir: str | Path) -> ConversionResult:
        """将电子版 PDF 转换为统一 Markdown + images/ + evidence.json。

        逐页提取(``page_chunks=True``)而不是整本一次:页边界是页码注释、页归属与
        跨页拼接的全部依据,整本一次提取会把它整段丢掉(见模块文档)。
        """
        pdf_path = Path(pdf_path)
        work_dir = Path(work_dir)
        work_dir.mkdir(parents=True, exist_ok=True)

        images_abs = work_dir / IMAGES_DIR
        images_abs.mkdir(parents=True, exist_ok=True)

        chunks, reasons = self._extract_chunks(pdf_path, images_abs)
        results: list[PageResult] = []
        evidence: list[dict] = []
        for i, chunk in enumerate(chunks):
            meta = chunk.get("metadata") or {}
            page_no = int(meta.get("page_number") or i + 1)     # 1-indexed
            text = _restore_sub_superscript(chunk.get("text") or "", pdf_path)
            results.append(PageResult(
                pages=(page_no,),
                source="text",
                markdown=normalize_image_refs(text, images_abs),
                backend=self.name,
            ))
            evidence.extend(page_evidence(text, page_no - 1))    # 证据层用 0-indexed
        results.sort(key=lambda r: r.page_no)

        # 页码注释由 merge_page_results 统一写出(格式只在这一处定义)
        md = merge_page_results(results)
        if self.bold_fonts:
            md = annotate_bold(md, pdf_path, extra_bold_fonts=self.bold_fonts)
        md = normalize_image_refs(md, images_abs)

        book_md = work_dir / "book.md"
        book_md.write_text(md, encoding="utf-8")
        write_local_evidence(work_dir, evidence,
                             backend=self.name, total_pages=len(results))
        img_count = len(list(images_abs.glob("*")))
        stats = {"chars": len(md), "images": img_count, "pages": len(results)}
        for reason in reasons:
            stats[reason] = True
        return ConversionResult(
            book_md=book_md,
            images_dir=images_abs,
            backend=self.name,
            stats=stats,
        )

    def page_results(
        self,
        pdf_path: str | Path,
        images_dir: str | Path,
        page_idxs: list[int],
    ) -> list[PageResult]:
        """只提取指定页(0-indexed)并**逐页**返回页单元(hybrid 流程用)。

        与 convert() 的差别:``page_chunks=True`` 让 PyMuPDF4LLM 按页返回,
        于是每页都能带着自己的页码进入 PageResult,交错页序不会错位。
        页码取自 chunk 元数据(1-indexed)而非入参顺序,再按页号排序 ——
        即使底层返回顺序变化,合并结果也不受影响。
        """
        pdf_path = Path(pdf_path)
        images_dir = Path(images_dir)
        images_dir.mkdir(parents=True, exist_ok=True)
        if not page_idxs:
            return []

        chunks, _reasons = self._extract_chunks(pdf_path, images_dir,
                                                pages=page_idxs)
        results: list[PageResult] = []
        for i, chunk in enumerate(chunks):
            meta = chunk.get("metadata") or {}
            page_no = int(meta.get("page_number") or i + 1)
            text = _restore_sub_superscript(chunk.get("text") or "", pdf_path)
            results.append(PageResult(
                pages=(page_no,),
                source="text",
                markdown=normalize_image_refs(text, images_dir),
                backend=self.name,
            ))
        results.sort(key=lambda r: r.page_no)
        return results


# 兼容旧调用:convert_pdf_to_markdown(pdf, work) -> Path
def convert_pdf_to_markdown(
    pdf_path: str | Path,
    work_dir: str | Path,
    write_images: bool = True,
) -> Path:
    return PyMuPDFBackend(write_images=write_images).convert(pdf_path, work_dir).book_md
