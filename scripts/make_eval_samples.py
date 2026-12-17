#!/usr/bin/env python3
"""生成评测样本集缺失类目的合成 PDF(T1)。

`samples/pdfs/` 已有的 6 类样本覆盖:单栏中文电子书(含图片/脚注)、双栏、
公式、扫描版、扫描版公式、混合型。v0.7.x 解析质量专项还缺三类:

- `跨页图片测试.pdf`       一张图跨页拆成上下两半,跨页题注
- `复杂表格测试.pdf`       合并单元格 + 跨页续表
- `特殊字符测试.pdf`       真实上下标排版、希腊字母、符号、拉丁扩展、生僻汉字

产物写入 `samples/pdfs/`,随后运行:

    uv run python scripts/make_eval_samples.py
    uv run python scripts/eval_samples.py --update-manifest

固定 metadata 并使用 `no_new_id=True`,同版本 PyMuPDF 重建应得到相同字节
(哈希以 `samples/eval/manifest.json` 为准;若 PyMuPDF 版本变化导致字节不同,
评测脚本会把哈希不符标为 `spec_mismatch`,需人工确认后重算清单)。

不新增依赖:只用已装的 PyMuPDF。
"""
from __future__ import annotations

from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "samples" / "pdfs"
FONT = "china-s"   # PyMuPDF 内置简体中文字体
META = {
    "title": "pdf2epub 评测样本",
    "author": "pdf2epub eval",
    "creationDate": "D:20261217000000Z",
    "modDate": "D:20261217000000Z",
}


def _save(doc: pymupdf.Document, name: str) -> None:
    """固定元数据并禁止重写文件 ID,保证可重建。"""
    doc.set_metadata(META)
    path = OUT / name
    doc.save(path, garbage=3, deflate=True, no_new_id=True)
    print(f"OK: {path} ({doc.page_count} 页)")


def _figure_half(top: bool, width: int = 400, height: int = 240) -> bytes:
    """现场画一张跨页示意图的一半(上蓝下绿,带横线),内存返回 PNG。

    上/下两半各自是独立图片,物理上位于相邻两页 —— 正是跨页图片要识别的形态。
    """
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, width, height))
    base = (170, 200, 230) if top else (180, 215, 180)
    pix.set_rect(pix.irect, base)
    for y in range(40, height, 80):
        pix.set_rect(pymupdf.IRect(30, y, width - 30, y + 6), (60, 80, 110))
    return pix.tobytes("png")


def make_cross_page_image() -> None:
    """跨页图片:同一张图的上半在第 1 页、下半在第 2 页,题注在第 2 页。"""
    doc = pymupdf.open()
    w, h = 595, 842
    m = 60
    png_top = _figure_half(True)
    png_bottom = _figure_half(False)
    fig_w, fig_h = 340, 204   # 每半页图 340x204(与 400x240 同比例)

    # 第 1 页:正文 + 图上半
    p = doc.new_page(width=w, height=h)
    p.insert_textbox(pymupdf.Rect(m, 60, w - m, 100), "第三章 跨页插图",
                     fontname=FONT, fontsize=18)
    p.insert_textbox(
        pymupdf.Rect(m, 110, w - m, 190),
        "本章用于验证跨页图片的识别:图 1 是一张跨页示意图,上半部分排在第 1 页底部,"
        "下半部分连同题注排在第 2 页顶部。提取工具不应把它拆成两张互不相关的图,"
        "也不应重复或遗漏其中一半。",
        fontname=FONT, fontsize=11, lineheight=1.7,
    )
    fig_x = (w - fig_w) / 2
    p.insert_image(
        pymupdf.Rect(fig_x, 600, fig_x + fig_w, 600 + fig_h),
        stream=png_top,
    )
    p.insert_textbox(pymupdf.Rect(m, h - 40, w - m, h - 20), "第 1 页",
                     fontname=FONT, fontsize=9, align=pymupdf.TEXT_ALIGN_CENTER)

    # 第 2 页:图下半 + 题注 + 正文
    p = doc.new_page(width=w, height=h)
    p.insert_image(
        pymupdf.Rect(fig_x, 60, fig_x + fig_w, 60 + fig_h),
        stream=png_bottom,
    )
    p.insert_textbox(
        pymupdf.Rect(m, 280, w - m, 315),
        "图 1 跨页示意图(上半在第 1 页,下半在第 2 页)",
        fontname=FONT, fontsize=10, align=pymupdf.TEXT_ALIGN_CENTER,
    )
    p.insert_textbox(
        pymupdf.Rect(m, 340, w - m, 430),
        "读完这张跨页图后,下一段正文继续讨论跨页图片与题注的关联关系。"
        "如果题注被当成普通正文或与图分到两章,人工检查入口应当能提示出来。",
        fontname=FONT, fontsize=11, lineheight=1.7,
    )
    p.insert_textbox(pymupdf.Rect(m, h - 40, w - m, h - 20), "第 2 页",
                     fontname=FONT, fontsize=9, align=pymupdf.TEXT_ALIGN_CENTER)
    _save(doc, "跨页图片测试.pdf")


def _draw_table(page: pymupdf.Page, top: float, rows: list[list[str]],
                *, header_rows: int = 1, merge_header: bool = True) -> float:
    """画一张四列表格,表头首行前两列合并(合并单元格)。

    返回表格底边的 y 坐标。不依赖 PyMuPDF 的 table API:直接画线与写字,
    文本层顺序与视觉顺序一致,便于检验提取。
    """
    m = 60
    col_w = [120, 120, 110, 125]
    row_h = 34
    bottom = top + row_h * len(rows)
    # 外框与横线
    page.draw_rect(pymupdf.Rect(m, top, m + sum(col_w), bottom), width=1)
    for i in range(1, len(rows)):
        y = top + i * row_h
        page.draw_line(pymupdf.Point(m, y), pymupdf.Point(m + sum(col_w), y), width=0.8)
    # 竖线:合并表头的前两列之间不画线
    x = m
    for ci in range(len(col_w) - 1):
        x += col_w[ci]
        y0 = top + (row_h if (merge_header and header_rows and ci == 0) else 0)
        page.draw_line(pymupdf.Point(x, y0), pymupdf.Point(x, bottom), width=0.8)
    # 文字
    for ri, row in enumerate(rows):
        y_text = top + ri * row_h + 21
        if merge_header and ri == 0 and len(row) >= 2:
            # 合并格:前两列共用一个单元格的文本
            page.insert_text(pymupdf.Point(m + 8, y_text), row[0],
                             fontname=FONT, fontsize=10)
            xs = [m + col_w[0] + col_w[1], m + col_w[0] + col_w[1] + col_w[2]]
            for ci, cell in zip((2, 3), row[1:], strict=True):
                page.insert_text(pymupdf.Point(xs[ci - 2] + 8, y_text),
                                 cell, fontname=FONT, fontsize=10)
            continue
        x = m
        for ci, cell in enumerate(row):
            page.insert_text(pymupdf.Point(x + 8, y_text), cell,
                             fontname=FONT, fontsize=10)
            x += col_w[ci]
    return bottom


def make_complex_table() -> None:
    """复杂表格:合并表头 + 跨页续表(第 2 页重复表头)。"""
    doc = pymupdf.open()
    w, h = 595, 842
    m = 60

    p = doc.new_page(width=w, height=h)
    p.insert_textbox(pymupdf.Rect(m, 60, w - m, 100), "第二章 复杂表格",
                     fontname=FONT, fontsize=18)
    p.insert_textbox(
        pymupdf.Rect(m, 110, w - m, 180),
        "本章表格包含合并单元格(表头前两列合并为「分组」)以及跨页续表,"
        "用于验证复杂表格结构与跨页连续性。",
        fontname=FONT, fontsize=11, lineheight=1.7,
    )
    p.insert_textbox(pymupdf.Rect(m, 190, w - m, 220), "表 1 合并单元格与跨页表格",
                     fontname=FONT, fontsize=10)
    rows1 = [
        ["分组", "指标", "数值"],
        ["第一组", "样本数", "120"],
        ["第一组", "平均页数", "318"],
        ["第一组", "平均耗时(秒)", "42.5"],
        ["第二组", "样本数", "96"],
    ]
    _draw_table(p, 230, rows1)
    p.insert_textbox(pymupdf.Rect(m, h - 40, w - m, h - 20), "第 1 页",
                     fontname=FONT, fontsize=9, align=pymupdf.TEXT_ALIGN_CENTER)

    p = doc.new_page(width=w, height=h)
    p.insert_textbox(pymupdf.Rect(m, 60, w - m, 90), "表 1(续)",
                     fontname=FONT, fontsize=10)
    rows2 = [
        ["分组", "指标", "数值"],
        ["第二组", "平均页数", "275"],
        ["第二组", "平均耗时(秒)", "38.1"],
        ["第三组", "样本数", "64"],
        ["第三组", "识别警告数", "3"],
    ]
    _draw_table(p, 100, rows2)
    p.insert_textbox(
        pymupdf.Rect(m, 300, w - m, 380),
        "续表结束后正文继续:跨页表格应当在阅读顺序上保持连续,"
        "重复的表头与续表题注不应被误当成新的独立表格。",
        fontname=FONT, fontsize=11, lineheight=1.7,
    )
    p.insert_textbox(pymupdf.Rect(m, h - 40, w - m, h - 20), "第 2 页",
                     fontname=FONT, fontsize=9, align=pymupdf.TEXT_ALIGN_CENTER)
    _save(doc, "复杂表格测试.pdf")


def _rich_line(page: pymupdf.Page, y: float, parts: list[tuple[str, float, int, int]],
               x0: float = 60, *, dejavu: str | None = None) -> None:
    """排一行带上下标的文字。

    parts 每项 ``(文本, 字号, 相对基线偏移, 字体)``,偏移为负表示上标(往上)。
    字体:0 = 内置 china-s,1 = DejaVu Sans(覆盖希腊 / 数学符号 / 拉丁扩展)。
    """
    x = x0
    for text, size, dy, fontkind in parts:
        if fontkind == 0 or dejavu is None:
            page.insert_text(pymupdf.Point(x, y + dy), text,
                             fontname=FONT, fontsize=size)
        else:
            page.insert_text(pymupdf.Point(x, y + dy), text,
                             fontname="dejavu", fontfile=dejavu, fontsize=size)
        # 估算宽度:中文按 1 em,拉丁按 0.56 em
        per = sum(1.0 if ord(ch) > 0x2E80 else 0.56 for ch in text)
        x += per * size


DEJAVU = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def make_special_chars() -> None:
    """上下标 / 特殊字符 / 字体回退样本。"""
    dejavu = DEJAVU if Path(DEJAVU).exists() else None
    doc = pymupdf.open()
    w, h = 595, 842
    m = 60
    p = doc.new_page(width=w, height=h)
    p.insert_textbox(pymupdf.Rect(m, 50, w - m, 90), "第一章 上下标与特殊字符",
                     fontname=FONT, fontsize=18)

    y = 128
    p.insert_textbox(
        pymupdf.Rect(m, 100, w - m, 124),
        "一、真实排版的上标与下标(小字号 + 基线偏移,不是 Unicode 上下标字符):",
        fontname=FONT, fontsize=11,
    )
    # 全部用 china-s(含数字/拉丁),避免混排丢字
    y += 6
    _rich_line(p, y, [("化学式:H", 12, 0, 0), ("2", 8, 4, 0), ("O、CO", 12, 0, 0),
                      ("2", 8, 4, 0), ("、H", 12, 0, 0), ("2", 8, 4, 0), ("SO", 12, 0, 0),
                      ("4", 8, 2, 0)])
    y += 32
    _rich_line(p, y, [("数学:E = mc", 12, 0, 0), ("2", 8, -5, 0),
                      ("、x", 12, 0, 0), ("1", 8, 4, 0), (" + x", 12, 0, 0),
                      ("2", 8, 4, 0), (" + … + x", 12, 0, 0), ("n", 8, 4, 0),
                      ("、10", 12, 0, 0), ("-3", 8, -5, 0)])
    y += 32
    _rich_line(p, y, [("离子:Ca", 12, 0, 0), ("2+", 8, -5, 0),
                      ("、SO", 12, 0, 0), ("4", 8, 4, 0), ("2-", 8, -5, 0)])
    y += 32
    _rich_line(p, y, [("正文引用示例:如文献所述", 12, 0, 0), ("[1]", 8, -5, 0),
                      ("与", 12, 0, 0), ("[2,3]", 8, -5, 0), ("。", 12, 0, 0)])

    y += 44
    p.insert_textbox(pymupdf.Rect(m, y, w - m, y + 24), "二、Unicode 上下标与特殊符号:",
                     fontname=FONT, fontsize=11)
    y += 28

    def emit_line(runs: list[tuple[str, int]], indent: int = 0) -> None:
        nonlocal y
        _rich_line(p, y, [(t, 11, 0, k) for t, k in runs], x0=m + indent,
                   dejavu=dejavu)
        y += 26

    # Unicode 上下标(DejaVu 覆盖 U+2080..209C 与拉丁扩展)
    emit_line([("Unicode 上下标:", 0),
               ("H₂O CO₂ x₁ x₂ xₙ E=mc² m³ 10⁻³ aⁱ SO₄²⁻", 1)])
    emit_line([("数学符号:", 0), ("± × ÷ ≤ ≥ ≠ ≈ ∞ ∑ ∫ √ ∂ ∈ ∉ ⊂ ∪ ∩ → ← ↑ ↓ ⇒ ⇔ ° ′ ″ ∶", 1)])
    emit_line([("标点与版权:", 0), ("© ® ™ § ¶ † ‡ • … — – « » “ ” ‘ ’", 1),
               (" 、。，；:!?()【】《》", 0)])
    emit_line([("希腊字母:", 0), ("α β γ δ ε ζ η θ λ μ ν π ρ σ τ φ χ ψ ω Ω Δ Θ Λ Σ Π Φ Ψ", 1)])
    emit_line([("拉丁扩展:", 0), ("café naïve Müller señor Łódź Ångström Ørsted İstanbul", 1)])
    emit_line([("生僻汉字(字体回退):", 0), ("龘 齉 䶮 嫑 靐 鱻 麤 鑫 淼 矗", 0)])
    emit_line([("中英混排:", 0), ("PDF 转 EPUB 时引用 Python 3.12 与 Pandoc 3.14。", 0)])

    y += 10
    p.insert_textbox(
        pymupdf.Rect(m, y, w - m, y + 70),
        "以上各行用于检查清理与 EPUB 转换后:上下标是否保留、特殊符号是否变成乱码或方块、"
        "生僻字缺失时是否有可定位的提示,而不是静默丢字。",
        fontname=FONT, fontsize=11, lineheight=1.7,
    )
    p.insert_textbox(pymupdf.Rect(m, h - 40, w - m, h - 20), "第 1 页",
                     fontname=FONT, fontsize=9, align=pymupdf.TEXT_ALIGN_CENTER)
    _save(doc, "特殊字符测试.pdf")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    make_cross_page_image()
    make_complex_table()
    make_special_chars()


if __name__ == "__main__":
    main()
