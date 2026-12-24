"""一键出发布包(计划 1.4)。

    uv run python scripts/build_release.py 0.6.0                 # 构建 + 打包 + 自检
    uv run python scripts/build_release.py 0.6.0 --skip-build    # 复用已有产物,只打包
    uv run python scripts/build_release.py 0.6.0 --no-check      # 不做发布包自检

产物: dist_release/pdf2epub-v<版本>-win-x64.zip
    内含 pdf2epub.exe(壳) + cli/(引擎 onedir) + config/ + README.md
    (+ 可选 pandoc/,见 `PANDOC_SRC`)

**引擎布局(v0.6+ onedir)**:PyInstaller 产物是 `cli/cli.exe + cli/_internal/…`
目录,不再用 onefile 单文件 —— 免去每次启动解压 95MB 到 %TEMP%,也显著降低
杀软误报。引擎目录与壳平级,`config/` 在安装根(引擎按「exe 同级 → exe 上级」
查找,见 src/pdf2epub/paths.py)。

**版本守卫**:各处版本号(pyproject / uv.lock / tauri.conf.json / Cargo.toml /
types.ts / README.md / README.zh-CN.md,见 bump_version.TARGETS)必须与传入版本一致,
否则拒绝打包 —— 防止「界面写着 v0.5.0、实际是旧版本的产物」。
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from bump_version import check_versions, read_versions   # noqa: E402

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DIST_CLI = PROJECT_ROOT / "dist_cli"
BUILD_CLI = PROJECT_ROOT / "build_cli"
DIST_RELEASE = PROJECT_ROOT / "dist_release"
DESKTOP = PROJECT_ROOT / "desktop"
TAURI_RELEASE = DESKTOP / "src-tauri" / "target" / "release"

#: 发布包内需要带上桌面的运行时配置(与源码 config/ 同源)
CONFIG_FILES = ("config.yaml", "book.css")
#: config/ 下随之整目录复制的子目录(内置 EPUB 样式:--css novel/academic/modern 靠它)
CONFIG_DIRS = ("styles",)

CLI_EXE_NAME = "cli.exe"
CLI_DIR_NAME = "cli"
SHELL_EXE_NAME = "pdf2epub.exe"

#: 可选的随包内置 pandoc 目录:仓库 `resources/pandoc/pandoc.exe` 存在时整个
#: 目录进发布包(安装根的 pandoc/,引擎按 src/pdf2epub/epub/pandoc.py 的查找链识别);
#: 不存在就静默跳过 —— 发布包不因「没准备 pandoc」而失败,引擎回退 PATH。
PANDOC_SRC = PROJECT_ROOT / "resources" / "pandoc"


def run(cmd: list[str], cwd: Path | None = None) -> None:
    print(f"$ {' '.join(cmd)}" + (f"   (cwd={cwd})" if cwd else ""))
    proc = subprocess.run(cmd, cwd=str(cwd) if cwd else None)
    if proc.returncode != 0:
        raise SystemExit(f"命令失败(exit={proc.returncode}): {' '.join(cmd)}")


def build_cli() -> Path:
    """PyInstaller 构建引擎(onedir,见 cli.spec):产物为 dist_cli/cli/cli.exe。"""
    run([sys.executable, "-m", "PyInstaller", "--noconfirm",
         "--distpath", str(DIST_CLI), "--workpath", str(BUILD_CLI),
         str(PROJECT_ROOT / "cli.spec")], cwd=PROJECT_ROOT)
    exe = DIST_CLI / CLI_DIR_NAME / CLI_EXE_NAME
    if not exe.exists():
        raise SystemExit(f"未生成 {exe}(onedir 产物应在 {CLI_DIR_NAME}/ 子目录下)")
    return exe


def cargo_binary() -> Path:
    """桌面壳在 target/release 下的实际文件名(= Cargo [package] name)。"""
    import tomllib

    data = tomllib.loads((DESKTOP / "src-tauri" / "Cargo.toml").read_text(encoding="utf-8"))
    name = (data.get("package") or {}).get("name", "desktop")
    return TAURI_RELEASE / f"{name}.exe"


def shell_exe() -> Path:
    """定位桌面壳产物。

    Tauri 2 产出的文件名是 Cargo crate 名(如 desktop.exe),而发布包统一叫
    pdf2epub.exe —— 这里负责找到它,`stage()` 负责重命名。
    """
    exe = cargo_binary()
    if exe.exists():
        return exe
    candidates = [p for p in TAURI_RELEASE.glob("*.exe") if p.is_file()]
    if not candidates:
        raise SystemExit(
            f"未找到桌面壳产物: {TAURI_RELEASE} 下没有 .exe\n"
            "先执行: cd desktop && npx tauri build --no-bundle"
        )
    return max(candidates, key=lambda p: p.stat().st_mtime)


def build_shell() -> Path:
    """Tauri 构建桌面壳(绿色版 exe,不打安装包)。

    **不要写 `npm run tauri build -- --no-bundle`**:`--no-bundle` 会被 npm 自己
    当成配置项解析(`Unknown cli flag: --bundle`,EUNKNOWNCONFIG),构建根本不会开始。
    直接调本地 devDependency 里的 tauri CLI(npx 优先用 node_modules 里那份)。
    """
    npx = shutil.which("npx") or "npx.cmd"
    run([npx, "tauri", "build", "--no-bundle"], cwd=DESKTOP)
    return shell_exe()


def stage(version: str, skip_build: bool, cli_dir: Path | None = None) -> Path:
    """把产物收集到 dist_release/v<版本>/ 下。

    ``cli_dir`` 可指定另一份已构建好的 cli/ 目录(CI 里 PyInstaller 落在
    ``dist_ci/cli``,与本地 ``dist_cli/cli`` 不同);默认用 DIST_CLI。
    """
    if cli_dir is not None:
        cli_exe = (Path(cli_dir) / CLI_EXE_NAME) if skip_build else build_cli()
    else:
        cli_exe = (DIST_CLI / CLI_DIR_NAME / CLI_EXE_NAME) if skip_build else build_cli()
    shell = shell_exe() if skip_build else build_shell()
    for exe in (cli_exe, shell):
        if not exe.exists():
            raise SystemExit(f"缺少产物: {exe}(先构建,或去掉 --skip-build)")
    cli_dir = cli_exe.parent
    if not (cli_dir / "_internal").is_dir():
        raise SystemExit(
            f"{cli_dir} 下没有 _internal/ —— 引擎不是 onedir 产物?"
            "检查 cli.spec 是否被改回 onefile。"
        )

    staging = DIST_RELEASE / f"v{version}"
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    shutil.copy2(shell, staging / SHELL_EXE_NAME)   # desktop.exe → pdf2epub.exe
    shutil.copytree(cli_dir, staging / CLI_DIR_NAME)  # cli/cli.exe + cli/_internal/…

    # 可选:随包内置 pandoc(准备见 PANDOC_SRC 注释;没准备就跳过)
    if (PANDOC_SRC / "pandoc.exe").is_file():
        shutil.copytree(PANDOC_SRC, staging / "pandoc")
        print(f"内置 pandoc: {PANDOC_SRC} → {staging / 'pandoc'}")

    cfg_dir = staging / "config"
    cfg_dir.mkdir()
    for name in CONFIG_FILES:
        src = PROJECT_ROOT / "config" / name
        if not src.exists():
            raise SystemExit(f"缺少配置文件: {src}")
        shutil.copy2(src, cfg_dir / name)
    for name in CONFIG_DIRS:
        src = PROJECT_ROOT / "config" / name
        if not src.is_dir():
            raise SystemExit(f"缺少配置目录: {src}")
        shutil.copytree(src, cfg_dir / name)

    readme = PROJECT_ROOT / "README.md"
    if readme.exists():
        shutil.copy2(readme, staging / "README.md")
    return staging


def make_zip(staging: Path, version: str) -> Path:
    zip_path = DIST_RELEASE / f"pdf2epub-v{version}-win-x64.zip"
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for path in sorted(staging.rglob("*")):
            if path.is_file():
                zf.write(path, path.relative_to(staging).as_posix())
    return zip_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="pdf2epub 发布打包")
    parser.add_argument("version", help="版本号,如 0.2.4")
    parser.add_argument("--skip-build", action="store_true",
                        help="复用现有 dist_cli/cli.exe 与桌面 release exe,只重新打包")
    parser.add_argument("--cli-dir", default=None,
                        help="复用另一份已构建的 cli/ 目录(CI 用 dist_ci/cli)")
    parser.add_argument("--no-check", action="store_true", help="跳过发布包自检")
    args = parser.parse_args(argv)

    # ---- 版本守卫 ----
    _ok, versions = check_versions()
    mismatched = {rel: v for rel, v in versions.items() if v != args.version}
    if mismatched:
        print("版本守卫未通过:代码里的版本与要发布的版本不一致", file=sys.stderr)
        for rel, v in versions.items():
            flag = "OK " if v == args.version else "✗  "
            print(f"  {flag}{v:<12} {rel}", file=sys.stderr)
        print(f"\n先运行: uv run python scripts/bump_version.py {args.version}", file=sys.stderr)
        return 2
    # 走到这里说明每一处都等于目标版本(否则 mismatched 一定非空),一致性自明

    staging = stage(args.version, args.skip_build, args.cli_dir)
    zip_path = make_zip(staging, args.version)
    size_mb = zip_path.stat().st_size / 1024 / 1024
    print(f"\n发布包: {zip_path}  ({size_mb:.1f} MB)")
    # onedir 引擎有数百个文件:按顶层目录汇总,再单列入口 exe
    for path in sorted(staging.iterdir()):
        if path.is_file():
            print(f"  {path.relative_to(staging).as_posix():<24} "
                  f"{path.stat().st_size / 1024 / 1024:7.1f} MB")
        else:
            n_files = sum(1 for _ in path.rglob("*") if _.is_file())
            dir_mb = sum(p.stat().st_size for p in path.rglob("*") if p.is_file()) / 1024 / 1024
            print(f"  {path.relative_to(staging).as_posix() + '/':<24} "
                  f"{dir_mb:7.1f} MB  ({n_files} 个文件)")

    if args.no_check:
        return 0

    # ---- 自检:解压 → 实跑引擎 → 结构校验 ----
    from check_release import check   # 延迟导入,避免循环依赖

    return check(zip_path)


if __name__ == "__main__":
    sys.exit(main())
