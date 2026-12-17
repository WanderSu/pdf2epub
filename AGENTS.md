# AGENTS.md — pdf2epub

Python CLI + Tauri 2/React 19 桌面端：把电子版/扫描版 PDF 和 Markdown 转成 EPUB。当前基线 v0.6.5（ROADMAP.md）。维护者使用说明以中文为主。

## 必读（动手前）

- `ROADMAP.md`：当前阶段、待办、已知行为与限制、开发原则
- `docs/design.md`：架构与取舍（为什么清理规则排序、三条验收基线）
- `CONTRIBUTING.zh-CN.md`：提交与测试约定

## 三条验收基线（不许降低）

1. 图片与公式是硬性验收项：必须在阅读器里能看，命令跑成功不算。
2. “Pandoc 执行成功” ≠ EPUB 合格：产物必须做结构 + 内容两层校验。
3. 正常产物零告警：告警只在真有问题时出现。

## 目录与边界

| 目录 | 内容 | 主要维护者 |
| --- | --- | --- |
| `src/pdf2epub/` | 检测、后端、IR、清理、EPUB、批量、CLI、AI 校对后端 | `pdf-core` |
| `desktop/` | React 19 + TS + Tailwind 4、Tauri 2/Rust、i18n | `pdf-desktop` |
| `tests/`、`scripts/`、`docs/`、`README*` | 测试、评估/验证脚本、文档 | `pdf-qa` |
| `config/`、`installer/`、`.github/` | 默认配置、安装器、CI | `pdf-lead` 把关 |

代码与 docstring 用中文；界面文案必须同时有中英文（`desktop/src/i18n.ts`）。

## 常用命令

```bash
uv sync                                  # 同步 Python 依赖
uv run ebook-converter "book.pdf" -o output
uv run pytest -q                         # Python 测试（离线可跑）
cd desktop && npm install && npm run build && npx vitest run
cd desktop/src-tauri && cargo test       # 需要 Rust + Windows 工具链
```

容器里可能缺少 `uv` / Rust 工具链：跑不了就如实写“未运行 + 原因”，禁止伪造通过。

## 协作约定（多 agent）

- 每个 agent 在自己的 git worktree 工作，分支 `bot/<name>`；不要直接改 `main`。
- 工作树：`/opt/data/workspace/pdf2epub-wt/{lead,core,desktop,qa}`
- 主克隆 `/opt/data/workspace/pdf2epub` 只用于参考与合并。
- 任务板与交接：`/opt/data/workspace/handoff/tasks.md`、`status-<name>.md`
- 只有 `pdf-lead` 合并、改 ROADMAP 状态、改版本号、动 CHANGELOG。
- 不 push 到 GitHub、不 Force push、不改写他人分支。

## 硬规则

- 原文优先：AI/清理不得静默覆盖唯一副本；不确定的修改保留为建议或待人工确认。
- 修改可追溯：保留来源、修改内容、理由、审核结果。
- 失败可恢复：重试/续跑不得造成重复计费或数据丢失。
- 控制复杂度：先验证再集成；新增解析后端必须用固定样本评测，且有明确收益。
- 不破坏现有 CLI、桌面端、IR 与离线测试。

## 当前机会点（ROADMAP 摘录）

- v0.7.x：Marker 等后端评估；多栏阅读顺序；跨页图片；图片/题注关联；跨页表格、合并单元格；公式显示兼容；上下标/特殊字符/字体回退；失败页局部重试（依赖后端能力）。
- v1.0：Windows 安装/升级/卸载验证、UAC 路径、数据迁移；代码签名评估。
- 已知限制不算 bug：见 ROADMAP「已知行为与限制」。
