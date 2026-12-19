"""T5 跨页图片回归 —— 真实样本 `samples/pdfs/跨页图片测试.pdf`。

失败样本先行(修复前 main):PDF 两页各 1 张图(第 1 页上半、第 2 页下半 + 题注),
但 `book.md` 只剩第 2 页那张,第 1 页(纯图页,无文字锚)整张丢 —— 双层校验 `0/0`
抓不到,因为缺的图不在源 Markdown 里,对照没得比。

lead 定的 T5 口径(不合并两半,「两半都保留、不丢不重复」):
1. 第 1 页上半与第 2 页下半各自是独立图片,按页序引用,各引用一次;
2. `md_images` 与 EPUB 图片引用一致(不含封面部分对得上),不丢、不重复;
3. 题注留在第 2 页图下方,不漂移、不变正文。

依赖 T5 修复:修复前 main 上「第 1 页有图」断言 RED;修后 GREEN。
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest

from pdf2epub.backends.pymupdf_backend import PyMuPDFBackend

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "samples" / "pdfs" / "跨页图片测试.pdf"

pytestmark = pytest.mark.skipif(
    not SAMPLE.exists(), reason=f"缺少真实样本 {SAMPLE.name}")

IMG_RE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)\)")
PAGE_SPLIT_RE = re.compile(r"<!--\s*page\s+\d+\s*-->")


def _convert(work: Path):
    return PyMuPDFBackend(write_images=True).convert(SAMPLE, work)


def _pages(md: str) -> list[str]:
    return [p for p in PAGE_SPLIT_RE.split(md)[1:] if p.strip()]


def _compact(text: str) -> str:
    return "".join(text.split())


def test_both_halves_extracted_one_image_per_page(tmp_path) -> None:
    """第 1 页上半与第 2 页下半各自独立成图、按页序引用(修复前第 1 页被丢)。"""
    result = _convert(tmp_path / "work")
    md = result.book_md.read_text(encoding="utf-8")
    pages = _pages(md)
    assert len(pages) == 2, f"应有 2 个页单元,实际 {len(pages)}"

    page1_imgs = IMG_RE.findall(pages[0])
    page2_imgs = IMG_RE.findall(pages[1])
    assert len(page1_imgs) == 1, (
        f"第 1 页(纯图页)应有 1 张图,实际 {len(page1_imgs)}: {page1_imgs}")
    assert len(page2_imgs) == 1, (
        f"第 2 页应有 1 张图,实际 {len(page2_imgs)}: {page2_imgs}")
    assert page1_imgs[0] != page2_imgs[0], "上下两半必须是两张独立图片,不得共用引用"


def test_images_not_lost_not_duplicated_and_files_exist(tmp_path) -> None:
    """全篇恰好 2 个图片引用、文件存在且两半内容不同;每个引用恰好出现一次。"""
    result = _convert(tmp_path / "work")
    md = result.book_md.read_text(encoding="utf-8")
    refs = IMG_RE.findall(md)

    assert len(refs) == 2, f"应有 2 个图片引用,实际 {len(refs)}: {refs}"
    assert len(set(refs)) == 2, f"图片引用重复: {refs}"
    for ref in refs:
        assert md.count(f"]({ref})") == 1, f"图片 {ref} 被引用多次"

    digests = []
    for ref in refs:
        img = result.book_md.parent / ref
        assert img.is_file(), f"Markdown 引用的图片未落盘: {ref}"
        assert img.stat().st_size > 0
        digests.append(hashlib.sha256(img.read_bytes()).hexdigest())
    assert len(set(digests)) == 2, "上下两半落盘内容相同(疑似重复导出同一张)"


def test_caption_stays_on_page_two_below_its_image(tmp_path) -> None:
    """题注「图 1 跨页示意图」留在第 2 页、位于该页图片之后,不漂移、不成正文。"""
    result = _convert(tmp_path / "work")
    md = result.book_md.read_text(encoding="utf-8")
    pages = _pages(md)
    assert "图 1 跨页示意图" not in _compact(pages[0]), "题注漂到第 1 页"

    page2 = _compact(pages[1])
    img_pos = page2.index("](images/")
    caption_pos = page2.index("图1跨页示意图")
    assert img_pos < caption_pos, "题注应在第 2 页图片下方"
    assert "上半在第1页" in page2 and "下半在第2页" in page2
    # 题注是独立一行(不并入下一段正文)
    raw_page2 = pages[1]
    caption_line = next(line for line in raw_page2.splitlines()
                        if "图 1 跨页示意图" in line)
    assert "读完这张跨页图后" not in caption_line


def test_full_pipeline_epub_image_count_matches_markdown(tmp_path) -> None:
    """端到端:EPUB 图片引用(不含封面)与 Markdown 一致,双层校验 0/0。"""
    import pdf2epub.batch as batch
    from pdf2epub.epub.verify import verify_epub

    cfg = {"pymupdf": {"write_images": True, "bold_fonts": []}}
    results = batch.process_batch(
        [SAMPLE], config=cfg, backend_override="pymupdf",
        work_root=tmp_path / "work", output_dir=tmp_path / "out", force=True,
    )
    assert [r.status for r in results] == ["done"], [r.error for r in results]
    result = results[0]
    assert result.verify.startswith("0 失败 0 警告"), result.verify

    work = tmp_path / "work" / batch.sanitize_name(SAMPLE.stem)
    md = (work / "book.md").read_text(encoding="utf-8")
    md_images = len(IMG_RE.findall(md))
    assert md_images == 2

    assert result.epub is not None and result.epub.exists()
    structure = verify_epub(result.epub)
    assert structure.errors == [] and structure.warnings == []
    body_images = structure.stats["images"] - (1 if structure.stats.get("cover") else 0)
    assert body_images == md_images, (
        f"EPUB 正文图片 {body_images} 与 Markdown 图片 {md_images} 不一致")
