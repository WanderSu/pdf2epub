# pdf2epub

一个用于将 PDF 和 Markdown 转换为 EPUB 电子书的工具。

支持电子版 PDF、扫描版 PDF、混合 PDF，以及已有的 Markdown 文件。  
可以自动提取文字、调用 OCR、整理 Markdown，并生成适合阅读器使用的 EPUB。

[![Release](https://img.shields.io/github/v/release/WanderSu/pdf2epub?label=release)](https://github.com/WanderSu/pdf2epub/releases)
[![Stars](https://img.shields.io/github/stars/WanderSu/pdf2epub?label=stars)](https://github.com/WanderSu/pdf2epub)
[![Platform](https://img.shields.io/badge/platform-Windows-0078D6)](https://github.com/WanderSu/pdf2epub/releases)
[![CI](https://github.com/WanderSu/pdf2epub/actions/workflows/ci.yml/badge.svg)](https://github.com/WanderSu/pdf2epub/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)

**中文** | [English](README.md)

---

## 目录

- [这是什么？](#这是什么)
- [效果](#效果)
- [主要功能](#主要功能)
- [安装](#安装)
- [使用桌面版](#使用桌面版)
- [命令行](#命令行)
- [OCR 配置](#ocr-配置)
- [输出文件](#输出文件)
- [EPUB 样式](#epub-样式)
- [常见问题](#常见问题)
- [CLI 参数](#cli-参数)
- [已知限制](#已知限制)
- [项目结构](#项目结构)
- [从源码运行](#从源码运行)
- [反馈问题](#反馈问题)

---

## 这是什么？

pdf2epub 是一个面向电子书阅读的 PDF → EPUB 转换工具。

它主要解决这样的问题：

> 手里有一本 PDF，但更希望在 Kindle、KOReader、Apple Books、Calibre 等阅读器中以 EPUB 的形式阅读。

不同类型的 PDF 会采用不同的处理方式：

- **电子版 PDF**：直接从 PDF 提取文字和图片。
- **扫描版 PDF**：使用 OCR 识别文字、图片和公式。
- **混合 PDF**：根据页面情况分别处理文字页和扫描页。
- **Markdown**：可以直接转换为 EPUB，也可以使用 OCR 产生的 Markdown 继续加工。

转换过程中还会处理常见的 PDF/OCR 问题，例如页码、页眉页脚、断行、中文空格和标题层级等。

---

## 效果

### 转换界面

| 浅色模式 | 深色模式 |
| --- | --- |
| ![转换界面](docs/screenshot-convert-light.png) | ![转换界面](docs/screenshot-convert-dark.png) |

队列里每个文件都有独立的工序条（制版 → 检字 → 校勘 → 付印 → 核验）和一条常驻进度线
（失败红、完成绿、跳过蓝、进行中朱砂），收起详情也能看到进度。

### 印前复核

![印前复核](docs/screenshot-review-sheet.png)

文件导入后先出一张复核表：类型、页数、后端和折帖都取自真实的预检计划，需要云端 OCR 的批次
会标出预计页数；确认之后才开始转换。中途取消的文件留在队列里，点「开始制版」可以再跑。

### 设置

![设置界面](docs/screenshot-settings-light.png)

### 书目

![书目界面](docs/screenshot-library-light.png)

桌面端采用「铅字工坊」的界面设计，将转换过程分成几个比较直观的步骤：

- **转换**：添加文件并开始转换
- **书目**：查看已经转换的电子书
- **规范**：设置 OCR、清理、输出和 EPUB 检查等选项

---

## 主要功能

### PDF 自动识别

工具会自动判断 PDF 的类型，并选择合适的处理方式：

- 有正常文字层的 PDF → 本地提取
- 扫描 PDF → OCR
- 文字和扫描页面混合 → 按页面分别处理
- 疑似存在损坏或无效文字层 → 提示用户选择处理方式

不需要每次手动判断一本 PDF 应该使用什么方法。

### OCR

目前支持：

- [MinerU](https://mineru.net/)
- PaddleOCR-VL

OCR 使用云端服务，因此扫描版 PDF 需要相应的 API Token（获取方式见 [OCR 配置](#ocr-配置)）。
使用云端 OCR 时，PDF 的页面图片会发送到所选的 OCR 服务。

对于超过单次任务页数限制的书籍，工具会自动分段处理，并按照原来的顺序合并。

### 脚注

扫描版的脚注（页底注释）来自 OCR 的结构化结果，工具会把正文里的注释标记与脚注对应起来，输出成电子书阅读器里的**原生脚注**：正文里的标记可以点击跳到注释，注释里可以点回正文。

对应关系只在证据充分时才建立：同一页（或紧邻的下一页）、注释标记一致、两边数量吻合。对不上的脚注不会硬猜，而是按原样留在正文里（普通文字），正文标记也保持不动 —— 宁可少链接，也不做错误链接。

### 中断后继续

OCR 任务提交后会保存任务信息。

如果转换过程中：

- 网络中断
- OCR 超时
- 关闭程序
- EPUB 生成失败

重新运行时可以继续使用已经提交的 OCR 任务，而不必重新上传整本书。

已经完成的分段结果也会保存下来。

### Markdown 清理

OCR 或 PDF 提取出来的 Markdown 往往不能直接拿来阅读，因此转换过程中会进行一些整理：

- 删除独立页码
- 删除重复页眉页脚
- 合并跨页断行
- 修正 OCR 产生的异常空格
- 修正中文排版空格
- 删除重复标题
- 修正标题层级
- 可选的粗体识别
- 检查图片引用

这些规则可以分别关闭，以便处理特殊排版的书籍。

### EPUB

最终输出为 EPUB 文件，并包含：

- 目录
- 标题层级
- 图片
- 表格
- 公式
- 脚注
- 代码块
- 内部链接
- EPUB 样式：内置「默认 / 小说 / 学术 / 现代」四套，或自定义 `.css`

同时会对生成的 EPUB 进行基本结构检查。

### 批量转换

可以一次转换多个文件或整个目录。

单个文件转换失败不会影响其他文件，并支持：

- 自动重试
- 跳过已经完成的文件
- 中断后继续
- 检查已有输出文件是否完整

### 转换报告

每次转换都会在 `work/<书名>/report.json` 写一份**质量报告**，书目行里的报告图标可以直接打开：

- 页数、后端、耗时、这次是否复用了已解析结果（没有重新 OCR）；
- 校验结果（失败 / 警告）与逐条问题；
- 清理统计（应用 / 建议 / 失败）与清理层留下的说明；
- 页覆盖（`415 / 417` 这类）与内容对照的统计数字；
- **页级质量**：空白页、纯图片页、短页的数量与空白页页码（空白页达到 3 页或 5% 时
  转换日志与报告里会给出「建议人工复核」的提示）。

报告只写在 `work/` 下，不影响 EPUB；老版本转换的书需要重新转换一次才会有。

### AI 校对（可选）

转换完成的 EPUB 可以在书目页点「AI 优化」，交给大模型做逐章校对：修错别字、OCR 误识、多余的换行与空格。

- 一章一次请求，模型返回「精确替换」列表并附上每条的理由与置信度，而不是重写整章 —— 长书不会因为输出被截断而丢内容。
- 每条修改都能单独接受或拒绝，也可以整章「全部接受 / 全部拒绝」或只重发这一章；还可以只重发一章里的某一页或几页（按 XHTML 页码注释切段），结果带页范围并入本章，其他页的审核决定保持不动。置信度低于 70% 或没给理由的默认停在「待确认」，不会自动改动正文。
- 每条替换必须在原文中唯一命中；写入前重新检查 XHTML 结构，会破坏标签配对的替换直接标为「无法落地」并说明原因。
- 预设与任务级配置：「文字校对 / 排版优化 / 学术文献 / 古籍 / 教材」五个内置预设，也可以把自己的提示词存成预设；本次任务的服务商、接口地址、模型、温度、最大输出都能单独改，不影响全局设置。
- 页面复核：原始 PDF 页与解析文本、IR 块并排对照；空白页、无文字、未归属、短页、疑似乱码都只是提示，不是结论。
- 逐字比对：按原页每一行去解析文本里定位，缺行、疑似错字（位置对得上但字符有差异）、多出文字、表格数量不符都会标出并给出样例；原页没有文字层的扫描页明确标为「无法比对」，不写成「没问题」。
- 写入前做输出完整性验证（mimetype、container/OPF、manifest、spine、XHTML 良构、图片引用），有错误就删掉半成品并把问题定位到具体文件；确认后另存为 `<原名>-AI优化.epub`，原文件不会被覆盖。
- 每次另存都记入历史（配置、审核决定、验证结果），可以在「历史」里恢复成新文件；历史保留最近 50 条，存在本机。产物在 `content.opf` 带 AI 标记，书目列表显示 AI 徽标。

需要自备 OpenAI 兼容接口（OpenAI、DeepSeek、DashScope、智谱、Moonshot、OpenRouter 或自建网关），在「规范 → AI 优化」里填写地址、模型与密钥。密钥保存在本机 `apikey.json`，界面不回显；校对时会把选中章节的内容发送到该服务。

---

## 安装

### Windows 桌面版

如果只是想使用 pdf2epub，推荐直接使用桌面版。目前桌面版只提供 Windows 版本，其他系统可以[从源码运行](#从源码运行)。

前往：

[GitHub Releases](https://github.com/WanderSu/pdf2epub/releases)

**方式一：安装包（推荐）**

下载最新的安装包，例如：

```text
pdf2epub-v0.7.0-win-x64-setup.exe
```

双击即可安装。默认**只为你自己安装**（装到 `%LOCALAPPDATA%\Programs\pdf2epub`，不弹 UAC），
会创建开始菜单快捷方式、并在「设置 → 应用」里登记卸载项；安装目录可以在向导里改。
升级时直接运行新版本的安装包即可，设置、书库与已计费的解析缓存都保留（它们不在安装目录里）。
卸载**不会**删除你的书和数据。

静默安装（脚本/批量部署）：

```powershell
pdf2epub-v0.7.0-win-x64-setup.exe /S /D=C:\Tools\pdf2epub
```

`/D=` 必须是最后一个参数、且路径不加引号。

**方式二：绿色压缩包**

下载 `pdf2epub-v0.7.0-win-x64.zip`，解压后运行：

```text
pdf2epub.exe
```

桌面版已经包含转换所需的 Python 运行环境，不需要另外安装 Python。

注意保持 `pdf2epub.exe`、`cli/`（引擎目录）和 `config/` 在同一个文件夹里，不要把 exe 或 `cli/` 单独挪出去；解压目录的整体结构不要打乱。

### 数据放在哪里

界面设置、书库，以及**会被程序写的东西**（凭证、中间产物、成品、内置 Pandoc）都放在每个
Windows 用户自己的目录里，不在解压目录里：

```text
%LOCALAPPDATA%\pdf2epub\
    settings.json     界面与转换偏好（主题、输出目录、清理开关…）
    library.json      已转换的书目
    apikey.json       云端 OCR / AI 凭证（设置页保存时写这里）
    work\             中间产物；_parts\ 是已计费的云端解析结果，重跑会复用
    output\           转换出的 EPUB（设置页可改到别处）
    pandoc\           程序内一键下载的 Pandoc
```

放在这里的好处是升级不会丢数据：把新版本解压覆盖到同一个文件夹，设置、书库、已付过费的
解析缓存都还在；装到 `Program Files` 这类只读位置也能正常转换。备份或换机时把这个文件夹
复制走即可。

> 旧版本把 `work/`、`output/`、`apikey.json`、`pandoc/` 放在解压目录里。这些位置**仍然
> 有效**：解压目录里已经存在的同名目录/文件会继续沿用，不会被悄悄搬走或清空。
>
> 想统一搬到用户目录（例如把绿色版换成安装包、或以后装到 `Program Files`），在
> 「规范 → 转换器 → 数据位置」点「迁移」：会把 `work/`、`output/`、`pandoc/`、
> `apikey.json` 搬过去，并把书库记录与输出目录里指向旧位置的路径一起改写；
> 目标位置已存在的项不会被覆盖（会列出保留项）。迁移完成后重启应用生效。
> 安装目录不可写（per-machine 安装）时，首次启动会自动做同一件事 —— 可写的绿色版
> 不会被自动改动。

清理开关的默认值来自解压目录里的 `config/config.yaml`：界面上**没动过**的开关跟随它，
动过的那几项以界面为准；「规范」页底部的「恢复默认」会把动过的项交还给它。

### 还需要安装 Pandoc

EPUB 生成使用 Pandoc，因此需要安装 Pandoc。有三种方式：

**方式一：程序内一键下载（推荐）**

第一次添加文件转换时，如果程序检测到没有安装 Pandoc，会弹窗询问是否立即下载。
选择「立即下载」，程序会自动下载（约 43 MB）并装进 `%LOCALAPPDATA%\pdf2epub\pandoc\`，
无需任何手动操作。下载完成后会先校验官方 SHA256 再解压执行，校验不通过会直接丢弃并提示
（不会运行来源不明的 exe）。

**方式二：手动安装**

```powershell
winget install pandoc
```

或从 Pandoc 官网下载安装：

[https://pandoc.org/installing.html](https://pandoc.org/installing.html)

安装完成后需要重新打开 pdf2epub（或者重新开一个终端窗口），Pandoc 才会被程序找到。

**方式三：便携内置**

把 `pandoc.exe` 放进解压目录的 `pandoc/` 文件夹（没有就新建一个），程序会优先使用它，
不依赖系统 PATH——适合把 pdf2epub 整个目录拷到 U 盘随身携带的场景。

### 第一次使用

如果转换的是普通电子版 PDF，只需要安装 Pandoc 即可。

如果需要转换扫描版 PDF，还需要配置 OCR 服务。

可以在桌面端：

```text
03 规范 → OCR 与凭证
```

中填写对应的 Token。

也可以在数据目录（`%LOCALAPPDATA%\pdf2epub\apikey.json`）或程序目录创建：

```text
apikey.json
```

例如：

```json
{
    "MinerU": "你的 MinerU Token",
    "PaddleOCR-VL": "你的 PaddleOCR Token"
}
```

`apikey.json` 不会被提交到 Git。

程序在读取与保存凭证时会自动把这个文件收紧为「仅当前用户可读写」——Windows 去掉继承权限、只留你的账号，Linux / macOS 设为 `600`，不需要手工处理。若确实要在多个系统账号间共享同一份凭证文件，可用环境变量 `PDF2EPUB_APIKEY_PERMS=0` 关掉这个行为。

---

## 使用桌面版

打开 `pdf2epub.exe` 后，将 PDF 或 Markdown 文件拖入转换区域即可。

基本流程：

```text
添加文件
   ↓
检测 PDF 类型
   ↓
选择处理方式
   ↓
提取文字 / OCR
   ↓
整理 Markdown
   ↓
生成 EPUB
   ↓
检查 EPUB
```

转换完成后，EPUB 会出现在设置的输出目录中。需要进一步校对时，切到「书目」页，对某本书点「AI 优化」。

---

## 命令行

如果需要批量处理，或者希望把 pdf2epub 集成到自己的工作流中，可以使用 CLI。

### 安装

需要：

* Python 3.12
* [uv](https://docs.astral.sh/uv/)
* [Pandoc](https://pandoc.org/installing.html) 3.0 或更高版本

```bash
git clone https://github.com/WanderSu/pdf2epub.git
cd pdf2epub
uv sync
```

后续示例使用 `uv run ebook-converter`：它会自动使用项目锁定的 Python 环境，适用于 Windows、macOS 和 Linux。

### 转换 PDF

```bash
uv run ebook-converter "我的书.pdf" -o output
```

程序会自动判断 PDF 类型。

### 批量转换

```bash
uv run ebook-converter samples/pdfs/ -o output
```

### 转换 Markdown

```bash
uv run ebook-converter "我的书.md" -o output
```

Markdown 里引用的图片放在同目录的 `images/` 文件夹中：

```text
我的书.md
images/
```

如果使用 MinerU 等工具提前生成了 Markdown，把输出的 `full.md` 改名为 `书名.md`（图片文件夹保持 `images/`）就可以直接转换。EPUB 的标题取自文件名，所以文件名要改成想要的书名。

### 转换前检查

如果只是想先看看 PDF 会采用什么处理方式，可以使用：

```bash
uv run ebook-converter "我的书.pdf" --dry-run
```

它不会生成 EPUB，也不会提交 OCR 任务。

可以查看：

* PDF 类型
* 页数
* 计划使用的后端
* OCR 分段情况
* 云端 OCR 页数需求

### 指定 OCR 后端

例如使用 MinerU：

```bash
uv run ebook-converter "扫描书.pdf" -o output --backend mineru
```

也可以使用 `--backend paddleocr` 或 `--backend pymupdf`。

默认情况下使用 `--backend auto`，由程序自动判断。

---

## OCR 配置

只有扫描版 PDF 需要 OCR。

### 获取 Token

- **MinerU**：在 [mineru.net](https://mineru.net/) 注册登录后，在控制台创建 API Token。免费额度按天计算，一般的书基本用不完。
- **PaddleOCR-VL**：Token 来自百度 [AI Studio](https://aistudio.baidu.com/)，在该服务页面开通后获取。

两个 Token 只需要填你实际要用的那一个。

### 填写凭证

在项目根目录（桌面版是程序所在目录）创建：

```text
apikey.json
```

内容：

```json
{
    "MinerU": "你的 MinerU Token",
    "PaddleOCR-VL": "你的 PaddleOCR Token"
}
```

也可以使用环境变量：

```text
MINERU_API_TOKEN
PADDLEOCR_TOKEN
```

环境变量优先级高于 `apikey.json`。桌面端也可以直接在「03 规范 → OCR 与凭证」里填写并保存。

### OCR 配额

OCR 是云端服务，通常按照页面消耗额度。

在开始正式转换之前，可以先运行：

```bash
uv run ebook-converter "扫描书.pdf" --dry-run
```

桌面端也会在开始转换前显示预计需要处理的 OCR 页面数量。

预检默认按每天 1000 页的额度判断，超出时会给出提示。

如果不希望失败后自动重试，可以使用 `--retries 0`。

---

## 输出文件

默认情况下，每本书会生成：

```text
output/
└── 书名.epub
```

输出的 EPUB 与源文件同名，只是把扩展名换成 `.epub`。

转换过程中产生的中间文件保存在：

```text
work/
└── 书名/
    ├── book.md
    └── images/
```

如果需要手动修改转换结果，可以直接编辑 `book.md`，然后再次生成 EPUB。

这对于处理特殊排版的书籍比较方便。

日志默认写入 `logs/batch-<时间>.log`。可以按书籍或任务自行归档；删除 `work/` 会使对应任务失去可继续使用的中间结果。

---

## EPUB 样式

随包提供四套样式 —— 默认样式与三套预设：

```text
config/book.css             # 默认 —— 精装书排版
config/styles/novel.css     # 小说：衬线正文、首行缩进、章节留白
config/styles/academic.css  # 论文与教材：无衬线标题、不缩进、段间留白
config/styles/modern.css    # 屏幕阅读：全无衬线、左对齐
```

在「设置 → EPUB 样式」里选一套，或在命令行传 `--css novel`、`--css academic`、`--css modern`；选「自定义 CSS 文件」（或 `--css <路径>`）可以换成你电脑上任意 `.css`。选中的样式表会内嵌进 EPUB，`config/` 里的文件不会被修改。

每套样式都覆盖中文正文、首行缩进、标题、图片、表格、公式、代码块与脚注，都不强制指定文字与背景颜色（一般可以配合阅读器的深色模式），字体和字号也仍可由阅读器覆盖。如果你有自己的阅读习惯，可以修改 `config/book.css`，或用 `--css` 指向自己的文件。

---

## 常见问题

<details>
<summary><b>扫描 PDF 为什么需要 API Token？</b></summary>

扫描 PDF 通常只有页面图片，没有可以直接提取的文字，因此需要 OCR。

目前 pdf2epub 使用 MinerU 或 PaddleOCR-VL 进行云端 OCR。

普通电子版 PDF 使用本地提取时不需要 OCR Token。

</details>

<details>
<summary><b>提示找不到 Pandoc 怎么办？</b></summary>

Pandoc 是生成 EPUB 的必需组件。

最省事的做法是让程序自己装：添加文件时检测不到 Pandoc，程序会弹窗提供「立即下载」，
自动下载约 43 MB 并安装到位，不需要任何手动操作。

手动安装则先确认已经装好（`winget install pandoc`），然后重新打开 pdf2epub，或者重新开一个终端窗口——刚安装的程序不会自动进入已经在运行的程序的运行环境。也可以把 `pandoc.exe` 直接放进解压目录的 `pandoc/` 文件夹，程序会优先使用这份内置副本。

桌面端可以在「03 规范 → 环境检查」里确认是否检测到 Pandoc（显示「内置」标记时说明用的是便携副本）。

检测不到 Pandoc 时，程序会在提取和 OCR 之前就停下来，不会白白消耗 OCR 额度。

</details>

<details>
<summary><b>超过 200 页的书可以转换吗？</b></summary>

可以。

当 OCR 后端存在单次任务页数限制时（MinerU 单任务上限为 200 页），pdf2epub 会自动将 PDF 分成多个部分处理，再按照原顺序合并。

因此不需要手动把一本大书拆成多个 PDF。

</details>

<details>
<summary><b>OCR 跑到一半关闭程序怎么办？</b></summary>

重新运行同一本书即可。

已经提交到云端的 OCR 任务会保存到：

```text
work/书名/.ocr_task.json
```

程序会尝试继续处理之前的任务，而不是重新上传整本书。

已经完成的分段结果也会保存。

</details>

<details>
<summary><b>为什么 PDF 里的文字看起来正常，转换后却出现乱码？</b></summary>

部分 PDF 虽然存在文字层，但文字层本身可能已经损坏，或者只是为了搜索而加入的伪文字层。

pdf2epub 会尝试检测这种情况。

如果确认文字层不可用，可以改用 OCR。

也可以强制使用本地提取（`--backend pymupdf`），但这种情况下结果可能仍然不可读。

</details>

<details>
<summary><b>转换后的文字出现很多断行怎么办？</b></summary>

pdf2epub 默认会尝试合并跨页断行。

如果某本书的排版比较特殊，可以在桌面端的设置中关闭对应清理规则，也可以使用 `--clean-disable join_lines`。反过来，如果 `config.yaml` 里把某项写成了 `false`，单次运行想临时打开它就用 `--clean-enable join_lines`。

诗歌等需要保留分行结构的内容，目前采用启发式规则进行判断，因此特殊排版仍可能需要手动检查。

</details>

<details>
<summary><b>可以保留图片和公式吗？</b></summary>

可以。图片会进入 EPUB。

公式的处理方式取决于转换后端：

* 本地 PDF 提取：部分公式会作为图片保存
* OCR 后端：支持识别 LaTeX，并转换为 EPUB 中的 MathML

如果一本书包含大量数学公式，通常更适合使用支持公式识别的 OCR 后端。

</details>

<details>
<summary><b>转换后的书名和作者不正确怎么办？</b></summary>

如果文件名采用：

```text
书名 - 作者.pdf
```

这种格式（短横线两侧要有空格），程序会自动将其作为 EPUB 的标题和作者。

例如：

```text
三体 - 刘慈欣.pdf
```

会生成：

```text
标题：三体
作者：刘慈欣
```

文件名不像书名时（扫描仪给的 `扫描0001`、`IMG_2043`、`新建 DOC 文档`），会继续往下找：先是 PDF 自带的文档元数据，再是第 1 页上的卷首字段（`作者：` `译者：` `出版社：`），最后是正文第一个大标题（章名与「前言 / 目录」不算）。每一级都可以在 JSON 事件流（`metadata` 事件）里看到来源，书名出问题时不用猜是哪一级给的值。

另有两条固定规矩：**作者位只放作者本人** —— 扉页上的译者不进作者，而是写进 EPUB 的 `dc:contributor`（角色 `trl`），作者名后的「著 / 编著 / 主编」会被去掉；`出版社：` 写进 `dc:publisher`。

</details>

<details>
<summary><b>如何重新转换已经转换过的书？</b></summary>

使用 `--force`：

```bash
uv run ebook-converter "我的书.pdf" -o output --force
```

默认情况下，程序会尽量跳过已经完成的文件。

`--force` 只绕过「已完成」这一关。已经成功、落在 `work/<书名>/_parts/` 里的云端
OCR 结果会被**复用**（那次云端已经计费 —— 一本 400 页的书两秒完成不是 bug，引擎会
发 `reuse` 事件说明）；要真正重新解析就再加 `--no-resume`（会重新上传、重新计费）。
桌面端把同一件事放在书库「重新转换」的印前检查表里：**强制重新解析（忽略缓存）**。

</details>

<details>
<summary><b>如何检查 EPUB 是否完整？</b></summary>

每次转换都会进行基本的 EPUB 检查，包括：

* EPUB 容器
* manifest
* spine
* XHTML
* 目录
* 封面
* 内部链接
* CSS
* 图片引用

检查结果分两级：**致命问题**（结构破损、内容丢失）在任何模式下都会让该文件判失败，
并把失败产物改名移出输出目录（`<名>.epub.failed`，不会被下一次运行当成「已完成」）；**非致命警告**
（孤立图片、空章节、样式未引用等）默认只记录，不阻断转换。

重转（`--force`）时若新一轮**构建成功但校验失败**，上一轮那份能读的成品会被还原回
`output/<名>.epub`（失败产物另存 `.failed`）—— 重转失败的代价不该是「连上一本一起没了」。
上一轮产物本身就是残缺的（打不开）时不还原：它没有保全价值，也不该被放回成功输出位置。

`--strict` 是更严的一档：内容对照的「疑似缩水」（正文/公式/表格/脚注数量减少）也判失败。

```bash
uv run ebook-converter "我的书.pdf" -o output --strict
```

</details>

---

## CLI 参数

完整命令格式：

```text
ebook-converter <文件或目录>... [-o 输出目录] [选项]
```

| 参数 | 说明 |
| --- | --- |
| `--backend {auto,pymupdf,mineru,paddleocr}` | 指定处理后端，默认 `auto` 自动检测 |
| `-o, --output DIR` | EPUB 输出目录，默认 `output/` |
| `--work DIR` | 中间文件目录，默认 `work/` |
| `--retries N` | 单个文件失败后的重试次数，默认 2 |
| `--force` | 忽略「已完成」，强制重新转换 |
| `--clean-disable LIST` | 关闭指定的 Markdown 清理规则（逗号分隔，可重复） |
| `--clean-enable LIST` | 开启指定的 Markdown 清理规则；用于覆盖 `config.yaml` 里写死的 `false`。两边都写同一项时以 `--clean-disable` 为准 |
| `--strict` | 严格模式：内容对照的「疑似缩水」也判失败（默认只警告）。致命校验错误在任何模式下都会判失败 |
| `--lang LANG` | 指定 EPUB 语言（如 `zh-CN`、`en`、`ja`），默认按正文自动判断 |
| `--css NAME\|PATH` | EPUB 样式：内置名（`default` / `novel` / `academic` / `modern`）或自定义 `.css` 的路径；默认用 `config/book.css`。桌面端在「设置 → EPUB 样式」里点选同一套选项 |
| `--dry-run` | 只进行转换前检查，不生成文件 |
| `--json` | 配合 `--dry-run`，以 JSON 输出预检结果 |
| `--json-events` | 以 JSON Lines 输出阶段事件，供桌面端使用 |
| `--dump-ir` | 将 Markdown 切分后的 IR 预览写入 `<work>/<书名>/ir/`，不生成 EPUB |
| `--no-resume` | 重新解析：不复用 `work/` 里已落盘/已提交的云端结果（会重新上传、重新计费） |
| `--log FILE` | 指定日志文件，默认 `logs/batch-<时间>.log` |
| `--no-log` | 不写日志文件 |
| `--verbose, -v` | 输出 DEBUG 日志 |

### 可选的 EPUBCheck 规范检查

自带的校验证明「包自洽、内容没丢」，但不是 EPUB 3 规范检查器。要在每次转换后再跑一次
[EPUBCheck](https://github.com/w3c/epubcheck)（需要 Java 11+）：

```powershell
uv run python scripts/install_epubcheck.py      # 下载到 .tools/epubcheck/（钉 SHA256）
```

`config.yaml` 的 `verify.epubcheck` 控制行为：`auto`（默认，装了就跑、问题只记警告）、
`on`（规范错误判转换失败）、`off`（不跑）。环境变量 `PDF2EPUB_EPUBCHECK` 可临时覆盖。
它抓到过真实问题：目录列表曾被改成 `<ul>` 去编号，EPUBCheck 对每一本产物报
`RSC-005` —— 现在保留 `<ol>`、用 CSS 去编号，产物 0 错误 0 警告。

清理规则包括：

| 规则 | 说明 |
| --- | --- |
| `page_numbers` | 删除独立成行的页码 |
| `running_heads` | 删除跨页重复的页眉页脚 |
| `front_matter` | 删掉卷首的封面/扉页文字（封面已单独渲染为图片），以及**与导航重复的印刷目录** |
| `join_lines` | 合并跨页断行（诗歌等分行结构会尽量保留） |
| `ocr_spaces` | 合并 OCR 拆开的单词 |
| `cjk_spaces` | 修正中文之间的多余空格 |
| `dup_headings` | 删除相邻的重复标题 |
| `headings` | 删除空标题，修正标题层级 |
| `bold` | 按字体把强调文字标为粗体（默认关闭） |
| `images` | 检查图片引用是否存在 |

例如关闭断行合并：

```bash
--clean-disable join_lines
```

关闭多个规则：

```bash
--clean-disable join_lines,cjk_spaces
```

---

## 已知限制

pdf2epub 目前仍然存在一些 PDF 转换本身难以完全解决的问题。

### PDF 提取和原始排版不是一回事

PDF 保存的是页面排版结果，而不是一本结构化电子书。

因此以下内容可能需要人工检查：

* 多栏复杂排版
* 复杂表格
* 特殊标题
* 诗歌
* 复杂脚注
* 跨页内容
* 特殊公式
* 图片中的文字

### 本地 PDF 提取的公式

PyMuPDF4LLM 提取公式时，部分公式会作为图片保存，而不是 LaTeX。

复杂公式的编号也可能与公式本体分开成为不同图片。

如果一本书包含大量公式，可以优先考虑使用 OCR 后端。

### 诗歌和特殊分行

程序会尝试识别诗歌等需要保留换行的内容，但这是基于规则判断的。

特别是较长的诗行、单行诗等特殊情况，仍可能需要手动检查。

另外，本地提取时段落内部的换行会被折成空格，这类分行信息丢了就找不回来，依赖分行的书更适合走 OCR 后端。

### 分段与混合排版

MinerU 分段之后，跨段边界的表格和段落可能被截断。

文字页和扫描页交错的书（混合 PDF）按真实页码合并；扫描区段过多时，程序会合并部分区段以控制云端任务数量，被合并区段内部的页序可能与原文不一致，日志中会给出警告。

### EPUB 检查

内置校验证明「包自洽、内容没丢」，但不是完整的 EPUB 3 规范检查。要在每次转换后再跑一次 [EPUBCheck](https://github.com/w3c/epubcheck)（需要 Java 11+）：

```powershell
uv run python scripts/install_epubcheck.py      # 下载到 .tools/epubcheck/（SHA256 固定）
```

`config.yaml` 的 `verify.epubcheck` 控制它：`auto`（默认 —— 装了就跑，问题记为警告）、`on`（规范错误判转换失败）、`off`（跳过）。单次运行可用 `PDF2EPUB_EPUBCHECK` 覆盖。它抓到过真问题：目录列表曾被从 `<ol>` 改写成 `<ul>` 来去编号，EPUBCheck 对每本产物都报 `RSC-005`；现在列表保持 `<ol>`、用 CSS 去编号 —— 0 错误 0 警告。

### 界面与其他

* 封面渲染失败时，书库中显示的是占位色块。
* 转换队列不跨重启保留（最近打开的文件列表会保留）。

### AI 校对

* 只做逐章文字层面的修正：不重排章节、不改图片与样式。
* 单章超过 512 KB 会被跳过（超出单次上下文），跳过原因写在章节行上。
* 模型给出的替换如果在原文里找不到唯一位置，会被跳过；工作台会写明有几处没匹配上。
* 校对质量取决于所选模型，不同模型的结果差异很明显。

---

## 项目结构

如果你准备参与开发，可以从下面这些目录开始：

```text
src/
└── pdf2epub/       # 引擎包(独立命名空间,避免与 PyPI 同名包互相覆盖)
    ├── backends/       # PDF / OCR 后端
    ├── detector/       # PDF 类型检测
    ├── clean/          # Markdown 清理(IR 引擎:规则 → Patch → 报告)
    ├── ir/             # IR(块 / 对齐 / 往返渲染)
    ├── markdown/       # 清理判定、阈值与脚注
    ├── epub/           # EPUB 生成与检查
    ├── batch.py        # 批处理编排
    ├── artifacts.py    # 产物路径 / 撞名 / 失败收尾
    ├── taskrun.py      # 任务状态 / 重试 / 汇总
    ├── net.py          # 网络下载保护
    ├── cli.py          # CLI
    ├── convert.py      # 转换流程
    └── paths.py        # 路径与配置

config/
├── config.yaml     # 默认配置
├── book.css        # 默认 EPUB 样式
└── styles/         # 内置样式（小说 / 学术 / 现代）

desktop/             # Windows 桌面端
docs/                # 截图、设计与验收资料
samples/             # 入库的 PDF / Markdown 测试样本
scripts/             # 构建、发布、验证与端到端脚本
tests/               # 自动化测试

# 以下目录会在运行或构建时生成
output/              # 转换完成的 EPUB
work/                # 可用于续跑和人工编辑的中间文件
logs/                # 运行日志
dist_release/        # 本地发布包
build_cli/ dist_cli/ # PyInstaller 临时目录和 CLI 成品
```

---

## 从源码运行

### Python / CLI

```bash
uv sync
uv run ebook-converter "我的书.pdf" -o output
```

### 桌面端

桌面端使用：

* Tauri 2
* React 19
* Tailwind CSS 4
* Rust

安装依赖：

```bash
cd desktop
npm install
```

开发模式：

```bash
npm run tauri dev
```

构建：

```bash
npx tauri build --no-bundle
```

构建桌面端需要：

* Node.js ≥ 20
* Rust
* Visual Studio Build Tools
* Windows C++ 开发环境

---

## 开发

运行测试与构建：

```bash
uv run pytest -q                      # Python 测试
cd desktop/src-tauri && cargo test    # Rust 测试
cd desktop && npm run build           # 前端类型检查与构建
```

测试默认完全离线(不调云端)。需要验证真实云端 OCR(会消耗额度)时显式开启：

```bash
PDF2EPUB_LIVE_OCR=1 uv run pytest tests/test_live_ocr_footnotes.py -q
```

项目中的设计思路和一些技术取舍可以参考：

[docs/design.md](https://github.com/WanderSu/pdf2epub/blob/main/docs/design.md)

后续计划、待办状态与版本规划见 [ROADMAP.md](https://github.com/WanderSu/pdf2epub/blob/main/ROADMAP.md)。

> 用完整 URL 而非相对路径：发布包里只带 `README.md`，不带 `docs/`，相对链接在下载包的目录里是断的。

---

## 反馈问题

如果你在转换过程中遇到问题，建议提交 Issue 时尽量提供：

* 操作系统
* pdf2epub 版本
* PDF 类型（电子版 / 扫描版 / 混合）
* 使用的转换后端
* 错误日志
* 出问题的 PDF 类型和排版情况

如果问题涉及具体 PDF，最好同时说明是哪一页出现问题。

---

## License

[MIT](LICENSE) © 2026 WanderSu

本项目仓库不包含任何书籍内容，仅包含程序代码和测试样本。

请确保你拥有所转换书籍的相应使用权。对于受版权保护的内容，请遵守当地法律以及相关服务的使用条款。
