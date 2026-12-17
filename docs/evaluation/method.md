# 解析质量评测方法（固定样本集 · T1 / T2）

> 面向 v0.7.x 解析质量专项与后端对比。**先验证再集成**：任何解析/清理改动、任何新后端，
> 都要在同一组固定样本上跑出可对照的结果，才进入下一轮讨论。
> 本文只定义「怎么测、记什么」；**不判定哪个后端更好**（T3 的事）。

## 1. 样本清单（固定不随评测变动）

清单：`samples/eval/manifest.json`（schema 1）。每项字段：

| 字段 | 含义 |
|---|---|
| `id` | 结果表里的样本标识（稳定，不带路径） |
| `file` | 仓库内相对路径（`samples/` 已入库） |
| `type` | `text` / `scanned` / `hybrid` / `markdown` / `corrupt` |
| `categories` | 覆盖的质量维度（多栏 / 跨页图片 / 复杂表格 / 公式 / 上下标 / 特殊字符 / 脚注 …） |
| `needs_cloud` | 是否必须云端 OCR 才有有意义的结果 |
| `expect` | 期望结果：`success` 或 `failure`（负向对照只有 `corrupt`） |
| `sha256` / `bytes` / `pages` | 样本指纹与规模；**哈希以清单为准** |

当前 11 个样本：

| id | type | 页 | 覆盖维度 | 来源 |
|---|---|---:|---|---|
| `text-book` | text | 3 | 单栏中文、标题、图片、脚注、页码 | 仓库自带 `中文电子书测试.pdf` |
| `two-column` | text | 2 | 多栏阅读顺序 | 仓库自带 `双栏测试.pdf` |
| `formula` | text | 1 | 行内 / 行间 / 多行公式 | 仓库自带 `公式测试.pdf`（xelatex） |
| `scanned-formula` | scanned | 1 | 扫描版 + 公式（需云端） | 仓库自带 |
| `scanned-book` | scanned | 3 | 扫描版（需云端） | 仓库自带 |
| `hybrid` | hybrid | 3 | 文字页 + 扫描页页级路由（需云端） | 仓库自带 `混合型测试.pdf` |
| `corrupt` | corrupt | – | 负向对照，应失败且不产出 EPUB | 仓库自带 `损坏文件.pdf` |
| `markdown` | markdown | – | 已 OCR 的 Markdown，不重新 OCR | 仓库自带 `samples/book_test.md` |
| `cross-page-image` | text | 2 | **跨页图片**（上下两半分处两页）+ 跨页题注 | `scripts/make_eval_samples.py` 合成 |
| `complex-table` | text | 2 | **复杂表格**：合并表头单元格 + 跨页续表 | 同上 |
| `special-chars` | text | 1 | **上下标**（真实排版与 Unicode）、希腊字母、数学符号、拉丁扩展、生僻汉字 | 同上 |

重建合成样本（仅当需要修改样本时）：

```bash
uv run python scripts/make_eval_samples.py         # 生成 3 个合成 PDF
uv run python scripts/eval_samples.py --update-manifest   # 重算 sha256/bytes/pages
```

合成 PDF 固定元数据并 `no_new_id=True`，同一 PyMuPDF 版本重建字节一致（已实测两次
生成 SHA256 相同）。若升级 PyMuPDF 后字节变了，脚本会把该样本标为
`spec_mismatch` 并**跳过**，需人工确认后 `--update-manifest`，不会拿改过的样本静默跑分。

## 2. 运行评测

```bash
# 列出清单
uv run python scripts/eval_samples.py --list

# 本地后端（离线可跑；扫描/混合样本的语义结果不具代表性，仅作对照）
uv run python scripts/eval_samples.py --backends pymupdf --label baseline

# 云端后端（有凭证时才真正发请求；无凭证自动 skipped + 原因）
uv run python scripts/eval_samples.py --backends mineru,paddleocr --only scanned-book,hybrid

# 只跑某几个样本（逗号分隔 id）
uv run python scripts/eval_samples.py --only two-column,complex-table,special-chars
```

- 结果写入 `docs/evaluation/results/eval-<backends>-<UTC时间>[-label].json` 与同名 `.md`
  （每次评测落一份，不覆盖旧结果）。`--out-dir` 可改落点。
- 每个样本在独立临时目录里跑（输出与 `work/` 分开），跑完即删，不污染仓库。
- 单样本超时 `--timeout`（默认 600s）；超时记 `status=timeout`。
- 退出码：全部样本与 `expect` 一致返回 0；有 `matches_expect=false` 返回 1。
- `--carry-human <上一轮.json>`：把上一轮已填的人工抽检结论按 `(sample_id, backend)`
  带入本轮，方便连续迭代不丢审核记录。

### 云端后端的「未跑」规则

- 凭证读取与引擎一致：环境变量 `MINERU_API_TOKEN` / `PADDLEOCR_TOKEN` 或项目根
  `apikey.json`（只检查是否存在非空值，**不打印、不落盘**）。
- 无凭证时：该样本写 `status=skipped`、`skip_reason="缺少 … 凭证(…)"`，**不发起网络请求**。
- `--backend auto` 遇到 `needs_cloud` 样本时，没有任何云端凭证同样 skipped。
- 任何情况下不得把 skipped 写成 done，也不得编造数字。

## 3. 每个样本记录什么

JSON 中每个 `(sample_id, backend)` 一条，Markdown 表每次评测每行一条：

| 列 | JSON 字段 | 说明 |
|---|---|---|
| sample | `sample_id` | 样本 id |
| type | `type` | 样本类别 |
| backend | `backend` | 本次运行的后端（`pymupdf` / `mineru` / `paddleocr` / `auto`） |
| status | `status` | `done` / `failed` / `skipped` / `timeout` |
| dur(s) | `duration_s` | 子进程墙钟，**含 Python 启动/导入**（本容器约 15s，见 §5） |
| pipe(s) | `report.seconds` | 引擎 `work/report.json` 记录的转换耗时（不含进程启动） |
| rss(MB) | `maxrss_mb` | 子进程（含其子进程）峰值 RSS |
| md chars | `metrics.md_chars` | `book.md` 去空白后的字符数（移除围栏代码块与页码注释） |
| img md/epub | `metrics.md_images` / `epub_images` | 源 Markdown 图片引用数 / EPUB 内图片条目数（含封面） |
| tables | `metrics.md_tables` | Markdown 表格数（按表头分隔行计） |
| math | `metrics.md_math_display` / `epub_math` | 行间公式数 / EPUB 内 MathML 数量 |
| footnotes | `metrics.md_footnotes` | Markdown 脚注定义数（`[^x]:`） |
| verify E/W | `metrics.verify_errors/warnings` | 结构校验（`epub/verify.py`）失败/警告数 |
| content E/W | `metrics.content_errors/warnings` | 内容对照（`epub/content.py`）失败/警告数 |
| 人工抽检 | `human.verdict` / `human.notes` | `unreviewed（无界面环境）` / `unreviewed` / `pass` / `issues` + 文字依据 |

JSON 还保留：`sha256_expected/actual/hash_match`、`expect`、`matches_expect`、`exit_code`、
`command`、`cpu_s`、`report`（backend / pdf_type / pages / cached / coverage / clean 统计）、
`metrics.issue_codes`（去重后的校验问题码）、失败时 `log_tail`。

### 计数口径说明

- `md_chars` 是近似正文规模（含表格竖线等 Markdown 语法字符），用于**前后对比**，不是精确字数。
- `md_images` 同时数 `![](...)` 与 `<img src=...>`；`epub_images` 含封面图，因此
  `md_images + 1` 与 `epub_images` 接近属正常，不直接判为缺陷。
- `md_tables` 按表头分隔行（`| --- |`）计；跨页续表若被拆成两个表格会显示 2（T7 的观察点）。
- 公式：本地 PyMuPDF 路径的行间公式会落成图片，所以 `epub_math` 为 0 不一定是丢公式；
  需结合 `epub_images` 与人工抽检判断（见 ROADMAP 已知行为）。
- 扫描书在本地 `pymupdf` 后端下的计数只代表「没有云端 OCR 时的基线」，不能当成识别质量结论。
- 负向样本（`corrupt`）期望 `failed`；`matches_expect=true` 才表示「按预期失败」。

## 4. 人工抽检（必须做，不能只看计数）

三条验收基线要求：**图片与公式要真的在阅读器里能看**、Pandoc 成功 ≠ 合格、正常产物零告警。
计数只能发现断崖式丢失；以下项必须人工在阅读器（至少一个，T8 再扩多阅读器）里确认：

1. 图片可见（含跨页图的上/下半是否都在、题注是否变正文）；
2. 公式可读（MathML 是否渲染，或降级为可读图片 / 有提示）；
3. 上下标与特殊字符未变方块/乱码/丢字；
4. 表格结构与阅读顺序（多栏、续表）；
5. 脚注位置与回链。

抽检后在结果 JSON 里改 `human.verdict` / `human.notes`（或在下一次运行用 `--carry-human`），
再重新生成 Markdown 表；**未抽检就保持 `unreviewed`**，不得写 `pass`。

结果模板见 `docs/evaluation/results-template.csv`（列与上表一致）；真机阅读器抽检清单见
`docs/evaluation/reader-spotcheck.md`。

### 无界面环境与基线封板口径（lead 已定）

- 评测容器无图形界面、无 EPUB 阅读器，无法真正肉眼验收。`--no-ui` 运行时
  `human.verdict` 统一记 `unreviewed（无界面环境）`，notes 指向 RG1；**永远不许写 `pass`**，
  不得用解包 / 校验计数冒充「在阅读器里看过」。
- **T2 基线封板条件**：计数 + 双层校验达标（`verify` / `content` 均 0/0）+ `matches_expect`。
  它只是 T3/T4 后续改动的对照参照，**不是**阅读器验收，也不代表「全部质量已验收」。
- **硬基线另有 gate**：图片 / 公式必须在阅读器里能看，是 v0.7.x 每轮宣称「有效」与发布前
  必须通过的真机 gate（任务 RG1，执行者=用户真机，清单 `reader-spotcheck.md`）。RG1 不阻塞
  T3/T4 开工，但没有它，任何「改好了」都不算数。

## 5. 可复现性与环境备注

- 记录环境：Python 版本、平台、pandoc 版本、git commit、命令模板、时间（UTC）。
- `dur(s)` 含子进程启动：本容器导入 `pdf2epub.cli` 约 13–15s（PyMuPDF layout 加载慢），
  所以短任务的 `dur` 与 `pipe(s)` 差距大是正常的。**比较后端速度以 `pipe(s)` 为主**，
  `dur` 只用于看整体墙钟；两者都不同机器不可直接横比。
- 样本哈希固定，结果表结构固定；同一环境重跑只允许时间/耗时类字段变化。
- 依赖不变：只用标准库 + 项目已装依赖（PyMuPDF / pandoc）。不新增包、不改版本号。
- 已知限制：本评测不替代 `tests/` 的回归测试，也不做多阅读器显示验证（属 T8）；T1 只搭架子，
  T2 产出基线对照数据，T3 才做后端优劣结论。
