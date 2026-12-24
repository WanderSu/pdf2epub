import { useEffect, useRef, useState, type ReactNode } from "react";
import { invoke } from "@tauri-apps/api/core";
import { open } from "@tauri-apps/plugin-dialog";
import { T, CLEAN_GROUPS, type Lang } from "../i18n";
import { mergeCleanOpts } from "../format";
import { Rule, Switch, Segment, RadioRow, ChapterHead, ToggleSwitch } from "../primitives";
import {
  BUILTIN_CSS, CLEAN_KEYS, type AiSettings, type BackendPref, type CleanKey, type CleanOpts, type EnvState,
} from "../types";

// ── SETTINGS SCREEN(规范页)───────────────────────────────────────────────────

/** 设置快照:未保存项数 = 与快照的差异个数(不是「改了几次」),DISCARD 也用它回滚 */
export interface SettingsSnapshot {
  backendPref: BackendPref;
  outputDir: string;
  cliPath: string;
  cleanOpts: CleanOpts;
  strictVerify: boolean;
  aiSettings: AiSettings;
  cssStyle: string;
}

/** 内置样式名(其余一律视为自定义 .css 路径)。 */
function isBuiltinCss(value: string): boolean {
  return (BUILTIN_CSS as readonly string[]).includes(value);
}

/* 以下三个组件必须是模块级定义:定义在 SettingsScreen 内部会在每次渲染时产生
   新的组件类型,React 会卸载重建整棵子树 —— 输入框输一个字符就失焦 */
function SectionCard({ lang, letter, title, summary, children }: {
  lang: Lang; letter: string; title: string; summary: string; children: ReactNode;
}) {
  return (
    <div className="mb-0">
      <div className="flex items-baseline gap-4 py-3 border-b border-[var(--border)]">
        <span className="font-mono text-[11px] tracking-[0.1em] text-[var(--muted-foreground)]">{letter}</span>
        <span className={`text-[20px] text-[var(--foreground)] flex-1 ${lang === "zh" ? "cjk-serif" : "font-serif"}`}>{title}</span>
        <span className="font-mono text-[11px] text-[var(--muted-foreground)]">{summary}</span>
      </div>
      <div className="py-4 space-y-0">{children}</div>
    </div>
  );
}

function FieldRow({ lang, label, children }: { lang: Lang; label: string; children: ReactNode }) {
  return (
    <div className="flex items-center gap-4 py-2 border-b border-[var(--border)]">
      <span className={`text-[13px] text-[var(--muted-foreground)] w-40 shrink-0 ${lang === "zh" ? "cjk" : ""}`}>{label}</span>
      {children}
    </div>
  );
}

/** 凭证行:只写不读(原值不回显,这是项目的凭证约定),SHOW 仅在已输入内容时可点。
 *  CLEAR 需要点两次:已存的密钥抹掉就再也取不回来,一次误点代价太大。 */
function TokenRow({ lang, label, configured, pending, value, onChange, onClear }: {
  lang: Lang; label: string; configured: boolean; pending: boolean; value: string;
  onChange: (v: string) => void; onClear: () => void;
}) {
  const t = T[lang].settings;
  const [show, setShow] = useState(false);
  const [armed, setArmed] = useState(false);
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => () => { if (timer.current) window.clearTimeout(timer.current); }, []);
  const hasInput = value.length > 0;
  const handleClear = () => {
    if (!armed) {
      setArmed(true);
      timer.current = window.setTimeout(() => setArmed(false), 3000);
      return;
    }
    if (timer.current) window.clearTimeout(timer.current);
    setArmed(false);
    onClear();
  };
  const chipClass = pending
    ? "border-[var(--warn)] text-[var(--warn)]"
    : configured
    ? "border-[var(--ok)] text-[var(--ok)]"
    : "border-[var(--muted-foreground)] text-[var(--muted-foreground)]";
  return (
    <div>
      <div className="flex items-center justify-between mb-1">
        <span className={`text-[12px] text-[var(--muted-foreground)] ${lang === "zh" ? "cjk" : "font-mono"}`}>{label}</span>
        <span className={`font-mono text-[10px] tracking-[0.08em] px-1.5 py-0.5 border ${chipClass}`}>
          {pending ? t.tokenPending : configured ? t.configured : t.missing}
        </span>
      </div>
      <div className="flex items-center border-b border-[var(--border)]">
        <input
          type={show ? "text" : "password"}
          value={value}
          onChange={e => onChange(e.target.value)}
          placeholder={configured ? t.tokenPlaceholderSet : t.tokenPlaceholder}
          spellCheck={false}
          autoComplete="off"
          className="flex-1 bg-transparent font-mono text-[11px] text-[var(--foreground)] placeholder-[var(--muted-foreground)] focus:outline-none py-1"
        />
        <button
          onClick={() => setShow(!show)}
          disabled={!hasInput}
          title={hasInput ? undefined : t.showHint}
          className={`font-mono text-[10px] tracking-[0.08em] uppercase px-2 ${hasInput ? "text-[var(--muted-foreground)] hover:text-[var(--foreground)]" : "text-[var(--border)] cursor-not-allowed"}`}>
          {show ? t.hide : t.show}
        </button>
        <button onClick={handleClear}
          className={`font-mono text-[10px] tracking-[0.08em] uppercase px-2 transition-colors
            ${armed ? "text-[var(--danger)] border border-[var(--danger)]" : "text-[var(--muted-foreground)] hover:text-[var(--danger)]"}`}>
          {armed ? `${t.clear} ?` : t.clear}
        </button>
      </div>
    </div>
  );
}

export function SettingsScreen({
  lang, setLang, darkMode, setDarkMode, backendPref, setBackendPref,
  outputDir, setOutputDir, cliPath, setCliPath, env,
  cleanOpts, cleanBaseline, setCleanOpts, strictVerify, setStrictVerify, aiSettings = { provider: "OpenAI", api_url: "https://api.openai.com/v1", model: "gpt-4.1-mini" }, setAiSettings = () => {}, cssStyle, setCssStyle, onInstallPandoc, onSave,
}: {
  lang: Lang;
  setLang: (l: Lang) => void;
  darkMode: boolean;
  setDarkMode: (v: boolean) => void;
  backendPref: BackendPref;
  setBackendPref: (v: BackendPref) => void;
  outputDir: string;
  setOutputDir: (v: string) => void;
  cliPath: string;
  setCliPath: (v: string) => void;
  env: EnvState | null;
  cleanOpts: CleanOpts;
  /** 清理开关的基线(config.yaml 的 clean: 段 + 引擎默认)——「恢复默认」拨回它 */
  cleanBaseline: Record<string, boolean>;
  setCleanOpts: (v: CleanOpts) => void;
  strictVerify: boolean;
  aiSettings?: AiSettings;
  setAiSettings?: (v: AiSettings) => void;
  /** EPUB 样式:内置名(default/novel/academic/modern)或自定义 .css 的绝对路径 */
  cssStyle: string;
  setCssStyle: (v: string) => void;
  /** pandoc 缺失时的一键下载(进度 overlay 由 App 渲染);成功返回 true */
  onInstallPandoc: () => Promise<boolean>;
  setStrictVerify: (v: boolean) => void;
  onSave: () => void;
}) {
  const t = T[lang].settings;
  const groups = CLEAN_GROUPS[lang];
  const [mineruToken, setMinerUToken] = useState("");
  const [paddleToken, setPaddleToken] = useState("");
  const [aiToken, setAiToken] = useState("");
  const [aiTest, setAiTest] = useState<string | null>(null);
  const [aiTesting, setAiTesting] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [copied, setCopied] = useState(false);
  const [pandocBusy, setPandocBusy] = useState(false);
  const [migrating, setMigrating] = useState(false);
  const [migrateNote, setMigrateNote] = useState<string | null>(null);
  const [savedFlash, setSavedFlash] = useState(false);

  const snapRef = useRef<SettingsSnapshot>({
    backendPref, outputDir, cliPath, cleanOpts: { ...cleanOpts }, strictVerify, aiSettings: { ...aiSettings }, cssStyle,
  });
  const snap = snapRef.current;
  const snapshot = (): SettingsSnapshot => ({
    backendPref, outputDir, cliPath, cleanOpts: { ...cleanOpts }, strictVerify, aiSettings: { ...aiSettings }, cssStyle,
  });
  // 差异数:把开关拨回去就归零(不再是「操作次数」)
  const dirty =
    (backendPref !== snap.backendPref ? 1 : 0) +
    (outputDir !== snap.outputDir ? 1 : 0) +
    (cliPath !== snap.cliPath ? 1 : 0) +
    (strictVerify !== snap.strictVerify ? 1 : 0) +
    (cssStyle !== snap.cssStyle ? 1 : 0) +
    (JSON.stringify(aiSettings) !== JSON.stringify(snap.aiSettings) ? 1 : 0) +
    CLEAN_KEYS.reduce((n, k) => n + (cleanOpts[k] !== snap.cleanOpts[k] ? 1 : 0), 0);
  // 凭证是「写入式」字段:已输入但未保存也必须计入未保存,
  // 否则粘完密钥、别处没改动 → 未保存数为 0 → 底部保存栏根本不出现
  const tokenPending = (mineruToken.trim() ? 1 : 0) + (paddleToken.trim() ? 1 : 0) + (aiToken.trim() ? 1 : 0);
  const unsaved = dirty + tokenPending;

  const backendIndex = backendPref === "auto" ? 0 : backendPref === "mineru" ? 1 : 2;
  const configuredMineru = env?.mineru_configured ?? false;
  const configuredPaddle = env?.paddle_configured ?? false;

  const discard = () => {
    setBackendPref(snap.backendPref);
    setOutputDir(snap.outputDir);
    setCliPath(snap.cliPath);
    setCleanOpts({ ...snap.cleanOpts });
    setStrictVerify(snap.strictVerify);
    setAiSettings({ ...snap.aiSettings });
    setCssStyle(snap.cssStyle);
    setMinerUToken("");
    setPaddleToken("");
    setAiToken("");
    setNote(null);
    setSavedFlash(false);
  };

  // 凭证:输入框有值才写盘(空 = 不改动;删除用 CLEAR)。返回是否真的写了密钥。
  const saveCredentials = async (): Promise<boolean> => {
    const jobs: { service: string; token: string }[] = [];
    if (mineruToken.trim()) jobs.push({ service: "MinerU", token: mineruToken });
    if (paddleToken.trim()) jobs.push({ service: "PaddleOCR-VL", token: paddleToken });
    if (aiToken.trim()) jobs.push({ service: "AI", token: aiToken });
    if (jobs.length === 0) return false;
    for (const j of jobs) await invoke<string>("save_apikey", { service: j.service, token: j.token });
    setMinerUToken("");
    setPaddleToken("");
    setAiToken("");
    setNote(null);
    return true;
  };

  const clearCredential = async (service: string) => {
    try {
      await invoke<string>("save_apikey", { service, token: "" });
      setNote(null);
      onSave();
    } catch (e) {
      setNote(String(e));
    }
  };

  /** 测试连接前先把刚粘贴、尚未点「保存设置」的密钥落盘，否则后端读不到它。
   *  顺带刷新环境检查，让 CONFIGURED 状态立刻更新。 */
  const testAi = async () => {
    setAiTesting(true);
    setAiTest(null);
    try {
      if (aiToken.trim()) {
        await invoke<string>("save_apikey", { service: "AI", token: aiToken });
        setAiToken("");
        onSave();
      }
      const res = await invoke<string>("ai_test_connection", { apiUrl: aiSettings.api_url });
      setAiTest(res);
    } catch (e) {
      setAiTest(String(e));
    } finally {
      setAiTesting(false);
    }
  };

  const handleSave = async () => {
    setSaving(true);
    try {
      const wroteKeys = await saveCredentials();
      snapRef.current = snapshot();   // 保存成功 → 建立新快照(未保存数归零)
      onSave();                        // 落盘设置 + 刷新环境检查(凭证才会变成 CONFIGURED)
      if (wroteKeys) {
        setSavedFlash(true);
        window.setTimeout(() => setSavedFlash(false), 2500);
      }
    } catch (e) {
      setNote(String(e));
    } finally {
      setSaving(false);
    }
  };

  const browseDir = async () => {
    const sel = await open({ directory: true });
    if (sel) setOutputDir(String(sel));
  };

  /** 自定义 CSS:选完立刻生效为当前选择(取消对话框则不动原值)。 */
  const browseCss = async () => {
    const sel = await open({ filters: [{ name: "CSS", extensions: ["css"] }] });
    if (sel) setCssStyle(String(sel));
  };
  const customCss = !isBuiltinCss(cssStyle);

  const copyInstall = async () => {
    try {
      await navigator.clipboard.writeText(t.installCmd);
      setCopied(true);
      setTimeout(() => setCopied(false), 1600);
    } catch { /* 剪贴板不可用时忽略 */ }
  };

  // pandoc 行的 path 非空 = 内置副本(detect_pandoc 只有内置命中才填 path;
  // PATH 命中时为 null)——与 Rust 侧的约定,前端靠它显示「内置」徽标
  const pandocBundled = (env?.pandoc.path ?? null) != null;
  const envRows = [
    { name: t.pandoc, status: env?.pandoc.status ?? "missing", version: env?.pandoc.version ?? null, path: env?.pandoc.path ?? null, bundled: pandocBundled },
    { name: t.cli, status: env?.engine.status ?? "missing", version: env?.engine.version ?? null, path: env?.engine.path ?? null, bundled: false },
  ];

  const installPandoc = async () => {
    if (pandocBusy) return;
    setPandocBusy(true);
    try {
      await onInstallPandoc();
    } finally {
      setPandocBusy(false);
    }
  };

  // 旧数据迁移:把安装目录里的 work/output/pandoc/apikey.json 搬到数据目录,
  // 并改写书库/输出目录里指向旧位置的路径。重启后生效(目录解析在启动时算一次)。
  const migrateLegacy = async () => {
    setMigrating(true);
    setMigrateNote(null);
    try {
      const r = await invoke<{ moved: string[]; kept: string[]; library_updated: number }>(
        "migrate_data", { source: null });
      if (r.moved.length === 0 && r.kept.length === 0) {
        setMigrateNote(t.migrateNothing);
      } else {
        const kept = r.kept.length ? ` (${r.kept.join(", ")})` : "";
        setMigrateNote(t.migrated(r.moved.length, r.library_updated) + kept);
      }
    } catch (e) {
      setMigrateNote(String(e));
    } finally {
      setMigrating(false);
    }
  };

  return (
    <div className="flex-1 flex flex-col overflow-hidden">
      <div className="gutter pt-8 shrink-0">
        <ChapterHead
          label={`03 ${T[lang].screens[2]}`}
          description={t.desc}
          state={unsaved > 0 ? t.dirty(unsaved) : undefined}
          lang={lang}
        />
      </div>

      <div className="flex-1 overflow-auto scroll-area gutter pb-24">
        {/* A: 转换器 */}
        <SectionCard lang={lang} letter="A" title={t.sections[0]} summary="">
          <FieldRow lang={lang} label={t.outputDir}>
            <input
              type="text" value={outputDir} onChange={e => setOutputDir(e.target.value)}
              spellCheck={false} autoComplete="off"
              className="flex-1 bg-transparent border-b border-[var(--border)] font-mono text-[11px] text-[var(--foreground)] focus:outline-none focus:border-[var(--primary)] py-1 selectable"
            />
            <button onClick={browseDir} className={`font-mono text-[10px] tracking-[0.08em] uppercase text-[var(--muted-foreground)] hover:text-[var(--foreground)] border border-[var(--border)] px-3 py-1 ${lang === "zh" ? "cjk font-sans" : ""}`}>{t.browse}</button>
          </FieldRow>
          <FieldRow lang={lang} label={t.cliPath}>
            <input
              type="text" value={cliPath} onChange={e => setCliPath(e.target.value)}
              placeholder={t.cliPlaceholder}
              spellCheck={false} autoComplete="off"
              className="flex-1 bg-transparent border-b border-[var(--border)] font-mono text-[11px] text-[var(--foreground)] placeholder-[var(--muted-foreground)] focus:outline-none focus:border-[var(--primary)] py-1 selectable"
            />
          </FieldRow>

          <div className="mt-4">
            <div className="font-mono text-[10px] tracking-[0.12em] uppercase text-[var(--muted-foreground)] mb-2">{t.envCheck}</div>
            <Rule />
            {envRows.map(item => (
              <div key={item.name} className="flex items-center gap-3 py-2 border-b border-[var(--border)]">
                <div className={`w-1.5 h-1.5 shrink-0 ${item.status === "ok" ? "bg-[var(--ok)]" : "bg-[var(--danger)]"}`} />
                <span className="font-mono text-[11px] text-[var(--foreground)] flex-1">{item.name}</span>
                {item.bundled && (
                  <span className={`font-mono text-[10px] tracking-[0.08em] px-1.5 py-0.5 border border-[var(--primary)] text-[var(--primary)] ${lang === "zh" ? "cjk font-sans" : ""}`}>{t.pandocBundled}</span>
                )}
                {item.version && <span className="font-mono text-[10px] text-[var(--muted-foreground)] tabular-nums">{item.version}</span>}
                {item.path && <span className="font-mono text-[10px] text-[var(--muted-foreground)] truncate max-w-[280px]">{item.path}</span>}
                <span className={`font-mono text-[10px] tracking-[0.08em] px-1.5 py-0.5 border ${item.status === "ok" ? "border-[var(--ok)] text-[var(--ok)]" : "border-[var(--danger)] text-[var(--danger)]"}`}>
                  {item.status === "ok" ? "OK" : "MISSING"}
                </span>
              </div>
            ))}
            {env?.apikey_perms_ok === false && (
              <p className={`text-[12px] text-[var(--danger)] mt-2 ${lang === "zh" ? "cjk" : ""}`}>
                {t.apikeyPermsWarn}
              </p>
            )}
            {env && env.pandoc.status !== "ok" && (
              <div className="my-2 border-l-[3px] border-[var(--danger)] pl-4 py-2">
                <p className={`text-[13px] text-[var(--foreground)] mb-2 ${lang === "zh" ? "cjk" : ""}`}>{t.pandocMissing}</p>
                <p className={`text-[12px] text-[var(--muted-foreground)] mb-3 ${lang === "zh" ? "cjk" : ""}`}>{t.pandocManualHint}</p>
                <div className="flex items-center gap-3">
                  <button
                    onClick={() => void installPandoc()}
                    disabled={pandocBusy}
                    className={`font-mono text-[11px] tracking-[0.08em] uppercase border border-[var(--primary)] text-[var(--primary)] px-4 py-1.5 hover:bg-[var(--primary)] hover:text-[var(--background)] disabled:opacity-50 disabled:pointer-events-none ${lang === "zh" ? "cjk font-sans" : ""}`}
                  >
                    {pandocBusy ? "…" : t.pandocDownload}
                  </button>
                  <code className="font-mono text-[11px] text-[var(--foreground)] bg-[var(--secondary)] px-3 py-1">{t.installCmd}</code>
                  <button onClick={copyInstall} className="font-mono text-[10px] tracking-[0.08em] border border-[var(--border)] px-2 py-1 text-[var(--muted-foreground)] hover:text-[var(--foreground)]">
                    {copied ? t.copied : t.copy}
                  </button>
                </div>
              </div>
            )}
          </div>

          {env?.data_dir && (
            <div className="mt-4">
              <div className="font-mono text-[10px] tracking-[0.12em] uppercase text-[var(--muted-foreground)] mb-2">{t.dataLocation}</div>
              <Rule />
              <div className="flex items-center gap-3 py-2 border-b border-[var(--border)]">
                <span className={`text-[11px] text-[var(--foreground)] ${lang === "zh" ? "cjk" : ""}`}>{t.dataDir}</span>
                <span className="font-mono text-[10px] text-[var(--muted-foreground)] truncate max-w-[420px] selectable">{env.data_dir}</span>
              </div>
              {(env.legacy_data?.length ?? 0) > 0 && (
                <div className="flex items-start gap-4 py-3">
                  <div className="flex-1">
                    <p className={`text-[12px] text-[var(--foreground)] ${lang === "zh" ? "cjk" : ""}`}>
                      {t.legacyDataFound}: <span className="font-mono text-[11px]">{env.legacy_data!.join(", ")}</span>
                    </p>
                    <p className={`text-[12px] leading-relaxed text-[var(--muted-foreground)] mt-1 ${lang === "zh" ? "cjk" : ""}`}>{t.migrateHint}</p>
                  </div>
                  <button
                    onClick={() => void migrateLegacy()}
                    disabled={migrating}
                    className={`font-mono text-[11px] tracking-[0.08em] uppercase border border-[var(--primary)] text-[var(--primary)] px-4 py-1.5 hover:bg-[var(--primary)] hover:text-[var(--background)] disabled:opacity-50 disabled:pointer-events-none ${lang === "zh" ? "cjk font-sans" : ""}`}
                  >
                    {migrating ? "…" : t.migrate}
                  </button>
                </div>
              )}
              {migrateNote && (
                <p className={`text-[12px] leading-relaxed mt-2 ${lang === "zh" ? "cjk" : ""} text-[var(--muted-foreground)]`}>{migrateNote}</p>
              )}
            </div>
          )}
        </SectionCard>
        <Rule />

        {/* B: OCR 与凭证 */}
        <SectionCard lang={lang} letter="B" title={t.sections[1]} summary="">
          <div className={`text-[12px] text-[var(--muted-foreground)] mb-3 ${lang === "zh" ? "cjk" : "font-mono"}`}>{t.backendLabel}</div>
          <div role="radiogroup">
            {t.backends.map(([label, desc], i) => (
              <RadioRow
                key={i}
                label={label}
                desc={desc}
                active={backendIndex === i}
                onClick={() => setBackendPref((i === 0 ? "auto" : i === 1 ? "mineru" : "paddleocr") as BackendPref)}
                lang={lang}
              />
            ))}
          </div>
          <div className="mt-4 space-y-3">
            <TokenRow
              lang={lang}
              label={t.mineruToken}
              configured={configuredMineru}
              pending={mineruToken.trim().length > 0}
              value={mineruToken}
              onChange={setMinerUToken}
              onClear={() => void clearCredential("MinerU")}
            />
            <TokenRow
              lang={lang}
              label={t.paddleToken}
              configured={configuredPaddle}
              pending={paddleToken.trim().length > 0}
              value={paddleToken}
              onChange={setPaddleToken}
              onClear={() => void clearCredential("PaddleOCR-VL")}
            />
            {savedFlash && (
              <p className={`text-[10px] text-[var(--ok)] ${lang === "zh" ? "cjk" : "font-mono"}`}>{t.tokenSaved}</p>
            )}
            {note && <p className={`text-[10px] leading-relaxed text-[var(--danger)] break-all ${lang === "zh" ? "cjk" : "font-mono"}`}>{note}</p>}
          </div>
        </SectionCard>
        <Rule />

        {/* C: 校勘流水线 */}
        <SectionCard lang={lang} letter="C" title={t.sections[2]}
          summary={`${CLEAN_KEYS.filter(k => cleanOpts[k]).length}/${CLEAN_KEYS.length} ON`}>
          {groups.map((group, gi) => {
            const onInGroup = group.items.filter(it => cleanOpts[it.key as CleanKey]).length;
            return (
              <div key={gi} className="mb-4">
                {/* 分组标题只做分区说明:批量开合交给每一项自己的开关(九项各自独立决策,
                    一个总开关很容易把用户刚调好的项全部冲掉) */}
                <div className="flex items-center gap-4 py-1.5 border-b border-[var(--border)]">
                  <span className={`text-[12px] text-[var(--muted-foreground)] flex-1 ${lang === "zh" ? "cjk font-medium" : "font-mono tracking-[0.08em]"}`}>{group.name}</span>
                  <span className="font-mono text-[10px] text-[var(--muted-foreground)] tabular-nums">
                    {onInGroup}/{group.items.length}
                  </span>
                </div>
                {group.items.map(item => {
                  const key = item.key as CleanKey;
                  const on = cleanOpts[key];
                  const toggle = () => setCleanOpts({ ...cleanOpts, [key]: !on });
                  // 行只响应鼠标;键盘入口是行内那个开关本身 —— 否则 Tab 会停在
                  // 一个不可见的 div 上,空格同时触发行与按钮,切两次等于没切。
                  return (
                    <div key={item.key} title={item.key}
                      className="group flex items-center h-11 gap-4 border-b border-[var(--border)] hover:bg-[var(--secondary)] transition-colors cursor-pointer"
                      onClick={toggle}>
                      <span className={`font-mono text-[13px] w-5 shrink-0 text-center transition-colors ${on ? "text-[var(--primary)]" : "text-[var(--muted-foreground)]"}`}>{item.glyph}</span>
                      <div className="flex-1 min-w-0">
                        <div className={`text-[13px] ${on ? "text-[var(--foreground)]" : "text-[var(--muted-foreground)]"} transition-colors ${lang === "zh" ? "cjk" : ""}`}>
                          {item.label}
                          {item.advanced && (
                            <span className="ml-2 font-mono text-[10px] tracking-[0.08em] border border-[var(--muted-foreground)] text-[var(--muted-foreground)] px-1">ADVANCED</span>
                          )}
                        </div>
                        <div className={`text-[12px] text-[var(--muted-foreground)] ${lang === "zh" ? "cjk" : "font-mono"}`}>{item.desc}</div>
                      </div>
                      <ToggleSwitch checked={on} onChange={toggle} label={item.label} />
                    </div>
                  );
                })}
              </div>
            );
          })}
          <div className="flex items-start gap-4 pt-1">
            <p className={`flex-1 text-[10px] leading-relaxed text-[var(--muted-foreground)] ${lang === "zh" ? "cjk" : "font-mono"}`}>{t.cleanNote}</p>
            {/* 「恢复默认」= 把九个开关拨回基线值。保存时「与基线相同」的键会被删掉,
                这几项就重新交给 config.yaml 管 —— 而不是写一句「用默认值」把管辖权
                永久夺走(两者点完界面一样,后续行为完全不同)。 */}
            <button
              onClick={() => setCleanOpts(mergeCleanOpts(cleanBaseline))}
              className={`shrink-0 border border-[var(--border)] px-3 py-1 font-mono text-[10px] tracking-[0.08em] uppercase text-[var(--muted-foreground)] hover:text-[var(--foreground)] hover:border-[var(--foreground)] transition-colors ${lang === "zh" ? "cjk font-sans" : ""}`}
            >
              {t.cleanReset}
            </button>
          </div>
        </SectionCard>
        <Rule />

        {/* D: 质量与外观 */}
        <SectionCard lang={lang} letter="D" title={t.sections[3]} summary="">
          <div className="border-b border-[var(--border)]">
            <Switch
              checked={strictVerify}
              onChange={setStrictVerify}
              label={t.epubValidation}
              description={t.epubValidationDesc}
              lang={lang}
            />
          </div>
          <div className="py-3 border-b border-[var(--border)]">
            <div className={`text-[13px] text-[var(--muted-foreground)] mb-2 ${lang === "zh" ? "cjk" : ""}`}>{t.cssLabel}</div>
            <div role="radiogroup" aria-label={t.cssLabel}>
              {t.cssStyles.map(([label, desc], i) => {
                const value = BUILTIN_CSS[i];
                return (
                  <RadioRow
                    key={value}
                    label={label}
                    desc={desc}
                    active={cssStyle === value}
                    onClick={() => setCssStyle(value)}
                    lang={lang}
                  />
                );
              })}
              <RadioRow
                label={t.cssCustom}
                desc={customCss ? cssStyle : t.cssCustomNone}
                active={customCss}
                onClick={() => void browseCss()}
                lang={lang}
              />
            </div>
            <p className={`text-[10px] leading-relaxed text-[var(--muted-foreground)] mt-2 ${lang === "zh" ? "cjk" : "font-mono"}`}>{t.cssDesc}</p>
          </div>
          <div className="py-3 border-b border-[var(--border)]">
            <div className={`text-[13px] text-[var(--muted-foreground)] mb-2 ${lang === "zh" ? "cjk" : ""}`}>{t.themeLabel}</div>
            <Segment
              options={[{ value: "light", label: t.themeLight }, { value: "dark", label: t.themeDark }]}
              value={darkMode ? "dark" : "light"}
              onChange={v => setDarkMode(v === "dark")}
            />
          </div>
          <div className="py-3 border-b border-[var(--border)]">
            <div className={`text-[13px] text-[var(--muted-foreground)] mb-2 ${lang === "zh" ? "cjk" : ""}`}>{t.langLabel}</div>
            <Segment
              options={[{ value: "en", label: t.langEn }, { value: "zh", label: t.langZh }]}
              value={lang}
              onChange={v => setLang(v as Lang)}
            />
          </div>
        </SectionCard>
        <Rule />

        {/* E: AI 优化（独立设置面板） */}
        <SectionCard lang={lang} letter="E" title={t.sections[4]} summary={aiSettings.model}>
          <div className={`text-[12px] text-[var(--muted-foreground)] mb-3 ${lang === "zh" ? "cjk" : ""}`}>{t.aiTitle}</div>
          <FieldRow lang={lang} label={t.aiProvider}>
            <select
              value={aiSettings.provider === "自定义" ? "Custom" : aiSettings.provider}
              onChange={e => {
                const provider = e.target.value;
                const presets: Record<string, Pick<AiSettings, "api_url" | "model">> = {
                  OpenAI: { api_url: "https://api.openai.com/v1", model: "gpt-4.1-mini" },
                  DeepSeek: { api_url: "https://api.deepseek.com/v1", model: "deepseek-chat" },
                  OpenRouter: { api_url: "https://openrouter.ai/api/v1", model: "openai/gpt-4.1-mini" },
                  DashScope: { api_url: "https://dashscope.aliyuncs.com/compatible-mode/v1", model: "qwen-plus" },
                  Zhipu: { api_url: "https://open.bigmodel.cn/api/paas/v4", model: "glm-4-flash" },
                  Moonshot: { api_url: "https://api.moonshot.cn/v1", model: "moonshot-v1-8k" },
                  Custom: { api_url: aiSettings.api_url, model: aiSettings.model },
                };
                setAiSettings({ provider, ...presets[provider] });
              }}
              className="flex-1 bg-transparent border-b border-[var(--border)] py-1 text-[12px] focus:outline-none selectable"
            >
              <option value="OpenAI">OpenAI</option>
              <option value="DeepSeek">DeepSeek</option>
              <option value="OpenRouter">OpenRouter</option>
              <option value="DashScope">通义千问 / DashScope</option>
              <option value="Zhipu">智谱 / Zhipu</option>
              <option value="Moonshot">Moonshot / Kimi</option>
              <option value="Custom">{t.aiCustom}</option>
            </select>
          </FieldRow>
          <FieldRow lang={lang} label={t.aiApiUrl}>
            <input value={aiSettings.api_url} onChange={e => setAiSettings({ ...aiSettings, api_url: e.target.value })}
              placeholder="https://api.example.com/v1" spellCheck={false} autoComplete="off"
              className="flex-1 bg-transparent border-b border-[var(--border)] font-mono text-[11px] py-1 focus:outline-none selectable" />
          </FieldRow>
          <FieldRow lang={lang} label={t.aiModel}>
            <input value={aiSettings.model} onChange={e => setAiSettings({ ...aiSettings, model: e.target.value })}
              placeholder={aiSettings.provider === "OpenRouter" ? "provider/model, e.g. openai/gpt-4.1-mini" : "gpt-4.1-mini"} spellCheck={false} autoComplete="off"
              className="flex-1 bg-transparent border-b border-[var(--border)] font-mono text-[11px] py-1 focus:outline-none selectable" />
          </FieldRow>
          <div className="mt-4">
            <TokenRow lang={lang} label={t.aiApiKey}
              configured={env?.ai_configured ?? false} pending={aiToken.trim().length > 0}
              value={aiToken} onChange={setAiToken} onClear={() => void clearCredential("AI")} />
          </div>
          <div className="flex items-center gap-3 mt-3">
            <button onClick={() => void testAi()} disabled={aiTesting}
              className="border border-[var(--border)] px-3 py-1 font-mono text-[10px] tracking-[0.08em] hover:border-[var(--foreground)] disabled:opacity-50">
              {aiTesting ? t.aiTesting : t.aiTest}
            </button>
            {aiTest && <span className={`text-[10px] break-all ${aiTest.startsWith("连接成功") ? "text-[var(--ok)]" : "text-[var(--danger)]"}`}>{aiTest}</span>}
          </div>
          <p className={`text-[10px] leading-relaxed text-[var(--muted-foreground)] mt-3 ${lang === "zh" ? "cjk" : "font-mono"}`}>{t.aiHint}</p>
        </SectionCard>
      </div>

      {unsaved > 0 && (
        <div className="shrink-0 border-t border-[var(--border)] flex items-center justify-end gap-4 gutter py-3 bg-[var(--card)]">
          <span className="font-mono text-[11px] text-[var(--muted-foreground)] flex-1">{t.dirty(unsaved)}</span>
          <button onClick={discard} className={`font-mono text-[10px] tracking-[0.08em] uppercase text-[var(--muted-foreground)] hover:text-[var(--foreground)] ${lang === "zh" ? "cjk font-sans" : ""}`}>{t.discard}</button>
          <button onClick={() => void handleSave()} disabled={saving} className={`px-6 py-2 bg-[var(--primary)] text-[var(--primary-foreground)] font-mono text-[10px] tracking-[0.1em] uppercase hover:opacity-90 transition-opacity disabled:opacity-60 ${lang === "zh" ? "cjk font-sans" : ""}`}>{t.save}</button>
        </div>
      )}
    </div>
  );
}
