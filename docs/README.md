# 文档索引（`docs/`）

面向维护者与评测/验收的文档导航；安装与使用见根目录 [README.zh-CN.md](../README.zh-CN.md) / [README.md](../README.md)，阶段路线图见 [ROADMAP.md](../ROADMAP.md)。

## 架构与工程

| 文档 | 内容 |
| --- | --- |
| [design.md](design.md) | 架构与设计取舍（统一中间格式、页级路由、IR 与可撤销 Patch 清理引擎、三条验收基线） |
| [ci-scenarios.md](ci-scenarios.md) | CI 场景与自动化测试覆盖说明 |
| [windows-install.md](windows-install.md) | Windows 桌面端安装、Pandoc 首启下载与排障说明 |

## 解析质量评测与真机验收（v0.7.x）

| 文档 / 产物 | 内容 |
| --- | --- |
| [evaluation/method.md](evaluation/method.md) | 固定 11 样本评测集（`samples/eval/manifest.json`）与可复现评测脚本用法 |
| [evaluation/baseline-v0.7.md](evaluation/baseline-v0.7.md) | v0.7.x 本地 `pymupdf` 后端对照基线（T2）与已知行为/候选缺陷归类 |
| [evaluation/reader-spotcheck.md](evaluation/reader-spotcheck.md) | **RG1 真机阅读器抽检清单**（双栏、跨页图片、跨页续表、公式/上下标、rag 段碎观感） |
| [evaluation/results-template.csv](evaluation/results-template.csv) | 评测结果记录表模板 |
| [evaluation/results/](evaluation/results/) | 归档的原始评测 JSON / Markdown 结果（含 T2 基线） |

## 界面截图

根目录 `docs/screenshot-*.png` 为桌面端 README 引用的界面截图（暗色/浅色转换页、书库、设置、校对抽屉）。
