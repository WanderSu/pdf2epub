"""T4 双栏阅读顺序回归 —— 真实样本 `samples/pdfs/双栏测试.pdf`。

这是「失败样本先行」的那份失败样本(不是现场合成):修复前 `book.md` 出现两种失败:

- 模式 A(行主序交替):左栏第 N 段 → 右栏第 N 段 → 左栏第 N+1 段 …;
- 模式 B(同高行并块致残):第 1 页左右栏第 4 段 y 相同,被并成一句乱文,
  左栏句子被右栏整句拦腰插断 —— 字符一个不少,双层校验 `verify 0/0` 抓不到。

本文件从 QA 侧锁死三件事(lead 评审口径):
1. 顺序:每一页「左栏第 N 段」都在「右栏第 N 段」之前(栏优先),左栏 1→4、右栏 1→4;
2. 完整性:每个段落标记恰好出现一次,且第 4 段不被插断(模式 B 消失);
3. 证据层不破:`evidence.json` 的 `page_idx` 逐页正确,不把第 2 页文字归到第 1 页。

依赖 T4 修复(栏优先重排);在修复前的 main 上顺序/完整性断言应是 RED,修后 GREEN。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from pdf2epub.backends.pymupdf_backend import PyMuPDFBackend

ROOT = Path(__file__).resolve().parent.parent
TWO_COLUMN = ROOT / "samples" / "pdfs" / "双栏测试.pdf"

pytestmark = pytest.mark.skipif(
    not TWO_COLUMN.exists(), reason=f"缺少真实样本 {TWO_COLUMN.name}")


def _convert(work: Path):
    return PyMuPDFBackend(write_images=True).convert(TWO_COLUMN, work)


def _compact(text: str) -> str:
    """去掉空白,只比字符序列(清理规则可能改动空格/换行)。"""
    return "".join(text.split())


def _page_md(md: str) -> list[str]:
    """按 `<!-- page N -->` 切页(丢掉开头的空段)。"""
    parts = re.split(r"<!--\s*page\s+\d+\s*-->", md)
    return [p for p in parts[1:] if p.strip()]


#: 样本段落标记(按期望的栏优先顺序:先左栏 1→4/1→3,再右栏)。
#: 第 1 页左栏第一段原文是「左栏第一段内容,…」,没有冒号,标记仍唯一。
PAGE_MARKERS = [
    ["左栏第一段", "左栏第二段", "左栏第三段", "左栏第四段",
     "右栏第一段", "右栏第二段", "右栏第三段", "右栏第四段"],
    ["续页左栏第一段", "续页左栏第二段", "续页左栏第三段",
     "续页右栏第一段", "续页右栏第二段", "续页右栏第三段"],
]


def test_two_column_sample_reading_order_column_first(tmp_path) -> None:
    """真实双栏样本:每页严格栏优先(左栏全部段落 → 右栏全部段落)。"""
    result = _convert(tmp_path / "work")
    md = result.book_md.read_text(encoding="utf-8")
    pages = _page_md(md)
    assert len(pages) == 2, f"页码注释应有 2 页,实际 {len(pages)}"

    for page_idx, (page_md, markers) in enumerate(zip(pages, PAGE_MARKERS, strict=True)):
        compact = _compact(page_md)
        positions = [compact.index(m) for m in markers]   # 缺一个就抛 ValueError
        assert positions == sorted(positions), (
            f"第 {page_idx + 1} 页顺序不是栏优先:"
            f"{list(zip(markers, positions, strict=True))}")


def test_two_column_sample_completeness_each_marker_once(tmp_path) -> None:
    """重排是块的置换不是改写:每页每个段落标记恰好出现一次。"""
    result = _convert(tmp_path / "work")
    pages = _page_md(result.book_md.read_text(encoding="utf-8"))
    assert len(pages) == 2
    for page_md, markers in zip(pages, PAGE_MARKERS, strict=True):
        compact = _compact(page_md)
        for marker in markers:
            assert compact.count(marker) == 1, (
                f"标记 {marker!r} 在第 {pages.index(page_md) + 1} 页出现 "
                f"{compact.count(marker)} 次")


def test_fourth_paragraph_not_interleaved(tmp_path) -> None:
    """模式 B 回归:第 1 页左右栏第 4 段同高,不得被并块拦腰插断。

    修复前的乱文:左栏第四段开头 + 右栏第四段整句 + 左栏第四段结尾混在一起。
    """
    result = _convert(tmp_path / "work")
    compact = _compact(result.book_md.read_text(encoding="utf-8"))

    left4 = compact.index("左栏第四段")
    right4 = compact.index("右栏第四段")
    assert left4 < right4, "左栏第四段必须先于右栏第四段"

    left4_text = compact[left4:right4]
    right4_text = compact[right4:]
    assert "工具应当先识别栏结构" in left4_text
    assert "组织段落" in left4_text
    assert "如果提取后左右栏文字混在一起" not in left4_text, (
        "左栏第四段被右栏第四段整句插断(模式 B 复发)")
    assert "如果提取后左右栏文字混在一起" in right4_text
    assert "将严重损害可读性" in right4_text


def test_evidence_layer_page_attribution_kept(tmp_path) -> None:
    """证据层不破:栏内重排不跨页,page_idx 仍逐页正确。"""
    work = tmp_path / "work"
    _convert(work)
    evidence = json.loads((work / "evidence.json").read_text(encoding="utf-8"))
    assert evidence["backend"] == "pymupdf"
    assert evidence["total_pages"] == 2

    items = evidence["items"]
    page0 = "".join(item["text"] for item in items if item["page_idx"] == 0)
    page1 = "".join(item["text"] for item in items if item["page_idx"] == 1)

    assert "左栏第一段" in page0 and "右栏第一段" in page0
    assert "续页左栏第一段" in page1 and "续页右栏第一段" in page1
    # 第 2 页的文字不能被错标到第 1 页(hybrid/rag 路径缺 page_number 时会出现)
    assert "续页" not in page0
    assert "介绍双栏排版的背景" not in page1      # 第 1 页左栏首段正文
    assert "跨页时双栏文本的连续性" in page1      # 第 2 页左栏首段正文


def test_full_pipeline_two_column_sample_zero_warnings(tmp_path) -> None:
    """端到端:真实双栏样本走完 提取→清理→EPUB→双层校验,且顺序仍为栏优先。"""
    import pdf2epub.batch as batch

    cfg = {"pymupdf": {"write_images": True, "bold_fonts": []}}
    results = batch.process_batch(
        [TWO_COLUMN], config=copy_cfg(cfg), backend_override="pymupdf",
        work_root=tmp_path / "work", output_dir=tmp_path / "out", force=True,
    )
    assert [r.status for r in results] == ["done"], [r.error for r in results]
    result = results[0]
    assert result.verify.startswith("0 失败 0 警告"), result.verify

    book_md = tmp_path / "work" / batch.sanitize_name(TWO_COLUMN.stem) / "book.md"
    compact = _compact(book_md.read_text(encoding="utf-8"))
    markers = [m for markers in PAGE_MARKERS for m in markers]
    positions = [compact.index(m) for m in markers]
    assert positions == sorted(positions), "端到端产物顺序被破坏"


def copy_cfg(cfg: dict) -> dict:
    """轻量深拷贝(避免测试之间共享可变 config 字典)。"""
    return json.loads(json.dumps(cfg))
