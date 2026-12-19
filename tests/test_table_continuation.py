"""T7 复杂表格(跨页续表合并)—— 真实样本 + 合成变体回归。

失败样本先行:真实 `samples/pdfs/复杂表格测试.pdf` 的第 1 页主表(4 数据行)与第 2 页
`## 表 1(续)` + 重复表头 + 4 数据行(共 8 数据行)在修复前被拆成 2 张表(`md_tables=2`),
`verify/content` 仍 0/0 —— 双层校验抓不到「表格被页边界截断」。

lead 定的 T7 口径:
1. 只认显式续标记(`表 N(续)` / `表 N 续` / `续表`),主表/续表表头+分隔行逐字节相同才合并;
2. 三条可撤销 Patch(replace_text 主表追加数据行 → delete 续题注 → delete 续表),
   带 before/after 哈希与 depends_on,进 clean-report.json / clean.diff;
3. 表头不一致只产 suggested(不自动改写、不走产物告警通道);
4. 「表 1 合并单元格与跨页表格」原题注保留、合并单元格空列保序。

依赖 T7 修复:修复前 main 上合并断言 RED;修后 GREEN。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "samples" / "pdfs" / "复杂表格测试.pdf"

pytestmark = pytest.mark.skipif(
    not SAMPLE.exists(), reason=f"缺少真实样本 {SAMPLE.name}")

TABLE_SEP_RE = re.compile(
    r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$", re.M)

#: 合并后应恰好出现一次的 8 个数据行(4+4;表头行与分隔行不算数据行)
DATA_ROWS = [
    "|第一组|样本数|120||",
    "|第一组|平均页数|318||",
    "|第一组|平均耗时(秒)|42.5||",
    "|第二组|样本数|96||",
    "|第二组|平均页数|275||",
    "|第二组|平均耗时(秒)|38.1||",
    "|第三组|样本数|64||",
    "|第三组|识别警告数|3||",
]
HEADER = "|分组||指标|数值|"


def _compact(text: str) -> str:
    return "".join(text.split())


def test_real_sample_complex_table_merged_end_to_end(tmp_path) -> None:
    """真实样本端到端:一张表、表头一次、8 数据行各一次、续题注消失、原题注保留。"""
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
    compact = _compact(md)

    # 合并成 1 张表(Markdown 表头分隔行只出现 1 次)
    assert len(TABLE_SEP_RE.findall(md)) == 1, "跨页续表应合并为 1 张表"
    assert compact.count(_compact(HEADER)) == 1, "表头应只出现一次"
    for row in DATA_ROWS:
        assert compact.count(_compact(row)) == 1, f"数据行 {row!r} 缺失或重复(完整性)"

    # 续表题注消失、原题注保留、后续正文不丢
    assert "表1(续)" not in compact, "续表题注未删除"
    assert "表1合并单元格与跨页表格" in compact, "原表题注被误删"
    assert "续表结束后正文继续" in compact, "续表后的正文丢失"

    # EPUB 侧也是 1 张表、结构/内容校验零失败零警告
    assert result.epub is not None and result.epub.exists()
    structure = verify_epub(result.epub)
    assert structure.errors == [] and structure.warnings == []
    assert structure.stats["tables"] == 1


def test_real_sample_clean_report_has_three_traceable_patches(tmp_path) -> None:
    """三条 Patch 可追溯:replace + 2 delete,均 applied,带 before/after 哈希与 depends_on;diff 可查。"""
    import pdf2epub.batch as batch

    cfg = {"pymupdf": {"write_images": True, "bold_fonts": []}}
    results = batch.process_batch(
        [SAMPLE], config=cfg, backend_override="pymupdf",
        work_root=tmp_path / "work", output_dir=tmp_path / "out", force=True,
    )
    assert [r.status for r in results] == ["done"], [r.error for r in results]

    ir_dir = tmp_path / "work" / batch.sanitize_name(SAMPLE.stem) / "ir"
    report = json.loads((ir_dir / "clean-report.json").read_text(encoding="utf-8"))
    patches = [p for p in report["patches"]
               if p["rule_id"] == "merge_table_continuation"]
    assert len(patches) == 3, f"应有 3 条续表合并 Patch,实际 {len(patches)}"

    ops = [p["operation"] for p in patches]
    assert ops == ["replace_text", "delete_block", "delete_block"], ops
    applied = [p for p in patches if p["status"] == "applied"]
    assert len(applied) == 3, "三条 Patch 都应 applied"

    replace = next(p for p in patches if p["operation"] == "replace_text")
    assert replace["before"]["sha256"] and replace["after"]["sha256"]
    for p in patches:
        assert p["before"]["sha256"], f"{p['patch_id']} 缺 before sha256"
    deletions = [p for p in patches if p["operation"] == "delete_block"]
    assert all(p["depends_on"] == replace["patch_id"] for p in deletions), (
        "两条删除都应依赖前置 replace_text(替换失败不留半修复)")
    # 表头一致时报告里不应有提示项(stats 里 3 条都 applied)
    assert report["stats"]["by_rule"].get("merge_table_continuation") == 3

    diff = (ir_dir / "clean.diff").read_text(encoding="utf-8")
    assert "-## 表 1(续)" in diff, "clean.diff 应能看出续题注被删"
    assert "-|分组||指标|数值|" in diff, "clean.diff 应能看出重复表头被删"


def test_continuation_caption_variants_all_recognized() -> None:
    """三种续标记形态都认(含无括号 `表 1 续`),普通题注不误认。"""
    from pdf2epub.clean.rules import _continuation_caption
    from pdf2epub.ir.model import Block, Provenance

    def heading(text: str) -> Block:
        return Block(id="x#m1", kind="heading", text=text, order=1,
                     prov=Provenance("synthetic", "book", 0),
                     kind_confidence="derived", editable=True,
                     md_span=(0, len(text)))

    for text in ("## 表 1(续)", "## 表 1 续", "## 表1续", "## 续表", "续表"):
        assert _continuation_caption(heading(text)) is not None, text
    for text in ("## 表 1 合并单元格与跨页表格", "## 表 1", "## 第二章 复杂表格"):
        assert _continuation_caption(heading(text)) is None, text


def test_header_mismatch_only_suggested_and_zero_warnings(tmp_path) -> None:
    """续标记成立但表头不一致:只产 suggested、正文不动,且产物校验零告警。"""
    import pdf2epub.batch as batch

    md_text = (
        "# 第二章 复杂表格\n\n"
        "表 1 示例表\n\n"
        "|分组||指标|数值|\n|---|---|---|---|\n"
        "|第一组|样本数|120||\n|第一组|平均页数|318||\n\n"
        "## 表 1(续)\n\n"
        "|分组||指标|数量|\n|---|---|---|---|\n"
        "|第二组|样本数|96||\n|第二组|平均页数|275||\n"
    )
    src = tmp_path / "mismatch.md"
    src.write_text(md_text, encoding="utf-8")

    results = batch.process_batch(
        [src], config={}, work_root=tmp_path / "work",
        output_dir=tmp_path / "out", force=True,
    )
    assert [r.status for r in results] == ["done"], [r.error for r in results]
    result = results[0]
    # 不能走产物告警通道(正常产物零告警基线)
    assert result.verify.startswith("0 失败 0 警告"), result.verify

    work = tmp_path / "work" / batch.sanitize_name(src.stem)
    out_md = (work / "book.md").read_text(encoding="utf-8")
    assert "表 1(续)" in out_md, "表头不一致时不得自动删除续题注"
    assert len(TABLE_SEP_RE.findall(out_md)) == 2, "表头不一致时两表保持原样"

    report = json.loads((work / "ir" / "clean-report.json").read_text(encoding="utf-8"))
    suggested = [p for p in report["patches"]
                 if p["rule_id"] == "merge_table_continuation"
                 and p["status"] == "suggested"]
    assert suggested, "表头不一致应留下 suggested 提示(不静默吞掉)"
    assert all(p["operation"] for p in suggested)
