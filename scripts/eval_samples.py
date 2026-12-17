#!/usr/bin/env python3
"""固定评测样本集运行器(T1 / T2)。

用途:在**同一组固定样本**上跑解析/转换流程,产出可复现、可对照的结果表。

    uv run python scripts/eval_samples.py --list
    uv run python scripts/eval_samples.py --backend pymupdf
    uv run python scripts/eval_samples.py --backends pymupdf,mineru,paddleocr
    uv run python scripts/eval_samples.py --only two-column,formula
    uv run python scripts/eval_samples.py --update-manifest

设计要点:
- 样本清单 `samples/eval/manifest.json` 固定 id / 路径 / 哈希;哈希不符直接
  跳过并标 `spec_mismatch`,不会默默拿一份改过的样本跑分。
- 每个样本在独立临时目录里跑(输出 / work 分开),跑完即删,不污染仓库。
- 记录:样本哈希 / 后端 / 命令 / 墙钟耗时 / CPU 时间 / 峰值 RSS /
  Markdown 侧计数 / EPUB 双层校验计数 / 报告字段 / 人工抽检占位列。
- 云端后端(MinerU / PaddleOCR-VL)在**没有凭证**时不发请求,如实写
  `status=skipped` + 原因;不编造结果。
- 结果落盘为同结构 JSON + Markdown 表(每次评测一行);`--carry-human`
  可把上一轮已填的人工抽检结论带到新一轮。

不新增依赖:subprocess / resource / hashlib / json 等标准库 + 已装的 PyMuPDF。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

DEFAULT_MANIFEST = ROOT / "samples" / "eval" / "manifest.json"
DEFAULT_OUT_DIR = ROOT / "docs" / "evaluation" / "results"
BACKENDS = ("auto", "pymupdf", "mineru", "paddleocr")
CLOUD_BACKENDS = ("auto", "mineru", "paddleocr")

#: 子进程包装:跑 CLI 并把自身 / 子进程的 CPU 与峰值 RSS 用标记行打到 stderr。
_CHILD_CODE = (
    "import json, resource, sys\n"
    "from pdf2epub.cli import main\n"
    "try:\n"
    "    rc = main(sys.argv[1:])\n"
    "except SystemExit as e:\n"
    "    rc = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)\n"
    "ru = resource.getrusage(resource.RUSAGE_SELF)\n"
    "ch = resource.getrusage(resource.RUSAGE_CHILDREN)\n"
    "print('__EVAL_CHILD__' + json.dumps({\n"
    "    'rc': int(rc or 0),\n"
    "    'maxrss_kb': max(ru.ru_maxrss, ch.ru_maxrss),\n"
    "    'cpu_s': ru.ru_utime + ru.ru_stime + ch.ru_utime + ch.ru_stime,\n"
    "}), file=sys.stderr)\n"
    "sys.exit(int(rc or 0))\n"
)

# ---- Markdown 侧计数(与 epub/content.py 的对照口径尽量一致) ----
IMG_MD_RE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)")
IMG_HTML_RE = re.compile(r"""<img\b[^>]*?\bsrc\s*=\s*["']([^"']+)["']""", re.I)
DISPLAY_MATH_RE = re.compile(r"\$\$.+?\$\$|\\\[.+?\\\]", re.S)
INLINE_MATH_RE = re.compile(r"(?<!\$)\$(?![\s$])[^$\n]+?(?<!\s)\$(?![\d$])")
FOOTNOTE_DEF_RE = re.compile(r"^\[\^[^\]]+\]:", re.M)
PAGE_MARK_RE = re.compile(r"<!--\s*page\s+[\d,\s-]+?(?:\s+[A-Za-z_]+)?\s*-->")
FENCE_RE = re.compile(r"```.*?```", re.S)
TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$", re.M)


def _markdown_metrics(md: str) -> dict:
    """从源 Markdown 提取可对照的计数(图片/表格/公式/脚注/页码注释/标题)。"""
    no_fence = FENCE_RE.sub("", md)
    body = PAGE_MARK_RE.sub("", no_fence)
    return {
        "md_chars": len(re.sub(r"\s+", "", body)),
        "md_headings": len(re.findall(r"(?m)^#{1,6}\s+", body)),
        "md_images": len(IMG_MD_RE.findall(body)) + len(IMG_HTML_RE.findall(body)),
        "md_tables": len(TABLE_SEP_RE.findall(body)),
        "md_math_display": len(DISPLAY_MATH_RE.findall(body)),
        "md_math_inline": len(INLINE_MATH_RE.findall(body)),
        "md_footnotes": len(FOOTNOTE_DEF_RE.findall(body)),
        "md_page_marks": len(PAGE_MARK_RE.findall(md)),
        "md_code_blocks": len(re.findall(r"```", md)) // 2,
    }


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _page_count(path: Path) -> int | None:
    if path.suffix.lower() != ".pdf":
        return None
    try:
        import pymupdf

        with pymupdf.open(path) as doc:
            return int(doc.page_count)
    except Exception:  # noqa: BLE001 - 损坏样本读不到页数
        return None


def _pandoc_version() -> str | None:
    exe = shutil.which("pandoc")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "--version"], capture_output=True, text=True,
                             timeout=10)
        return out.stdout.splitlines()[0] if out.stdout else None
    except Exception:  # noqa: BLE001
        return None


def _git_commit() -> str | None:
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT,
                             capture_output=True, text=True, timeout=10)
        return out.stdout.strip() or None
    except Exception:  # noqa: BLE001
        return None


def _apikey_services() -> set[str]:
    """项目根 apikey.json 里带非空值的服务名(小写)。只读,不打印值。"""
    path = ROOT / "apikey.json"
    if not path.exists():
        return set()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return set()
    out: set[str] = set()
    if isinstance(data, dict):
        for k, v in data.items():
            if isinstance(v, str) and v.strip():
                out.add(k.lower())
            elif isinstance(v, dict) and any(
                isinstance(x, str) and x.strip() for x in v.values()
            ):
                out.add(k.lower())
    return out


def missing_credentials(backend: str) -> str | None:
    """返回缺少凭证的说明;凭证存在或无需凭证返回 None。不暴露任何密钥值。"""
    if backend == "pymupdf":
        return None
    keys = _apikey_services()
    if backend == "mineru":
        ok = bool(os.environ.get("MINERU_API_TOKEN")) or any("miner" in k for k in keys)
        return None if ok else "缺少 MinerU 凭证(环境变量 MINERU_API_TOKEN 或 apikey.json)"
    if backend == "paddleocr":
        ok = bool(os.environ.get("PADDLEOCR_TOKEN")) or any("paddle" in k for k in keys)
        return None if ok else "缺少 PaddleOCR-VL 凭证(环境变量 PADDLEOCR_TOKEN 或 apikey.json)"
    # auto:任云端凭证存在即可;具体用哪个由引擎判定
    ok = (bool(os.environ.get("MINERU_API_TOKEN"))
          or bool(os.environ.get("PADDLEOCR_TOKEN"))
          or any("miner" in k or "paddle" in k for k in keys))
    return None if ok else "缺少云端 OCR 凭证(MINERU_API_TOKEN / PADDLEOCR_TOKEN / apikey.json)"


def _load_manifest(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema") != 1:
        raise SystemExit(f"manifest schema 不支持: {data.get('schema')!r}")
    return data


def _cmd_update_manifest(manifest_path: Path) -> int:
    data = _load_manifest(manifest_path)
    changed = 0
    for item in data["samples"]:
        path = ROOT / item["file"]
        if not path.exists():
            raise SystemExit(f"样本文件缺失: {item['file']}")
        sha = _sha256(path)
        pages = _page_count(path)
        for key, val in (("sha256", sha), ("bytes", path.stat().st_size),
                         ("pages", pages)):
            if item.get(key) != val:
                item[key] = val
                changed += 1
    data["updated_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    manifest_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
    print(f"manifest 已更新: {manifest_path.relative_to(ROOT)} ({changed} 个字段变动)")
    return 0


def _cmd_list(manifest: dict) -> int:
    print(f"{'id':<22} {'type':<9} {'pages':>5} {'bytes':>9}  categories / notes")
    for item in manifest["samples"]:
        pages = "-" if item.get("pages") is None else str(item["pages"])
        print(f"{item['id']:<22} {item.get('type', ''):<9} {pages:>5} "
              f"{item.get('bytes', 0):>9}  {','.join(item.get('categories', []))} "
              f"— {item.get('notes', '')}")
    return 0


def _env_for_child() -> dict[str, str]:
    env = dict(os.environ)
    old = env.get("PYTHONPATH")
    env["PYTHONPATH"] = str(SRC) + (os.pathsep + old if old else "")
    # pandoc 定位交给引擎(epub/pandoc.py:_resolve_pandoc):沿用调用方 PATH 里的
    # pandoc 或 PDF2EPUB_PANDOC,不在脚本里硬编码任何容器路径。
    return env


def _run_cli(pdf: Path, backend: str, out_dir: Path, work_dir: Path,
             timeout: int) -> dict:
    """跑一次 CLI,返回 exit_code / 耗时 / CPU / 峰值 RSS / 日志尾部。"""
    args = [str(pdf), "--backend", backend, "--output", str(out_dir),
            "--work", str(work_dir), "--no-log", "--force"]
    cmd = [sys.executable, "-c", _CHILD_CODE, *args]
    t0 = time.monotonic()
    timed_out = False
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                              cwd=ROOT, env=_env_for_child())
        stdout, stderr, rc = proc.stdout, proc.stderr, proc.returncode
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        stdout = exc.stdout or ""
        stderr = (exc.stderr or "") + f"\n[timeout] 超过 {timeout}s"
        rc = 124
    wall = round(time.monotonic() - t0, 3)

    rusage: dict = {"rc": rc, "maxrss_kb": None, "cpu_s": None}
    log_lines: list[str] = []
    for line in stderr.splitlines():
        if line.startswith("__EVAL_CHILD__"):
            try:
                rusage.update(json.loads(line[len("__EVAL_CHILD__"):]))
            except json.JSONDecodeError:
                pass
        else:
            log_lines.append(line)
    if isinstance(stdout, bytes):
        stdout = stdout.decode("utf-8", "replace")
    if isinstance(stderr, bytes):
        stderr = stderr.decode("utf-8", "replace")
    return {
        "exit_code": int(rusage["rc"]),
        "timed_out": timed_out,
        "duration_s": wall,
        "cpu_s": None if rusage["cpu_s"] is None else round(float(rusage["cpu_s"]), 3),
        "maxrss_mb": (None if rusage["maxrss_kb"] is None
                      else round(float(rusage["maxrss_kb"]) / 1024, 1)),
        "command": " ".join(cmd[2:]),
        "log_tail": "\n".join(log_lines)[-2000:],
        "stdout_tail": stdout[-1000:],
    }


def _epub_metrics(epub: Path, work_dir: Path, stem: str) -> dict:
    """跑双层校验并取计数(结构 + 内容)。任何一层读不了都如实返回空值。"""
    from pdf2epub.artifacts import sanitize_name
    from pdf2epub.epub.content import verify_content
    from pdf2epub.epub.verify import verify_epub

    out: dict = {
        "epub_ok": False,
        "verify_errors": None, "verify_warnings": None,
        "content_errors": None, "content_warnings": None,
        "epub_images": None, "epub_math": None, "epub_tables": None,
        "epub_footnote_refs": None, "epub_text_chars": None, "epub_chapters": None,
        "issue_codes": [],
    }
    if not epub.exists():
        return out
    try:
        structure = verify_epub(epub)
    except Exception as exc:  # noqa: BLE001
        out["issue_codes"] = [f"verify_exception:{type(exc).__name__}"]
        return out
    out["epub_ok"] = bool(structure.ok)
    out["verify_errors"] = len(structure.errors)
    out["verify_warnings"] = len(structure.warnings)
    stats = structure.stats or {}
    out["epub_images"] = stats.get("images")
    out["epub_math"] = stats.get("math")
    out["epub_tables"] = stats.get("tables")
    out["epub_footnote_refs"] = stats.get("footnote_refs")
    out["epub_text_chars"] = stats.get("text_chars")
    out["epub_chapters"] = stats.get("chapters")
    codes = [i.code for i in structure.issues]
    book_md = work_dir / sanitize_name(stem) / "book.md"
    if book_md.exists():
        try:
            content = verify_content(book_md, epub, structure=structure)
            out["content_errors"] = len(content.errors)
            out["content_warnings"] = len(content.warnings)
            codes.extend(i.code for i in content.issues)
        except Exception as exc:  # noqa: BLE001
            codes.append(f"content_exception:{type(exc).__name__}")
    out["issue_codes"] = sorted(set(codes))
    return out


def _read_report(work_dir: Path, stem: str) -> dict | None:
    from pdf2epub.artifacts import sanitize_name

    path = work_dir / sanitize_name(stem) / "report.json"
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
    return {
        "backend": data.get("backend"),
        "pdf_type": data.get("pdf_type"),
        "pages": data.get("pages"),
        "seconds": data.get("seconds"),
        "cached": data.get("cached"),
        "verify_summary": (data.get("verify") or {}).get("summary"),
        "clean": {k: (data.get("clean") or {}).get(k)
                  for k in ("applied", "suggested", "failed")},
        "coverage": data.get("coverage"),
    }


def _evaluate_sample(item: dict, backend: str, *, timeout: int,
                     allow_hash_mismatch: bool,
                     prev_human: dict,
                     default_human: dict | None = None) -> dict:
    from pdf2epub.artifacts import sanitize_name

    path = ROOT / item["file"]
    sha = _sha256(path) if path.exists() else None
    row: dict = {
        "sample_id": item["id"],
        "file": item["file"],
        "type": item.get("type"),
        "categories": item.get("categories", []),
        "needs_cloud": bool(item.get("needs_cloud", False)),
        "expect": item.get("expect", "success"),
        "sha256_expected": item.get("sha256"),
        "sha256_actual": sha,
        "hash_match": sha == item.get("sha256"),
        "backend": backend,
        "status": "not_run",
        "skip_reason": None,
        "matches_expect": None,
        "exit_code": None,
        "timed_out": None,
        "duration_s": None,
        "cpu_s": None,
        "maxrss_mb": None,
        "command": None,
        "report": None,
        "metrics": None,
        "log_tail": "",
        "human": dict(prev_human.get((item["id"], backend),
                                     default_human
                                     or {"verdict": "unreviewed", "notes": ""})),
    }
    if not row["hash_match"] and not allow_hash_mismatch:
        row["status"] = "skipped"
        row["skip_reason"] = "spec_mismatch:sha256 与 manifest 不符(先确认样本变更再重算清单)"
        return row

    # 云端:没凭证就不发请求
    if backend in CLOUD_BACKENDS:
        need_cloud = backend in ("mineru", "paddleocr") or row["needs_cloud"]
        if need_cloud:
            missing = missing_credentials(backend)
            if missing:
                row["status"] = "skipped"
                row["skip_reason"] = missing
                return row

    stem = path.stem
    with tempfile.TemporaryDirectory(prefix="pdf2epub-eval-") as td:
        tmp = Path(td)
        out_dir = tmp / "out"
        work_dir = tmp / "work"
        res = _run_cli(path, backend, out_dir, work_dir, timeout=timeout)
        row["command"] = res["command"]
        row["exit_code"] = res["exit_code"]
        row["timed_out"] = res["timed_out"]
        row["duration_s"] = res["duration_s"]
        row["cpu_s"] = res["cpu_s"]
        row["maxrss_mb"] = res["maxrss_mb"]
        row["log_tail"] = res["log_tail"] if res["exit_code"] != 0 else ""
        epub = out_dir / f"{stem}.epub"
        row["produced_epub"] = epub.exists()
        if res["timed_out"]:
            row["status"] = "timeout"
        elif res["exit_code"] == 0:
            row["status"] = "done"
        elif res["exit_code"] == 2:
            # 批次流程对「有失败文件」的常见返回码;产物不存在就是失败
            row["status"] = "failed"
        else:
            row["status"] = "failed"

        work_ok = work_dir.exists()
        metrics = _markdown_metrics("") if not work_ok else None
        book_md = work_dir / sanitize_name(stem) / "book.md"
        if book_md.exists():
            metrics = _markdown_metrics(book_md.read_text(encoding="utf-8", errors="replace"))
        elif metrics is None:
            metrics = _markdown_metrics("")
        row["report"] = _read_report(work_dir, stem)
        metrics.update(_epub_metrics(epub, work_dir, stem))
        row["metrics"] = metrics

        # 无论产物在不在,失败样本也要保留证据(临时目录即将删除)
        if row["status"] == "done":
            row["matches_expect"] = row["expect"] == "success"
        else:
            row["matches_expect"] = row["expect"] == "failure"
        if res["exit_code"] == 0 and not epub.exists():
            row["status"] = "failed"
            row["skip_reason"] = "exit_code=0 但未产出 EPUB"
    return row


def _emit_markdown(result: dict, out_path: Path) -> None:
    lines = [
        f"# 评测结果 — backend={result['run']['backend']}",
        "",
        f"- 运行时间(UTC): {result['run']['started_at']} → {result['run']['finished_at']}",
        f"- 命令模板: `{result['run']['command_template']}`",
        f"- 环境: Python {result['run']['python']} · pandoc {result['run']['pandoc']} · "
        f"commit {result['run']['git_commit']}",
        "",
        "| sample | type | backend | status | dur(s) | pipe(s) | rss(MB) | md chars | img md/epub | "
        "tables | math | footnotes | verify E/W | content E/W | 人工抽检 | 备注 |",
        "| --- | --- | --- | --- | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | --- | --- | --- | --- |",
    ]
    for r in result["results"]:
        m = r.get("metrics") or {}
        rep = r.get("report") or {}
        pipe = rep.get("seconds") if rep.get("seconds") is not None else "-"
        img = (f"{m.get('md_images')}/{m.get('epub_images')}"
               if m.get("epub_images") is not None else str(m.get("md_images")))
        math = (f"{m.get('md_math_display')}/{m.get('epub_math')}"
                if m.get("epub_math") is not None else str(m.get("md_math_display")))
        v = (f"{m.get('verify_errors')}/{m.get('verify_warnings')}"
             if m.get("verify_errors") is not None else "-")
        c = (f"{m.get('content_errors')}/{m.get('content_warnings')}"
             if m.get("content_errors") is not None else "-")
        note = r.get("skip_reason") or (",".join(m.get("issue_codes") or []) or "")
        human = r.get("human") or {}
        human_txt = human.get("verdict", "unreviewed")
        if human.get("notes"):
            human_txt += f": {human['notes']}"
        lines.append(
            f"| {r['sample_id']} | {r.get('type') or '-'} | {r['backend']} | {r['status']} | "
            f"{r['duration_s'] if r['duration_s'] is not None else '-'} | "
            f"{pipe} | "
            f"{r['maxrss_mb'] if r['maxrss_mb'] is not None else '-'} | "
            f"{m.get('md_chars', '-')} | {img} | {m.get('md_tables', '-')} | {math} | "
            f"{m.get('md_footnotes', '-')} | {v} | {c} | {human_txt} | {note} |"
        )
    lines += [
        "",
        "> 人工抽检列默认 `unreviewed`;抽检后填 `pass` / `issues` 并在 notes 写依据"
        "(`--no-ui` 运行时统一记 `unreviewed（无界面环境）`,不得冒充阅读器验收)。",
        "> `dur(s)` 是子进程墙钟(含 Python 启动/导入,容器内约 15s,见 method.md);"
        "`pipe(s)` 取自 `report.json` 的转换耗时。",
        "> 计数口径见 `docs/evaluation/method.md`;`-` 表示该层未产出/未运行。",
        "",
    ]
    out_path.write_text("\n".join(lines), encoding="utf-8")


def _carry_human(prev_path: Path) -> dict:
    if not prev_path.exists():
        return {}
    try:
        data = json.loads(prev_path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}
    out = {}
    for r in data.get("results", []):
        human = r.get("human") or {}
        if not str(human.get("verdict", "unreviewed")).startswith("unreviewed"):
            out[(r.get("sample_id"), r.get("backend"))] = human
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="pdf2epub 固定样本评测运行器")
    ap.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    ap.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    ap.add_argument("--label", default="", help="结果文件名后缀(如 baseline)")
    ap.add_argument("--backends", default="pymupdf",
                    help=f"逗号分隔的后端列表,可选: {','.join(BACKENDS)}")
    ap.add_argument("--only", default="", help="逗号分隔的样本 id 过滤")
    ap.add_argument("--timeout", type=int, default=600, help="单样本超时秒数")
    ap.add_argument("--list", action="store_true", help="列出样本清单后退出")
    ap.add_argument("--update-manifest", action="store_true",
                    help="重算 manifest 中的 sha256/bytes/pages 后退出")
    ap.add_argument("--allow-hash-mismatch", action="store_true",
                    help="哈希不符仍运行(默认跳过并标 spec_mismatch)")
    ap.add_argument("--carry-human", default="",
                    help="从上一轮结果 JSON 带入已填的人工抽检结论")
    ap.add_argument("--no-ui", action="store_true",
                    help="无界面环境标记:人工抽检列默认记 unreviewed（无界面环境）")
    args = ap.parse_args(argv)

    manifest_path = Path(args.manifest)
    manifest = _load_manifest(manifest_path)
    if args.update_manifest:
        return _cmd_update_manifest(manifest_path)
    if args.list:
        return _cmd_list(manifest)

    backends = [b.strip() for b in args.backends.split(",") if b.strip()]
    for b in backends:
        if b not in BACKENDS:
            raise SystemExit(f"未知 backend: {b!r},可选 {BACKENDS}")
    only = {s.strip() for s in args.only.split(",") if s.strip()}
    items = [i for i in manifest["samples"] if not only or i["id"] in only]
    if only and not items:
        raise SystemExit(f"--only 没有匹配到样本: {sorted(only)}")

    prev_human = _carry_human(Path(args.carry_human)) if args.carry_human else {}
    default_human = None
    if args.no_ui:
        default_human = {
            "verdict": "unreviewed（无界面环境）",
            "notes": "无界面容器,未在 EPUB 阅读器中抽检;真机抽检见 RG1 / docs/evaluation/reader-spotcheck.md",
        }
    started = datetime.now(UTC)
    rows = []
    for backend in backends:
        for item in items:
            print(f"[eval] {item['id']} ({backend}) ...", flush=True)
            row = _evaluate_sample(item, backend, timeout=args.timeout,
                                   allow_hash_mismatch=args.allow_hash_mismatch,
                                   prev_human=prev_human,
                                   default_human=default_human)
            print(f"        -> {row['status']} "
                  f"{'' if row['duration_s'] is None else str(row['duration_s']) + 's'} "
                  f"{row.get('skip_reason') or ''}", flush=True)
            rows.append(row)
    finished = datetime.now(UTC)

    result = {
        "schema": 1,
        "run": {
            "started_at": started.isoformat(timespec="seconds"),
            "finished_at": finished.isoformat(timespec="seconds"),
            "backend": ",".join(backends),
            "only": sorted(only) if only else None,
            "label": args.label or None,
            "command_template": (
                "uv run python scripts/eval_samples.py "
                f"--backends {','.join(backends)}"
                + (f" --only {','.join(sorted(only))}" if only else "")
                + (f" --label {args.label}" if args.label else "")
                + (" --no-ui" if args.no_ui else "")
            ),
            "python": platform.python_version(),
            "platform": platform.platform(),
            "pandoc": _pandoc_version(),
            "git_commit": _git_commit(),
            "timeout_s": args.timeout,
            "manifest": str(manifest_path.relative_to(ROOT))
            if manifest_path.is_relative_to(ROOT) else str(manifest_path),
        },
        "results": rows,
    }
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = started.strftime("%Y%m%dT%H%M%SZ")
    name = f"eval-{'-'.join(backends)}-{stamp}"
    if args.label:
        name += f"-{args.label}"
    json_path = out_dir / f"{name}.json"
    md_path = out_dir / f"{name}.md"
    json_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                         encoding="utf-8")
    _emit_markdown(result, md_path)
    print(f"结果: {json_path}")
    print(f"      {md_path}")

    bad = [r for r in rows if r.get("matches_expect") is False]
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
