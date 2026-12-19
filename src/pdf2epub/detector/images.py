"""孤立图检测(detector/images.py)。

只回答一个问题:**这一页是否存在「下方没有正文锚」的图片**。它是 pymupdf 后端
把该页切到栏感知(rag)路径的第二个判据(与 detector/columns.py 并列)。

背景(tasks.md T5):pymupdf4llm 默认的版式模型对「页底、正文流末尾之后」的图片会
整张静默丢弃 —— 图片既不出现在 ``book.md``、也不落盘,且双层校验抓不到(缺图根本
不在源 Markdown 里)。实测 ``samples/eval`` 的 ``跨页图片测试.pdf`` 第 1 页:正文止于
y≈190,图片在 y≈600(其下只有页码页脚),版式模型把它当孤立区丢弃;而 rag 路径
(``output_images``)能正确落地两半。这类「孤立图/纯图页」正是版式模型漏内容的形态。

判据(纯几何,只用 fitz 的图 bbox 与文字块 y 坐标):
- 取页内图片(``page.get_image_info()``)与正文文字块(``y1`` 在页脚带之上的块);
- 任一图片 ``y0`` 落在**最后一个正文块之下**,或该页根本没有正文块(纯图页) → 判为孤立;
- 题注/后续正文在图片**下方**时,``last_body_y1 > image.y0``,不判孤立(有锚,安全)。

保守性同 columns.py:只在几何上干净、可确定时才放行,否则返回 False 保持原路径。
"""
from __future__ import annotations

import pymupdf

from pdf2epub.cover import detect_cover

#: 页底页脚带高度(点):``y1 > page_height - FOOTER_BAND`` 的文字块视为页码/页脚,
#: 不参与「图片下方有没有正文」的判断 —— 否则页码会让「页底孤立图」永远有锚。
FOOTER_BAND = 60.0


def _body_blocks(page: pymupdf.Page, body_limit: float) -> list[tuple[float, float]]:
    """正文文字块的 (y0, y1),含标题/段落,不含 ``body_limit`` 之下的页码页脚带。"""
    out: list[tuple[float, float]] = []
    for block in page.get_text("blocks"):
        if block[6] != 0:  # 0 = 文字块
            continue
        if not (block[4] or "").strip():
            continue
        if block[3] < body_limit:
            out.append((float(block[1]), float(block[3])))
    return out


def detect_image_orphan(page: pymupdf.Page, *, footer_band: float = FOOTER_BAND) -> bool:
    """该页是否存在「下方无正文锚」的图片(孤立图/纯图页)。

    返回 ``True`` 表示这一页大概率会被版式模型漏图,应切到栏感知路径;
    无图、或图片下方有正文/题注锚点时返回 ``False``。
    """
    images = page.get_image_info()
    if not images:
        return False

    page_height = page.rect.height
    body = _body_blocks(page, page_height - footer_band)
    if not body:
        return True  # 纯图页:没有任何正文块,图片天然孤立
    last_body_y1 = max(b[1] for b in body)
    for info in images:
        y0 = float(info["bbox"][1])
        if y0 > last_body_y1:
            return True
    return False


def image_risk_pages(pdf_path, *, footer_band: float = FOOTER_BAND) -> list[int]:
    """0-indexed 的「孤立图/纯图页」页号列表;没有则返回空列表。

    封面页(第 1 页整页图)不计入:它由 cover.detect_cover / render_cover 单独走
    cover.jpg 流程,不该再被当成正文图提取 —— 否则同一个封面图会既当 cover.jpg、
    又当正文插图出现一次(重复)。
    """
    cover_idx = 0 if detect_cover(pdf_path, 0).is_cover else None
    out: list[int] = []
    with pymupdf.open(pdf_path) as doc:
        for idx, page in enumerate(doc):
            if idx == cover_idx:
                continue
            if detect_image_orphan(page, footer_band=footer_band):
                out.append(idx)
    return out
