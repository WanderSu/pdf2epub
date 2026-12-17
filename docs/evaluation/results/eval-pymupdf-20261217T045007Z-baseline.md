# 评测结果 — backend=pymupdf

- 运行时间(UTC): 2026-12-17T04:50:07+00:00 → 2026-12-17T04:55:01+00:00
- 命令模板: `uv run python scripts/eval_samples.py --backends pymupdf --label baseline`
- 环境: Python 3.12.16 · pandoc pandoc 3.14 · commit eca0b33

| sample | type | backend | status | dur(s) | pipe(s) | rss(MB) | md chars | img md/epub | tables | math | footnotes | verify E/W | content E/W | 人工抽检 | 备注 |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | --- | --- | --- | --- |
| text-book | text | pymupdf | done | 43.04 | 16.63 | 352.4 | 629 | 2/3 | 0 | 0/0 | 0 | 0/0 | 0/0 | unreviewed（无界面环境）: 无界面容器,未在 EPUB 阅读器中抽检;真机抽检见 RG1 / docs/evaluation/reader-spotcheck.md |  |
| two-column | text | pymupdf | done | 30.487 | 9.13 | 355.0 | 417 | 0/1 | 0 | 0/0 | 0 | 0/0 | 0/0 | unreviewed（无界面环境）: 无界面容器,未在 EPUB 阅读器中抽检;真机抽检见 RG1 / docs/evaluation/reader-spotcheck.md |  |
| formula | text | pymupdf | done | 25.435 | 5.2 | 265.6 | 366 | 4/5 | 0 | 0/0 | 0 | 0/0 | 0/0 | unreviewed（无界面环境）: 无界面容器,未在 EPUB 阅读器中抽检;真机抽检见 RG1 / docs/evaluation/reader-spotcheck.md |  |
| scanned-formula | scanned | pymupdf | done | 27.68 | 6.49 | 279.3 | 0 | 0/1 | 0 | 0/0 | 0 | 0/1 | 0/0 | unreviewed（无界面环境）: 无界面容器,未在 EPUB 阅读器中抽检;真机抽检见 RG1 / docs/evaluation/reader-spotcheck.md | empty_chapters |
| scanned-book | scanned | pymupdf | done | 33.038 | 12.73 | 381.6 | 0 | 0/1 | 0 | 0/0 | 0 | 0/1 | 0/0 | unreviewed（无界面环境）: 无界面容器,未在 EPUB 阅读器中抽检;真机抽检见 RG1 / docs/evaluation/reader-spotcheck.md | empty_chapters |
| hybrid | hybrid | pymupdf | done | 28.69 | 10.56 | 364.3 | 416 | 2/3 | 0 | 0/0 | 0 | 0/0 | 0/0 | unreviewed（无界面环境）: 无界面容器,未在 EPUB 阅读器中抽检;真机抽检见 RG1 / docs/evaluation/reader-spotcheck.md |  |
| corrupt | corrupt | pymupdf | failed | 21.683 | - | 180.4 | 0 | 0 | 0 | 0 | 0 | - | - | unreviewed（无界面环境）: 无界面容器,未在 EPUB 阅读器中抽检;真机抽检见 RG1 / docs/evaluation/reader-spotcheck.md |  |
| markdown | markdown | pymupdf | done | 16.797 | 1.13 | 180.9 | 1106 | 2/2 | 1 | 2/4 | 2 | 0/0 | 0/0 | unreviewed（无界面环境）: 无界面容器,未在 EPUB 阅读器中抽检;真机抽检见 RG1 / docs/evaluation/reader-spotcheck.md |  |
| cross-page-image | text | pymupdf | done | 21.027 | 5.28 | 363.0 | 213 | 1/2 | 0 | 0/0 | 0 | 0/0 | 0/0 | unreviewed（无界面环境）: 无界面容器,未在 EPUB 阅读器中抽检;真机抽检见 RG1 / docs/evaluation/reader-spotcheck.md |  |
| complex-table | text | pymupdf | done | 23.206 | 8.16 | 379.8 | 304 | 0/1 | 2 | 0/0 | 0 | 0/0 | 0/0 | unreviewed（无界面环境）: 无界面容器,未在 EPUB 阅读器中抽检;真机抽检见 RG1 / docs/evaluation/reader-spotcheck.md |  |
| special-chars | text | pymupdf | done | 20.407 | 6.72 | 275.4 | 537 | 0/1 | 0 | 0/0 | 0 | 0/0 | 0/0 | unreviewed（无界面环境）: 无界面容器,未在 EPUB 阅读器中抽检;真机抽检见 RG1 / docs/evaluation/reader-spotcheck.md |  |

> 人工抽检列默认 `unreviewed`;抽检后填 `pass` / `issues` 并在 notes 写依据(`--no-ui` 运行时统一记 `unreviewed（无界面环境）`,不得冒充阅读器验收)。
> `dur(s)` 是子进程墙钟(含 Python 启动/导入,容器内约 15s,见 method.md);`pipe(s)` 取自 `report.json` 的转换耗时。
> 计数口径见 `docs/evaluation/method.md`;`-` 表示该层未产出/未运行。
