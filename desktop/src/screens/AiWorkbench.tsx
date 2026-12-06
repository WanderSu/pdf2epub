import { useCallback, useEffect, useMemo, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { T, type Lang } from "../i18n";
import { Rule } from "../primitives";
import type {
  AiChapter, AiChapterPages, AiEditItem, AiHistoryEntry, AiPage, AiPageReview, AiPreset,
  AiPreview, AiProgress, AiSettings, AiVerifyIssue, LibraryBook,
} from "../types";

/**
 * AI 校对的审核工作台。
 *
 * 左列是章节与任务信息，右列四个视图：
 *   修改项 —— 逐条接受/拒绝，低置信度的默认不写入；
 *   全文   —— 按当前接受结果重建的章节全文，与原文对照；
 *   页面复核 —— 原始 PDF 页与解析文本/IR 块对照，所有标记都只是提示；
 *   历史   —— 每次另存的配置、审核决定、验证结果，可恢复为新文件。
 *
 * 原 EPUB 永远不被覆盖：写入的是新文件，写之前先做结构/资源/完整性校验。
 */
const STATUS_COLOR: Record<string, string> = {
  changed: "var(--ok)",
  unchanged: "var(--muted-foreground)",
  failed: "var(--danger)",
  skipped: "var(--muted-foreground)",
  running: "var(--primary)",
  pending: "var(--muted-foreground)",
};

const EDIT_COLOR: Record<string, string> = {
  accepted: "var(--ok)",
  pending: "var(--warn)",
  rejected: "var(--muted-foreground)",
  skipped: "var(--danger)",
};

/** 模型给的片段可能带标签：展示时剥掉，避免把 <p> 当成正文读。 */
function plain(s: string): string {
  return s.replace(/<[^>]*>/g, "").replace(/&lt;/g, "<").replace(/&gt;/g, ">")
    .replace(/&quot;/g, "\"").replace(/&#39;/g, "'").replace(/&nbsp;/g, " ")
    .replace(/&amp;/g, "&").replace(/\s+/g, " ").trim();
}

function mergeChapter(job: AiPreview, ch: AiChapter): AiPreview {
  const chapters = job.chapters.map(c => (c.path === ch.path ? ch : c));
  const sum = (f: (c: AiChapter) => number) => chapters.reduce((a, c) => a + f(c), 0);
  return {
    ...job,
    chapters,
    changed: chapters.filter(c => c.status === "changed").length,
    unchanged: chapters.filter(c => c.status === "unchanged").length,
    failed: chapters.filter(c => c.status === "failed").length,
    skipped: chapters.filter(c => c.status === "skipped").length,
    accepted: sum(c => c.edits),
    pending: sum(c => c.pending),
    rejected: sum(c => c.rejected),
  };
}

type Tab = "edits" | "text" | "pages" | "history";

export function AiWorkbench({
  lang, book, aiSettings, onClose, onSaved,
}: {
  lang: Lang;
  book: LibraryBook;
  aiSettings: AiSettings;
  onClose: () => void;
  /** 另存成功后刷新书目 */
  onSaved: () => void;
}) {
  const t = T[lang].library;
  const zh = lang === "zh";

  const [job, setJob] = useState<AiPreview | null>(null);
  /** 运行中的实时清单：事件只带状态与字数，不带全文 */
  const [live, setLive] = useState<AiChapter[]>([]);
  const [total, setTotal] = useState(0);
  const [running, setRunning] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [side, setSide] = useState<"after" | "before">("after");
  const [tab, setTab] = useState<Tab>("edits");
  const [busyEdit, setBusyEdit] = useState<string | null>(null);
  const [rerunning, setRerunning] = useState(false);

  // 按页重发：只把选中页段送模型，其余页的审核决定保持不动。
  const [pageRerunOpen, setPageRerunOpen] = useState(false);
  const [pageRerun, setPageRerun] = useState<AiChapterPages | null>(null);
  const [pageRerunLoading, setPageRerunLoading] = useState(false);
  const [pageRerunError, setPageRerunError] = useState<string | null>(null);
  const [pagePick, setPagePick] = useState<number[]>([]);
  const [rerunPagesBusy, setRerunPagesBusy] = useState(false);

  // 任务级配置：默认取设置页的连接参数，每次任务可以单独改，不改全局设置。
  const [presets, setPresets] = useState<AiPreset[]>([]);
  const [presetId, setPresetId] = useState("builtin:proofread");
  const [instruction, setInstruction] = useState("");
  const [cfg, setCfg] = useState({
    provider: aiSettings.provider, api_url: aiSettings.api_url, model: aiSettings.model,
    temperature: 0.1, max_tokens: 8192,
  });
  const [showCfg, setShowCfg] = useState(false);
  const [presetName, setPresetName] = useState("");
  const [presetMsg, setPresetMsg] = useState<string | null>(null);

  // 页面复核
  const [pages, setPages] = useState<AiPageReview | null>(null);
  const [pagesLoading, setPagesLoading] = useState(false);
  const [pagesError, setPagesError] = useState<string | null>(null);
  const [page, setPage] = useState(0);
  const [pageImage, setPageImage] = useState<string | null>(null);
  const [imageError, setImageError] = useState<string | null>(null);
  const [imageLoading, setImageLoading] = useState(false);

  // 历史
  const [history, setHistory] = useState<AiHistoryEntry[] | null>(null);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [expanded, setExpanded] = useState<string | null>(null);
  const [restoring, setRestoring] = useState<string | null>(null);

  const currentPreset = presets.find(p => p.id === presetId) ?? null;

  useEffect(() => {
    void invoke<AiPreset[]>("ai_presets")
      .then(list => {
        setPresets(list);
        const first = list.find(p => p.id === "builtin:proofread") ?? list[0];
        if (first) setInstruction(first.instruction);
      })
      .catch(() => { /* 预设读不到时仍可手写提示词 */ });
  }, []);

  useEffect(() => {
    const un = listen<AiProgress>("ai-progress", e => {
      const p = e.payload;
      if (p.phase === "start") {
        setTotal(p.total);
        setLive([]);
        return;
      }
      if (!p.path) return;
      setLive(prev => {
        const next = prev.filter(c => c.path !== p.path);
        next.push({
          path: p.path!, title: p.title ?? p.path!, status: p.status ?? "running",
          note: p.note ?? null, edits: p.edits ?? 0, pending: p.pending ?? 0,
          rejected: 0, skipped: 0,
          before_chars: p.before_chars ?? 0, after_chars: p.after_chars ?? 0,
          before_text: "", after_text: "", items: [],
        });
        return next;
      });
    });
    return () => { void un.then(f => f()); };
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const chapters = job ? job.chapters : live;
  const current = useMemo(
    () => chapters.find(c => c.path === selected)
      ?? chapters.find(c => c.items.length > 0)
      ?? chapters[0] ?? null,
    [chapters, selected],
  );
  const done = chapters.filter(c => c.status !== "running" && c.status !== "pending").length;

  const loadHistory = useCallback(() => {
    setHistoryLoading(true);
    setHistoryError(null);
    void invoke<AiHistoryEntry[]>("ai_history", { epub: book.epub })
      .then(setHistory)
      .catch(e => setHistoryError(String(e)))
      .finally(() => setHistoryLoading(false));
  }, [book.epub]);

  const loadPages = useCallback(() => {
    setPagesLoading(true);
    setPagesError(null);
    void invoke<AiPageReview>("ai_page_review", { epub: book.epub })
      .then(res => {
        setPages(res);
        setPage(res.available && res.pages.length > 0 ? res.pages[0].page : 0);
      })
      .catch(e => setPagesError(String(e)))
      .finally(() => setPagesLoading(false));
  }, [book.epub]);

  useEffect(() => {
    if (tab === "history" && history === null && !historyLoading && !historyError) loadHistory();
  }, [tab, history, historyLoading, historyError, loadHistory]);

  useEffect(() => {
    if (tab === "pages" && pages === null && !pagesLoading && !pagesError) loadPages();
  }, [tab, pages, pagesLoading, pagesError, loadPages]);

  useEffect(() => {
    if (tab !== "pages" || page <= 0 || !pages?.available) return;
    let alive = true;
    setImageLoading(true);
    setPageImage(null);
    setImageError(null);
    void invoke<string>("ai_page_image", { epub: book.epub, page })
      .then(src => { if (alive) setPageImage(src); })
      .catch(e => { if (alive) setImageError(String(e)); })
      .finally(() => { if (alive) setImageLoading(false); });
    return () => { alive = false; };
  }, [tab, page, pages, book.epub]);

  const start = () => {
    if (!cfg.model.trim()) { setError(t.aiNeedModel); return; }
    setRunning(true);
    setError(null);
    setSaved(null);
    setJob(null);
    setLive([]);
    setSelected(null);
    setTotal(0);
    setTab("edits");
    void invoke<AiPreview>("ai_optimize", {
      epub: book.epub,
      apiUrl: cfg.api_url,
      model: cfg.model,
      provider: cfg.provider,
      presetName: currentPreset?.name ?? "自定义",
      instruction,
      temperature: cfg.temperature,
      maxTokens: cfg.max_tokens,
    })
      .then(res => {
        setJob(res);
        const first = res.chapters.find(c => c.items.length > 0) ?? res.chapters[0] ?? null;
        setSelected(first?.path ?? null);
        setSide("after");
      })
      .catch(e => setError(String(e)))
      .finally(() => setRunning(false));
  };

  const syncChapter = (ch: AiChapter) => {
    setJob(j => (j ? mergeChapter(j, ch) : j));
    setLive(prev => prev.map(c => (c.path === ch.path ? { ...c, ...ch } : c)));
  };

  const toggle = async (item: AiEditItem, accept: boolean) => {
    if (!job) return;
    setBusyEdit(item.id);
    setError(null);
    try {
      syncChapter(await invoke<AiChapter>("ai_toggle_edit", {
        jobId: job.id, chapter: current?.path ?? "", editId: item.id, accept,
      }));
    } catch (e) { setError(String(e)); } finally { setBusyEdit(null); }
  };

  const bulk = async (accept: boolean) => {
    if (!job || !current) return;
    setBusyEdit("*");
    setError(null);
    try {
      syncChapter(await invoke<AiChapter>("ai_chapter_bulk", {
        jobId: job.id, chapter: current.path, accept,
      }));
    } catch (e) { setError(String(e)); } finally { setBusyEdit(null); }
  };

  const rerun = async () => {
    if (!job || !current) return;
    setRerunning(true);
    setError(null);
    try {
      syncChapter(await invoke<AiChapter>("ai_rerun_chapter", {
        jobId: job.id, chapter: current.path,
      }));
    } catch (e) { setError(String(e)); } finally { setRerunning(false); }
  };

  // 打开面板 / 切章时重新读取这一章的页段：没有页码注释就直说不能按页重发。
  const pageJobId = job?.id ?? "";
  const pageChapter = current?.path ?? "";
  useEffect(() => {
    if (!pageRerunOpen || !pageJobId || !pageChapter) return;
    let alive = true;
    setPageRerunLoading(true);
    setPageRerunError(null);
    setPageRerun(null);
    setPagePick([]);
    void invoke<AiChapterPages>("ai_chapter_pages", { jobId: pageJobId, chapter: pageChapter })
      .then(res => { if (alive) setPageRerun(res); })
      .catch(e => { if (alive) setPageRerunError(String(e)); })
      .finally(() => { if (alive) setPageRerunLoading(false); });
    return () => { alive = false; };
  }, [pageRerunOpen, pageJobId, pageChapter]);

  const togglePageSpan = (pages: number[]) => {
    if (pages.length === 0) return;
    setPagePick(prev => {
      const on = pages.every(p => prev.includes(p));
      if (on) return prev.filter(p => !pages.includes(p));
      return Array.from(new Set([...prev, ...pages])).sort((a, b) => a - b);
    });
  };

  const rerunSelectedPages = async () => {
    if (!job || !current) return;
    if (pagePick.length === 0) { setPageRerunError(t.aiPickPagesFirst); return; }
    setRerunPagesBusy(true);
    setPageRerunError(null);
    try {
      syncChapter(await invoke<AiChapter>("ai_rerun_pages", {
        jobId: job.id, chapter: current.path, pages: pagePick,
      }));
      setPagePick([]);
      setPageRerunOpen(false);
    } catch (e) {
      setPageRerunError(String(e));
    } finally {
      setRerunPagesBusy(false);
    }
  };

  const apply = () => {
    if (!job) return;
    setSaving(true);
    setError(null);
    void invoke<string>("ai_apply_preview", { jobId: job.id })
      .then(path => {
        setSaved(path);
        onSaved();
        setHistory(null);
        if (tab === "history") loadHistory();
      })
      .catch(e => setError(String(e)))
      .finally(() => setSaving(false));
  };

  const savePreset = () => {
    setPresetMsg(null);
    // 名字留空 = 更新当前自定义预设;填了新名字 = 另存为新预设。
    const targetId = !presetName.trim() && currentPreset && !currentPreset.builtin
      ? currentPreset.id
      : undefined;
    void invoke<AiPreset[]>("ai_save_preset", {
      name: presetName || currentPreset?.name || t.aiPreset,
      instruction,
      id: targetId,
    })
      .then(list => {
        setPresets(list);
        const saved = list.find(p => !p.builtin && p.name === (presetName || currentPreset?.name));
        if (saved) setPresetId(saved.id);
        setPresetMsg(t.aiPresetSaved);
        setPresetName("");
      })
      .catch(e => setPresetMsg(String(e)));
  };

  const deletePreset = () => {
    if (!currentPreset || currentPreset.builtin) return;
    void invoke<AiPreset[]>("ai_delete_preset", { id: currentPreset.id })
      .then(list => {
        setPresets(list);
        setPresetId(list[0]?.id ?? "builtin:proofread");
        setInstruction(list[0]?.instruction ?? "");
      })
      .catch(e => setPresetMsg(String(e)));
  };

  const restore = (entry: AiHistoryEntry) => {
    setRestoring(entry.id);
    setError(null);
    void invoke<string>("ai_restore_version", { epub: book.epub, entryId: entry.id })
      .then(path => { setSaved(path); onSaved(); })
      .catch(e => setError(String(e)))
      .finally(() => setRestoring(null));
  };

  const mono = "font-mono text-[10px] tracking-[0.08em] uppercase text-[var(--muted-foreground)]";
  const cjk = zh ? "cjk" : "";
  const bodyText = current ? (side === "after" ? current.after_text : current.before_text) : "";
  const tabCount: Record<Tab, number> = {
    edits: job ? job.accepted + job.pending + job.rejected : 0,
    text: chapters.length,
    pages: pages?.total_pages ?? 0,
    history: history?.length ?? 0,
  };

  return (
    <div className="fixed inset-0 z-50 flex flex-col" style={{ background: "var(--background)" }} role="dialog" aria-modal="true">
      {/* ── 顶栏 ── */}
      <header className="gutter flex items-center gap-4 py-4 border-b border-[var(--border)] shrink-0">
        <div className="min-w-0">
          <div className="font-mono text-[10px] tracking-[0.12em] text-[var(--primary)] uppercase">{t.aiTitle}</div>
          <div className="font-serif text-[18px] text-[var(--foreground)] truncate" title={book.epub}>{book.title}</div>
        </div>
        <div className="flex-1" />
        {job && (
          <span className="font-mono text-[10px] tabular-nums text-[var(--muted-foreground)]">
            {t.aiAcceptedCount(job.accepted)} · {t.aiPendingCount(job.pending)} · {t.aiRejectedCount(job.rejected)}
          </span>
        )}
        {(running || job) && (
          <span className="font-mono text-[11px] tabular-nums text-[var(--muted-foreground)]">
            {running ? t.aiProgress(done, total || chapters.length) : t.aiProgress(chapters.length, chapters.length)}
          </span>
        )}
        <button
          onClick={() => setShowCfg(v => !v)}
          className="border border-[var(--border)] px-3 py-2 font-mono text-[10px] tracking-[0.08em] uppercase text-[var(--muted-foreground)] hover:text-[var(--foreground)]"
        >
          {t.aiTaskConfig}
        </button>
        {!saved && (
          <button
            onClick={start}
            disabled={running || saving}
            className="border border-[var(--primary)] text-[var(--primary)] px-4 py-2 font-mono text-[10px] tracking-[0.08em] uppercase disabled:opacity-40"
          >
            {running ? t.aiGenerating : job ? t.aiRegenerate : t.aiGenerate}
          </button>
        )}
        {job && !saved && (
          <button
            onClick={apply}
            disabled={saving || running || job.accepted === 0}
            className="bg-[var(--primary)] text-[var(--primary-foreground)] px-4 py-2 font-mono text-[10px] tracking-[0.08em] uppercase disabled:opacity-40"
          >
            {saving ? t.aiApplying : t.aiApply}
          </button>
        )}
        <button onClick={onClose} className="border border-[var(--border)] px-4 py-2 font-mono text-[10px] tracking-[0.08em] uppercase">
          {saved ? t.aiDone : t.aiCancel}
        </button>
      </header>

      {/* ── 任务配置：预设 + 连接参数 + 提示词 ── */}
      {showCfg && (
        <div className="gutter py-4 border-b border-[var(--border)] shrink-0 space-y-3">
          <div className="flex flex-wrap items-end gap-3">
            <label className="space-y-1">
              <div className={mono}>{t.aiPreset}</div>
              <select
                value={presetId}
                onChange={e => {
                  const id = e.target.value;
                  setPresetId(id);
                  const p = presets.find(x => x.id === id);
                  if (p) setInstruction(p.instruction);
                }}
                className="bg-transparent border border-[var(--border)] px-2 py-1.5 text-[12px] text-[var(--foreground)]"
              >
                {presets.map(p => (
                  <option key={p.id} value={p.id} className="bg-[var(--background)]">
                    {p.name}{p.builtin ? "" : " *"}
                  </option>
                ))}
              </select>
            </label>
            <label className="space-y-1">
              <div className={mono}>{t.aiProviderLabel}</div>
              <input value={cfg.provider} onChange={e => setCfg({ ...cfg, provider: e.target.value })}
                className="w-32 bg-transparent border border-[var(--border)] px-2 py-1.5 font-mono text-[11px] text-[var(--foreground)]" />
            </label>
            <label className="space-y-1 flex-1 min-w-[220px]">
              <div className={mono}>{t.aiApiUrl}</div>
              <input value={cfg.api_url} onChange={e => setCfg({ ...cfg, api_url: e.target.value })}
                className="w-full bg-transparent border border-[var(--border)] px-2 py-1.5 font-mono text-[11px] text-[var(--foreground)]" />
            </label>
            <label className="space-y-1">
              <div className={mono}>{t.aiModel}</div>
              <input value={cfg.model} onChange={e => setCfg({ ...cfg, model: e.target.value })}
                className="w-44 bg-transparent border border-[var(--border)] px-2 py-1.5 font-mono text-[11px] text-[var(--foreground)]" />
            </label>
            <label className="space-y-1">
              <div className={mono}>{t.aiTemperature}</div>
              <input type="number" step="0.1" min="0" max="2" value={cfg.temperature}
                onChange={e => setCfg({ ...cfg, temperature: Number(e.target.value) })}
                className="w-20 bg-transparent border border-[var(--border)] px-2 py-1.5 font-mono text-[11px] text-[var(--foreground)]" />
            </label>
            <label className="space-y-1">
              <div className={mono}>{t.aiMaxTokens}</div>
              <input type="number" step="512" min="512" max="32768" value={cfg.max_tokens}
                onChange={e => setCfg({ ...cfg, max_tokens: Number(e.target.value) })}
                className="w-24 bg-transparent border border-[var(--border)] px-2 py-1.5 font-mono text-[11px] text-[var(--foreground)]" />
            </label>
          </div>
          <label className="block space-y-1">
            <div className={mono}>{t.aiInstruction}</div>
            <textarea
              value={instruction}
              onChange={e => setInstruction(e.target.value)}
              rows={3}
              className={`w-full bg-transparent border border-[var(--border)] px-2 py-1.5 text-[12px] leading-relaxed text-[var(--foreground)] ${cjk}`}
            />
          </label>
          <div className="flex items-center gap-3">
            <input
              value={presetName}
              onChange={e => setPresetName(e.target.value)}
              placeholder={t.aiPresetName}
              className={`w-48 bg-transparent border border-[var(--border)] px-2 py-1.5 text-[11px] text-[var(--foreground)] ${cjk}`}
            />
            <button onClick={savePreset} className="border border-[var(--primary)] text-[var(--primary)] px-3 py-1.5 font-mono text-[10px] uppercase">
              {t.aiSaveAsPreset}
            </button>
            {currentPreset && !currentPreset.builtin && (
              <button onClick={deletePreset} className="border border-[var(--danger)] text-[var(--danger)] px-3 py-1.5 font-mono text-[10px] uppercase">
                {t.aiPresetDelete}
              </button>
            )}
            {presetMsg && <span className={`text-[11px] text-[var(--muted-foreground)] ${cjk}`}>{presetMsg}</span>}
          </div>
        </div>
      )}

      <div className="flex-1 flex overflow-hidden">
        {/* ── 左列：书籍信息 + 章节清单 ── */}
        <aside className="w-[330px] shrink-0 border-r border-[var(--border)] flex flex-col overflow-hidden">
          <div className="pl-[var(--gutter)] pr-5 py-4 border-b border-[var(--border)] space-y-2 shrink-0">
            <div className={mono}>{t.aiFileInfo}</div>
            <div className={`text-[12px] text-[var(--muted-foreground)] ${cjk}`}>
              {book.author || "—"} · {book.pages || "—"} {zh ? "页" : "pp"} · {book.size}
            </div>
            <div className="font-mono text-[10px] text-[var(--muted-foreground)] break-all" title={book.epub}>{book.epub}</div>
            <Rule />
            <div className={mono}>{t.aiModel}</div>
            <div className="font-mono text-[11px] text-[var(--foreground)] break-all">{cfg.model}</div>
            <div className={`text-[11px] leading-relaxed text-[var(--muted-foreground)] ${cjk}`}>
              {t.aiPreset}: {job?.preset_name ?? currentPreset?.name ?? "—"} · {t.aiTemperature} {job?.temperature ?? cfg.temperature} · {t.aiMaxTokens} {job?.max_tokens ?? cfg.max_tokens}
            </div>
            <div className={`text-[11px] leading-relaxed text-[var(--muted-foreground)] break-all ${cjk}`}>
              {job?.context ? t.aiContext(job.context) : job ? t.aiNoContext : ""}
            </div>
          </div>

          <div className={`px-5 py-3 border-b border-[var(--border)] shrink-0 text-[12px] leading-relaxed ${cjk} ${error ? "text-[var(--danger)]" : "text-[var(--muted-foreground)]"}`}>
            {error ?? (job ? job.summary : saved ? t.aiSaved(saved) : t.aiIntro)}
          </div>

          <div className="flex-1 overflow-auto scroll-area">
            <div className={`px-5 pt-4 pb-2 ${mono}`}>{t.aiToc}</div>
            {chapters.length === 0 && (
              <p className={`px-5 py-3 text-[12px] text-[var(--muted-foreground)] ${cjk}`}>{running ? t.aiGenerating : t.aiEmptyToc}</p>
            )}
            {chapters.map((c, i) => {
              const active = current?.path === c.path;
              return (
                <button
                  key={c.path}
                  onClick={() => { setSelected(c.path); setTab("edits"); }}
                  title={c.note ?? c.path}
                  className={`w-full flex items-baseline gap-2 px-5 py-2 text-left transition-colors
                    ${active ? "bg-[var(--secondary)]" : "hover:bg-[var(--secondary)]"}`}
                >
                  <span className="font-mono text-[10px] tabular-nums text-[var(--muted-foreground)] w-5 shrink-0">{i + 1}</span>
                  <span className={`flex-1 min-w-0 truncate text-[12px] ${active ? "text-[var(--foreground)]" : "text-[var(--muted-foreground)]"} ${cjk}`}>
                    {c.title}
                  </span>
                  {c.pending > 0 && (
                    <span className="font-mono text-[9px] tabular-nums text-[var(--warn)]" title={t.aiPendingCount(c.pending)}>?{c.pending}</span>
                  )}
                  {c.edits > 0 && (
                    <span className="font-mono text-[9px] tabular-nums text-[var(--muted-foreground)]" title={t.aiEdits(c.edits)}>{t.aiEdits(c.edits)}</span>
                  )}
                  <span className="font-mono text-[9px] tracking-[0.06em] shrink-0" style={{ color: STATUS_COLOR[c.status] }}>
                    {t.aiStatus[c.status]}
                  </span>
                </button>
              );
            })}
          </div>
        </aside>

        {/* ── 右列：审核视图 ── */}
        <section className="flex-1 flex flex-col overflow-hidden">
          <div className="flex items-center gap-4 px-6 border-b border-[var(--border)] shrink-0">
            <div className="flex flex-1 items-stretch">
              {(["edits", "text", "pages", "history"] as const).map(k => (
                <button
                  key={k}
                  onClick={() => setTab(k)}
                  className={`px-4 py-3 font-mono text-[10px] tracking-[0.08em] uppercase border-b-2 transition-colors
                    ${tab === k ? "text-[var(--primary)] border-b-[var(--primary)]" : "text-[var(--muted-foreground)] border-b-transparent hover:text-[var(--foreground)]"}`}
                >
                  {k === "edits" ? t.aiTabEdits : k === "text" ? t.aiTabText : k === "pages" ? t.aiTabPages : t.aiTabHistory}
                  {tabCount[k] > 0 && <span className="ml-1.5 tabular-nums text-[9px] opacity-70">{tabCount[k]}</span>}
                </button>
              ))}
            </div>
            {current && (
              <div className="min-w-0 max-w-[40%] text-right shrink-0">
                <div className={`font-serif text-[14px] text-[var(--foreground)] truncate ${cjk}`}>{current.title}</div>
                <div className="font-mono text-[9px] text-[var(--muted-foreground)] break-all">{current.path}</div>
              </div>
            )}
          </div>

          {/* 修改项 */}
          {tab === "edits" && (
            <>
              <div className="flex items-center gap-3 px-6 py-3 border-b border-[var(--border)] shrink-0">
                <span className={`flex-1 text-[11px] text-[var(--muted-foreground)] ${cjk}`}>
                  {current?.note ?? t.aiAcceptHint}
                </span>
                {current && current.items.length > 0 && !saved && (
                  <>
                    <button onClick={() => void bulk(true)} disabled={!!busyEdit || rerunning || saving}
                      className="border border-[var(--border)] px-3 py-1.5 font-mono text-[10px] uppercase disabled:opacity-40">
                      {t.aiAcceptAll}
                    </button>
                    <button onClick={() => void bulk(false)} disabled={!!busyEdit || rerunning || saving}
                      className="border border-[var(--border)] px-3 py-1.5 font-mono text-[10px] uppercase disabled:opacity-40">
                      {t.aiRejectAll}
                    </button>
                    <button onClick={() => void rerun()} disabled={!!busyEdit || rerunning || saving || running}
                      className="border border-[var(--primary)] text-[var(--primary)] px-3 py-1.5 font-mono text-[10px] uppercase disabled:opacity-40">
                      {rerunning ? t.aiRerunning : t.aiRerunChapter}
                    </button>
                  </>
                )}
                {job && current && current.status !== "running" && !saved && (
                  <button onClick={() => setPageRerunOpen(v => !v)} disabled={rerunPagesBusy}
                    className="border border-[var(--border)] px-3 py-1.5 font-mono text-[10px] uppercase disabled:opacity-40">
                    {t.aiRerunPages}
                  </button>
                )}
              </div>
              {pageRerunOpen && job && current && (
                <div className="px-6 py-3 border-b border-[var(--border)] space-y-2 shrink-0 bg-[var(--secondary)]/40">
                  <div className="flex items-center gap-3">
                    <span className={`flex-1 text-[11px] leading-relaxed text-[var(--muted-foreground)] ${cjk}`}>
                      {t.aiRerunPagesHint}
                    </span>
                    <button onClick={() => setPageRerunOpen(false)} disabled={rerunPagesBusy}
                      className="font-mono text-[10px] uppercase text-[var(--muted-foreground)] hover:text-[var(--foreground)]">
                      ×
                    </button>
                  </div>
                  {pageRerunLoading && (
                    <p className={`text-[11px] text-[var(--muted-foreground)] ${cjk}`}>{t.aiPageLoading}</p>
                  )}
                  {pageRerunError && <p className={`text-[11px] text-[var(--danger)] ${cjk}`}>{pageRerunError}</p>}
                  {pageRerun && !pageRerun.available && (
                    <p className={`text-[11px] leading-relaxed text-[var(--muted-foreground)] ${cjk}`}>{pageRerun.note}</p>
                  )}
                  {pageRerun?.available && (
                    <>
                      <div className="flex flex-wrap gap-1.5">
                        {pageRerun.pages.map(span => {
                          const on = span.pages.length > 0 && span.pages.every(p => pagePick.includes(p));
                          return (
                            <button
                              key={`${span.label}-${span.pages.join(",")}`}
                              onClick={() => togglePageSpan(span.pages)}
                              disabled={!span.selectable || rerunPagesBusy}
                              className={`border px-2 py-1 font-mono text-[10px] disabled:opacity-40 ${on
                                ? "border-[var(--primary)] text-[var(--primary)] bg-[var(--secondary)]"
                                : "border-[var(--border)] text-[var(--muted-foreground)] hover:text-[var(--foreground)]"}`}
                            >
                              {span.selectable ? span.label : t.aiPageSpanNoLabel} · {t.aiPageSpanChars(span.chars)}
                            </button>
                          );
                        })}
                      </div>
                      <div className="flex items-center gap-3">
                        <button onClick={() => void rerunSelectedPages()} disabled={rerunPagesBusy || pagePick.length === 0}
                          className="border border-[var(--primary)] text-[var(--primary)] px-3 py-1.5 font-mono text-[10px] uppercase disabled:opacity-40">
                          {rerunPagesBusy ? t.aiRerunPageRunning : t.aiRerunPages}
                        </button>
                        <span className="font-mono text-[10px] tabular-nums text-[var(--muted-foreground)]">
                          {pagePick.length > 0 ? t.aiScopeTag(pagePick.join(",")) : ""}
                        </span>
                      </div>
                    </>
                  )}
                </div>
              )}
              <div className="flex-1 overflow-auto scroll-area px-6 py-5 space-y-3">
                {!current && (
                  <p className={`text-[13px] text-[var(--muted-foreground)] ${cjk}`}>{t.aiPickChapter}</p>
                )}
                {current && current.items.length === 0 && (
                  <p className={`text-[13px] text-[var(--muted-foreground)] ${cjk}`}>
                    {current.status === "running" ? t.aiGenerating : current.note ?? t.aiNoItems}
                  </p>
                )}
                {current?.items.map(item => {
                  const disabled = !!busyEdit || rerunning || saving || saved !== null;
                  return (
                    <article key={item.id} className="border border-[var(--border)] p-3 space-y-2">
                      <div className="flex items-center gap-3">
                        <span className="font-mono text-[9px] tracking-[0.08em] uppercase shrink-0" style={{ color: EDIT_COLOR[item.status] }}>
                          {t.aiEditStatus[item.status] ?? item.status}
                        </span>
                        {item.scope && (
                          <span className="font-mono text-[9px] tracking-[0.06em] uppercase px-1.5 py-0.5 border border-[var(--border)] text-[var(--muted-foreground)] shrink-0">
                            {t.aiScopeTag(item.scope)}
                          </span>
                        )}
                        {item.confidence != null && (
                          <span className="font-mono text-[9px] tabular-nums text-[var(--muted-foreground)]">
                            {t.aiConfidence(item.confidence)}
                          </span>
                        )}
                        <span className={`flex-1 min-w-0 truncate text-[11px] text-[var(--muted-foreground)] ${cjk}`}>
                          {t.aiReason}: {item.reason || t.aiNoReason}
                        </span>
                        {item.status !== "skipped" && (
                          <div className="flex border border-[var(--border)] shrink-0">
                            <button
                              onClick={() => void toggle(item, true)}
                              disabled={disabled || item.status === "accepted"}
                              className={`px-3 py-1 font-mono text-[9px] uppercase disabled:opacity-40 ${item.status === "accepted" ? "text-[var(--ok)]" : "text-[var(--muted-foreground)] hover:text-[var(--foreground)]"}`}
                            >
                              {t.aiAccept}
                            </button>
                            <button
                              onClick={() => void toggle(item, false)}
                              disabled={disabled || item.status === "rejected"}
                              className={`px-3 py-1 border-l border-[var(--border)] font-mono text-[9px] uppercase disabled:opacity-40 ${item.status === "rejected" ? "text-[var(--danger)]" : "text-[var(--muted-foreground)] hover:text-[var(--foreground)]"}`}
                            >
                              {t.aiReject}
                            </button>
                          </div>
                        )}
                        {item.status === "skipped" && (
                          <span className="font-mono text-[9px] uppercase text-[var(--danger)] shrink-0">{t.aiSkippedNote}</span>
                        )}
                      </div>

                      <div className={`text-[12px] leading-[1.8] break-words text-[var(--muted-foreground)] ${cjk}`}>
                        {item.before && <span>…{item.before}</span>}
                        <span className="mx-1 line-through decoration-[var(--danger)] text-[var(--danger)]">{plain(item.find)}</span>
                        <span className="mx-1 px-1 bg-[var(--secondary)] text-[var(--ok)]">{plain(item.replace)}</span>
                        {item.after && <span>{item.after}…</span>}
                      </div>

                      {item.note && (
                        <div className={`text-[11px] leading-relaxed text-[var(--warn)] ${cjk}`}>{item.note}</div>
                      )}
                    </article>
                  );
                })}
              </div>
            </>
          )}

          {/* 全文 */}
          {tab === "text" && (
            <>
              <div className="flex items-center gap-4 px-6 py-3 border-b border-[var(--border)] shrink-0">
                <span className={`flex-1 text-[11px] text-[var(--muted-foreground)] ${cjk}`}>{current?.note ?? ""}</span>
                {current && (
                  <div className="flex border border-[var(--border)] shrink-0">
                    {(["before", "after"] as const).map((k, i) => {
                      const chars = k === "after" ? current.after_chars : current.before_chars;
                      return (
                        <button
                          key={k}
                          onClick={() => setSide(k)}
                          className={`px-3 py-1.5 font-mono text-[10px] tracking-[0.06em] tabular-nums transition-colors ${i > 0 ? "border-l border-[var(--border)]" : ""}
                            ${side === k ? "text-[var(--primary)] border-b-2 border-b-[var(--primary)]" : "text-[var(--muted-foreground)] hover:text-[var(--foreground)]"}`}
                        >
                          {k === "after" ? t.aiSideAfter : t.aiSideBefore} {chars}
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>
              <div className="flex-1 overflow-auto scroll-area px-6 py-6">
                {!current && <p className={`text-[13px] text-[var(--muted-foreground)] ${cjk}`}>{t.aiPickChapter}</p>}
                {current && !bodyText && (
                  <p className={`text-[13px] text-[var(--muted-foreground)] ${cjk}`}>
                    {current.status === "running" ? t.aiGenerating : current.note ?? t.aiPickChapter}
                  </p>
                )}
                {bodyText && (
                  <article className={`mx-auto max-w-[44rem] whitespace-pre-wrap break-words font-serif text-[14px] leading-[1.9] text-[var(--foreground)] ${cjk}`}>
                    {bodyText}
                  </article>
                )}
              </div>
            </>
          )}

          {/* 页面复核 */}
          {tab === "pages" && (
            <div className="flex-1 flex overflow-hidden">
              <div className="w-[220px] shrink-0 border-r border-[var(--border)] flex flex-col overflow-hidden">
                <div className={`px-4 py-3 border-b border-[var(--border)] ${mono}`}>{t.aiPageReview}</div>
                <div className="flex-1 overflow-auto scroll-area">
                  {pagesLoading && <p className={`px-4 py-3 text-[11px] text-[var(--muted-foreground)] ${cjk}`}>{t.aiPageLoading}</p>}
                  {pages?.pages.map(p => {
                    const warn = p.flags.some(f => f.level === "warning");
                    return (
                      <button
                        key={p.page}
                        onClick={() => setPage(p.page)}
                        title={p.flags.map(f => t.aiFlags[f.code] ?? f.code).join(" · ")}
                        className={`w-full flex items-center gap-2 px-4 py-1.5 text-left ${page === p.page ? "bg-[var(--secondary)]" : "hover:bg-[var(--secondary)]"}`}
                      >
                        <span className="font-mono text-[10px] tabular-nums text-[var(--muted-foreground)] w-8">{p.page}</span>
                        <span className="font-mono text-[9px] tabular-nums text-[var(--muted-foreground)]">{p.chars}</span>
                        <span className="flex-1" />
                        {p.flags.length > 0 && (
                          <span className="font-mono text-[9px] tabular-nums" style={{ color: warn ? "var(--warn)" : "var(--muted-foreground)" }}>
                            {p.flags.length}
                          </span>
                        )}
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="flex-1 overflow-auto scroll-area px-6 py-5">
                {pagesError && (
                  <div className="space-y-2">
                    <p className="text-[12px] text-[var(--danger)]">{pagesError}</p>
                    <button onClick={loadPages} className="border border-[var(--border)] px-3 py-1.5 font-mono text-[10px] uppercase">
                      {t.aiPageLoad}
                    </button>
                  </div>
                )}
                {!pagesError && pages && !pages.available && (
                  <div className={`space-y-2 text-[12px] leading-relaxed text-[var(--muted-foreground)] ${cjk}`}>
                    <p>{t.aiPageUnavailable}</p>
                    {pages.notes.map((n, i) => <p key={i}>{n}</p>)}
                    <button onClick={loadPages} className="border border-[var(--border)] px-3 py-1.5 font-mono text-[10px] uppercase">
                      {t.aiPageLoad}
                    </button>
                  </div>
                )}
                {pages?.available && (
                  <div className="space-y-4">
                    <div className="flex flex-wrap items-center gap-3">
                      <span className="font-serif text-[16px] text-[var(--foreground)]">{t.aiPageOf(page, pages.total_pages)}</span>
                      <span className="font-mono text-[10px] text-[var(--muted-foreground)]">
                        {t.aiPageSummary(
                          pages.summary.blank ?? 0, pages.summary.no_text ?? 0,
                          pages.summary.unattributed ?? 0, pages.summary.short ?? 0,
                        )}
                      </span>
                      {pages.source && (
                        <span className="font-mono text-[10px] text-[var(--muted-foreground)] break-all">{t.aiPageSource(pages.source)}</span>
                      )}
                    </div>

                    {(() => {
                      const p: AiPage | undefined = pages.pages.find(x => x.page === page);
                      if (!p) return null;
                      return (
                        <>
                          <div className="flex flex-wrap gap-1.5">
                            {p.flags.map((f, i) => (
                              <span
                                key={`${f.code}${i}`}
                                title={f.detail}
                                className="font-mono text-[9px] tracking-[0.06em] uppercase px-2 py-0.5 border"
                                style={{ color: f.level === "warning" ? "var(--warn)" : "var(--muted-foreground)",
                                  borderColor: f.level === "warning" ? "var(--warn)" : "var(--border)" }}
                              >
                                {t.aiFlags[f.code] ?? f.code}
                              </span>
                            ))}
                          </div>
                          <div className="grid grid-cols-2 gap-5">
                            <div className="space-y-2">
                              <div className={mono}>{t.aiPageImage}</div>
                              {imageLoading && <p className={`text-[11px] text-[var(--muted-foreground)] ${cjk}`}>{t.aiPageImageLoading}</p>}
                              {!imageLoading && pageImage && (
                                <img src={pageImage} alt={`page ${p.page}`} className="w-full border border-[var(--border)]" />
                              )}
                              {!imageLoading && !pageImage && (
                                <p className={`text-[11px] leading-relaxed ${imageError ? "text-[var(--danger)]" : "text-[var(--muted-foreground)]"} ${cjk}`}>
                                  {imageError ?? t.aiPageNoImage}
                                </p>
                              )}
                            </div>
                            <div className="space-y-2 min-w-0">
                              <div className={mono}>{t.aiPageText}</div>
                              <p className={`whitespace-pre-wrap break-words text-[12px] leading-[1.8] text-[var(--foreground)] ${cjk}`}>
                                {p.text || "—"}
                              </p>
                              <div className={mono}>{t.aiPageBlocks}</div>
                              <div className="space-y-1">
                                {p.blocks.map(b => (
                                  <div key={b.id} className="flex gap-2 text-[11px] text-[var(--muted-foreground)]">
                                    <span className="font-mono text-[9px] shrink-0">{b.id}</span>
                                    <span className="font-mono text-[9px] shrink-0 opacity-70">{b.kind}</span>
                                    <span className={`flex-1 min-w-0 truncate ${cjk}`}>{b.preview}</span>
                                  </div>
                                ))}
                              </div>
                            </div>
                          </div>
                          {p.diff && (
                            <div className="pt-3 border-t border-[var(--border)] space-y-2">
                              <div className={mono}>{t.aiDiff}</div>
                              {!p.diff.comparable ? (
                                <p className={`text-[11px] leading-relaxed text-[var(--muted-foreground)] ${cjk}`}>
                                  {t.aiDiffUnavailable(p.diff.reason)}
                                </p>
                              ) : (
                                <>
                                  <p className="font-mono text-[10px] tabular-nums text-[var(--muted-foreground)]">
                                    {t.aiDiffSummary(
                                      p.diff.coverage != null ? `${Math.round(p.diff.coverage * 100)}%` : "—",
                                      p.diff.missing_chars, p.diff.changed_lines, p.diff.extra_chars,
                                    )}
                                  </p>
                                  {p.diff.changed.length > 0 && (
                                    <div className="space-y-1">
                                      <div className={mono}>{t.aiDiffChanged}</div>
                                      {p.diff.changed.map((c, i) => (
                                        <p key={i} className={`text-[11px] leading-relaxed break-words ${cjk}`}>
                                          <span className="line-through text-[var(--danger)]">{c.pdf}</span>
                                          <span className="mx-1 text-[var(--muted-foreground)]">→</span>
                                          <span className="text-[var(--ok)]">{c.text}</span>
                                          <span className="ml-1 font-mono text-[9px] text-[var(--muted-foreground)] tabular-nums">
                                            {Math.round(c.similarity * 100)}%
                                          </span>
                                        </p>
                                      ))}
                                    </div>
                                  )}
                                  {p.diff.missing.length > 0 && (
                                    <div className="space-y-1">
                                      <div className={mono}>{t.aiDiffMissing}</div>
                                      {p.diff.missing.map((m, i) => (
                                        <p key={i} className={`text-[11px] leading-relaxed break-words text-[var(--warn)] ${cjk}`}>
                                          {m.text}
                                        </p>
                                      ))}
                                    </div>
                                  )}
                                  {p.diff.extra.length > 0 && (
                                    <div className="space-y-1">
                                      <div className={mono}>{t.aiDiffExtra}</div>
                                      {p.diff.extra.map((m, i) => (
                                        <p key={i} className={`text-[11px] leading-relaxed break-words text-[var(--muted-foreground)] ${cjk}`}>
                                          {m.text}
                                        </p>
                                      ))}
                                    </div>
                                  )}
                                  {p.diff.table_pdf != null && (
                                    <p className="font-mono text-[10px] text-[var(--muted-foreground)]">
                                      {t.aiDiffPdfTable(p.diff.table_pdf)}
                                    </p>
                                  )}
                                  {p.diff.changed.length === 0 && p.diff.missing.length === 0 && p.diff.extra.length === 0 && (
                                    <p className={`text-[11px] text-[var(--muted-foreground)] ${cjk}`}>{t.aiDiffNoIssues}</p>
                                  )}
                                </>
                              )}
                            </div>
                          )}
                        </>
                      );
                    })()}
                    {pages.notes.length > 0 && (
                      <div className={`pt-3 border-t border-[var(--border)] space-y-1 text-[10px] leading-relaxed text-[var(--muted-foreground)] ${cjk}`}>
                        {pages.notes.map((n, i) => <p key={i}>{n}</p>)}
                      </div>
                    )}
                  </div>
                )}
              </div>
            </div>
          )}

          {/* 历史 */}
          {tab === "history" && (
            <div className="flex-1 overflow-auto scroll-area px-6 py-5 space-y-3">
              {historyLoading && <p className={`text-[12px] text-[var(--muted-foreground)] ${cjk}`}>{t.aiHistoryLoading}</p>}
              {historyError && (
                <div className="space-y-2">
                  <p className="text-[12px] text-[var(--danger)]">{historyError}</p>
                  <button onClick={loadHistory} className="border border-[var(--border)] px-3 py-1.5 font-mono text-[10px] uppercase">
                    {t.aiHistoryTitle}
                  </button>
                </div>
              )}
              {history && history.length === 0 && (
                <p className={`text-[12px] text-[var(--muted-foreground)] ${cjk}`}>{t.aiHistoryEmpty}</p>
              )}
              {history?.map(entry => {
                const open = expanded === entry.id;
                const issues: AiVerifyIssue[] = entry.verification?.issues ?? [];
                return (
                  <article key={entry.id} className="border border-[var(--border)] p-3 space-y-2">
                    <div className="flex flex-wrap items-center gap-3">
                      <span className="font-mono text-[10px] tabular-nums text-[var(--foreground)]">
                        {new Date(entry.at * 1000).toLocaleString()}
                      </span>
                      <span className="font-mono text-[10px] text-[var(--muted-foreground)]">{entry.model}</span>
                      <span className={`text-[11px] text-[var(--muted-foreground)] ${cjk}`}>{entry.preset}</span>
                      <span className="flex-1" />
                      <span className="font-mono text-[10px] tabular-nums" style={{
                        color: (entry.verification?.errors ?? 0) > 0 ? "var(--danger)" : "var(--ok)",
                      }}>
                        {entry.verification
                          ? entry.verification.errors > 0
                            ? t.aiVerifyIssues(entry.verification.errors, entry.verification.warnings)
                            : t.aiVerifyOk
                          : "—"}
                      </span>
                      <button
                        onClick={() => setExpanded(open ? null : entry.id)}
                        className="border border-[var(--border)] px-2.5 py-1 font-mono text-[9px] uppercase"
                      >
                        {t.aiDecisions}
                      </button>
                      <button
                        onClick={() => restore(entry)}
                        disabled={restoring !== null || !entry.output}
                        className="border border-[var(--primary)] text-[var(--primary)] px-2.5 py-1 font-mono text-[9px] uppercase disabled:opacity-40"
                      >
                        {restoring === entry.id ? t.aiRestoring : t.aiRestore}
                      </button>
                    </div>
                    <div className={`font-mono text-[10px] text-[var(--muted-foreground)] break-all`}>
                      {t.aiOutput}: {entry.output ?? "—"}
                    </div>
                    <div className={`text-[11px] text-[var(--muted-foreground)] ${cjk}`}>
                      {t.aiHistoryCounts(entry.accepted, entry.pending, entry.rejected, entry.skipped)}
                    </div>
                    <div className={`text-[11px] leading-relaxed text-[var(--muted-foreground)] ${cjk}`}>
                      {t.aiInstruction}: {entry.instruction || "—"}
                    </div>
                    {open && (
                      <div className="space-y-2 pt-2 border-t border-[var(--border)]">
                        {entry.decisions.map(d => (
                          <div key={d.path} className="space-y-1">
                            <div className={`text-[11px] text-[var(--foreground)] ${cjk}`}>
                              {d.title}
                              <span className="ml-2 font-mono text-[9px] text-[var(--muted-foreground)]">
                                {t.aiAcceptedCount(d.accepted.length)} · {t.aiRejectedCount(d.rejected.length)} · {t.aiSkippedCount(d.skipped)}
                              </span>
                            </div>
                            {d.accepted.slice(0, 3).map((e, i) => (
                              <div key={`a${i}`} className={`text-[10px] leading-relaxed text-[var(--muted-foreground)] ${cjk}`}>
                                <span className="text-[var(--ok)]">+</span> {plain(e.find).slice(0, 60)} → {plain(e.replace).slice(0, 60)}
                              </div>
                            ))}
                            {d.rejected.slice(0, 3).map((e, i) => (
                              <div key={`r${i}`} className={`text-[10px] leading-relaxed text-[var(--muted-foreground)] ${cjk}`}>
                                <span className="text-[var(--danger)]">−</span> {plain(e.find).slice(0, 60)}
                              </div>
                            ))}
                          </div>
                        ))}
                        {issues.length > 0 && (
                          <div className="space-y-1 pt-1">
                            {issues.slice(0, 5).map((i, n) => (
                              <div key={n} className={`font-mono text-[9px] break-all ${i.level === "error" ? "text-[var(--danger)]" : "text-[var(--muted-foreground)]"}`}>
                                {i.level.toUpperCase()} {i.code} {i.path} — {i.message}
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    )}
                  </article>
                );
              })}
            </div>
          )}

          <footer className="px-6 py-3 border-t border-[var(--border)] shrink-0 flex items-center gap-4">
            <span className="font-mono text-[10px] text-[var(--muted-foreground)] tabular-nums">
              {job ? `${job.accepted} / ${job.accepted + job.pending + job.rejected}` : `${chapters.length}`}
            </span>
            {saved && <span className="font-mono text-[10px] text-[var(--ok)] break-all ml-auto">{t.aiSaved(saved)}</span>}
            {!saved && error && <span className="text-[10px] text-[var(--danger)] truncate ml-auto" title={error}>{error}</span>}
          </footer>
        </section>
      </div>
    </div>
  );
}
