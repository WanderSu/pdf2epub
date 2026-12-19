"""cross-page 续表合并规则(merge_table_continuation)的行为测试(T7)。

覆盖:
- 正常合并:两个 table 块 + 「表 N(续)」题注 → 一张表 + 表头一次 + 数据行恰好一次;
- 三种续标记形态:``表 1(续)`` / ``表 1 续`` / ``续表``;
- 表头不一致 → 只产 suggested、正文一字不动、不报警告;
- 依赖链:前置替换失败 → 续表删除按 prerequisite_missing 跳过,不留半合并;
- 幂等:第二次运行零提案;
- 撤销:apply → revert 逐字节还原。

夹具全部合成,不含真实书籍正文。
"""
from __future__ import annotations

from pdf2epub.clean import apply_patches, propose_merge_table_continuation, revert_patches
from pdf2epub.ir import build_ir, render_ir
from pdf2epub.ir.model import Block, BookIR, Provenance

MD = """\
# 第二章 复杂表格

表 1 合并单元格与跨页表格

|分组||指标|数值|
|---|---|---|---|
|第一组|样本数|120||
|第一组|平均页数|318||
|第一组|平均耗时(秒)|42.5||
|第二组|样本数|96||

<!-- page 2 -->
## 表 1(续)

|分组||指标|数值|
|---|---|---|---|
|第二组|平均页数|275||
|第二组|平均耗时(秒)|38.1||
|第三组|样本数|64||
|第三组|识别警告数|3||

续表结束后正文继续。
"""

#: 合并后应恰好出现一次的数据行(MD 里两表数据行去重后的全集)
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


def _ir(md: str = MD) -> BookIR:
    return build_ir(md, source="synthetic.md", backend="synthetic", total_pages=2)


def _apply(md: str = MD):
    ir = _ir(md)
    proposal = propose_merge_table_continuation(ir)
    if not proposal.patches:
        return render_ir(ir), (), ir
    result = apply_patches(ir, proposal.patches, started_at=0, finished_at=0)
    return render_ir(result.ir), result.report.patches, result.ir


def test_merge_table_continuation_single_table(tmp_path) -> None:
    """两表 + 续标记 → 一张表,表头一次、8 数据行各一次、题注消失。"""
    md, patches, _ = _apply()
    compact = "".join(md.split())

    # 表头 + 分隔行各一次
    assert compact.count("|分组||指标|数值||---") == 1, "表头/分隔行应对齐且只出现一次"
    # 每个数据行恰好一次(不丢、不重复)
    for row in DATA_ROWS:
        assert compact.count("".join(row.split())) == 1, f"数据行 {row!r} 缺失或重复"
    # 续表题注消失、原题注保留
    assert "表1(续)" not in compact, "续表题注未删除"
    assert "表1合并单元格与跨页表格" in compact, "原表题注被误删"

    # 三条 Patch:replace(主表) + delete(题注) + delete(续表),删除依赖 replace
    ops = [p.operation for p in patches if p.status == "applied"]
    assert ops == ["replace_text", "delete_block", "delete_block"], ops
    dels = [p for p in patches if p.operation == "delete_block" and p.status == "applied"]
    assert len(dels) == 2
    assert all(p.depends_on for p in dels), "两条删除都应依赖前置替换成功"


def test_merge_table_continuation_idempotent() -> None:
    """第二次运行零提案(重复执行不改再改)。"""
    _, _, ir = _apply()
    again = propose_merge_table_continuation(ir)
    assert not again.patches, "已合并的书不应再产出续表提案"


def test_merge_table_continuation_revert_roundtrip() -> None:
    """apply → revert 逐字节还原原始 markdown。"""
    ir = _ir()
    proposal = propose_merge_table_continuation(ir)
    result = apply_patches(ir, proposal.patches, started_at=0, finished_at=0)
    merged = render_ir(result.ir)
    assert merged != MD                # 确实改了

    reverted = revert_patches(result.ir, result.report, finished_at=0)
    assert render_ir(reverted.ir) == MD, "撤销后应逐字节还原"


def test_header_mismatch_only_suggests() -> None:
    """续标记成立但表头不一致 → 只产 suggested、正文一字不动。"""
    md = MD.replace("## 表 1(续)\n\n|分组||指标|数值|",
                    "## 表 1(续)\n\n|分组||指标|数量|")
    out, patches, _ = _apply(md)
    # 正文不被改写(两表仍在、题注仍在)
    assert out == md, "表头不一致时不应改动正文"
    suggested = [p for p in patches if p.status == "suggested"]
    assert suggested, "应有一条 suggested 记录提示「疑似续表未合并」"


def test_continuation_caption_variants(tmp_path) -> None:
    """三种续标记形态都要认:``表 1(续)`` / ``表 1 续`` / ``续表``。"""
    from pdf2epub.clean.rules import _continuation_caption
    from pdf2epub.ir.model import Block

    def blk(text: str) -> Block:
        return Block(id="x#m1", kind="heading", text=text, order=1,
                     prov=Provenance("synthetic", "book", 0),
                     kind_confidence="derived", editable=True, md_span=(0, len(text)))

    for txt in ("## 表 1(续)", "## 表 1 续", "## 表1续", "## 续表"):
        assert _continuation_caption(blk(txt)) is not None, txt
    for txt in ("## 表 1 合并单元格", "## 表 1", "正文段落"):
        assert _continuation_caption(blk(txt)) is None, txt


def test_replace_failure_blocks_delete() -> None:
    """依赖链:若前置 replace_text 失败(表头文本被外部改过),续表不删。"""
    ir = _ir()
    proposal = propose_merge_table_continuation(ir)
    # 构造一个 before 哈希对不上的场景:篡改主表块的正文后再应用
    tampered = render_ir(ir).replace("|第二组|样本数|96||", "|第二组|样本数|XX||", 1)
    ir2 = build_ir(tampered, source="synthetic.md", backend="synthetic", total_pages=2)
    result = apply_patches(ir2, proposal.patches, started_at=0, finished_at=0)
    out = render_ir(result.ir)
    # 续表块与题注仍在(两条删除都被前置替换失败挡住,不留半修复),内容不丢
    assert "|第三组|识别警告数|3||" in out, "续表数据在替换失败时不应被删"
    assert "表 1(续)" in out, "替换失败时题注也不应被删(不留半修复)"
