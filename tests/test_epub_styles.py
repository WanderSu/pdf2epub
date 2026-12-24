"""EPUB 样式选择(`--css` / 桌面端「EPUB 样式」)的解析、内置样式守卫与端到端校验。

三层各守一件事:
1. ``resolve_css`` 能把内置名 / 自定义路径 / 缺省值解析对,写错要当场报错(不静默回退);
2. 内置样式文件本身守「相对字号、不写死颜色、大括号配对」几条硬约束;
3. 真正转换一次,内嵌进 EPUB 的样式文件与选中的那份逐字节一致 —— 只测解析器不够,
   参数没透传下去时解析照样全绿。
"""
from __future__ import annotations

import hashlib
import re
import shutil
import zipfile
from pathlib import Path

import pytest
from conftest import PROJECT_ROOT, make_pdf

from pdf2epub.cli import main as cli_main
from pdf2epub.paths import BUILTIN_STYLES, book_css, resolve_css, styles_dir

#: 内置样式名 → 仓库里的 CSS 文件(default 就是随包的 book.css)
STYLE_FILES = {
    "default": PROJECT_ROOT / "config" / "book.css",
    **{name: PROJECT_ROOT / "config" / "styles" / f"{name}.css"
       for name in BUILTIN_STYLES if name != "default"},
}

BODY_MD = "# 样式测试\n\n正文一段,足够长一些,用来生成可校验的 EPUB。\n"


def _embedded_css(epub: Path) -> bytes:
    """读出 EPUB 里唯一那份样式表(行尾归一成 LF 便于比字节)。"""
    with zipfile.ZipFile(epub) as z:
        name = next(n for n in z.namelist() if n.endswith(".css"))
        return z.read(name).replace(b"\r\n", b"\n")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------- 解析

def test_default_and_empty_resolve_to_book_css() -> None:
    assert resolve_css(None) == book_css()
    assert resolve_css("") == book_css()
    assert resolve_css("   ") == book_css()
    assert resolve_css("default") == book_css()
    assert resolve_css("Default") == book_css()


@pytest.mark.parametrize("name", [n for n in BUILTIN_STYLES if n != "default"])
def test_builtin_names_resolve_to_files_under_styles_dir(name: str) -> None:
    path = resolve_css(name)
    assert path.is_file()
    assert path.parent == styles_dir()


def test_custom_css_path_is_used_as_is(tmp_path: Path) -> None:
    css = tmp_path / "my-style.css"
    css.write_text("p { margin: 0; }\n", encoding="utf-8")
    assert resolve_css(str(css)) == css
    assert resolve_css(css) == css


def test_unknown_style_fails_loudly_with_builtin_list(tmp_path: Path) -> None:
    """写错样式名不能静默回退默认样式 —— 那样用户以为选了、产物却没变。"""
    with pytest.raises(FileNotFoundError) as exc:
        resolve_css(str(tmp_path / "no-such-style.css"))
    message = str(exc.value)
    assert "no-such-style.css" in message
    for name in BUILTIN_STYLES:
        assert name in message


# ---------------------------------------------------------------- 内置样式卫生

def test_every_builtin_style_has_a_file() -> None:
    for name, path in STYLE_FILES.items():
        assert path.is_file(), f"内置样式 {name} 缺文件: {path}"


@pytest.mark.parametrize("name", BUILTIN_STYLES)
def test_builtin_stylesheet_is_sane(name: str) -> None:
    """大括号配对;不写死文字/背景色(夜间模式会看不见);线/底纹只用半透明中性灰。"""
    text = STYLE_FILES[name].read_text(encoding="utf-8")
    assert text.count("{") > 0 and text.count("{") == text.count("}")
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", text), "样式里出现了写死的十六进制颜色"
    assert not re.search(r"(?<![-\w])color\s*:", text), "样式里出现了写死的文字颜色"
    for value in re.findall(r"background\s*:\s*([^;]+);", text):
        value = value.strip()
        assert value.startswith("rgba(127, 127, 127") or value == "transparent", value
    assert "font-family" in text


# ---------------------------------------------------------------- 端到端

def test_cli_css_flag_embeds_the_selected_stylesheet(tmp_path: Path) -> None:
    """`--css novel` 必须把 novel.css 原样嵌进 EPUB(只测解析器看不出参数有没有透传)。"""
    md = tmp_path / "book.md"
    md.write_text(BODY_MD, encoding="utf-8")
    out = tmp_path / "out"
    rc = cli_main([str(md), "-o", str(out), "--work", str(tmp_path / "work"),
                   "--css", "novel", "--no-log"])
    assert rc == 0
    epub = next(out.glob("*.epub"))
    expected = STYLE_FILES["novel"].read_bytes().replace(b"\r\n", b"\n")
    assert _sha(_embedded_css(epub)) == _sha(expected)


def test_config_css_is_used_when_flag_is_absent(tmp_path: Path, monkeypatch) -> None:
    """config.yaml 的 `css:` 是 CLI 缺省时的取值(与 `language:` 同一口径)。"""
    home = tmp_path / "home"
    cfg = home / "config"
    (cfg / "styles").mkdir(parents=True)
    (cfg / "config.yaml").write_text("css: academic\n", encoding="utf-8")
    (cfg / "book.css").write_text("p { margin: 0; }\n", encoding="utf-8")
    shutil.copy(PROJECT_ROOT / "config" / "styles" / "academic.css",
                cfg / "styles" / "academic.css")
    monkeypatch.setenv("PDF2EPUB_HOME", str(home))

    md = tmp_path / "book.md"
    md.write_text(BODY_MD, encoding="utf-8")
    out = tmp_path / "out"
    rc = cli_main([str(md), "-o", str(out), "--work", str(tmp_path / "work"), "--no-log"])
    assert rc == 0
    epub = next(out.glob("*.epub"))
    expected = (cfg / "styles" / "academic.css").read_bytes().replace(b"\r\n", b"\n")
    assert _sha(_embedded_css(epub)) == _sha(expected)


def test_cli_rejects_unknown_style_before_converting(tmp_path: Path, capsys) -> None:
    """样式写错要在建目录/花额度之前失败,并给出可选的内置名。"""
    pdf = make_pdf(tmp_path / "本地书.pdf")
    out = tmp_path / "out"
    rc = cli_main([str(pdf), "-o", str(out), "--work", str(tmp_path / "work"),
                   "--css", "no-such-style", "--no-log"])
    assert rc == 2
    captured = capsys.readouterr()
    assert "no-such-style" in captured.err and "novel" in captured.err
    assert not out.exists()
