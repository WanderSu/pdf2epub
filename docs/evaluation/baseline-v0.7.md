# v0.7.x 基线评测（本地 pymupdf 后端） — T2

> 对应 `docs/evaluation/method.md`。样本清单 `samples/eval/manifest.json`（T1，已合并）。
> 原始结果：`docs/evaluation/results/eval-pymupdf-20261217T045007Z-baseline.json` / `.md`。
> 人工抽检列统一记 `unreviewed（无界面环境）`（无界面容器，未在阅读器中抽检）；
> 按 lead 口径封板 = 计数 + 双层校验达标 + `matches_expect`，真机阅读器验收见 RG1 /
> `docs/evaluation/reader-spotcheck.md`。

## 运行信息

- 命令：`uv run python scripts/eval_samples.py --backends pymupdf --label baseline`
  （运行前需 `export PATH="/opt/data/.local/pandoc/usr/bin:$PATH"`，见 method.md 环境备注）
- 时间（UTC）：2026-12-17 04:50:07 → 04:55:01
- 环境：Python 3.12.16 · pandoc 3.14 · commit `eca0b33`（main，含 T1）
- 后端：仅本地 `pymupdf`；MinerU / PaddleOCR-VL **未跑**（容器内无凭证）——本表不代表云端 OCR 质量。

## 结果表

| sample | type | status | dur(s) | pipe(s) | rss(MB) | md chars | img md/epub | tables | math md/epub | footnotes | verify E/W | content E/W |
| --- | --- | --- | ---: | ---: | ---: | ---: | --- | ---: | --- | ---: | --- | --- |
| text-book | text | done | 43.04 | 16.63 | 352.4 | 629 | 2/3 | 0 | 0/0 | 0 | 0/0 | 0/0 |
| two-column | text | done | 30.49 | 9.13 | 355.0 | 417 | 0/1 | 0 | 0/0 | 0 | 0/0 | 0/0 |
| formula | text | done | 25.44 | 5.2 | 265.6 | 366 | 4/5 | 0 | 0/0 | 0 | 0/0 | 0/0 |
| scanned-formula | scanned | done | 27.68 | 6.49 | 279.3 | 0 | 0/1 | 0 | 0/0 | 0 | 0/1 (empty_chapters) | 0/0 |
| scanned-book | scanned | done | 33.04 | 12.73 | 381.6 | 0 | 0/1 | 0 | 0/0 | 0 | 0/1 (empty_chapters) | 0/0 |
| hybrid | hybrid | done | 28.69 | 10.56 | 364.3 | 416 | 2/3 | 0 | 0/0 | 0 | 0/0 | 0/0 |
| corrupt | corrupt | failed | 21.68 | – | 180.4 | 0 | – | – | – | – | – | – |
| markdown | markdown | done | 16.80 | 1.13 | 180.9 | 1106 | 2/2 | 1 | 2/4 | 2 | 0/0 | 0/0 |
| cross-page-image | text | done | 21.03 | 5.28 | 363.0 | 213 | 1/2 | 0 | 0/0 | 0 | 0/0 | 0/0 |
| complex-table | text | done | 23.21 | 8.16 | 379.8 | 304 | 0/1 | 2 | 0/0 | 0 | 0/0 | 0/0 |
| special-chars | text | done | 20.41 | 6.72 | 275.4 | 537 | 0/1 | 0 | 0/0 | 0 | 0/0 | 0/0 |

- `corrupt` 期望失败，`matches_expect=true`；其余与 `expect` 一致。
- `epub_images` 含封面（`cover` 计入），故 `md_images + 1` 与 `epub_images` 接近属正常口径，不是缺陷。
- `dur(s)` 含子进程启动/导入（容器内约 15s）；比较后端速度看 `pipe(s)`。

## 基线解读（哪些是已知行为 / 哪些是候选缺陷）

### 已知行为（ROADMAP「已知行为与限制」/ design.md，不作为新 bug）

1. **本地路径公式落成图片**：`formula` 的 `md_math_display=0`、`epub_math=0` 但 `md_images=4`、`epub_images=5`（含封面）——PyMuPDF4LLM 把行间公式渲染为 PNG，公式数的语义要看图片与人工抽检；公式多的书走云端后端（design §6、ROADMAP 已知限制）。
2. **扫描书在本地后端无文字层**：`scanned-formula` / `scanned-book` `md_chars=0`、`verify 0/1 (empty_chapters)`——本地 PyMuPDF 不 OCR；云端 MinerU / PaddleOCR-VL **未跑（无凭证）**，这两行只代表「没有云端 OCR 时的基线」，不能当成识别质量结论。
3. **混合型只覆盖文字页**：`hybrid` 的 416 字符来自前 2 页文字层，第 3 页扫描图未解析（需云端），与页级路由设计一致。
4. **文本层脚注未成为 Markdown 脚注 —— 路径不覆盖，不是缺陷**：`text-book` 的 `footnotes=0`、`epub_footnote_refs=0`。脚注引擎 `markdown/footnotes.reconstruct_footnotes` **只在云端后端（MinerU / PaddleOCR）调用**，依赖结构化结果里的 `page_footnote` 块与圈码配对；`pymupdf` 路径（PyMuPDF4LLM 纯文字层 → Markdown）不产出这种块、也从未调用该引擎。**不要记成「引擎坏了」**。
   - **边界（归 T8，不混入脚注这条）**：`reconstruct_footnotes` 的 `REF_RE` 只认圈码 `①②③`，不认 `[1]`/`[2]` 方括号编号；而 `text-book` 样本用的正是 `[1]` 式编号 —— 即使走云端后端也不会转换。这是引擎 marker 覆盖面缺口，交 T8「特殊字符 / 标记」范围评估。
5. **`epub_images` 含封面**（口径见上）。

### 候选缺陷 / 第二波失败样本与后续进展

> 下表记录的是 T2 基线封板时发现的候选缺陷（历史基线数字保持不变）；后续已在 PR #44（`7514754`）修复的条目在行末注明状态，真机观感仍以 RG1 为准。

6. **`cross-page-image`：第 1 页整张图在 `book.md` 丢失**（`md_images=1`，PDF 两页各 1 张图；`epub_images=2` 含封面）。→ 归 T5「跨页图片」（**已修复并合入 main / PR #44**，两半图均保留）。
7. **`complex-table`：跨页续表被拆成 2 个独立表格**（`md_tables=2`，第 2 页「表 1(续)」未与表 1 连续）。→ 归 T7「复杂表格」（**已修复并合入 main / PR #44**，通过 3 条可撤销 Patch 合为 1 张表）。
8. **`special-chars`：真实排版上下标 `<sup>` 判定错位**（`H2<sup>O、CO</sup> …`，把相邻正文一起包进上标）；Unicode 上下标 / 希腊字母 / 数学符号 / 生僻汉字完整保留。→ 归 T8「上下标 / 特殊字符」（**已修复**：本地 PDF 后端按原始 span 的字号与基线重建 `<sub>/<sup>`；脚注引擎同时支持单编号 `[1]`，多编号 `[2,3]` 因无法可靠判定对应项仍保留原文；真机观感以 RG1 为准）。同一范围的副作用：重建后源侧 `<sub>/<sup>` 标签变多，内容校验把透传标签算进正文字符而误报 `content_text_less`，已改为与生成侧同一白名单判据剥掉透传标签。
9. 补充：`two-column` 在 T2 基线里虽为 `done / verify 0/0`，但 T4 复现确认存在「行主序交替 + 同高行并块致残」，归 T4「多栏阅读顺序」（**已修复并合入 main / PR #44**）。

## 人工抽检状态（按 lead 口径）

- 全部 11 行 `human.verdict = unreviewed（无界面环境）`，notes 指向 RG1；**不写 `pass`**。
- 基线封板条件（lead 已定）：计数 + 双层校验达标（`verify` / `content` 均 0/0）+ `matches_expect`；
  该基线只作 T3/T4 的对照参照，**不是** EPUB 阅读器验收。
- 硬基线「图片与公式必须在阅读器里能看」另设真机 gate **RG1**（执行者=用户真机，清单
  `docs/evaluation/reader-spotcheck.md`）：不阻塞 T3/T4，但 v0.7.x 每轮宣称「有效」与发布前
  必须通过；未过 RG1 的「改好了」不算数。
