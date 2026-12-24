"""ebook-converter CLI(见 docs/design.md §9 命令行与批处理)。

用法:
    ebook-converter book.pdf
    ebook-converter book.pdf --backend pymupdf|mineru|paddleocr
    ebook-converter book.md
    ebook-converter ./books/            # 目录批量
    ebook-converter a.pdf b.md -o out/ --force --retries 2
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from pdf2epub.batch import process_batch, setup_logging
from pdf2epub.clean.options import CLEAN_KEYS, normalize_clean_keys, resolve_options
from pdf2epub.convert import load_config
from pdf2epub.detector.pdf_detector import PDFDetector
from pdf2epub.paths import book_css, config_file, resolve_css
import pdf2epub.events as events

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="ebook-converter",
        description="PDF/Markdown → EPUB 电子书转换工具",
    )
    p.add_argument("paths", nargs="+", help="PDF/Markdown 文件或目录(目录递归)")
    p.add_argument("--backend", choices=["auto", "pymupdf", "mineru", "paddleocr"],
                   default="auto", help="解析后端(默认 auto 自动检测)")
    p.add_argument("--output", "-o", default="output", help="EPUB 输出目录(默认 output/)")
    p.add_argument("--work", default="work", help="中间工作目录(默认 work/)")
    p.add_argument("--retries", type=int, default=2, help="单文件失败重试次数(默认 2)")
    p.add_argument("--force", action="store_true", help="强制重新处理(忽略已完成)")
    p.add_argument("--clean-disable", default=None,
                   help="关闭指定清理项(逗号分隔,可重复): " + ",".join(CLEAN_KEYS))
    p.add_argument("--clean-enable", default=None,
                   help="开启指定清理项(逗号分隔,可重复);覆盖 config 里写死的 false。"
                        "两边都写同一项时以 --clean-disable 为准")
    p.add_argument("--no-resume", action="store_true",
                   help="重新解析:不复用 work/ 下已落盘/已提交的云端结果 —— 会重新上传、"
                        "重新 OCR、重新计费(桌面端「强制重新解析」就是它)")
    p.add_argument("--strict", action="store_true",
                   help="严格模式:内容对照的「疑似缩水」也判失败(默认只告警);"
                        "致命校验错误(结构破损/内容丢失)在任何模式下都判失败")
    p.add_argument("--lang", default=None,
                   help="EPUB 语言(如 zh-CN/en/ja/ko);默认按正文脚本自动检测")
    p.add_argument("--css", default=None,
                   help="EPUB 样式:内置名(default/novel/academic/modern)或自定义 .css 文件路径;"
                        "默认 config/book.css")
    p.add_argument("--jsonevents", "--json-events", dest="json_events", action="store_true",
                   help="把阶段事件以 JSON Lines 写到 stdout(人类日志改走 stderr),供桌面端消费")
    p.add_argument("--dry-run", action="store_true",
                   help="预检:只检测类型/页数/计划后端/分片与额度,不产出任何文件")
    p.add_argument("--json", action="store_true",
                   help="配合 --dry-run:以 JSON 输出预检结果(桌面端解析用)")
    p.add_argument("--dump-ir", action="store_true",
                   help="把输入的 Markdown 切成 IR 并写到 <work>/<书名>/ir/(预览用,不生成 EPUB)")
    p.add_argument("--log", default=None, help="日志文件(默认 logs/batch-<时间>.log)")
    p.add_argument("--no-log", action="store_true", help="不写日志文件(仅控制台)")
    p.add_argument("--verbose", "-v", action="store_true", help="详细日志")
    # 页面复核(桌面端 AI 工作台):只读 IR/PDF,不重解析、不改任何产物
    p.add_argument("--review-pages", action="store_true",
                   help="输出每页的解析文本 / IR 块 / 疑似问题(JSON),供界面按页对照原始 PDF")
    p.add_argument("--review-limit", type=int, default=0,
                   help="配合 --review-pages:只输出前 N 页(0 = 全部)")
    p.add_argument("--review-page", type=int, default=0,
                   help="把 PDF 的第 N 页渲染成图片(配合 --review-image-out)")
    p.add_argument("--review-image-out", default=None,
                   help="--review-page 的输出图片路径(JPEG)")
    return p


def main(argv: list[str] | None = None) -> int:
    # stdout 被桌面端管道捕获时默认块缓冲,进度日志不实时;强制行缓冲。
    # errors="replace":控制台编码可能不是 UTF-8(cp1252 / cp936),日志里的 → ↗ ✓
    # 这类字符会让 print 抛 UnicodeEncodeError —— 冻结成 exe 后尤其明显(不认
    # PYTHONUTF8),一次输出就能把整次转换打死。宁可降级成 ?。
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(line_buffering=True, errors="replace")
        except (AttributeError, OSError, ValueError):
            continue
    args = build_parser().parse_args(argv)

    # --json-events:stdout 只留给 JSON 事件,人类可读输出(print)改走 stderr。
    # 与 --dry-run 同用时忽略:预检自带结构化 JSON 输出,不该被事件流挤到 stderr。
    if args.json_events and not args.dry_run:
        events.configure(stream=sys.stdout)
        sys.stdout = sys.stderr

    if args.no_log or args.dry_run or args.review_pages or args.review_page:
        log_file = None
    else:
        log_file = args.log or (Path.cwd() / "logs" / f"batch-{datetime.now().strftime('%Y%m%d-%H%M%S')}.log")
    setup_logging(log_file=log_file, verbose=args.verbose)

    paths = [Path(p) for p in args.paths]
    backend_override = None if args.backend == "auto" else args.backend

    # 清理开关:config 的 clean: 段为默认值,--clean-disable / --clean-enable 叠加覆盖
    try:
        config = load_config(config_file())
        clean_options = resolve_options(config, args.clean_disable, args.clean_enable)
    except ValueError as e:
        # 配置类失败也发事件:桌面端据此显示「配置错误」而不是笼统的「转换失败」
        print(f"参数错误: {e}", file=sys.stderr)
        events.emit("error", code="config_error", message=f"参数错误: {e}")
        return 2
    except FileNotFoundError as e:
        print(f"配置缺失: {e}", file=sys.stderr)
        events.emit("error", code="config_error", message=f"配置缺失: {e}")
        return 2
    if args.no_resume:
        for name in ("mineru", "paddleocr"):
            config.setdefault(name, {})["resume"] = False

    # 样式:CLI --css > config `css:` > 默认 book.css。写错要在这里就失败 ——
    # 等转换阶段才发现的话,第一本书的云端 OCR 额度已经花掉了。
    try:
        css_file = resolve_css(args.css or config.get("css"))
    except FileNotFoundError as e:
        print(f"参数错误: {e}", file=sys.stderr)
        events.emit("error", code="config_error", message=f"参数错误: {e}")
        return 2
    if css_file != book_css() and not args.json:
        # --dry-run --json 的 stdout 只有 JSON,多一行提示就把解析弄崩了
        print(f"[style] EPUB 样式: {css_file.name}")

    disabled = [k for k in CLEAN_KEYS if not getattr(clean_options, k)]
    if args.clean_disable and disabled:
        print(f"[clean] 已关闭清理项: {', '.join(disabled)}")
    if args.clean_enable:
        # 显式开启是覆盖配置的动作,必须打出来:否则「我明明勾上了」无从查起
        print(f"[clean] 本次开启(覆盖配置): {', '.join(normalize_clean_keys(args.clean_enable))}")

    # IR 预览(--dump-ir):只切片与落盘,不转换、不联网、不改 EPUB 输出
    if args.dump_ir:
        return _dump_ir(paths, Path(args.work))

    # 页面复核:只读 IR 与 PDF,不重解析、不写任何产物(界面的「页面复核」视图)
    if args.review_pages:
        from pdf2epub.review import build_page_review, to_json
        report = build_page_review(paths[0], args.work, limit=args.review_limit)
        print(to_json(report))
        return 0 if report.get("available") else 1

    if args.review_page:
        from pdf2epub.review import render_page
        if not args.review_image_out:
            print("--review-page 需要同时给出 --review-image-out", file=sys.stderr)
            return 2
        try:
            print(json.dumps(render_page(paths[0], args.review_page, args.review_image_out),
                             ensure_ascii=False))
        except Exception as e:  # noqa: BLE001 - 渲染失败要如实回报
            print(f"页面渲染失败: {e}", file=sys.stderr)
            return 1
        return 0

    # 预检(--dry-run):只检测与规划,不建目录、不调后端、不产出文件
    if args.dry_run:
        from pdf2epub.dryrun import plan, render, to_json
        items = plan(paths, config, backend_override)
        print(to_json(items, config, backend_override) if args.json
              else render(items, config, backend_override))
        return 0

    # 交互询问:单文件 + auto + 交互终端 + 检测到疑似伪文字层(乱码)时,
    # 由用户手动决定是否改用云端 OCR。批处理/非交互模式不询问。
    if (
        backend_override is None
        and len(paths) == 1
        and paths[0].is_file()
        and paths[0].suffix.lower() == ".pdf"
        and sys.stdin.isatty()
    ):
        det = PDFDetector().detect(paths[0])
        if det.suspicious_pages > 0 and det.pdf_type.value != "scanned":
            print(
                f"⚠️ 检测到 {det.suspicious_pages}/{det.total_pages} 页疑似文字层损坏(乱码),"
                f"本地提取的文本可能不可读(当前类型: {det.pdf_type.value})。"
            )
            choice = input(
                "是否改用云端 OCR?\n"
                "  [1] MinerU\n"
                "  [2] PaddleOCR-VL\n"
                "  [3] 继续本地提取\n"
                "  [0] 取消\n"
                "请选择 [0-3]: "
            ).strip()
            if choice == "1":
                backend_override = "mineru"
            elif choice == "2":
                backend_override = "paddleocr"
            elif choice == "3":
                pass
            else:
                return 0  # 取消

    results = process_batch(
        paths,
        config=config,
        work_root=args.work,
        output_dir=args.output,
        backend_override=backend_override,
        retries=args.retries,
        force=args.force,
        clean_options=clean_options,
        strict=args.strict,
        lang=args.lang,
        css=css_file,
    )
    if not results:
        # 没有可处理的文件(路径不存在 / 扩展名不支持)→ 也是「输入错误」,
        # 让桌面端能显示原因,而不是只说「失败」
        events.emit("error", code="input_error",
                    message="没有找到可处理的文件:路径不存在或扩展名不受支持(支持 .pdf / .md)")
        return 2

    failed = [r for r in results if r.status == "failed"]
    if failed:
        print(f"\n失败 {len(failed)} 个:")
        for r in failed:
            print(f"  ✗ {r.source.name}: {r.error}")
        return 1
    return 0


def _dump_ir(paths: list[Path], work_root: Path) -> int:
    """为 Markdown 输入生成 IR 并落盘(预览入口,不参与 EPUB 输出)。

    PDF 输入不在这里预览:正式转换时 IR 已经直接落到 ``work/<书名>/ir/``,
    再给一条"看起来能用"的第二条路径只会让两边行为分叉。
    """
    from pdf2epub.ir import Producer, build_ir, dump_ir, render_ir
    failed = 0
    for path in paths:
        if path.suffix.lower() not in {".md", ".markdown"}:
            print(f"跳过 {path}:--dump-ir 只接受 Markdown"
                  f"(PDF 的 IR 在正式转换时落到 work/<书名>/ir/)",
                  file=sys.stderr)
            failed += 1
            continue
        md = path.read_text(encoding="utf-8")
        ir = build_ir(
            md, source=str(path), backend="markdown",
            # 这份 md 是磁盘上现成的文件,产出方记 markdown 而不是猜某个 OCR 后端
            producer=Producer.from_backend("markdown", source=str(path),
                                           variant="original"),
        )
        # work/<书名>/book.md 这种布局用书名当目录名,别都落到 book/ 里
        slug = path.parent.name if path.stem.lower() in {"book", "output"} else path.stem
        out = dump_ir(ir, work_root / slug)
        same = render_ir(ir) == md
        print(f"[ir] {path} → {out}({len(ir.editable_blocks)} 块,"
              f"往返{'一致' if same else '不一致'})")
        if not same:
            failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
