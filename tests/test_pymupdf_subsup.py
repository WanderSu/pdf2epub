"""PyMuPDF 文本层真实上下标的回归测试。"""
from __future__ import annotations

from pathlib import Path


def test_real_sub_superscript_uses_source_span_geometry(tmp_path: Path) -> None:
    """小字号偏移不能错包其后的正文，化学式、指数与引用均须保留。"""
    from pdf2epub.backends.pymupdf_backend import PyMuPDFBackend

    root = Path(__file__).resolve().parents[1]
    pdf = root / "samples" / "pdfs" / "特殊字符测试.pdf"
    result = PyMuPDFBackend().convert(pdf, tmp_path / "work")
    md = result.book_md.read_text(encoding="utf-8")

    assert "H<sub>2</sub>O、CO<sub>2</sub>、H<sub>2</sub>SO<sub>4</sub>" in md
    assert "mc<sup>2</sup>、x<sub>1</sub> + x<sub>2</sub>" in md
    assert "x<sub>n</sub>、10<sup>-3</sup>" in md
    assert "Ca<sup>2+</sup>、SO<sub>4</sub><sup>2-</sup>" in md
    assert "所述<sup>[1]</sup>与<sup>[2,3]</sup>。" in md
    assert "<sup>O、CO</sup>" not in md
