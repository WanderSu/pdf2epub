// 领域类型:队列行 / 书库条目 / CLI 计划 / 清理项键。
// 这里只放**跨模块共享**的类型;只在一个组件里用的局部类型留在该组件文件。
import type { EventState, Signatures, StageNode } from "./events";

// ── TYPES ─────────────────────────────────────────────────────────────────────

export type Screen = "convert" | "library" | "settings";
/**
 * 队列行的状态。**三个终态不能混**:
 *   done    = 本次真的跑完了整条链路(引擎 `complete`)
 *   skipped = 本次什么都没做,产物早已存在(引擎 `skip`)—— 不是「成功」
 *   failed  = 失败(带分类码与原文)
 */
export type FileStatus = "pending" | "converting" | "done" | "skipped" | "failed" | "cancelled";
export type Backend = "Local" | "MinerU" | "PaddleOCR" | "Auto";
export type FileType = "TXT" | "SCN" | "HYB" | "MD";
export type BackendPref = "auto" | "mineru" | "paddleocr";
/**
 * 复核表里**逐行**可以指定的后端。比 `BackendPref` 多一个 `pymupdf`:
 * 检测把扫描书误判成「自带文字层」时可以强制 OCR,反过来把带乱码文字层的书
 * 强制走本地也可以。`auto`(或没选)= 不指定,听检测 + 设置里的全局偏好。
 */
export type RowBackend = "auto" | "pymupdf" | "mineru" | "paddleocr";

export interface QueueFile {
  id: string;
  path: string;
  name: string;
  size: string;
  status: FileStatus;
  progress: number;
  backend: Backend;
  pages: number;
  type?: FileType;
  stages: StageNode[];
  signatures?: Signatures;
  /** 当前阶段的页级进度(引擎 progress 事件):有它才能在行内显示「12/417 页」 */
  progressDetail?: { current: number; total: number };
  /** 本次没有重新 OCR(直接复用了已落盘的云端解析结果) */
  reused?: boolean;
  cloudPages?: number;
  lastLog?: string;
  log: string[];
  warning?: boolean;
  error?: string;
  /** 错误的机器可读分类(引擎 error 事件 / convert_file 的 error_code) */
  errorCode?: string;
  /** 引擎正在重试(第 N 次尝试失败,即将重跑)—— 与「卡住不动」区分开 */
  retrying?: { attempt: number; total: number } | null;
  epub?: string;
  date?: string;
  /** 引擎事件流状态(--json-events);进度与阶段由它驱动 */
  engine?: EventState;
  /** 该文件出现过「非事件」日志 → 退化为旧正则解析(老版 CLI 兜底) */
  legacy?: boolean;
}

export interface ConsoleLine {
  ts: string;
  level: "INFO" | "WARN" | "ERROR";
  text: string;
  /** 该行来自「老版 CLI + 正则兜底」路径(事件流缺失) */
  legacy?: boolean;
}

/** Toast 抽屉里的一条播报。tone 只决定左侧 2px 竖线的颜色。 */
export interface Notice {
  id: string;
  tone: "ok" | "danger" | "info";
  message: string;
}

export interface LibraryBook {
  id: string;
  title: string;
  author: string;
  /** 已格式化的展示值("1.2 MB")—— 只用于显示,排序与合计一律用 bytes */
  size: string;
  /** 原始字节数:排序/合计必须用它,不能 parseFloat("512 KB") */
  bytes: number;
  pages: number;
  date: string;
  type?: FileType;
  backend?: Backend;
  epub: string;
  path?: string;
}

export interface LibEntry {
  path: string;
  title: string;
  author: string;
  size: number;
  /** 文件最后一次被写的时间(秒)。**不用于展示**:阅读器/编辑器碰一下就会变。 */
  mtime: number;
  /** 首次入库时间(秒):手动放进 output/ 的书靠它定日期。 */
  added_at: number;
  /** 本机转换写出这份 EPUB 的时间(秒)。书目日期列以它为准,没有则退回
   *  added_at。旧记录没有这个键。 */
  converted_at?: number | null;
  /** 转换时回写的元数据(旧记录可能是 null → 界面显示未知) */
  kind?: string | null;
  backend?: string | null;
  pages?: number | null;
  /** 源文件路径(PDF/MD):书库「重新转换」要用它。后端只在文件真的存在时给出,
   *  所以有值即可放心显示按钮。旧记录可能是 null。 */
  source?: string | null;
}

/** 一次转换的质量报告(引擎写在 `work/<书名>/report.json`,书库「报告」读它)。 */
export interface ConversionReport {
  schema: number;
  generated_at?: string;
  file?: string;
  epub?: string;
  title?: string | null;
  author?: string | null;
  backend?: string;
  pdf_type?: string;
  pages?: number;
  seconds?: number;
  cached?: boolean;
  verify?: {
    summary?: string;
    errors?: number;
    warnings?: number;
    issues?: { level: string; code: string; message: string }[];
  };
  clean?: {
    applied?: number;
    suggested?: number;
    failed?: number;
    issues?: string[];
  };
  coverage?: {
    pages_covered?: number | null;
    pages_expected?: number | null;
    md_page_marks?: number;
    /** IR 页账的「已归属页数」(与正文页码注释覆盖不是一回事) */
    ir_pages_covered?: number | null;
    /** 页级质量检查:空白页 / 纯图片页 / 短页 */
    pages_blank?: number;
    pages_image_only?: number;
    pages_short?: number;
    blank_pages?: string;
  };
  stats?: Record<string, number>;
}

export interface EnvState {
  pandoc: { status: string; version: string | null; path: string | null };
  engine: { status: string; version: string | null; path: string | null };
  mineru_configured: boolean;
  paddle_configured: boolean;
  ai_configured?: boolean;
  apikey_path: string | null;
  /** 凭证文件权限是否已收紧(null = 还没有凭证文件) */
  apikey_perms_ok: boolean | null;
  /** 数据根(设置页展示,也是「迁移旧数据」的目标) */
  data_dir?: string;
  /** 安装目录里还存在的旧数据项(work/output/pandoc/apikey.json) */
  legacy_data?: string[];
}

/** CLI `--dry-run --json` 的单个文件计划(印前检查的原始数据) */
export interface PreflightFile {
  name: string;
  path: string;
  kind: string;
  backend: string;
  pages: number;
  text_pages: number;
  ocr_pages: number;
  shards: number;
  needs_ocr: boolean;
  notes: string[];
}

export interface PreflightReport {
  files: PreflightFile[];
  total_ocr_pages: number;
  total_shards: number;
  quota: number;
  over_quota: boolean;
}

/**
 * 导入复核表的一行:数据来自**真实 preflight**(CLI `--dry-run --json`)。
 * `known=false` = 这个文件还没拿到计划(命令行失败/引擎没回),界面显示占位,
 * 不自己脑补类型与页数 —— 假数据比空更难发现,它会骗过下一个人。
 */
export interface ReviewRow {
  id: string;
  name: string;
  path: string;
  type?: FileType;
  pages?: number;
  backend?: Backend;
  shards?: number;
  ocrPages?: number;
  known: boolean;
  /** 用户在这一行上亲手指定的后端(见 `RowBackend`);缺省 = 听检测与全局偏好 */
  override?: RowBackend;
  /** 这一行正在按新后端重跑 preflight(换了后端,类型/页数/折帖都要重算) */
  busy?: boolean;
}

/** 一批新导入文件的复核请求(App 持有,ConvertScreen 渲染)。 */
export interface ReviewSheet {
  rows: ReviewRow[];
  /** 这批来自「书库 → 重新转换」:允许勾选「强制重新解析」 */
  allowForceReparse?: boolean;
  /** 用户勾了「强制重新解析」→ 透传 CLI `--no-resume`(不复用已落盘的云端结果) */
  noResume?: boolean;
}

/** 复核表结算结果:`null`(取消)由调用方区分,这里只表示「开跑」。 */
export interface ReviewDecision {
  rows: ReviewRow[];
  /** 勾了「强制重新解析」:不读 work/ 里的云端结果缓存(--no-resume) */
  noResume: boolean;
}

export interface RecentEntry {
  path: string;
  name: string;
  at: number;
}

/**
 * `%LOCALAPPDATA%\pdf2epub\settings.json` 的内容。
 *
 * 字段**全部可缺省**:旧版本写的文件、或用户手改过的文件都要能读进来,缺的项由
 * 内置默认值补齐(读失败不该让人丢设置)。
 *
 * `clean` 存的是**稀疏映射** —— 只记用户亲手改过的开关。存全量会把「用户没意见」
 * 也变成「用户要这样」,`config.yaml` 从此再也管不着那几项,而用户不知道自己
 * 刚把可配置性关掉了。没记的键 = 听 config.yaml(基线)。
 */
export interface SettingsFile {
  theme?: "dark" | "light";
  lang?: "zh" | "en";
  backend?: BackendPref;
  output_dir?: string;
  cli_path?: string;
  clean?: Record<string, boolean>;
  strict?: boolean;
  /**
   * EPUB 样式:内置名(default / novel / academic / modern)或自定义 .css 的绝对路径。
   * null / 缺省 = 没改过 → 引擎用随包的 config/book.css(或在 config.yaml 里配的 css)。
   */
  css?: string | null;
  recent?: RecentEntry[];
  ai?: AiSettings;
}

export interface AiSettings {
  provider: string;
  api_url: string;
  model: string;
}

export type AiChapterStatus = "changed" | "unchanged" | "failed" | "skipped" | "running" | "pending";
/** 一条修改项的处置状态：accepted 写入、pending 待确认、rejected 拒绝、skipped 无法安全落地。 */
export type AiEditStatus = "accepted" | "pending" | "rejected" | "skipped";

export interface AiEditItem {
  id: string;
  find: string;
  replace: string;
  reason?: string | null;
  confidence?: number | null;
  status: AiEditStatus;
  note?: string | null;
  /** 原文里这段片段的前后文（去标签），不翻全文也能判断改的是哪儿。 */
  before: string;
  after: string;
  /** 来自「按页重发」的页范围标签（如 `3-5`）；整章请求为 null。 */
  scope?: string | null;
  /** 页范围涉及的页码；同一批页重发会替换旧条目。 */
  scope_pages?: number[];
}

/** 一章的校对结果；before_text / after_text 是去标签后的全文，供编辑器式预览。 */
export interface AiChapter {
  path: string;
  title: string;
  status: AiChapterStatus;
  note?: string | null;
  /** 已接受 / 待确认 / 已拒绝 / 已跳过 的条数。 */
  edits: number;
  pending: number;
  rejected: number;
  skipped: number;
  before_chars: number;
  after_chars: number;
  before_text: string;
  after_text: string;
  items: AiEditItem[];
}

export interface AiPreset {
  id: string;
  name: string;
  instruction: string;
  builtin: boolean;
}

export interface AiPreview {
  id: string;
  summary: string;
  /** 实际读到的 work/book.md 路径；没有上下文时为 null。 */
  context?: string | null;
  /** 本次任务实际使用的配置：界面如实展示，复现时不用猜。 */
  model: string;
  provider: string;
  api_url: string;
  preset_name: string;
  temperature: number;
  max_tokens: number;
  created_at: number;
  total: number;
  changed: number;
  failed: number;
  unchanged: number;
  skipped: number;
  accepted: number;
  pending: number;
  rejected: number;
  chapters: AiChapter[];
}

/** `ai-progress` 事件：start 报总章数，chapter 逐章回报（不含全文）。 */
export interface AiProgress {
  phase: "start" | "chapter";
  total: number;
  index?: number;
  path?: string;
  title?: string;
  status?: AiChapterStatus;
  edits?: number;
  pending?: number;
  before_chars?: number;
  after_chars?: number;
  note?: string | null;
}

/** 页面复核：每页一张卡，flags 全部是提示，不是结论。 */
export interface AiPageFlag {
  code: string;
  level: "info" | "warning";
  detail: string;
}

export interface AiPageBlock {
  id: string;
  kind: string;
  chars: number;
  preview: string;
}

/** 逐字比对（v0.6.4）：原页文字层与解析文本的行级对照，全部只是提示。 */
export interface AiPageDiff {
  comparable: boolean;
  reason: string;
  pdf_chars: number;
  text_chars: number;
  /** 可比对字符的覆盖率；没有可比对内容时为 null。 */
  coverage: number | null;
  missing: { text: string; chars: number }[];
  missing_chars: number;
  missing_lines: number;
  changed: { pdf: string; text: string; similarity: number }[];
  changed_chars: number;
  changed_lines: number;
  extra: { text: string; chars: number }[];
  extra_chars: number;
  extra_lines: number;
  /** 原页检测到的表格数量（仅当 IR 有表格块时尝试）。 */
  table_pdf?: number | null;
}

export interface AiPage {
  page: number;
  chars: number;
  blocks: AiPageBlock[];
  flags: AiPageFlag[];
  text: string;
  truncated: boolean;
  diff?: AiPageDiff | null;
}

/** 一章里由页码注释切出的页段，供「重发所选页」选择。 */
export interface AiPageSpan {
  label: string;
  pages: number[];
  chars: number;
  selectable: boolean;
}

export interface AiChapterPages {
  available: boolean;
  note: string;
  pages: AiPageSpan[];
}

export interface AiPageReview {
  schema: number;
  available: boolean;
  source: string;
  work_dir: string;
  total_pages: number;
  pages: AiPage[];
  summary: Record<string, number>;
  notes: string[];
}

export interface AiVerifyIssue {
  level: "error" | "warning";
  code: string;
  path: string;
  message: string;
}

export interface AiHistoryEdit {
  find: string;
  replace: string;
  reason?: string | null;
  confidence?: number | null;
}

export interface AiHistoryChapter {
  path: string;
  title: string;
  status: string;
  accepted: AiHistoryEdit[];
  rejected: AiHistoryEdit[];
  skipped: number;
}

export interface AiHistoryEntry {
  id: string;
  at: number;
  epub: string;
  output?: string | null;
  model: string;
  provider: string;
  api_url: string;
  preset: string;
  instruction: string;
  temperature: number;
  max_tokens: number;
  accepted: number;
  pending: number;
  rejected: number;
  skipped: number;
  verification?: { errors: number; warnings: number; checked: number; issues: AiVerifyIssue[] } | null;
  decisions: AiHistoryChapter[];
}

/** 渲染前就读好的设置:文件内容 + 清理开关的基线(引擎那侧的口径)。 */
export interface InitialSettings {
  file: SettingsFile;
  baseline: Record<string, boolean>;
  /** 默认目录(由壳给出):输出/中间产物/数据根都是绝对路径,不把 %LOCALAPPDATA% 写进界面 */
  dirs?: DefaultDirs;
}

/** 壳的 `default_dirs` 命令:输出目录、work 目录与数据根。 */
export interface DefaultDirs {
  output: string;
  work: string;
  data: string;
}

export const APP_VERSION = "v0.6.5";
export const MAX_RECENT = 8;

/**
 * 旧版把设置存在 localStorage 里(%LOCALAPPDATA%\com.wandersu.pdf2epub\)。
 * 现在设置与书库都落在 `%LOCALAPPDATA%\pdf2epub\`,下面这些键**只用于一次性迁移**,
 * 迁移成功后即删除 —— 留着它们会让「设置到底存在哪」有两个答案。
 */
export const LEGACY_KEYS = {
  theme: "pdf2epub.dark",
  lang: "pdf2epub.lang",
  backend: "pdf2epub.backend",
  outputDir: "pdf2epub.outputDir",
  cliPath: "pdf2epub.cliPath",
  clean: "pdf2epub.clean",
  strict: "pdf2epub.strict",
  recent: "pdf2epub.recent",
} as const;

/**
 * 内置 EPUB 样式的取值与顺序:必须与引擎 `paths.BUILTIN_STYLES` 一致
 * (显示文案在 i18n 的 settings.cssStyles,按同一顺序排列)。
 */
export const BUILTIN_CSS = ["default", "novel", "academic", "modern"] as const;

//: 清理项开关顺序必须与 CLI 的 cleaner.CLEAN_KEYS 一致
export const CLEAN_KEYS = [
  "page_numbers", "running_heads", "front_matter", "join_lines", "ocr_spaces", "cjk_spaces",
  "dup_headings", "headings", "bold", "images",
] as const;
export type CleanKey = (typeof CLEAN_KEYS)[number];
/**
 * 以 key 为索引存开关,不用 boolean[]:
 * 数组靠下标与 Python 侧对齐,后端**顺序一变**(项数不变)长度校验照样通过,
 * 开关就会静默错位 —— 用户以为关掉了「删除页码」,实际关掉的是「校验图片引用」。
 */
export type CleanOpts = Record<CleanKey, boolean>;

export const CLEAN_DEFAULTS: CleanOpts = {
  page_numbers: true,
  running_heads: true,
  front_matter: true,
  join_lines: true,
  ocr_spaces: true,
  cjk_spaces: true,
  dup_headings: true,
  headings: true,
  bold: false,
  images: true,
};
