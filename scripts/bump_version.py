"""版本号同步(计划 1.4)。

版本号散落在多处,手工同步容易漏 —— 本脚本是唯一入口:

    uv run python scripts/bump_version.py 0.2.4          # 写入
    uv run python scripts/bump_version.py --check        # 只检查是否一致

同步目标(7 处):
  - pyproject.toml               (Python 包版本)
  - uv.lock                      (锁文件里的包版本;漏同步 → 下一次 `uv run` 改脏工作区)
  - desktop/src-tauri/tauri.conf.json (壳:安装包/窗口版本)
  - desktop/src-tauri/Cargo.toml (Rust crate 版本)
  - desktop/src/types.ts         (界面左下角显示的 APP_VERSION;拆分前在 App.tsx)
  - README.md / README.zh-CN.md  (发布包文件名,避免下载引导指向旧版本)
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

#: (相对路径, 版本号正则, 替换模板)。模板用 {v} 占位;跨行匹配的模式同时给出
#: ``nl`` 命名组,模板里用 {nl} 复现原文的换行风格(CRLF / LF),不往文件里混进另一种行尾。
TARGETS: tuple[tuple[str, str, str], ...] = (
    ("pyproject.toml",
     r'(?m)^version\s*=\s*"([^"]+)"',
     'version = "{v}"'),
    # uv.lock 里的 pdf2epub 包版本。uv 会按 pyproject 重写这条记录,所以只同步
    # pyproject 时,下一次 `uv run` 就把工作区改脏了(依赖包的版本号不归我们管,
    # 用 `name = "pdf2epub"` 定位,不能拿 `^version = ` 通配)。
    ("uv.lock",
     r'(?ms)^\[\[package\]\](?P<nl>\r?\n)name = "pdf2epub"(?P=nl)version = "(?P<v>[^"]+)"',
     '[[package]]{nl}name = "pdf2epub"{nl}version = "{v}"'),
    ("desktop/src-tauri/tauri.conf.json",
     r'"version"\s*:\s*"([^"]+)"',
     '"version": "{v}"'),
    ("desktop/src-tauri/Cargo.toml",
     r'(?m)^version\s*=\s*"([^"]+)"',
     'version = "{v}"'),
    # 界面版本常量。原在 App.tsx,拆分后移到 types.ts(App.tsx 只做装配)。
    ("desktop/src/types.ts",
     r'APP_VERSION\s*=\s*"v([^"]+)"',
     'APP_VERSION = "v{v}"'),
    # README 里的发布包文件名(下载引导):安装包和绿色包都要同步 —— 只盯 .zip
    # 时,安装包名会停在上一个版本,下载引导半新半旧。同一文件里可能出现多次,
    # 所以下面按「全部命中」处理,不做只换第一处。
    ("README.md",
     r'pdf2epub-v(?P<v>\d+\.\d+\.\d+)-win-x64(?P<tail>\.zip|-setup\.exe)',
     'pdf2epub-v{v}-win-x64{tail}'),
    ("README.zh-CN.md",
     r'pdf2epub-v(?P<v>\d+\.\d+\.\d+)-win-x64(?P<tail>\.zip|-setup\.exe)',
     'pdf2epub-v{v}-win-x64{tail}'),
)

SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")


def _matched_version(m: re.Match[str]) -> str:
    """取匹配到的版本号:优先命名组 ``v``(跨行模式用),否则第一个捕获组。"""
    return m.group("v") if "v" in m.groupdict() else m.group(1)


def _render(m: re.Match[str], template: str, new: str) -> str:
    """按模板重写一处命中;命名组原样带回(``nl`` 换行、``tail`` 文件名后缀)。"""
    groups = {k: (v or "") for k, v in m.groupdict().items()}
    return template.format(v=new, nl=groups.get("nl") or "\n", tail=groups.get("tail", ""))


def read_versions(root: Path = PROJECT_ROOT) -> dict[str, str]:
    """读取各处的当前版本号(文件缺失 → 值为 "<缺失>")。"""
    versions: dict[str, str] = {}
    for rel, pattern, _ in TARGETS:
        path = root / rel
        if not path.exists():
            versions[rel] = "<缺失>"
            continue
        matches = list(re.finditer(pattern, path.read_text(encoding="utf-8")))
        if not matches:
            versions[rel] = "<未找到>"
            continue
        found = sorted({_matched_version(m) for m in matches})
        # 同一文件里出现两个版本号(比如 README 的安装包写了旧的)→ 不算一致,
        # 直接报出来,别让守卫在「第一个数字对」时放行。
        versions[rel] = found[0] if len(found) == 1 else "<不一致:" + "/".join(found) + ">"
    return versions


def check_versions(root: Path = PROJECT_ROOT) -> tuple[bool, dict[str, str]]:
    """四处版本是否一致。返回 (是否一致, 各文件版本)。"""
    versions = read_versions(root)
    return len(set(versions.values())) == 1, versions


def write_versions(new: str, root: Path = PROJECT_ROOT) -> dict[str, tuple[str, str]]:
    """写入版本号,返回 {文件: (旧版本, 新版本)}。

    按字节读/写,保留各文件原有的换行风格(工作区多为 CRLF),避免整文件 diff。
    """
    changes: dict[str, tuple[str, str]] = {}
    for rel, pattern, template in TARGETS:
        path = root / rel
        if not path.exists():
            raise FileNotFoundError(f"版本目标文件不存在: {path}")
        text = path.read_bytes().decode("utf-8")
        matches = list(re.finditer(pattern, text))
        if not matches:
            raise ValueError(f"在 {rel} 中找不到版本号(正则不匹配,文件结构变了?)")
        found = sorted({_matched_version(m) for m in matches})
        old = found[0] if len(found) == 1 else "/".join(found)
        if found == [new]:
            changes[rel] = (new, new)
            continue
        updated = re.sub(pattern, lambda m: _render(m, template, new), text)
        path.write_bytes(updated.encode("utf-8"))
        changes[rel] = (old, new)
    return changes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="同步 pdf2epub 各处版本号")
    parser.add_argument("version", nargs="?", help="新版本号,如 0.2.4")
    parser.add_argument("--check", action="store_true", help="只检查各处是否一致")
    args = parser.parse_args(argv)

    if args.check or not args.version:
        ok, versions = check_versions()
        for rel, v in versions.items():
            print(f"  {v:<12} {rel}")
        print("版本一致 ✓" if ok else "版本不一致 ✗(先运行 bump_version.py <版本> 同步)")
        return 0 if ok else 1

    if not SEMVER_RE.match(args.version):
        print(f"版本号格式无效: {args.version}(应形如 0.2.4)", file=sys.stderr)
        return 2

    before_ok, _ = check_versions()
    for rel, (old, new) in write_versions(args.version).items():
        mark = "=" if old == new else "→"
        print(f"  {old:<12} {mark} {new:<12} {rel}")
    print(f"版本已同步为 {args.version}" + ("" if before_ok else "(此前各处版本不一致)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
