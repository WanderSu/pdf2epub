"""多栏阅读顺序(T4):栏检测 + pymupdf 后端栏优先重排的回归钉死。

背景(tasks.md T4):pymupdf4llm 默认的版式模型路径对双栏正文会退化成
「行主序交替 + 同高行并块致残」——内容字符一个不少、只是错位,双层校验抓不到。
修复思路(见 backends/pymupdf_backend.py 与 detector/columns.py):

1. ``detector.columns`` 只在「干净」检出 ≥2 栏时才放行(聚类间有明确空档、无叠压);
2. 后端据此把多栏页切到 pymupdf4llm 的栏感知(rag/column_boxes)路径,其余文档零变更;
3. 证据层(page_idx)不跨页、逐页保持,跨块拼接不会拿错页号。

这里钉死三样(也是 lead 评审要看的):失败样本先行(现场合成两栏 PDF)、
顺序 + 完整性断言、证据层不破。
"""
from __future__ import annotations

import json

import pymupdf
from conftest import make_pdf, make_two_column_pdf


def _column_markers() -> list[str]:
    return [f"{side}栏第{n}段" for side in ("左", "右") for n in (1, 2, 3, 4)]


# ---------------------------------------------------------------- 栏检测单元


def test_detect_columns_two_column_clean(tmp_path) -> None:
    """干净两栏 → 检出一栏以上的栏数(每个左缘簇都是「栏候选」)。"""
    from pdf2epub.detector.columns import detect_columns, multi_column_pages

    pdf = make_two_column_pdf(tmp_path / "tc.pdf")
    assert multi_column_pages(pdf) == [0]
    with pymupdf.open(pdf) as doc:
        assert detect_columns(doc[0]) == 2


def test_detect_columns_single_column(tmp_path) -> None:
    """单栏正文 → 不判定为多栏(保持原顺序)。"""
    from pdf2epub.detector.columns import detect_columns

    pdf = make_pdf(tmp_path / "single.pdf", pages=1, with_image=False)
    with pymupdf.open(pdf) as doc:
        assert detect_columns(doc[0]) < 2


def test_detect_columns_overlapping_not_clean(tmp_path) -> None:
    """两文本区 x 区间重叠、无明确空档 → 宁可不排(判 0),不猜。"""
    from pdf2epub.detector.columns import detect_columns

    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    for y in (150.0, 230.0, 310.0):
        page.insert_textbox(pymupdf.Rect(55, y, 360, y + 40),
                            "左区正文足够长", fontname="china-s", fontsize=10)
        page.insert_textbox(pymupdf.Rect(300, y, 533, y + 40),
                            "右区正文足够长", fontname="china-s", fontsize=10)
    pdf = tmp_path / "ov.pdf"
    doc.save(pdf)
    doc.close()
    with pymupdf.open(pdf) as d:
        assert detect_columns(d[0]) < 2


# ---------------------------------------------------------------- 端到端回归


def test_two_column_reading_order_column_first(tmp_path) -> None:
    """两栏 PDF → 栏优先(左栏先于右栏)、逐栏自上而下,且内容不丢、证据层不破。"""
    from pdf2epub.backends.pymupdf_backend import PyMuPDFBackend

    pdf = make_two_column_pdf(tmp_path / "tc.pdf")
    work = tmp_path / "work"
    result = PyMuPDFBackend(write_images=True).convert(pdf, work)

    md = result.book_md.read_text(encoding="utf-8")
    compact = "".join(md.split())          # 去掉换行/空格,只比字符序列

    markers = _column_markers()
    positions = [compact.index(m) for m in markers]   # index 抛错即「内容丢失」
    assert positions == sorted(positions), (
        f"栏优先顺序被破坏:{list(zip(markers, positions, strict=True))}"
    )
    for m in markers:
        assert compact.count(m) == 1, f"标记 {m!r} 出现次数异常(完整性)"

    # 证据层不破:单页 page_idx=0,后端名正确
    evidence = json.loads((work / "evidence.json").read_text(encoding="utf-8"))
    assert evidence["backend"] == "pymupdf"
    assert evidence["total_pages"] == 1
    assert {item["page_idx"] for item in evidence["items"]} == {0}

    # 走了栏感知路径,stats 留痕
    assert result.stats.get("multi_column") is True


def test_multi_page_two_column_keeps_page_attribution(tmp_path) -> None:
    """跨页双栏:栏内重排不跨页,每页证据层的 page_idx 各自正确。"""
    import re

    from pdf2epub.backends.pymupdf_backend import PyMuPDFBackend

    pdf = make_two_column_pdf(tmp_path / "tc2.pdf", pages=2)
    work = tmp_path / "work"
    result = PyMuPDFBackend(write_images=True).convert(pdf, work)

    md = result.book_md.read_text(encoding="utf-8")
    pages = re.split(r"<!-- page \d+ -->\n", md)[1:]   # 丢掉开头的空段
    assert len(pages) == 2

    markers = [f"{side}栏第{n}段" for side in ("左", "右") for n in (1, 2, 3, 4)]
    for page_md in pages:
        compact = "".join(page_md.split())
        positions = [compact.index(m) for m in markers]
        assert positions == sorted(positions), f"页内栏优先顺序被破坏:{positions}"
        for m in markers:
            assert compact.count(m) == 1, f"页内标记 {m!r} 数量异常(完整性)"

    evidence = json.loads((work / "evidence.json").read_text(encoding="utf-8"))
    assert evidence["total_pages"] == 2
    assert {item["page_idx"] for item in evidence["items"]} == {0, 1}


def test_single_column_unchanged(tmp_path) -> None:
    """单栏文档不触发栏感知路径,行为与改动前一致(stats 无标记)。"""
    from pdf2epub.backends.pymupdf_backend import PyMuPDFBackend

    pdf = make_pdf(tmp_path / "single.pdf", pages=2, with_image=False)
    result = PyMuPDFBackend(write_images=True).convert(pdf, tmp_path / "work")
    assert "multi_column" not in result.stats, "单栏文档不应走栏感知路径"


def test_page_results_keeps_page_number_on_multi_column(tmp_path) -> None:
    """hybrid 流程取非零起页时,rag 路径也要补齐页号(默认布局路径带、rag 不带)。

    若缺这个补丁,rag 路径的 chunk metadata 不含 page_number,下游会退回
    ``i + 1``(位置索引),第 2 页就错标成第 1 页 → 跨块拼接拿错页号。
    """
    from pdf2epub.backends.pymupdf_backend import PyMuPDFBackend

    pdf = make_two_column_pdf(tmp_path / "tc2.pdf", pages=2)
    # 只取第 2 页(0-indexed=1),期望 page_no == 2(1-indexed),而非位置索引 1
    results = PyMuPDFBackend(write_images=True).page_results(
        pdf, tmp_path / "imgs", page_idxs=[1])
    assert [r.page_no for r in results] == [2], "多栏页在 rag 路径下页号错标"
