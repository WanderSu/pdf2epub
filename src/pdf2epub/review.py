"""页面复核(桌面端 AI 工作台的「页面复核」视图,蓝图 v0.6 第 1 项)。

这个模块只做一件事:把**已经落盘的 IR 与页归属审计**整理成"一眼能对照"的
页面清单,让复核者把 PDF 原页、解析文本和 IR 节点放在一起看。它不重新解析、
不改 IR、不改 EPUB —— 所有判定都是**提示**,不是结论。

为什么放在引擎而不是壳里:页归属、`page_gaps` 的判据(证据层里这一页留下了
什么)都定义在 IR 里;在 Rust 侧重算一遍只会得到第二套口径,两边说的
"空白页"就不再是同一个意思。

输出(``schema=1``)::

    {
      "schema": 1,
      "available": true,
      "source": "…/book.pdf",          # 原始 PDF(来自 IR meta.source),可能为空
      "work_dir": "…/work/书名",
      "total_pages": 417,
      "pages": [
        {"page": 1, "chars": 812, "blocks": [...], "flags": [...], "text": "…"}
      ],
      "summary": {"blank": 2, "no_text": 5, ...},
      "notes": ["…"]
    }

``flags`` 的 code 固定,前端据此本地化;``detail`` 是可读的原因,供人工核对:

``blank``          证据层里这一页没有任何内容条目
``no_text``        有版面区域但没有可识别文字(图版页或跨页续页)
``unattributed``   证据层有内容、却没有块归属到这一页(对齐缺口)
``no_evidence``    整份 IR 没有证据层,无从判定
``short``          该页正文明显短于全书页中位数
``suspicious``     替换字符/私用区/控制字符比例偏高(疑似乱码)
``table``          该页含表格块,需人工核对结构
``image``          该页含图片块
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from pdf2epub.ir.model import BookIR
from pdf2epub.ir.pages import GAP_STATES, PageGap, page_gaps
from pdf2epub.ir.store import load_ir

SCHEMA = 1
TEXT_LIMIT = 4000
PREVIEW_CHARS = 80

#: 判定为「疑似乱码」的字符:替换符、私用区、控制字符、方框绘制。
_BAD_CHARS = re.compile(r"[\ufffd\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f\ue000-\uf8ff\ufff0-\uffff]")


def _book_stem(stem: str) -> str:
    """去掉工作台另存/恢复加的后缀,回到原书的工作目录名。

    ``书名-AI优化.epub``、``书名-AI优化-2.epub``、``书名-恢复.epub`` 都指回
    ``work/书名``;否则对 AI 产物做页面复核会找不到 IR。
    """
    return re.sub(r"-(?:AI优化|恢复)(?:-\d+)?$", "", stem)


def find_work_dir(target: Path, work_root: Path) -> Path | None:
    """按 `work/<书名>/book.md` 的布局找这本书的工作目录。

    与壳里的 ``ai_work_context`` 同一套路:先看 EPUB 旁及上级(常见布局
    ``work/<书名>/out/x.epub`` → ``work/<书名>/book.md``),再退回
    ``<work_root>/<书名>``。找不到就返回 None,由调用方如实说明。
    """
    if target.is_dir():
        return target
    stem = target.stem
    if stem.lower() in {"book", "output"} and target.parent.name:
        stem = target.parent.name
    stem = _book_stem(stem)
    candidates: list[Path] = []
    d = target.parent
    for _ in range(3):
        candidates.append(d / "book.md")
        if d.parent == d:
            break
        d = d.parent
    candidates.append(work_root / stem / "book.md")
    for c in candidates:
        if c.is_file():
            return c.parent
    return None


def _page_blocks(ir: BookIR, page: int) -> list:
    """取这一页的块。

    优先**正文层**(它才是写进 EPUB 的内容,且对齐后带页归属);正文层没有
    任何页归属时(未对齐的旧 IR)退回证据层,保证仍能与原页对照,并在
    ``notes`` 里说明来源。两层混用会把同一段文字数两遍。
    """
    layer = ir.editable_blocks
    if not any(b.prov.page_idx is not None for b in layer):
        layer = ir.evidence_blocks
    return [b for b in layer if b.prov.page_idx == page - 1]


def _page_text(blocks: list) -> str:
    parts: list[str] = []
    for b in blocks:
        text = (b.text or "").strip()
        if not text and b.kind == "table":
            text = str(b.extra.get("table_body") or "").strip()
        if text:
            parts.append(text)
    return "\n".join(parts)


def _suspicious(text: str) -> bool:
    # 太短的页面(目录项、页码)样本不足,比例会被一两个坏字放大;20 字起判。
    if len(text) < 20:
        return False
    bad = len(_BAD_CHARS.findall(text))
    return bad / max(len(text), 1) > 0.02


def _flag(code: str, level: str, detail: str) -> dict:
    return {"code": code, "level": level, "detail": detail}


def build_page_review(
    target: str | Path,
    work_root: str | Path = "work",
    *,
    limit: int = 0,
) -> dict:
    """生成页面复核数据。``target`` 可以是 EPUB、PDF 或工作目录本身。

    ``limit > 0`` 时只返回前 N 页(界面首屏用),``summary`` 仍按全书统计。
    """
    path = Path(target)
    work_dir = find_work_dir(path, Path(work_root))
    empty = {
        "schema": SCHEMA,
        "available": False,
        "source": "",
        "work_dir": str(work_dir) if work_dir else "",
        "total_pages": 0,
        "pages": [],
        "summary": {},
        "notes": [],
    }
    if work_dir is None:
        empty["notes"].append("没有找到这本书的 work 目录(IR),无法按页对照;请先用当前版本重新转换一次。")
        return empty
    try:
        ir = load_ir(work_dir)
    except Exception as e:  # noqa: BLE001 - 读不到 IR 是正常分支,如实回报
        empty["notes"].append(f"IR 读取失败:{e}")
        return empty

    total = ir.meta.total_pages or len(ir.pages)
    gaps: dict[int, PageGap] = {g.page: g for g in page_gaps(ir)}
    has_layer = bool(ir.evidence_blocks)

    raw_pages: list[dict] = []
    for page in range(1, total + 1):
        blocks = _page_blocks(ir, page)
        text = _page_text(blocks)
        entry = {
            "page": page,
            "chars": len(text),
            "blocks": [
                {
                    "id": b.id,
                    "kind": b.kind,
                    "chars": len((b.text or "").strip()),
                    "preview": re.sub(r"\s+", " ", (b.text or "").strip())[:PREVIEW_CHARS],
                }
                for b in blocks
            ],
            "flags": [],
            "text": text[:TEXT_LIMIT],
            "truncated": len(text) > TEXT_LIMIT,
        }
        gap = gaps.get(page)
        if gap is not None:
            code = "no_evidence" if gap.state == "unavailable" else gap.state
            level = "warning" if gap.state in {"blank", "unattributed"} else "info"
            entry["flags"].append(_flag(code, level, gap.detail))
        if not has_layer:
            entry["flags"].append(_flag("no_evidence", "info", "整份 IR 没有证据层,页归属无从判定(输入形态决定,不是失败)"))
        if any(b.kind == "table" for b in blocks):
            entry["flags"].append(_flag("table", "info", f"该页含 {sum(b.kind == 'table' for b in blocks)} 个表格块,请核对合并单元格与跨页结构"))
        if any(b.kind == "image" for b in blocks):
            entry["flags"].append(_flag("image", "info", "该页含图片块,请核对跨页图片是否被拆分或重复"))
        if _suspicious(text):
            entry["flags"].append(_flag("suspicious", "warning", "替换字符/私用区/控制字符比例偏高,疑似乱码或字体缺字"))
        raw_pages.append(entry)

    # 短页阈值取「有正文页」的中位数四成,至少 30 字:避免把诗歌页、
    # 章首页一律判成异常;阈值只用于提示,不改任何内容。
    lens = sorted(p["chars"] for p in raw_pages if p["chars"] > 0)
    median = lens[len(lens) // 2] if lens else 0
    threshold = max(30, int(median * 0.4))
    for p in raw_pages:
        if 0 < p["chars"] < threshold:
            p["flags"].append(_flag("short", "warning", f"本页 {p['chars']} 字,明显短于全书页中位数 {median} 字(可能是漏字或断页)"))

    summary: dict[str, int] = {code: 0 for code in ("blank", "no_text", "unattributed", "no_evidence", "short", "suspicious", "table", "image")}
    for p in raw_pages:
        for f in p["flags"]:
            if f["code"] in summary:
                summary[f["code"]] += 1
    summary["pages_with_text"] = sum(1 for p in raw_pages if p["chars"] > 0)

    notes = [
        "所有标记都是提示:不自动改写,也不把「判不了」写成「没问题」。",
        "短页阈值 = 有正文页中位数的 40%(下限 30 字),诗歌页与章首页可能被标出。",
        "乱码判定只看字符类别,不理解语义;确认请对照原始 PDF 页面。",
    ]
    if not any(b.prov.page_idx is not None for b in ir.editable_blocks):
        notes.append("正文层没有页归属(可能是未对齐的旧 IR),本页文本与块取自证据层。")
    pages = raw_pages[:limit] if limit and limit > 0 else raw_pages
    return {
        "schema": SCHEMA,
        "available": True,
        "source": ir.meta.source or "",
        "work_dir": str(work_dir),
        "total_pages": total,
        "pages": pages,
        "summary": summary,
        "notes": notes,
    }


def render_page(pdf: str | Path, page: int, out: str | Path, *, dpi: int = 110) -> dict:
    """把 PDF 的第 ``page`` 页(1-based)渲染成 JPEG,供界面与解析文本对照。

    只读打开 PDF;渲染失败如实抛错,不返回空白图冒充成功。
    """
    import pymupdf  # 延迟导入:只有真正要出图时才需要它

    src = Path(pdf)
    if not src.is_file():
        raise FileNotFoundError(f"原始 PDF 不存在:{src}")
    doc = pymupdf.open(src)
    try:
        if page < 1 or page > doc.page_count:
            raise ValueError(f"页码超出范围: {page}(共 {doc.page_count} 页)")
        pg = doc[page - 1]
        pix = pg.get_pixmap(dpi=dpi, colorspace=pymupdf.csRGB, alpha=False)
        dest = Path(out)
        dest.parent.mkdir(parents=True, exist_ok=True)
        pix.save(str(dest), jpg_quality=78)
    finally:
        doc.close()
    return {"page": page, "image": str(dest)}


def to_json(report: dict) -> str:
    return json.dumps(report, ensure_ascii=False)
