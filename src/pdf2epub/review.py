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
``text_loss``      原页有文字层,但解析文本缺行/缺字(逐字比对,v0.6.4)
``text_diff``      原页与解析文本位置对得上、字符有出入(疑似错字)
``text_extra``     解析文本多出原页没有的整行(重复或串页)
``pdf_no_text``    原页没有可提取文字层(扫描页),无法逐字比对
``table_diff``     原页表格数量与 IR 表格块对不上,需人工核对
"""
from __future__ import annotations

import difflib
import json
import re
import unicodedata
from pathlib import Path

from pdf2epub.ir.model import BookIR
from pdf2epub.ir.pages import PageGap, page_gaps
from pdf2epub.ir.store import load_ir

SCHEMA = 1
TEXT_LIMIT = 4000
PREVIEW_CHARS = 80

#: 逐字比对:太短的行(页码、栏目标题、单个词)样本不足,不参与判定。
_MIN_DIFF_LINE = 6
#: 一行在解析文本里找到同位置、但字符相似度低于这个值时判为「漏行」;
#: 高于等于它判为「位置对得上、字符有差异」(疑似错字/OCR 替换)。
_DIFF_SIMILARITY = 0.80
#: 缺字/多字占原页字数超过这个比例才升级为警告,避免标点与页眉差异刷屏。
_DIFF_RATIO = 0.02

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


def _norm_for_compare(text: str) -> str:
    """比对用的规范化:全角转半角、去掉所有空白。

    只用于**判断有没有**,不用于显示;原文片段另存。这样换行、缩进、
    全角空格造成的差异不会冒充漏字。
    """
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))


#: Markdown 的结构前缀不是正文:标题 `#`、列表符号、引用、表格竖线都要先剥掉,
#: 否则 `# 双栏排版测试` 会被当成「原页没有的多字」。
_MD_PREFIX = re.compile(r"^\s*(?:#{1,6}\s+|[-*+]\s+|>\s+|\d+[.)]\s+)")


def _norm_line(line: str) -> str:
    return _norm_for_compare(_MD_PREFIX.sub("", line).replace("|", ""))


def _clip(text: str, limit: int = 80) -> str:
    flat = re.sub(r"\s+", " ", text).strip()
    return flat if len(flat) <= limit else flat[:limit] + "…"


def _match_window(src: str, dst: str) -> tuple[int, float, str]:
    """在 ``dst`` 里找与 ``src`` 对应的一段,返回 (位置, 相似度, 解析侧片段)。

    先用行首 12 字定位,再用行尾复核:OCR 常把行首几个字改坏,只认行首会
    把「错字」误报成「整行丢失」。找不到返回 (-1, 0, "")。
    """
    anchors = [(src[: min(12, len(src))], 0)]
    if len(src) >= 16:
        # 行尾锚点要一起回退窗口,否则窗口只剩行尾一小段,相似度永远不够。
        anchors.append((src[-12:], len(src) - 12))
    for anchor, offset in anchors:
        if not anchor:
            continue
        pos = dst.find(anchor)
        if pos < 0:
            continue
        start = max(0, pos - offset)
        window = dst[start : start + len(src) + 8]
        ratio = difflib.SequenceMatcher(None, src, window, autojunk=False).ratio()
        if ratio >= _DIFF_SIMILARITY:
            return start, ratio, window
    return -1, 0.0, ""


def _compare_text(pdf_doc, page: int, parsed_text: str) -> dict:
    """把原页文字层与解析文本做行级比对(v0.6.4 的「逐字漏字」地基)。

    * 行级定位:按原页的每一行去解析文本里找对应位置;
    * 漏行:找不到对应位置(含行内大部分内容消失);
    * 疑似错字:位置对得上,但字符相似度低于 1 且不低于 0.80;
    * 多行:解析文本里有、原页文字层没有的整行。

    只做**提示**,不改任何内容;原页没有文字层(扫描页)时如实返回
    ``comparable=False``,不把「判不了」写成「没问题」。
    """
    result: dict = {
        "comparable": False,
        "reason": "",
        "pdf_chars": 0,
        "text_chars": len(_norm_for_compare(parsed_text)),
        "coverage": None,
        "missing": [],
        "missing_chars": 0,
        "changed": [],
        "changed_chars": 0,
        "extra": [],
        "extra_chars": 0,
        "table_pdf": None,
    }
    try:
        pdf_text = pdf_doc[page - 1].get_text("text")
    except Exception as e:  # noqa: BLE001 - 单页取字失败不该毁掉整份报告
        result["reason"] = f"原页文字提取失败:{e}"
        return result
    if not pdf_text.strip():
        result["reason"] = "原页没有可提取的文字层(扫描页/图版页),无法逐字比对"
        return result

    src_norm = _norm_for_compare(pdf_text)
    dst_norm = _norm_for_compare(parsed_text)
    result["comparable"] = True
    result["pdf_chars"] = len(src_norm)

    matched = 0
    source_chars = 0
    for line in pdf_text.splitlines():
        src = _norm_line(line)
        if len(src) < _MIN_DIFF_LINE:
            continue
        source_chars += len(src)
        if src in dst_norm:
            matched += len(src)
            continue
        _pos, ratio, window = _match_window(src, dst_norm)
        if ratio > 0:
            matched += int(len(src) * ratio)
            result["changed"].append({
                "pdf": _clip(line),
                "text": _clip(window),
                "similarity": round(ratio, 2),
            })
            result["changed_chars"] += max(0, len(src) - int(len(src) * ratio))
            continue
        result["missing"].append({"text": _clip(line), "chars": len(src)})
        result["missing_chars"] += len(src)

    # 反向:解析文本多出来的整行。列序重排不会命中这里(逐行内容仍在原页);
    # 只有原页根本没有的整行才算多字/串页。
    for line in parsed_text.splitlines():
        dst = _norm_line(line)
        if len(dst) < _MIN_DIFF_LINE or dst in src_norm:
            continue
        if _match_window(dst, src_norm)[1] > 0:
            continue
        result["extra"].append({"text": _clip(line), "chars": len(dst)})
        result["extra_chars"] += len(dst)

    result["coverage"] = round(matched / source_chars, 3) if source_chars else None
    result["missing_lines"] = len(result["missing"])
    result["changed_lines"] = len(result["changed"])
    result["extra_lines"] = len(result["extra"])
    # 样例只留前 3 条:页面视图是提示,不是完整 diff 报告。
    result["missing"] = result["missing"][:3]
    result["changed"] = result["changed"][:3]
    result["extra"] = result["extra"][:3]
    return result


def _diff_flags(diff: dict, parsed_text: str) -> list[dict]:
    """把比对结果翻成页面标记。只有达到阈值才升级为警告。"""
    flags: list[dict] = []
    if not diff.get("comparable"):
        if parsed_text.strip() and diff.get("reason"):
            flags.append(_flag("pdf_no_text", "info", diff["reason"]))
        return flags
    pdf_chars = diff.get("pdf_chars") or 0
    missing = diff.get("missing_chars") or 0
    missing_lines = diff.get("missing_lines") or 0
    big_missing = any(m.get("chars", 0) >= 12 for m in diff.get("missing") or [])
    if pdf_chars and missing and (missing / pdf_chars > _DIFF_RATIO or big_missing):
        sample = "；".join(m["text"] for m in (diff.get("missing") or [])[:2])
        flags.append(_flag(
            "text_loss", "warning",
            f"原页 {pdf_chars} 字(可比对),解析缺 {missing} 字、{missing_lines} 行;缺失样例:{sample}"))
    changed_lines = diff.get("changed_lines") or 0
    if changed_lines:
        sample = "；".join(
            f"原「{c['pdf']}」→ 解析「{c['text']}」" for c in (diff.get("changed") or [])[:2]
        )
        flags.append(_flag(
            "text_diff", "info",
            f"{changed_lines} 行位置对得上但字符有差异(疑似错字/OCR 替换);样例:{sample}"))
    extra = diff.get("extra_chars") or 0
    extra_lines = diff.get("extra_lines") or 0
    big_extra = any(e.get("chars", 0) >= 12 for e in diff.get("extra") or [])
    if pdf_chars and extra and (extra / pdf_chars > _DIFF_RATIO or big_extra):
        sample = "；".join(e["text"] for e in (diff.get("extra") or [])[:2])
        flags.append(_flag(
            "text_extra", "info",
            f"解析文本多出 {extra} 字、{extra_lines} 行,原页没有对应内容(重复或串页);样例:{sample}"))
    return flags


def _table_compare(pdf_doc, page: int, blocks: list) -> int | None:
    """原页能检测到的表格数量;失败或没有表格块时返回 None。

    只在 IR 这一页确实有表格块时调用:``find_tables`` 比取字慢,不该为
    每页都付这个成本;扫描页检测不到表格是正常的,不当作错误。
    """
    if not any(b.kind == "table" for b in blocks):
        return None
    try:
        return len(pdf_doc[page - 1].find_tables().tables)
    except Exception:  # noqa: BLE001 - 表格检测是增强信息,失败就少一条提示
        return None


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

    # 逐字比对要原始 PDF 的文字层:只在文件还在原位置时打开一次。
    # 打开失败不能拖垮页清单 —— 如实写进 notes,其余提示照旧给。
    pdf_doc = None
    pdf_error: str | None = None
    if ir.meta.source:
        src = Path(ir.meta.source)
        if src.is_file():
            try:
                import pymupdf

                pdf_doc = pymupdf.open(src)
            except Exception as e:  # noqa: BLE001 - 打不开原 PDF 是常见分支
                pdf_error = f"原始 PDF 打不开,逐字比对不可用:{e}"
        else:
            pdf_error = f"原始 PDF 不在原位置,逐字比对不可用:{src}"
    else:
        pdf_error = "IR 没有记录原始 PDF 路径,逐字比对不可用。"

    raw_pages: list[dict] = []
    try:
        for page in range(1, total + 1):
            blocks = _page_blocks(ir, page)
            text = _page_text(blocks)
            diff = _compare_text(pdf_doc, page, text) if pdf_doc is not None else None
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
                "diff": diff,
            }
            gap = gaps.get(page)
            if gap is not None:
                code = "no_evidence" if gap.state == "unavailable" else gap.state
                level = "warning" if gap.state in {"blank", "unattributed"} else "info"
                entry["flags"].append(_flag(code, level, gap.detail))
            if not has_layer:
                entry["flags"].append(_flag(
                    "no_evidence", "info",
                    "整份 IR 没有证据层,页归属无从判定(输入形态决定,不是失败)",
                ))
            if any(b.kind == "table" for b in blocks):
                count = sum(b.kind == "table" for b in blocks)
                pdf_tables = _table_compare(pdf_doc, page, blocks) if pdf_doc is not None else None
                if diff is not None and pdf_tables is not None:
                    diff["table_pdf"] = pdf_tables
                detail = f"该页含 {count} 个表格块,请核对合并单元格与跨页结构"
                if pdf_tables is not None and pdf_tables != count:
                    entry["flags"].append(_flag(
                        "table_diff", "info",
                        f"IR 记录 {count} 个表格块,原页检测到 {pdf_tables} 个表格"
                        "(无边框表格可能检测不到,请对照页图人工核对)"))
                entry["flags"].append(_flag("table", "info", detail))
            if any(b.kind == "image" for b in blocks):
                entry["flags"].append(_flag("image", "info", "该页含图片块,请核对跨页图片是否被拆分或重复"))
            if _suspicious(text):
                entry["flags"].append(_flag(
                    "suspicious", "warning",
                    "替换字符/私用区/控制字符比例偏高,疑似乱码或字体缺字",
                ))
            if diff is not None:
                entry["flags"].extend(_diff_flags(diff, text))
            raw_pages.append(entry)
    finally:
        if pdf_doc is not None:
            pdf_doc.close()

    # 短页阈值取「有正文页」的中位数四成,至少 30 字:避免把诗歌页、
    # 章首页一律判成异常;阈值只用于提示,不改任何内容。
    lens = sorted(p["chars"] for p in raw_pages if p["chars"] > 0)
    median = lens[len(lens) // 2] if lens else 0
    threshold = max(30, int(median * 0.4))
    for p in raw_pages:
        if 0 < p["chars"] < threshold:
            p["flags"].append(_flag(
                "short", "warning",
                f"本页 {p['chars']} 字,明显短于全书页中位数 {median} 字(可能是漏字或断页)",
            ))

    summary: dict[str, int] = {
        code: 0
        for code in (
            "blank", "no_text", "unattributed", "no_evidence", "short", "suspicious",
            "table", "image", "text_loss", "text_diff", "text_extra", "pdf_no_text", "table_diff",
        )
    }
    for p in raw_pages:
        for f in p["flags"]:
            if f["code"] in summary:
                summary[f["code"]] += 1
    summary["pages_with_text"] = sum(1 for p in raw_pages if p["chars"] > 0)
    summary["pages_compared"] = sum(1 for p in raw_pages if (p.get("diff") or {}).get("comparable"))

    notes = [
        "所有标记都是提示:不自动改写,也不把「判不了」写成「没问题」。",
        "短页阈值 = 有正文页中位数的 40%(下限 30 字),诗歌页与章首页可能被标出。",
        "乱码判定只看字符类别,不理解语义;确认请对照原始 PDF 页面。",
        "逐字比对按原页每一行去解析文本里定位:位置对得上、字符相似度低于 1 的算疑似错字;整行找不到才算漏行。",
        "列序重排不会冒充漏字(逐行内容仍在原页);只有原页确实没有的整行才算多字/串页。",
    ]
    if pdf_error:
        notes.append(pdf_error)
    if pdf_doc is None and not pdf_error:
        notes.append("这次没有打开原始 PDF,逐字比对不可用。")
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
