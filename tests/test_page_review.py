"""页面复核数据(v0.6「AI 页面视觉复核」的地基)。

这一组只守三件事:

1. 页面清单必须来自**已落盘的 IR**,不是重新解析 —— 复核看到的就是转换时的样子;
2. 零归属页的判定沿用 ``page_gaps`` 的口径(blank / no_text / unattributed /
   no_evidence),不另起一套;
3. 短页 / 乱码 / 表格只是**提示**,不阻断、不改写,判不了就明说判不了。
"""
from __future__ import annotations

from pathlib import Path

from pdf2epub.ir import build_ir, dump_ir
from pdf2epub.review import build_page_review, render_page


def _work(tmp_path: Path, md: str, evidence: list[dict], total_pages: int) -> Path:
    ir = build_ir(md, backend="mineru", total_pages=total_pages, evidence=evidence,
                  source=str(tmp_path / "book.pdf"))
    work = tmp_path / "work" / "book"
    dump_ir(ir, work)
    # 让 find_work_dir 的 `work/<书名>/book.md → 上级` 命中
    (work / "book.md").write_text(md, encoding="utf-8")
    return work


def test_pages_follow_ir_and_report_gap_states(tmp_path: Path) -> None:
    md = "# 第一章 起头\n\n正文第一段,内容足够长,用来做页归属与短页阈值的参照。\n"
    evidence = [
        {"type": "text", "text": "第一章 起头", "page_idx": 0},
        {"type": "text", "text": "正文第一段,内容足够长,用来做页归属与短页阈值的参照。",
         "page_idx": 0},
        # 第 2 页:有版面区域、没有可识别文字 → no_text(不判成 blank)
        {"type": "text", "text": "", "page_idx": 1, "bbox": [0, 0, 100, 100]},
    ]
    work = _work(tmp_path, md, evidence, total_pages=3)
    report = build_page_review(work)

    assert report["available"] is True
    assert report["total_pages"] == 3
    assert [p["page"] for p in report["pages"]] == [1, 2, 3]
    flags = {p["page"]: {f["code"] for f in p["flags"]} for p in report["pages"]}
    # 第 3 页:证据层里什么都没有 → blank
    assert "blank" in flags[3]
    # 第 2 页:区域无文字 → no_text(不判成 blank)
    assert "no_text" in flags[2]
    assert "blank" not in flags[2]
    # 每页都带 IR 块 id,来源关系可追
    assert report["pages"][0]["blocks"]
    assert report["pages"][0]["blocks"][0]["id"]
    assert report["summary"]["blank"] == 1
    assert report["summary"]["no_text"] == 1


def test_short_and_suspicious_pages_are_hints_only(tmp_path: Path) -> None:
    long = "长" * 400 + "。"
    short = "只有一句。"
    md = f"# 章\n\n{long}\n\n{short}\n"
    evidence = [
        {"type": "text", "text": "章", "page_idx": 0},
        {"type": "text", "text": long, "page_idx": 0},
        {"type": "text", "text": short, "page_idx": 1},
        {"type": "text", "text": "乱码\ufffd\ufffd\ufffd\ufffd\ufffd 这一段几乎全是替换字符,\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd",
         "page_idx": 2},
    ]
    # 让 md 与证据数量对得上:把乱码段也写进 md(页码归属只在证据层)
    md = f"# 章\n\n{long}\n\n{short}\n\n乱码\ufffd\ufffd\ufffd\ufffd\ufffd 这一段几乎全是替换字符,\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd\n"
    work = _work(tmp_path, md, evidence, total_pages=3)
    report = build_page_review(work)
    flags = {p["page"]: {f["code"] for f in p["flags"]} for p in report["pages"]}
    assert "short" in flags[2], "短页只提示"
    assert "suspicious" in flags[3], "替换字符比例高 → 疑似乱码"
    assert all(f["level"] in {"info", "warning"} for p in report["pages"] for f in p["flags"])


def test_table_pages_are_flagged_for_manual_check(tmp_path: Path) -> None:
    md = "# 章\n\n| a | b |\n| --- | --- |\n| 1 | 2 |\n"
    evidence = [
        {"type": "text", "text": "章", "page_idx": 0},
        {"type": "table", "table_body": "| a | b |\n| --- | --- |\n| 1 | 2 |", "page_idx": 0},
    ]
    work = _work(tmp_path, md, evidence, total_pages=1)
    report = build_page_review(work)
    codes = {f["code"] for f in report["pages"][0]["flags"]}
    assert "table" in codes


def test_missing_work_dir_is_reported_not_faked(tmp_path: Path) -> None:
    report = build_page_review(tmp_path / "nowhere.epub", tmp_path / "work")
    assert report["available"] is False
    assert report["pages"] == []
    assert report["notes"], "必须说明为什么没有数据"


def test_ai_output_names_map_back_to_the_original_work_dir(tmp_path: Path) -> None:
    """`书名-AI优化[-N].epub` / `书名-恢复[-N].epub` 仍要能找到 `work/书名`。"""
    md = "# 章\n\n正文。\n"
    work = _work(tmp_path, md, [{"type": "text", "text": "正文。", "page_idx": 0}], 1)
    assert work.name == "book"
    out = tmp_path / "out"
    out.mkdir()
    for name in ("book-AI优化.epub", "book-AI优化-2.epub", "book-恢复.epub", "book-恢复-3.epub"):
        report = build_page_review(out / name, tmp_path / "work")
        assert report["available"] is True, name
        assert report["total_pages"] == 1, name


def test_render_page_writes_a_real_image(tmp_path: Path) -> None:
    import pymupdf

    pdf = tmp_path / "one.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 100), "Page one")
    doc.save(pdf)
    doc.close()

    out = tmp_path / "img" / "p1.jpg"
    info = render_page(pdf, 1, out)
    assert Path(info["image"]).is_file()
    assert out.stat().st_size > 500


def test_pdf_text_is_compared_line_by_line(tmp_path: Path) -> None:
    """逐字比对(v0.6.4):漏行、疑似错字、多行都要标记,且只提示不改写。"""
    import pymupdf

    rows = [
        "Line one: this text is fully preserved in the parsed output.",
        "Line two: this sentence is dropped entirely from the parsed output.",
        "Line three: this text has a single typo in the parsed output.",
    ]
    pdf = tmp_path / "book.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    for i, line in enumerate(rows):
        page.insert_text((72, 90 + i * 24), line)
    doc.save(pdf)
    doc.close()

    parsed = "\n".join([
        rows[0],
        # 第二行整行丢掉 → text_loss
        rows[2].replace("single", "singl"),
        # 原页没有的整行 → text_extra
        "Extra line: this line does not exist on the original page.",
    ])
    md = f"# 章\n\n{parsed}\n"
    work = _work(tmp_path, md, [{"type": "text", "text": parsed, "page_idx": 0}], total_pages=1)
    report = build_page_review(work)
    page = report["pages"][0]
    diff = page["diff"]

    assert diff["comparable"] is True
    assert diff["missing_lines"] == 1, "整行消失必须算漏行"
    assert diff["changed_lines"] == 1, "位置对得上、只有一个字符不同 → 疑似错字"
    assert diff["extra_lines"] >= 1, "解析里多出的整行要如实标出"
    assert 0 < diff["coverage"] < 1
    codes = {f["code"] for f in page["flags"]}
    assert "text_loss" in codes
    assert "text_diff" in codes
    assert "text_extra" in codes
    assert all(f["level"] in {"info", "warning"} for f in page["flags"])
    assert report["summary"]["pages_compared"] == 1


def test_pages_without_a_pdf_text_layer_are_not_judged(tmp_path: Path) -> None:
    """扫描页没有文字层:判不了就明说,不写成「没问题」。"""
    import pymupdf

    pdf = tmp_path / "book.pdf"
    doc = pymupdf.open()
    doc.new_page()  # 空白页,没有文字层
    doc.save(pdf)
    doc.close()

    parsed = "这一页是扫描图版,解析文本来自 OCR,但原页没有可提取的文字层。"
    md = f"# 章\n\n{parsed}\n"
    work = _work(tmp_path, md, [{"type": "text", "text": parsed, "page_idx": 0}], total_pages=1)
    report = build_page_review(work)
    page = report["pages"][0]
    assert page["diff"]["comparable"] is False
    assert page["diff"]["reason"]
    codes = {f["code"] for f in page["flags"]}
    assert "pdf_no_text" in codes
    assert "text_loss" not in codes
