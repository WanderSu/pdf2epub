"""栏布局检测(detector/columns.py)。

只回答一个问题:**这一页文本是否「干净」地分为 ≥2 栏**。它是 pymupdf 后端在
「栏感知提取路径」和「默认(版面模型)路径」之间选择的判据,本身不做重排。

为什么判据要保守(详见 tasks.md T4 与 lead 的四条硬约束):
- 重排错了比不排更糟 —— 双层校验只数字符,抓不到「字符没丢、只是错位」的内容损坏;
- 所以这里**只要有任何歧义就返回 0/1**,调用方保持原顺序,绝不猜。

判据(纯几何,只用 fitz 文本块 bbox):
1. 文本块按左缘 ``x0`` 聚类(同一栏内首行缩进/字号差异在 ``cluster_tol`` 内);
2. 单成员簇是标题/途经块/页眉,不算栏(须 ``>= min_column_blocks`` 个块);
3. 相邻栏的 x 区间必须互不重叠、且有明确水平空档(栏沟 ``>= gutter_min``)。

—— 跨栏居中标题(1~2 块)天然被第 2 条过滤;若标题恰好拆成多块、或栏沟被
途经块占据,第 3 条会让整页退回「不干净」,这正是我们想要的安全兜底。
"""
from __future__ import annotations

from dataclasses import dataclass

import pymupdf

#: 同一栏内块左缘(x0)允许的抖动(点)。
CLUSTER_TOL = 15.0
#: 栏候选至少要有这么多块,否则判定为标题/途经块/页眉,而非一栏。
MIN_COLUMN_BLOCKS = 2
#: 相邻两栏之间判定为「明确空档」的最小水平间距(点)。
GUTTER_MIN = 5.0


@dataclass(frozen=True)
class _Rect:
    x0: float
    y0: float
    x1: float
    y1: float


def _text_rects(page: pymupdf.Page) -> list[_Rect]:
    """页内非空文字块的 bbox(块类型 0)。"""
    out: list[_Rect] = []
    for block in page.get_text("blocks"):
        if block[6] != 0:  # 0 = 文字块
            continue
        x0, y0, x1, y1, text = block[0], block[1], block[2], block[3], block[4]
        if not text or not text.strip():
            continue
        out.append(_Rect(float(x0), float(y0), float(x1), float(y1)))
    return out


def detect_columns(
    page: pymupdf.Page,
    *,
    cluster_tol: float = CLUSTER_TOL,
    min_column_blocks: int = MIN_COLUMN_BLOCKS,
    gutter_min: float = GUTTER_MIN,
) -> int:
    """检测该页是否「干净」分为 ≥2 栏。

    返回干净检出的栏数;``0``/``1`` 都表示「不判定为多栏」——调用方应保持原
    顺序。只有 ``>= 2`` 才表示可以安全走栏感知路径。
    """
    rects = _text_rects(page)
    if len(rects) < 2 * min_column_blocks:
        return 0  # 块太少,谈不上多栏

    # 按左缘升序聚类:相邻 x0 跳变超过 cluster_tol 视为新簇
    ordered = sorted(rects, key=lambda r: r.x0)
    clusters: list[list[_Rect]] = []
    for r in ordered:
        if clusters and abs(r.x0 - clusters[-1][-1].x0) <= cluster_tol:
            clusters[-1].append(r)
        else:
            clusters.append([r])

    # 栏候选 = 成员数达标的簇(单成员簇是标题/途经块/页眉)
    columns = [c for c in clusters if len(c) >= min_column_blocks]
    if len(columns) < 2:
        return 0

    # 按左缘排序,检查相邻栏之间 x 区间互不重叠且有明确空档
    columns.sort(key=lambda c: min(r.x0 for r in c))
    for i in range(len(columns) - 1):
        left_x1 = max(r.x1 for r in columns[i])
        right_x0 = min(r.x0 for r in columns[i + 1])
        if right_x0 - left_x1 < gutter_min:  # 无明确空档 → 不干净
            return 0
    return len(columns)


def multi_column_pages(pdf_path, **kwargs) -> list[int]:
    """0-indexed 的「干净多栏」页号列表;没有则返回空列表。"""
    out: list[int] = []
    with pymupdf.open(pdf_path) as doc:
        for idx, page in enumerate(doc):
            if detect_columns(page, **kwargs) >= 2:
                out.append(idx)
    return out
