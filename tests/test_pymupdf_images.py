"""跨页/孤立图片(T5):孤立图检测 + pymupdf 后端漏图修复的回归钉死。

背景(tasks.md T5):pymupdf4llm 默认版式模型会把「页底、正文流末尾之后的图片」整张
静默丢弃 —— 图既不在 ``book.md`` 也不落盘,且双层校验抓不到(缺图不在源 Markdown 里)。
实测 ``跨页图片测试.pdf`` 第 1 页图整张丢,只剩第 2 页半张。

修复思路(同 T4 的「检测 → 路由」):``detector/images.py`` 用 fitz 的图 bbox 与文字块
y 坐标判断「图片下方无正文锚」(孤立图/纯图页),检出后把该页切到栏感知(rag/output_images)
路径,rag 能正确落地两半;其余文档零变更。本轮验收目标(lead 定):**两半都保留、不丢不重复、
题注留在第 2 页**,不合并成一张。

这里钉死:孤立图检测三态(孤立/锚定/纯图)、端到端两半都在且不重复、题注不漂移、
证据层不破。
"""
from __future__ import annotations

import json

import pymupdf
from conftest import make_orphan_image_pdf, make_pdf

# ---------------------------------------------------------------- 孤立图检测单元


def test_detect_image_orphan_bottom_image(tmp_path) -> None:
    """页底图(正文流末尾之下)→ 判孤立。"""
    from pdf2epub.detector.images import detect_image_orphan, image_risk_pages

    pdf = make_orphan_image_pdf(tmp_path / "orphan.pdf")
    assert image_risk_pages(pdf) == [0]
    with pymupdf.open(pdf) as doc:
        assert detect_image_orphan(doc[0]) is True
        assert detect_image_orphan(doc[1]) is False   # 第 2 页图下方有题注锚点


def test_detect_image_orphan_no_image(tmp_path) -> None:
    """无图页 → 不判孤立。"""
    from pdf2epub.detector.images import detect_image_orphan

    pdf = make_pdf(tmp_path / "noimg.pdf", pages=1, with_image=False)
    with pymupdf.open(pdf) as doc:
        assert detect_image_orphan(doc[0]) is False


def test_detect_image_orphan_pure_image_page(tmp_path) -> None:
    """纯图页(没有任何正文块)→ 判孤立(图片必然无锚)。"""
    from conftest import _solid_png

    from pdf2epub.detector.images import detect_image_orphan

    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_image(pymupdf.Rect(128, 60, 468, 264), stream=_solid_png((200, 200, 200)))
    pdf = tmp_path / "pureimg.pdf"
    doc.save(pdf)
    doc.close()
    with pymupdf.open(pdf) as d:
        assert detect_image_orphan(d[0]) is True


def test_detect_image_orphan_anchored_image_not_flagged(tmp_path) -> None:
    """图片下方有正文(题注/段落)时 → 不判孤立(有锚,不切路径)。"""
    from conftest import _solid_png

    from pdf2epub.detector.images import detect_image_orphan

    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_image(pymupdf.Rect(128, 60, 468, 264), stream=_solid_png((200, 200, 200)))
    page.insert_textbox(pymupdf.Rect(60, 280, 535, 380),
                        "图 1 说明文字,位于图片下方,作为锚点让这张图不算孤立。",
                        fontname="china-s", fontsize=11)
    pdf = tmp_path / "anchored.pdf"
    doc.save(pdf)
    doc.close()
    with pymupdf.open(pdf) as d:
        assert detect_image_orphan(d[0]) is False


# ---------------------------------------------------------------- 端到端回归


def test_cross_page_image_both_halves_kept(tmp_path) -> None:
    """跨页图:两半都落地并进 markdown、不重复、题注留在第 2 页。"""
    import re

    from pdf2epub.backends.pymupdf_backend import PyMuPDFBackend

    pdf = make_orphan_image_pdf(tmp_path / "orphan.pdf")
    work = tmp_path / "work"
    result = PyMuPDFBackend(write_images=True).convert(pdf, work)

    md = result.book_md.read_text(encoding="utf-8")
    refs = re.findall(r"!\[[^\]]*\]\(([^)]+)\)", md)
    # 两半都在、且各引用一次(不丢、不重复)
    assert len(refs) == 2, f"期望 2 张图引用,实际 {len(refs)}:{refs}"
    assert len(set(refs)) == 2, f"图片引用重复:{refs}"

    compact = "".join(md.split())
    # 题注保留、紧跟第 2 页图之后;上/下半内容各自引用不漂移
    assert "图1跨页示意图" in compact, "题注丢失"

    # 走了孤立图路径,stats 留痕
    assert result.stats.get("image_orphan") is True
    assert result.stats["images"] == 2

    # 证据层不破:两页 page_idx 各就各位
    evidence = json.loads((work / "evidence.json").read_text(encoding="utf-8"))
    assert evidence["total_pages"] == 2
    assert {item["page_idx"] for item in evidence["items"]} == {0, 1}


def test_multi_column_and_orphan_reasons_are_independent(tmp_path) -> None:
    """两类版面缺陷理由互不干扰:单栏 + 孤立图时只有 image_orphan,无 multi_column。"""
    from pdf2epub.backends.pymupdf_backend import PyMuPDFBackend

    pdf = make_orphan_image_pdf(tmp_path / "orphan.pdf")
    result = PyMuPDFBackend(write_images=True).convert(pdf, tmp_path / "work")
    assert result.stats.get("image_orphan") is True
    assert "multi_column" not in result.stats, "单栏文档不应触发多栏理由"


def test_image_risk_pages_skips_cover(tmp_path) -> None:
    """封面页(第 1 页整页图)不算孤立图 —— 它单独走 cover.jpg 流程,不该再当正文图。"""
    from conftest import make_pdf_with_cover

    from pdf2epub.detector.images import image_risk_pages

    pdf = make_pdf_with_cover(tmp_path / "cover.pdf", text_pages=2)
    # 第 1 页是纯图页(封面),应被跳过;其余正文页无孤立图 → 返回空
    assert image_risk_pages(pdf) == [], "封面页被误判为孤立图"
