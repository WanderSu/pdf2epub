"""批处理核心(见 docs/design.md §9 命令行与批处理)。

能力:
  - 批量处理(文件或目录,串行执行,优先稳定性)
  - 日志(控制台 + 文件)
  - 失败重试(指数退避)
  - 跳过已完成文件(EPUB 存在且不早于源文件)
  - 断点续跑(重跑时自动跳过已完成)
  - 单个文件失败不中断整体

状态判定:output/<name>.epub 存在、容器写完整、且 mtime ≥ 源文件 mtime → 已完成
(只看「存在 + 非空 + 更新」会把截断/写坏的产物判成完成,见 is_done)。
失败产物会被移出 output/(改名加 .failed),避免下一次运行把它当成已完成而跳过。
重转(--force)时若新一轮「构建成功但校验失败」,上一轮**完整可读**的成品会还原回
原位(见 preserve_previous_output):失败的是新一轮,不该连上一轮的书一起赔进去。
"""
from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import shutil
import tempfile
import time
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from pdf2epub.backends import get_backend
from pdf2epub.taskrun import (
    BatchSummary,
    TaskResult,
    retry_delay,
    run_with_retries,
)
from pdf2epub.artifacts import (
    FAILED_OUTPUT_SUFFIX,
    discard_failed_output,
    drop_previous_backup,
    epub_path,
    existing_epub,
    name_conflicts,
    output_stem,
    preserve_previous_output,
    restore_previous_output,
    sanitize_name,
    source_identity,
    stat_signature,
)
from pdf2epub.artifacts import drop_previous_backup as _drop_previous_backup
from pdf2epub.backends.base import (VARIANT_ORIGINAL, BackendError, collect_evidence,                           file_fingerprint, fix_img_size_attrs, is_retryable)
from pdf2epub.clean import CleanEngineError, CleanOutcome, clean_book_md
from pdf2epub.clean.options import CleanOptions, resolve_options
from pdf2epub.convert import convert_auto, load_config, planned_shards
from pdf2epub.cover import COVER_QUALITY, COVER_WIDTH, CoverInfo, detect_cover
from pdf2epub.cover import render_cover as render_cover_page
from pdf2epub.epub.content import verify_content
from pdf2epub.epub.pandoc import (DEFAULT_CSS, MISSING_PANDOC_HINT, PandocError, PandocMissingError,                        build_epub, pandoc_available)
from pdf2epub.epub.epubcheck import MAX_MESSAGES as EPUBCHECK_MAX_MESSAGES
from pdf2epub.epub.epubcheck import resolve_mode, run_epubcheck
from pdf2epub.epub.verify import (VerifyResult, archive_issue, fatal_issue, verify_epub)
from pdf2epub.ir import Producer
from pdf2epub.lang_detect import resolve_language
from pdf2epub.metadata import first_heading, front_fields, pdf_document_meta, resolve_book_meta
from pdf2epub.paths import book_css, config_file, resolve_css
import pdf2epub.events as events
#: 语言检测读取的正文前多少字符(整本读没必要,前几万字足够定脚本)
LANG_SAMPLE_CHARS = 20000


def stable_identifier(source: Path, epub_stem: str) -> str:
    """由**源文件内容指纹**派生的稳定 dc:identifier。

    同一本书重复转换必须得到同一个 id(否则阅读器会把它当新书,书架重复、
    阅读进度丢失);内容变了才换 id。所以用 uuid5(内容指纹)而不是随机 uuid4。
    """
    digest = file_fingerprint(source)
    return f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, f'pdf2epub:{epub_stem}:{digest}')}"


def source_date(source: Path) -> str:
    """dc:date:优先用 PDF 内嵌的创建日期,取不到就用源文件修改日期(ISO)。"""
    if source.suffix.lower() == ".pdf":
        try:
            import pymupdf

            with pymupdf.open(source) as doc:
                raw = (doc.metadata or {}).get("creationDate", "")
            parsed = _parse_pdf_date(raw)
            if parsed:
                return parsed
        except Exception:  # noqa: BLE001 - 元数据读不到不是失败理由
            pass
    return datetime.fromtimestamp(source.stat().st_mtime).date().isoformat()


def _parse_pdf_date(raw: str) -> str | None:
    """PDF 的 `D:20200101120000+08'00'` → `2020-01-01`。"""
    m = re.match(r"D:(\d{4})(\d{2})?(\d{2})?", raw or "")
    if not m or not m.group(2) or not m.group(3):
        return None
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"


def render_cover(pdf: Path, work_dir: Path, *, width: int = COVER_WIDTH,
                 quality: int = COVER_QUALITY,
                 info: "CoverInfo | None" = None) -> Path | None:
    """把封面页写成 ``<work>/cover.jpg``(见 :mod:`cover`)。

    返回 None 表示这次没做成封面(渲染失败 / 空 PDF)—— 不阻断转换,EPUB 只是没封面。
    取图规则(原书封面图优先、按主图矩形裁切)在 :func:`cover.render_cover`;
    这里只负责把路径固定成 ``work/cover.jpg``。
    """
    out = Path(work_dir) / "cover.jpg"
    cover = render_cover_page(pdf, out, info=info, width=width, quality=quality)
    if cover is None:
        logger.warning("封面渲染失败(%s);本次 EPUB 不带封面", Path(pdf).name)
    return cover


def epub_language(book_md: Path, override: str | None) -> str:
    """EPUB dc:language:显式覆盖 > 正文脚本检测 > zh-CN。"""
    try:
        text = book_md.read_text(encoding="utf-8", errors="replace")[:LANG_SAMPLE_CHARS]
    except OSError:
        text = ""
    return resolve_language(text, override=override)


def source_page_count(source: Path) -> int:
    """PDF 页数(只打开文档读页数,不解析内容)。

    只用于**展示与进度分母**:读不出来就返回 0,由消费方显示为未知 —— 页数报错
    比没页数更糟(进度条会按错的分母算)。真正需要页数的阶段(后端分片/校验)
    各自从文档读,不依赖这里。
    """
    try:
        import pymupdf

        with pymupdf.open(source) as doc:
            return int(doc.page_count)
    except Exception:  # noqa: BLE001 - 页数只是展示用,读不到不是失败理由
        return 0


def _write_report(work: Path, *, source: Path, epub: Path, meta, backend: str,
                  pdf_type: str, pages: int, elapsed: float, cached: bool,
                  verify, cleaned) -> Path:
    """写 `work/report.json`:一次转换的「质量报告」(页数 / 校验 / 清理 / 覆盖)。

    为什么落盘而不是只打日志:用户反馈问题时要能一眼看到「这次到底跑了什么、丢了什么」,
    桌面端也能直接读它做展示(书库里的「报告」)。**不影响产物**:只写在 work/ 下,
    失败也不让整次转换失败(报告是附属品)。
    """
    issues = [{"level": i.level, "code": i.code, "message": i.message}
              for i in getattr(verify, "issues", ())]
    stats = getattr(verify, "stats", {}) or {}
    clean_report = getattr(cleaned, "report", None)
    coverage_pages = getattr(getattr(clean_report, "verification", None), "pages", {}) or {}
    report = {
        "schema": 1,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "file": source.name,
        "epub": epub.name,
        "title": getattr(meta, "title", None),
        "author": getattr(meta, "author", None),
        "backend": backend,
        "pdf_type": pdf_type,
        "pages": int(pages or 0),
        "seconds": round(elapsed, 2),
        "cached": bool(cached),
        "verify": {
            "summary": getattr(verify, "summary", lambda: "")(),
            "errors": len(getattr(verify, "errors", ())),
            "warnings": len(getattr(verify, "warnings", ())),
            "issues": issues,
        },
        "clean": {
            "applied": len(getattr(clean_report, "applied", ())),
            "suggested": len(getattr(clean_report, "by_status", lambda _s: ())("suggested")),
            "failed": len(getattr(clean_report, "failed", ())),
            "issues": list(getattr(cleaned, "issues", ()) or ()),
        },
        "coverage": {
            # 「页覆盖」用**正文页码注释**的覆盖(用户能核对:book.md 里有几页的注释),
            # 不是 IR 页账的「已归属页数」——后者在逐页 OCR 的书里会因为对齐链接少
            # 而只有十几页(实测 18/402),当成「页覆盖」展示会误导。
            "pages_covered": int(stats.get("content_covered_pages")
                                 or coverage_pages.get("covered") or 0),
            "pages_expected": coverage_pages.get("expected"),
            "ir_pages_covered": coverage_pages.get("covered"),
            "md_page_marks": int(stats.get("content_covered_pages") or 0),
            # 页级质量检查(见 epub/content.py::page_quality):空白页/纯图片页/短页
            "pages_blank": int(stats.get("content_pages_blank") or 0),
            "pages_image_only": int(stats.get("content_pages_image_only") or 0),
            "pages_short": int(stats.get("content_pages_short") or 0),
            "blank_pages": stats.get("content_pages_blank_list") or "",
        },
        "stats": {k: v for k, v in stats.items() if str(k).startswith("content_")},
    }
    path = work / "report.json"
    try:
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as exc:              # 报告是附属品:写不进去不该判失败
        logger.warning("转换报告写入失败(%s): %s", path, exc)
    return path


def _announce_cache_reuse(conv, pages: int) -> None:
    """本次直接复用了已落盘(已计费)的云端结果 → 发一条 `reuse` 事件。

    复用本身是对的(云端那一次已经计费,重跑不该再买一次),但**不能静默**:
    一本 400 页的书「两秒就完成」与「被跳过、直接拿旧产物」在界面上长得一模一样,
    用户没有理由相信这次真的读过 PDF —— 于是会去删 work/ 强跑,白白再付一次钱。
    """
    stats = getattr(conv, "stats", None) or {}
    if not stats.get("cached"):
        return
    events.emit("reuse", backend=conv.backend, pages=int(pages or 0),
                parts=stats.get("parts"), reused_parts=stats.get("reused_parts"))
    logger.info("[extract] 复用已落盘的解析结果(%s,未重新 OCR、未计费)",
                conv.backend)

logger = logging.getLogger("pdf2epub.batch")

SUPPORTED_SUFFIXES = {".pdf", ".md"}


class VerifyError(RuntimeError):
    """EPUB 结构校验未通过(--strict)。确定性失败:不重试。"""


class VerifyStageError(RuntimeError):
    """校验**过程**自己出错(不是「校验不通过」),如校验器内部异常、读盘失败。

    与 :class:`VerifyError` 的区别:后者是确定性结论(同一份产物再验还是不过),
    重试只会把整条链路——含云端 OCR 额度——白跑一遍;前者可能是临时故障,保留
    重试机会。错误码仍归 ``verify_failed``:问题出在校验阶段,报成「转换失败」
    会让使用者去查 pandoc,而 pandoc 其实已经写出了产物。
    """


def parse_title_author(stem: str) -> tuple[str, str | None]:
    """解析文件名中的「标题 - 作者」模式。
    匹配形如 "马克思主义与性少数解放 - 瑞士红星党" 的文件名:
    - 以「空格-空格」分隔,前后两段
    - 返回 (标题, 作者);不匹配时返回 (原文件名, None)
    """
    m = re.match(r"^(.*?)\s+-\s+(.+)$", stem)
    if m:
        title = re.sub(r"\s+", " ", m.group(1)).strip()
        author = re.sub(r"\s+", " ", m.group(2)).strip()
        if len(title) >= 2 and author:
            return title, author
    return stem, None


#: 目录递归时的排除清单:产物/环境/工程目录里的 .md/.pdf 不是「用户要转的书」
#: (实测 `ebook-converter <目录>` 在项目根上命中 771 个文件,含 work/ 的中间产物、
#: README 与 docs;撞名还会显式失败,把一次误操作变成一堆错误)。
_SKIP_SOURCE_DIRS = frozenset({
    "work", "output", "node_modules", "desktop", "tests", "docs", "__pycache__",
    "dist", "build", "dist_cli", "dist_release", "build_cli",
})

#: 目录递归时按**文件名**跳过的仓库文档(README / CHANGELOG 这类不是书)。
#: 只作用于「扫目录」:显式把文件路径交给 CLI 时照常转换 —— 真有一本书叫
#: `readme.md`,直传路径就能转。
_SKIP_SOURCE_NAMES = frozenset({
    "readme.md", "readme.en.md", "readme.zh-cn.md", "changelog.md",
    "contributing.md", "contributing.zh-cn.md",
    "license.md", "security.md", "security.zh-cn.md", "code_of_conduct.md",
})


def iter_sources(paths: list[Path]) -> list[Path]:
    """展开输入:文件直接收,目录递归收集支持的扩展名。

    递归时跳过产物/环境/工程目录(``_SKIP_SOURCE_DIRS`` 与一切 ``.`` 开头的
    目录):那些地方的 .md 是转换中间产物(work/*/book.md)或文档,不是输入。
    """
    sources: list[Path] = []
    for p in paths:
        p = Path(p)
        if p.is_dir():
            for dirpath, dirnames, filenames in os.walk(p):
                dirnames[:] = sorted(
                    d for d in dirnames
                    if d not in _SKIP_SOURCE_DIRS and not d.startswith(".")
                )
                for name in sorted(filenames):
                    f = Path(dirpath) / name
                    if name.casefold() in _SKIP_SOURCE_NAMES:
                        continue
                    if f.suffix.lower() in SUPPORTED_SUFFIXES:
                        sources.append(f)
        elif p.is_file():
            sources.append(p)
        else:
            logger.warning("路径不存在,跳过: %s", p)
    return sources


def is_done(source: Path, output_dir: Path, force: bool = False) -> bool:
    """EPUB 已存在、**容器写完整**且不早于源文件 → 视为已完成。

    只比「文件存在 + 大小 > 0 + mtime ≥ 源」是不够的:被截断或写坏的 EPUB 同样
    「非空且比源新」,于是被打上「已完成」永久跳过 —— 交付物打不开,用户还无从发现
    (重跑也会跳过)。所以完成判定必须先把容器完整性验一遍,不完整就重转。
    """
    if force:
        return False
    epub = existing_epub(source, output_dir)
    if epub is None:
        return False
    issue = archive_issue(epub)          # 0 字节、截断、数据区损坏都在这里被挡下
    if issue is not None:
        logger.warning("已有产物不完整(%s),将重新转换: %s", issue, epub.name)
        events.emit("warning", code="output_incomplete", message=issue,
                    file=source.name, epub=epub.name)
        return False
    return epub.stat().st_mtime >= source.stat().st_mtime


def _fail(result: TaskResult, source: Path, error: Exception, *, code: str,
          out_epub: Path, before_output: tuple[int, float] | None,
          backup: Path | None = None) -> TaskResult:
    """统一的失败收尾:标记失败 → 移走本次的失败产物 → 还原上一轮成品 → 发事件 + 日志。"""
    result.status = "failed"
    result.error = str(error)
    result.epub = None                    # 失败产物不是交付物
    quarantined = discard_failed_output(out_epub, before_output)
    if quarantined is not None:
        result.error += f"(失败产物已移到 {quarantined.name},不会被当成已完成)"
    if restore_previous_output(out_epub, backup):
        result.error += f"(已恢复上一轮的成品 {out_epub.name})"
    category = getattr(error, "category", None)
    events.emit("error", code=events.error_code(error, default=code), message=str(error),
                file=source.name, category=category)
    logger.error("失败: %s → %s(分类: %s)", source.name, result.error,
                 category or events.error_code(error, default=code))
    return result


def _normalize_book_md(book_md: Path) -> None:
    """写盘后再统一修一次原始 HTML 图片的尺寸属性(见 fix_img_size_attrs)。

    放在这里而不是只放各后端里:复用段缓存/续跑时 Markdown 是**直接读回来**的,
    不会再过后端的归一化;而 ``<img width="52%">`` 这类写法会让 EPUBCheck 对整本
    书报 RSC-005。只改工作副本,不动已落盘的段缓存(下次转换仍按同一规则修)。
    """
    try:
        text = book_md.read_text(encoding="utf-8")
    except OSError:
        return
    fixed = fix_img_size_attrs(text)
    if fixed != text:
        book_md.write_text(fixed, encoding="utf-8")


def _epubcheck_mode(config: dict | None) -> str | None:
    """config.yaml 的 `verify.epubcheck`(off/auto/on);没写就交给默认(auto)。"""
    section = (config or {}).get("verify") or {}
    value = section.get("epubcheck") if isinstance(section, dict) else None
    return str(value) if value is not None else None


def verify_output(epub: Path, *, strict: bool = False,
                  book_md: Path | None = None,
                  expected_pages: int | None = None,
                  epubcheck: str | None = None) -> VerifyResult:
    """EPUB 结构与内容完整性校验(见 docs/design.md §7),接入转换流程。

    - 结构:容器 / manifest / 链接 / 图片 / 公式 / CSS(verify_epub)
    - 内容:对照源 Markdown 检查有无内容丢失(book_md 非空时追加)

    **致命问题(``error`` 级)在任何模式下都判失败**(抛 :class:`VerifyError`):
    产物残缺这件事不因为没加 ``--strict`` 就变成"成功" —— 旧行为把带断链的
    EPUB 留在 output/ 里、退出码还是 0,调用方无从发现(P7 R-1),现在收敛为:
    判失败 + 退出码非 0 + 失败产物改名移出完成判定视野(见 ``_fail``)。

    ``strict=True`` 额外把**内容对照类** warning(疑似缩水/数量减少)也判失败;
    排版与格式类提示(孤立图片、空章节、封面顺序…)在两种模式下都只提示,
    不升级成错误 —— 否则正常书每次都会被判失败,用户很快学会忽略提示。

    校验结论(含失败)都会先发 ``verify`` 事件再抛:调用方要看得到失败项。

    校验器**自己**抛异常时(不是「校验不通过」):``verify`` 阶段同样要发 ``done``
    收尾 —— 前端按 start/done 配对算进度,只有 start 没有 done 会永久卡在 95%;
    异常包成 :class:`VerifyStageError`,错误码归 ``verify_failed``(问题出在校验
    阶段,不是 pandoc 构建),重试语义保持不变(可能是临时故障)。
    """
    try:
        result = verify_epub(epub)
        if book_md is not None and Path(book_md).exists():
            # 结构结果已算好,传进去复用 —— 否则同一本 EPUB 的结构校验跑两遍
            content = verify_content(book_md, epub, expected_pages=expected_pages,
                                     structure=result)
            result.issues.extend(content.issues)
            result.stats.update(content.stats)
    except Exception as e:                   # noqa: BLE001 - 校验器内部错误也要收尾
        events.stage("verify", "done", failed=True)
        raise VerifyStageError(f"EPUB 校验过程出错: {e}") from e

    # EPUBCheck(可选):装了 java + jar 才跑。auto 只把问题记成警告(不改变成败),
    # on 才把规范错误判失败 —— 它依赖外部 Java,不能变成硬依赖;但「自校验通过、
    # 规范检查红」的书必须能在报告里看到(实测目录曾用 <ul>,EPUBCheck 报 RSC-005)。
    mode = resolve_mode(epubcheck)
    if mode != "off":
        outcome = run_epubcheck(epub)
        if outcome.skipped:
            logger.info("[verify] EPUBCheck 跳过(%s)", outcome.skipped)
        else:
            for message in outcome.errors[:EPUBCHECK_MAX_MESSAGES]:
                text = f"EPUBCheck: {message.render()}"
                if mode == "on":
                    result.fail("epubcheck_error", text)
                else:
                    result.warn("epubcheck_error", text)
            for message in outcome.warnings[:EPUBCHECK_MAX_MESSAGES]:
                result.warn("epubcheck_warning", f"EPUBCheck: {message.render()}")
            logger.info("[verify] EPUBCheck %s:%d 错误 / %d 警告",
                        "通过" if outcome.ok else "未通过",
                        len(outcome.errors), len(outcome.warnings))

    for issue in result.issues:
        log = logger.warning if issue.level == "warning" else logger.error
        log("[verify] %s", issue.message)
    logger.info("[verify] %s", result.summary())
    events.emit("verify", errors=len(result.errors), warnings=len(result.warnings),
                message=result.errors[0].message if result.errors else
                        (result.warnings[0].message if result.warnings else ""))
    fatal = fatal_issue(result, strict=strict)
    if fatal is not None:
        events.stage("verify", "done", failed=True,
                     errors=len(result.errors), warnings=len(result.warnings))
        raise VerifyError(
            f"EPUB 校验未通过({result.summary()}): {fatal.message}"
        )
    events.stage("verify", "done",
                 errors=len(result.errors), warnings=len(result.warnings))
    return result


def _conflict_result(source: Path, others: list[Path]) -> TaskResult:
    """重名冲突的失败结果(不转换、不覆盖,并且**不静默**)。"""
    result = TaskResult(source=source, status="failed")
    result.error = (
        f"源文件重名冲突:与 {'、'.join(sorted(p.name for p in others))} 解析出相同的"
        f"输出文件名/工作目录(会互相覆盖产物,并被误判为「已完成」而静默跳过)"
        f" —— 请重命名其中一个,或分开转换"
    )
    logger.error("失败: %s → %s", source.name, result.error)
    events.emit("error", code="name_conflict", message=result.error, file=source.name)
    return result


def process_one(
    source: Path,
    *,
    config: dict,
    work_root: Path,
    output_dir: Path,
    backend_override: str | None = None,
    retries: int = 2,
    force: bool = False,
    clean_options: CleanOptions | None = None,
    strict: bool = False,
    lang_override: str | None = None,
    css: str | Path | None = None,
) -> TaskResult:
    """处理单个文件(PDF 或 Markdown),带重试与跳过。

    lang_override: 显式指定的 EPUB 语言(CLI `--lang` / 配置),优先于正文检测。
    css: EPUB 样式文件(已由 :func:`pdf2epub.paths.resolve_css` 解析);None = 默认 book.css。
    """
    t0 = time.time()
    result = TaskResult(source=source)
    safe_stem = sanitize_name(source.stem)   # 工作目录名(PyMuPDF 限制:不能含空格)
    out_epub = epub_path(source, output_dir)  # 输出 EPUB(保留原文空格)

    if is_done(source, output_dir, force):
        result.status = "skipped"
        result.epub = existing_epub(source, output_dir) or out_epub
        result.elapsed = time.time() - t0
        logger.info("跳过(已完成): %s", source.name)
        events.emit("skip", file=source.name, epub=result.epub.name)
        return result

    # 失败时用它判断 out_epub 是不是本次运行写出来的(见 discard_failed_output)
    before_output = stat_signature(out_epub)
    # 重转(--force / 源比产物新)会就地覆盖 output/<名>.epub:先把上一轮的有效
    # 成品备份下来,失败时放回原位(见 preserve_previous_output)。
    previous_backup = preserve_previous_output(out_epub)

    try:
        # 环境缺失(未安装 pandoc)必须在昂贵阶段之前暴露:否则提取(含云端 OCR)全跑完
        # 才发现生成不了 EPUB,重跑还得再花一次额度。
        if not pandoc_available():
            return _fail(
                result, source,
                PandocMissingError(f"{MISSING_PANDOC_HINT};本次未执行提取与 OCR"),
                code="missing_dependency", out_epub=out_epub,
                before_output=before_output, backup=previous_backup,
            )

        def _run_once() -> TaskResult:
            if source.suffix.lower() == ".md":
                result.backend, result.pdf_type = "markdown", "markdown"
                return _process_markdown(source, work_root, output_dir, t0, result,
                                       safe_stem, out_epub.stem, clean_options, strict,
                                       lang_override, config=config, css=css)
            return _process_pdf(source, config, work_root, output_dir,
                                backend_override, t0, result, safe_stem, out_epub.stem,
                                clean_options, strict, lang_override, css=css)

        outcome, last_error = run_with_retries(
            _run_once, retries=retries, file_label=source.name, logger=logger,
            deterministic=(VerifyError, CleanEngineError, PandocMissingError),
        )
        if outcome is not None:
            return outcome
        code = ("verify_failed" if isinstance(last_error, VerifyError)
                else "missing_dependency" if isinstance(last_error, PandocMissingError)
                else "pandoc_error" if isinstance(last_error, PandocError)
                else "clean_failed" if isinstance(last_error, CleanEngineError)
                else "convert_failed")
        return _fail(result, source, last_error, code=code, out_epub=out_epub,
                     before_output=before_output, backup=previous_backup)
    finally:
        _drop_previous_backup(previous_backup)


def clean_stage(book_md: Path, *, backend: str, work: Path, source: Path,
                total_pages: int = 0, options: CleanOptions | None = None,
                images_dir: Path | None = None,
                title_hint: str | None = None) -> CleanOutcome:
    """正式清理阶段(IR 引擎的唯一入口)。

    P6 起没有第二条路:清理只有 ``clean.clean_book_md`` 一条实现,失败就抛
    :class:`CleanEngineError` 并让该文件判失败 —— **不回退到旧引擎**(旧引擎已删除),
    也不允许"清理没做成但照样出 EPUB"。清理结果(逐条 Patch + 页账)落在
    ``work/<书>/ir/`` 里,事后可复核、可撤销。

    参数都是**显式**的,因为这些正是"清理看得到什么"的全部:

    - ``backend``:这份 md 是哪个后端产出的(``hybrid(paddleocr)`` 这类复合名原样传);
    - ``source`` + 内容指纹:回放时据此判断"这份 IR 对应的还是不是同一个 PDF";
    - ``total_pages``:后端/检测给出的真实页数(页账的分母),没有就交给证据层;
    - ``evidence``:段缓存里的 ``content_list``,页归属与跨块删除的唯一结构依据;
    - ``title_hint``:书名。``front_matter`` 用它判断"第 1 页那个大标题是不是书名",
      从而把封面/扉页从正文里去掉(封面图另由 cover.jpg 承担)。
    """
    events.stage("clean", "start")
    bundle = collect_evidence(work, backend=backend)
    if bundle.note:
        logger.debug("[clean] 证据层: %s", bundle.note)
    # 绝对路径:IR 会被桌面端的「页面复核」用来重新打开原始 PDF,
    # 相对路径在安装版里会按安装根解析而找不到文件。
    source_abs = str(source.resolve())
    producer = Producer.from_backend(
        backend, source=source_abs, source_sha256=file_fingerprint(source),
        variant=VARIANT_ORIGINAL,
    )
    try:
        outcome = clean_book_md(
            book_md, backend=backend, evidence=list(bundle.items),
            total_pages=total_pages or bundle.total_pages,
            variant=VARIANT_ORIGINAL, source=source_abs, producer=producer,
            options=options, images_dir=images_dir, title_hint=title_hint,
        )
    except CleanEngineError:
        events.stage("clean", "done", failed=True)
        raise
    for issue in outcome.issues:
        logger.info("[clean] %s", issue)
    logger.info("[clean] %s", outcome.summary())
    events.stage("clean", "done", issues=len(outcome.issues),
                 applied=outcome.applied, suggested=outcome.suggested,
                 failed=outcome.failed,
                 chars=[len(outcome.md_before), len(outcome.md_after)])
    return outcome


def _process_pdf(source, config, work_root, output_dir, backend_override, t0, result,
                 safe_stem, out_name, clean_options=None, strict=False,
                 lang_override=None, css=None) -> TaskResult:
    work = work_root / safe_stem
    detection = None                      # 手动指定后端时没有检测结果
    pages = 0                             # 本次的页数(进度分母 / 事件里的页数)
    if backend_override and backend_override != "auto":
        # 手动指定后端时不看「文字层检测」的结论(用户已经替检测做了决定),但**页数
        # 必须报**:桌面端拿它当进度分母、在队列行显示「页数」。此前这条分支一条
        # plan 都不发,于是「整本 417 页正在 OCR」在界面上就是「没有进度、页数 —」,
        # 看起来像被直接跳过了(见 docs/design.md §9 事件流)。
        pages = source_page_count(source)
        ocr_pages = 0 if backend_override == "pymupdf" else pages
        events.emit(
            "plan", backend=backend_override, pages=pages, ocr_pages=ocr_pages,
            ocr_runs=1 if ocr_pages else 0,
            # 与预检(--dry-run)同一口径:分片数按该后端的单任务页数上限算
            shards=(planned_shards(pages, backend_override,
                                   config.get(backend_override, {}))
                    if ocr_pages else 0),
        )
        events.stage("detect", "done", skipped=True)
        events.stage("extract", "start", backend=backend_override)
        backend = get_backend(backend_override, config.get(backend_override, {}))
        conv = backend.convert(source, work)
        result.backend = conv.backend
        result.pdf_type = "manual"
        _normalize_book_md(conv.book_md)
        _announce_cache_reuse(conv, pages)
        events.stage("extract", "done", backend=conv.backend)
    else:
        # detect / extract 阶段事件由 convert_auto 负责(检测与提取都在里面)
        conv, detection = convert_auto(source, work, config=config)
        result.backend = conv.backend
        result.pdf_type = detection.pdf_type.value
        pages = detection.total_pages
        _normalize_book_md(conv.book_md)
        _announce_cache_reuse(conv, pages)
        if getattr(detection, "suspicious_pages", 0) > 0:
            logger.warning(
                "⚠️ %s: %d/%d 页疑似文字层损坏(乱码),本地提取可能不可读;"
                "如需 OCR 请用 --backend mineru/paddleocr 重跑",
                source.name, detection.suspicious_pages, detection.total_pages,
            )
            events.emit("warning", code="suspicious_pages",
                        message=f"{detection.suspicious_pages}/{detection.total_pages} 页疑似文字层损坏",
                        pages=detection.total_pages, suspicious_pages=detection.suspicious_pages)

    # 书名/作者先解析:清理阶段要用它判定「第 1 页那个大标题是不是书名」
    stem_title, stem_author = parse_title_author(source.stem)

    # Markdown 清理(IR 引擎;按 clean_options 开关,失败即判该文件失败)
    cleaned = clean_stage(conv.book_md, backend=conv.backend, work=work, source=source,
                          total_pages=(pages or int(conv.stats.get("pages") or 0)),
                          options=clean_options, images_dir=conv.images_dir,
                          title_hint=stem_title)

    # 元数据分级(文件名 > PDF 元数据 > 卷首字段 > 首个 H1)。
    # 卷首字段要从**清理前**的正文里读(front_matter 规则正是把它们删掉的那一步),
    # 首个 H1 要从**清理后**的正文里读(清理会把书名那一级标题归一到 H1 之下)。
    meta = resolve_book_meta(
        stem_title=stem_title, stem_author=stem_author,
        pdf_meta=pdf_document_meta(source),
        front=front_fields(cleaned.md_before),
        heading=first_heading(cleaned.md_after),
    )
    events.emit("metadata", **meta.to_dict())

    events.stage("build", "start")
    # 封面:一律用**第 1 页**渲染成 cover.jpg —— 扫描版与电子版同一口径。
    # 不再让 pandoc 生成「书名 + 作者 + 日期」标题页:那是引擎自己造的封面,
    # 原书并没有这一页,读者打开书先看到一张凭空生成的扉页(实测电子版 PDF 里
    # 就出现了 title_page.xhtml,而扫描版是第 1 页的图)。渲染失败不阻断转换。
    info = detect_cover(source)
    cover = render_cover(source, work, info=info)
    events.emit("cover", is_cover=info.is_cover, reason=info.reason,
                image_ratio=round(info.image_ratio, 3), text_chars=info.text_chars)
    epub = build_epub(conv.book_md, work, output_dir, title=meta.title, author=meta.author,
                      publisher=meta.publisher, translator=meta.translator,
                      out_name=out_name,
                      lang=epub_language(conv.book_md, lang_override),
                      identifier=stable_identifier(source, out_name),
                      date=source_date(source), cover_image=cover,
                      css=css or DEFAULT_CSS, title_page=False)
    events.stage("build", "done", cover=bool(cover))
    result.epub = epub
    events.stage("verify", "start")
    verify = verify_output(
        epub, strict=strict, book_md=conv.book_md,
        expected_pages=pages or conv.stats.get("pages"),
        epubcheck=_epubcheck_mode(config),
    )
    result.verify = verify.summary()
    result.elapsed = time.time() - t0
    _write_report(work, source=source, epub=epub, meta=meta, backend=result.backend,
                  pdf_type=result.pdf_type, pages=pages, elapsed=result.elapsed,
                  cached=bool(conv.stats.get("cached")), verify=verify, cleaned=cleaned)
    events.emit("complete", file=source.name, epub=epub.name, backend=result.backend,
                pdf_type=result.pdf_type, verify=result.verify,
                # cached:本次**没有重新 OCR**(直接复用了已落盘的云端结果)。
                # 与 `reuse` 事件同一条事实:终态界面据此说明「为什么这么快」。
                cached=bool(conv.stats.get("cached")),
                seconds=round(result.elapsed, 2))
    logger.info("完成(%s/%s): %s → %s", result.pdf_type, result.backend, source.name, epub.name)
    return result


def _read_markdown_source(source: Path) -> str:
    """读取用户提供的 .md 输入,带编码兜底。

    之前是 ``utf-8 + errors="replace"``:UTF-8 BOM 会把首个 ``# 标题`` 顶成
    ``\\ufeff# 标题``(不再被识别为标题),GBK 存盘的书则整篇变 ``# ``
    **照常转换出一本乱码书、零告警**。口径:
    - BOM → utf-8-sig(剥掉 BOM);
    - 严格 UTF-8 成功 → 直接用;
    - 失败 → 回退 GB18030(中文 Windows 最常见的误存编码)并告警;
    - 都解不出 → 明确失败(编码错误是输入问题,重试无意义)。
    """
    raw = Path(source).read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        text = raw.decode("utf-8-sig")
        return _normalize_newlines(text)
    try:
        return _normalize_newlines(raw.decode("utf-8"))
    except UnicodeDecodeError:
        pass
    try:
        text = raw.decode("gb18030")
    except UnicodeDecodeError as e:
        # 输入编码是事实问题,重试不会改变字节 → 确定性失败(不占用重试次数)
        raise BackendError(
            f"Markdown 文件编码无法识别(既非 UTF-8 也非 GB18030): {source.name} — {e}",
            retryable=False,
        ) from e
    logger.warning("%s 不是 UTF-8 编码,已按 GB18030 解码(建议另存为 UTF-8)", source.name)
    events.emit("warning", code="encoding_fallback", file=source.name,
                message="非 UTF-8 编码,已按 GB18030 解码")
    return _normalize_newlines(text)


def _normalize_newlines(text: str) -> str:
    """换行符归一为 ``\\n``(read_bytes 不做通用换行转换,CRLF 原样残留会改变正文哈希)。"""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _process_markdown(source, work_root, output_dir, t0, result, safe_stem, out_name,
                      clean_options=None, strict=False, lang_override=None,
                      config: dict | None = None, css=None) -> TaskResult:
    work = work_root / safe_stem
    work.mkdir(parents=True, exist_ok=True)
    # 已有 Markdown:复制到统一 work 目录(连同 images/)
    book_md = work / "book.md"
    # Markdown 输入也可能夹着带单位/百分比的 <img width>,这里一并修掉(见 fix_img_size_attrs)
    book_md.write_text(fix_img_size_attrs(_read_markdown_source(source)), encoding="utf-8")
    src_images = source.parent / "images"
    if src_images.is_dir():
        import shutil

        dst_images = work / "images"
        dst_images.mkdir(parents=True, exist_ok=True)
        for img in src_images.iterdir():
            if img.is_file():
                shutil.copy2(img, dst_images / img.name)

    # Markdown 输入没有「提取」这一步(只是复制),extract 直接以 skipped 收尾
    events.stage("extract", "done", backend="markdown", skipped=True)
    # 现成的 md 没有证据层(没有 content_list):页账记 undecided,
    # 需要结构证据的跨块拼接/删除只产建议 —— 不猜、不补页号
    stem_title, stem_author = parse_title_author(source.stem)
    cleaned = clean_stage(book_md, backend="markdown", work=work, source=source,
                          options=clean_options, images_dir=work / "images",
                          title_hint=stem_title)
    # 没有 PDF 元数据这一级:文件名 > 卷首字段 > 首个 H1
    meta = resolve_book_meta(
        stem_title=stem_title, stem_author=stem_author,
        front=front_fields(cleaned.md_before),
        heading=first_heading(cleaned.md_after),
    )
    events.emit("metadata", **meta.to_dict())
    events.stage("build", "start")
    epub = build_epub(book_md, work, output_dir, title=meta.title, author=meta.author,
                      publisher=meta.publisher, translator=meta.translator,
                      out_name=out_name,
                      lang=epub_language(book_md, lang_override),
                      identifier=stable_identifier(source, out_name),
                      date=source_date(source), css=css or DEFAULT_CSS)
    events.stage("build", "done", cover=False)
    result.epub = epub
    events.stage("verify", "start")
    verify = verify_output(epub, strict=strict, book_md=book_md,
                            epubcheck=_epubcheck_mode(config))
    result.verify = verify.summary()
    result.elapsed = time.time() - t0
    _write_report(work, source=source, epub=epub, meta=meta, backend="markdown",
                  pdf_type="markdown", pages=0, elapsed=result.elapsed,
                  cached=False, verify=verify, cleaned=cleaned)
    events.emit("complete", file=source.name, epub=epub.name, backend="markdown",
                pdf_type="markdown", verify=result.verify, cached=False,
                seconds=round(result.elapsed, 2))
    logger.info("完成(markdown): %s → %s", source.name, epub.name)
    return result


def process_batch(
    paths: list[Path],
    *,
    config: dict | None = None,
    config_path: Path | None = None,
    work_root: str | Path = "work",
    output_dir: str | Path = "output",
    backend_override: str | None = None,
    retries: int = 2,
    force: bool = False,
    clean_options: CleanOptions | None = None,
    strict: bool = False,
    lang: str | None = None,
    css: str | Path | None = None,
) -> list[TaskResult]:
    """批量处理,返回全部任务结果。单个失败不中断。

    clean_options=None → 按 config 的 `clean:` 段(CleanOptions 默认值)。
    传入的开关会先落到 config(如关闭 bold 等价于 pymupdf.bold_fonts 为空),
    再逐文件生效。

    校验不通过(致命问题:结构破损 / 内容丢失)一律判该任务失败 —— 默认模式也不
    例外(残缺产物不能报成功)。
    strict=True → 额外把内容对照的「疑似缩水」类警告也判失败;排版/格式类提示
    任何模式下都只提示。

    lang → EPUB dc:language 的显式覆盖(CLI `--lang`);为 None 时用配置 `language:`
    再回退到正文脚本检测。

    css → EPUB 样式(CLI `--css` 的内置名或 .css 路径);为 None 时用配置 `css:`,
    再回退到随包的 config/book.css。**在跑任何文件之前解析** —— 样式写错要当场报错,
    而不是等第一本书(可能已经花掉云端 OCR 额度)转换完才失败。

    同一批输入里两个源文件解析出相同的输出名/工作目录时,它们会互相覆盖产物,后一个
    还会被 is_done() 判成「已完成」而静默跳过(交付物悄悄少一本)—— 这种冲突一律判
    失败,见 name_conflicts。
    """
    if config is None:
        config = load_config(config_path or config_file())
    if clean_options is None:
        clean_options = resolve_options(config)
    clean_options.apply(config)

    work_root = Path(work_root)
    output_dir = Path(output_dir)
    work_root.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    # 语言:CLI --lang > config `language:` > 正文脚本检测(逐文件)
    lang_override = lang or config.get("language") or None
    if lang_override:
        logger.info("EPUB 语言: %s(显式指定)", lang_override)
    # 样式:CLI --css > config `css:` > 默认 book.css
    css_file = resolve_css(css or config.get("css"))
    if css_file != book_css():
        logger.info("EPUB 样式: %s", css_file)

    sources = iter_sources(paths)
    if not sources:
        logger.warning("没有找到可处理的文件")
        return []

    logger.info("共 %d 个文件待处理", len(sources))
    logger.debug("清理项: %s", clean_options)
    conflicts = name_conflicts(sources)
    results: list[TaskResult] = []
    for src in sources:
        others = conflicts.get(source_identity(src))
        if others:                    # 撞名:明确失败,不转换、不覆盖、不静默跳过
            results.append(_conflict_result(src, others))
            continue
        results.append(process_one(
            src,
            config=config,
            work_root=work_root,
            output_dir=output_dir,
            backend_override=backend_override,
            retries=retries,
            force=force,
            clean_options=clean_options,
            strict=strict,
            lang_override=lang_override,
            css=css_file,
        ))

    # 汇总
    checked = [r for r in results if r.verify]
    if checked:
        # 校验摘要:有 error 的条目单独列出(便于 --strict 时定位)
        bad = [r for r in checked if not r.verify.startswith("0 失败")]
        logger.info("结构校验: %d 个 EPUB, %d 个存在失败项", len(checked), len(bad))
        for r in bad:
            logger.warning("  ⚠ %s: %s", r.source.name, r.verify)
    summary = BatchSummary.of(results)
    logger.info("批处理完成: 共 %d, 成功 %d, 跳过 %d, 失败 %d, 总耗时 %.1fs",
                summary.total, summary.done, summary.skipped, summary.failed,
                summary.seconds)
    return results


def setup_logging(log_file: Path | None = None, verbose: bool = False) -> None:
    """配置日志:控制台 + 可选文件。"""
    handlers: list[logging.Handler] = []
    console = logging.StreamHandler()
    console.setLevel(logging.DEBUG if verbose else logging.INFO)
    console.setFormatter(logging.Formatter("%(message)s"))
    handlers.append(console)
    if log_file:
        log_file = Path(log_file)
        log_file.parent.mkdir(parents=True, exist_ok=True)
        fh = logging.FileHandler(log_file, encoding="utf-8")
        fh.setLevel(logging.DEBUG)
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        handlers.append(fh)
    logging.basicConfig(level=logging.DEBUG, handlers=handlers, force=True)
