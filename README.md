# pdf2epub

A tool that converts PDF and Markdown files into EPUB ebooks.

It handles digital PDFs, scanned PDFs, mixed PDFs, and existing Markdown files. Text extraction, OCR, Markdown cleanup and EPUB generation are handled for you, so the result reads properly on Kindle, KOReader, Apple Books, Calibre and similar readers.

[![Release](https://img.shields.io/github/v/release/WanderSu/pdf2epub?label=release)](https://github.com/WanderSu/pdf2epub/releases)
[![Stars](https://img.shields.io/github/stars/WanderSu/pdf2epub?label=stars)](https://github.com/WanderSu/pdf2epub)
[![Platform](https://img.shields.io/badge/platform-Windows-0078D6)](https://github.com/WanderSu/pdf2epub/releases)
[![CI](https://github.com/WanderSu/pdf2epub/actions/workflows/ci.yml/badge.svg)](https://github.com/WanderSu/pdf2epub/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)

[中文](README.zh-CN.md) | **English**

---

## Contents

- [What it does](#what-it-does)
- [Screenshots](#screenshots)
- [Features](#features)
- [Installation](#installation)
- [Using the desktop app](#using-the-desktop-app)
- [Command line](#command-line)
- [OCR setup](#ocr-setup)
- [Output](#output)
- [EPUB styling](#epub-styling)
- [FAQ](#faq)
- [CLI options](#cli-options)
- [Known limitations](#known-limitations)
- [Project layout](#project-layout)
- [Running from source](#running-from-source)
- [Reporting issues](#reporting-issues)

---

## What it does

pdf2epub converts a PDF into an EPUB for reading.

It is mainly meant for this situation:

> You have a PDF, but you would rather read it as an EPUB on Kindle, KOReader, Apple Books, Calibre or another reader.

Different kinds of PDF are handled differently:

- **Digital PDF**: text and images are extracted directly from the file.
- **Scanned PDF**: text, figures and formulas are recognised with OCR.
- **Mixed PDF**: text pages and scanned pages are routed separately, page by page.
- **Markdown**: converted to EPUB as is, or used as the starting point after OCR.

Along the way it also deals with the usual PDF and OCR problems: page numbers, running heads, broken lines, spacing in Chinese text, heading levels and so on.

---

## Screenshots

### Convert

| Light | Dark |
| --- | --- |
| ![convert, light theme](docs/screenshot-convert-light.png) | ![convert, dark theme](docs/screenshot-convert-dark.png) |

Each file in the queue gets its own stage strip (detect → extract → clean → build → verify)
and a persistent progress line (failed = red, done = green, skipped = blue, running = cinnabar),
visible even when the row details are collapsed.

### Preflight check

![preflight check](docs/screenshot-review-sheet.png)

Importing files opens a review sheet first: type, page count, backend and signature count come
straight from the real preflight plan, and batches that need cloud OCR show the estimated page
count. Conversion starts only after you confirm; cancelling leaves the files queued, and START
runs them later.

### Settings

![settings](docs/screenshot-settings-light.png)

### Library

![library](docs/screenshot-library-light.png)

The desktop app uses a letterpress-inspired layout and splits the work into three workspaces:

- **Convert**: add files and start converting
- **Library**: browse the ebooks you have already produced
- **Settings**: OCR, cleanup, output and EPUB checks

---

## Features

### Automatic PDF detection

The tool decides what kind of PDF it is looking at and picks the right path:

- PDF with a usable text layer → local extraction
- Scanned PDF → OCR
- Text pages mixed with scanned pages → handled page by page
- Damaged or fake text layer → asks you how to proceed

You do not have to work out the right method for each book yourself.

### OCR

Supported services:

- [MinerU](https://mineru.net/)
- PaddleOCR-VL

OCR runs in the cloud, so scanned PDFs need an API token (see [OCR setup](#ocr-setup)).
When cloud OCR is used, the page images of your PDF are sent to the service you selected.

Books longer than a single cloud task are split automatically and merged back in the original order.

### Footnotes

Footnotes in scanned books (notes printed at the bottom of a page) come from the OCR structured result. The tool links a marker in the body text to its note and writes real **native EPUB footnotes**: the marker jumps to the note, and the note links back to the text.

A link is only created when the evidence is solid: same page (or the page right after), matching marker, and matching counts on both sides. A footnote that cannot be confirmed is left in place as plain text and the body marker stays untouched — better a missing link than a wrong one.

### Resuming after an interruption

Submitted OCR tasks are recorded.

If a conversion is interrupted by a network failure, an OCR timeout, a closed window or a failed EPUB build, running it again continues from the submitted task instead of uploading the whole book a second time.

Finished parts are kept as well.

### Markdown cleanup

Markdown produced by OCR or by PDF extraction usually is not pleasant to read as is, so the conversion cleans it up:

- remove standalone page numbers
- remove repeated running heads
- join lines broken across pages
- fix odd spaces introduced by OCR
- fix spacing in Chinese text
- drop duplicate headings
- repair heading levels
- optional bold detection
- check image references

Each rule can be turned off for books with unusual typography.

### EPUB

The final output is an EPUB containing:

- table of contents
- heading hierarchy
- images
- tables
- formulas
- footnotes
- code blocks
- internal links
- EPUB stylesheet: built-in Default / Novel / Academic / Modern presets, or your own `.css`

The result is also checked for basic structural problems.

### Batch conversion

Several files, or a whole directory, can be converted at once.

One failing file does not affect the others, and the batch supports:

- automatic retries
- skipping files that are already done
- resuming after an interruption
- checking whether an existing output file is complete

### Conversion report

Every conversion writes a quality report to `work/<book>/report.json`, and the report icon on a
library row opens it:

- pages, backend, elapsed time, and whether this run reused an already-parsed result (no OCR);
- verification result (errors / warnings) with the individual issues;
- clean-up statistics (applied / suggested / failed) plus any notes the clean-up layer left;
- page coverage (e.g. `415 / 417`) and the content-comparison numbers;
- **page-level quality**: how many pages are blank, image-only or very short, plus the
  blank page numbers (a `needs a manual look` hint is logged and reported once blank pages
  reach 3 or 5% of the book).

The report lives under `work/` only and never affects the EPUB; books converted by older versions
need one re-conversion to get it.

### AI proofreading (optional)

Any finished EPUB can be proofread from the Library screen with "AI OPTIMIZE": a model fixes typos, OCR mistakes and spurious line breaks, chapter by chapter.

- One request per chapter, and the model answers with a list of exact replacements, each carrying a reason and a confidence score, instead of rewriting the chapter — a long book cannot lose content to a truncated answer.
- Every edit can be accepted or rejected on its own, accepted/rejected in bulk per chapter, or the chapter can be re-asked; you can also re-ask only one page or a page range within a chapter (split by the XHTML page markers), and the new edits are merged with their page scope while decisions on other pages stay untouched. Anything below 70% confidence or without a reason stays pending and is never applied automatically.
- Every replacement must match the source exactly once; the chapter is re-checked as XML before writing, and a replacement that unbalances tags is marked "not applied" with the reason.
- Presets and per-task config: five built-in presets (proofreading, typography, academic, classics, textbooks) plus your own saved prompts; endpoint, model, temperature and max output can be changed for one run without touching global settings.
- Page review: the original PDF page next to the extracted text and IR blocks; blank, no-text, unattributed, short-page and garbled-text flags are hints, not verdicts.
- Character-level diff: each line of the PDF text layer is located in the extracted text; missing lines, suspected typos (same position, different characters), extra lines and table-count mismatches are reported with samples. Pages without a PDF text layer are marked as not comparable instead of being called clean.
- Before writing, the package is verified (mimetype, container/OPF, manifest, spine, well-formed XHTML, image references); on any error the partial output is deleted and the problem is reported with its file. Confirming saves a new `<name>-AI优化.epub`; the original is never overwritten.
- Every save lands in the history (config, decisions, verification) and can be restored as a new file; the last 50 entries are kept locally. The output carries an AI marker in `content.opf` and the library shows an AI badge.

You need an OpenAI-compatible endpoint (OpenAI, DeepSeek, DashScope, Zhipu, Moonshot, OpenRouter or your own gateway); set URL, model and key under Settings → AI optimization. The key stays in the local `apikey.json` and is never shown back; the chapters being proofread are sent to that service.

---

## Installation

### Windows desktop app

If you just want to use pdf2epub, the desktop app is the recommended way. It is Windows only; on other systems you can [run from source](#running-from-source).

Go to:

[GitHub Releases](https://github.com/WanderSu/pdf2epub/releases)

**Option 1: installer (recommended)**

Download the latest installer, for example:

```text
pdf2epub-v0.7.0-win-x64-setup.exe
```

Run it. By default it installs **for the current user only** (into
`%LOCALAPPDATA%\Programs\pdf2epub`, no UAC prompt), adds a Start Menu shortcut and an entry
in Settings → Apps (with an uninstaller); the directory can be changed in the wizard.
Upgrading is just running the newer installer — settings, library and paid parse caches are kept
(they do not live in the install directory), and uninstalling never deletes your books or data.

Silent install (for scripts / mass deployment):

```powershell
pdf2epub-v0.7.0-win-x64-setup.exe /S /D=C:\Tools\pdf2epub
```

`/D=` must come last, and the path must not be quoted.

**Option 2: portable zip**

Download `pdf2epub-v0.7.0-win-x64.zip`, unzip it and run:

```text
pdf2epub.exe
```

The desktop build bundles the Python runtime it needs, so no separate Python installation is required.

Keep `pdf2epub.exe`, `cli/` (the engine directory) and `config/` in the same folder — do not move the exe out on its own.

### Where your data lives

UI settings, the book library, and everything the app **writes** (credentials, intermediate files,
finished EPUBs, bundled Pandoc) live in the per-user data folder, not in the unzipped directory:

```text
%LOCALAPPDATA%\pdf2epub\
    settings.json     UI and conversion preferences (theme, output dir, cleanup switches…)
    library.json      the books you have produced
    apikey.json       cloud OCR / AI credentials (saved from the Settings page)
    work\             intermediate files; _parts\ holds billed cloud-parse results, reused on re-runs
    output\           finished EPUBs (configurable in Settings)
    pandoc\           Pandoc downloaded by the in-app installer
```

This keeps data safe across upgrades — unzip a newer build over the same folder and settings,
library and paid parse caches survive — and it also works when the app is installed into a
read-only location such as `Program Files`. To back up or move to another machine, copy that folder.

> Older versions kept `work/`, `output/`, `apikey.json` and `pandoc/` inside the extracted folder.
> Those locations still work: if they already exist they are used as-is and are **not** silently
> moved or cleared.
>
> To move them into the user data folder (for example when switching from the portable build to the
> installer, or when installing under `Program Files`), use **Settings → Converter → data location →
> MIGRATE**: it moves `work/`, `output/`, `pandoc/` and `apikey.json`, rewrites the library records and
> the output-dir path that pointed at the old location, and never overwrites something already present
> at the destination (kept items are listed). Restart the app afterwards. When the install folder is
> **not writable** (per-machine install), the same migration runs automatically on first start — a
> writable portable folder is left untouched.

Cleanup switches default to `config/config.yaml` in the unzipped folder: switches you have **not**
touched follow it, the ones you changed win, and RESET at the bottom of the Settings page hands the
changed ones back to it.

### Pandoc is also required

EPUB files are produced by Pandoc, so Pandoc has to be installed. There are three ways:

**Option 1: in-app download (recommended)**

When you add files for the first time and Pandoc is missing, the app offers to download it right away — about 43 MB, installed into `%LOCALAPPDATA%\pdf2epub\pandoc\` automatically, no manual steps.
The download is verified against the official SHA256 before extraction and execution; a mismatch is discarded with an error instead of running an unverified exe.

**Option 2: manual install**

```powershell
winget install pandoc
```

Or download it from the Pandoc website:

[https://pandoc.org/installing.html](https://pandoc.org/installing.html)

Pandoc is only picked up by programs started afterwards, so reopen pdf2epub (or open a new terminal window) once the installation is finished.

**Option 3: portable copy**

Drop `pandoc.exe` into the `pandoc/` folder inside the extracted directory (create it if needed). The app prefers this bundled copy and ignores the system PATH — handy when carrying the whole folder on a USB stick.

### First run

For an ordinary digital PDF, installing Pandoc is all you need.

Scanned PDFs additionally need an OCR service, configured in the desktop app under:

```text
03 Settings → OCR & credentials
```

You can also create this file in the data folder (`%LOCALAPPDATA%\pdf2epub\apikey.json`) or in the program folder:

```text
apikey.json
```

for example:

```json
{
    "MinerU": "your MinerU token",
    "PaddleOCR-VL": "your PaddleOCR token"
}
```

`apikey.json` is never committed to Git.

Whenever a credential file is read or written, the app automatically narrows its permissions to the
current user only — on Windows it strips inherited entries and keeps your account, on Linux / macOS
it chmods to `600`. Nothing to configure by hand. If you genuinely need to share one credential file
between several OS accounts, set `PDF2EPUB_APIKEY_PERMS=0` to opt out.

---

## Using the desktop app

Open `pdf2epub.exe` and drop a PDF or Markdown file onto the convert area.

The flow:

```text
add a file
   ↓
detect the PDF type
   ↓
choose how to handle it
   ↓
extract text / OCR
   ↓
clean up the Markdown
   ↓
build the EPUB
   ↓
check the EPUB
```

Once it finishes, the EPUB is in the output directory configured in settings. To proofread it, open the Library screen and choose AI OPTIMIZE on the book's row.

---

## Command line

The CLI is meant for batch work, or for hooking pdf2epub into your own workflow.

### Install

You need:

* Python 3.12
* [uv](https://docs.astral.sh/uv/)
* [Pandoc](https://pandoc.org/installing.html) 3.0 or newer

```bash
git clone https://github.com/WanderSu/pdf2epub.git
cd pdf2epub
uv sync
```

The examples below use `uv run ebook-converter`. It automatically uses the project's locked Python environment and works on Windows, macOS and Linux.

### Convert a PDF

```bash
uv run ebook-converter "my-book.pdf" -o output
```

The PDF type is detected automatically.

### Batch conversion

```bash
uv run ebook-converter samples/pdfs/ -o output
```

### Convert Markdown

```bash
uv run ebook-converter "my-book.md" -o output
```

Images referenced by the Markdown go in an `images/` folder next to it:

```text
my-book.md
images/
```

If the Markdown was produced by a tool such as MinerU, rename its `full.md` to `书名.md` (keep the image folder as `images/`) and convert it directly. The EPUB title comes from the file name, so name the file after the book.

### Preflight

To see how a PDF would be handled before converting anything:

```bash
uv run ebook-converter "my-book.pdf" --dry-run
```

It writes no EPUB and submits no OCR task. It reports:

* PDF type
* page count
* planned backend
* how the book would be split
* how many cloud OCR pages it needs

### Choosing an OCR backend

For example, to use MinerU:

```bash
uv run ebook-converter "scanned.pdf" -o output --backend mineru
```

`--backend paddleocr` and `--backend pymupdf` work the same way.

The default is `--backend auto`, which lets the program decide.

---

## OCR setup

Only scanned PDFs need OCR.

### Getting a token

- **MinerU**: register at [mineru.net](https://mineru.net/) and create an API token in the console. The free allowance is counted per day and is normally more than enough for a book.
- **PaddleOCR-VL**: the token comes from [Baidu AI Studio](https://aistudio.baidu.com/); enable the service there to get one.

You only need to fill in the token for the service you actually use.

### Credentials

In the data folder (or the project root when running from a checkout) create:

```text
apikey.json
```

with:

```json
{
    "MinerU": "your MinerU token",
    "PaddleOCR-VL": "your PaddleOCR token"
}
```

Environment variables work too:

```text
MINERU_API_TOKEN
PADDLEOCR_TOKEN
```

They take precedence over `apikey.json`. In the desktop app you can also paste and save the tokens under `03 Settings → OCR & credentials`.

### Quota

OCR is a cloud service and is normally billed per page.

Before a real conversion you can run:

```bash
uv run ebook-converter "scanned.pdf" --dry-run
```

The desktop app also shows how many OCR pages a book is expected to need before it starts.

Preflight assumes a daily allowance of 1000 pages and warns when a book exceeds it.

If you would rather not have failed pages retried automatically, use `--retries 0`.

---

## Output

By default each book produces:

```text
output/
└── <title>.epub
```

The EPUB keeps the source file name, with the extension changed to `.epub`.

Intermediate files are kept in:

```text
work/
└── <title>/
    ├── book.md
    └── images/
```

Logs are written to `logs/batch-<timestamp>.log` by default. Archive them by book or task as needed; deleting a book's `work/` directory also removes its resumable intermediate state.

If you want to fix something by hand, edit `book.md` and build the EPUB again. That is convenient for books with unusual typography.

---

## EPUB styling

Four stylesheets ship with the app — the default one and three presets:

```text
config/book.css             # default — hardcover book layout
config/styles/novel.css     # fiction: indented serif text, roomy chapter openings
config/styles/academic.css  # papers and textbooks: sans headings, no indent, spaced paragraphs
config/styles/modern.css    # screen reading: sans-serif throughout, left aligned
```

Pick one in Settings → EPUB stylesheet, or pass `--css novel`, `--css academic` or `--css modern` on the command line. "Custom CSS file" (or `--css <path>`) embeds any `.css` from your computer instead. The selected stylesheet is copied into the EPUB; the file in `config/` is never modified.

Every stylesheet covers body text for Chinese, first-line indentation, headings, images, tables, formulas, code blocks and footnotes. None of them forces text or background colours, so they generally work with a reader's dark mode, and fonts and font sizes can still be overridden by the reader. If you have your own preferences, edit `config/book.css` or point `--css` at your own file.

---

## FAQ

<details>
<summary><b>Why do scanned PDFs need an API token?</b></summary>

A scanned PDF is a set of page images with no text to extract, so OCR is required.

pdf2epub uses MinerU or PaddleOCR-VL for cloud OCR.

Ordinary digital PDFs are extracted locally and need no token.

</details>

<details>
<summary><b>It cannot find Pandoc — what now?</b></summary>

Pandoc is required to build the EPUB.

The easiest route is to let the app handle it: when Pandoc is missing, adding files brings up a dialog offering an in-app download (about 43 MB, fully automatic).

For a manual install, make sure it is done (`winget install pandoc`), then reopen pdf2epub or open a new terminal window — a program that is already running does not pick up a newly installed tool. You can also drop `pandoc.exe` into the `pandoc/` folder of the extracted directory; the bundled copy takes priority.

In the desktop app you can check `03 Settings → Environment check` (a `Bundled` badge means the portable copy is in use).

When Pandoc is missing, the conversion stops before extraction or OCR, so no OCR quota is spent.

</details>

<details>
<summary><b>Can it convert books longer than 200 pages?</b></summary>

Yes.

When an OCR backend has a per-task page limit (MinerU allows 200 pages per task), pdf2epub splits the PDF into parts automatically and merges them back in order.

There is no need to split a large book into several PDFs by hand.

</details>

<details>
<summary><b>I closed the program in the middle of OCR — what happens?</b></summary>

Run the same book again.

Submitted cloud tasks are recorded in:

```text
work/<title>/.ocr_task.json
```

The program continues the existing task instead of uploading the book again.

Parts that already finished are kept too.

</details>

<details>
<summary><b>The text in the PDF looks fine, but the output is garbage. Why?</b></summary>

Some PDFs do have a text layer, but it is damaged, or it was only added for searching.

pdf2epub tries to detect this.

If the text layer really is unusable, switch to OCR.

You can also force local extraction (`--backend pymupdf`), but the result may still be unreadable.

</details>

<details>
<summary><b>The output has too many line breaks. Can I change that?</b></summary>

pdf2epub joins lines that were broken across pages by default.

For books with unusual typography you can turn the corresponding cleanup rule off in the desktop settings, or use `--clean-disable join_lines`. Conversely, if `config.yaml` has a rule pinned to `false`, use `--clean-enable join_lines` to turn it on for a single run.

Poetry and other content that must keep its line structure is handled by heuristics, so unusual layouts may still need a manual check.

</details>

<details>
<summary><b>Are images and formulas kept?</b></summary>

Yes. Images end up in the EPUB.

Formulas depend on the backend:

* local PDF extraction: some formulas are stored as images
* OCR backends: LaTeX is recognised and converted to MathML in the EPUB

For a book with many formulas, an OCR backend that recognises formulas is usually the better choice.

</details>

<details>
<summary><b>The title or author is wrong.</b></summary>

Name the file like this:

```text
Title - Author.pdf
```

(a space on both sides of the dash) and the metadata follows the file name.

For example:

```text
Meditations - Marcus Aurelius.pdf
```

becomes:

```text
title: Meditations
author: Marcus Aurelius
```

If the file name does not look like a title (`扫描0001`, `IMG_2043`, `新建 DOC 文档`),
the resolver keeps looking: first the PDF's own document metadata, then the labelled
front-matter fields on page 1 (`作者：` `译者：` `出版社：`), and finally the first real
heading in the body (chapter names and "Preface / Contents" do not count). The `metadata`
event in the JSON event stream records which level each field came from.

Two rules are absolute: **the author slot holds only the author** — a translator found on
the title page never becomes a second `dc:creator`, it goes to `dc:contributor` with the
`trl` role; and a trailing 「著 / 编著 / 主编」 is stripped. `出版社：` becomes
`dc:publisher`.

</details>

<details>
<summary><b>How do I convert a book again?</b></summary>

Use `--force`:

```bash
uv run ebook-converter "my-book.pdf" -o output --force
```

By default the program skips files that are already done.

`--force` only bypasses the "already built" check. A cloud OCR result that already
succeeded and was saved under `work/<book>/_parts/` is **reused** (it was already
billed — a 400-page book finishing in two seconds is not a bug, and the engine says
so with a `reuse` event). To really parse it again, add `--no-resume` (it re-uploads
and re-bills). The desktop app exposes the same thing as **RE-PARSE (ignore cached
OCR)** in the press-check sheet of a library re-convert.

</details>

<details>
<summary><b>How do I check whether the EPUB is complete?</b></summary>

Every conversion runs a basic EPUB check covering:

* the EPUB container
* the manifest
* the spine
* XHTML
* the table of contents
* the cover
* internal links
* CSS
* image references

Findings come in two levels: **fatal problems** (broken structure, lost content) fail
that file in any mode — the failed artefact is renamed to `<name>.epub.failed` so the
next run cannot mistake it for "already done"; **non-fatal warnings** (orphan images, empty
chapters, unlinked styles) are recorded but never block the conversion.

When a re-run (`--force`) builds a new EPUB that then fails verification, the previous
readable artefact is restored to `output/<name>.epub` (the failed one is kept as `.failed`)
— losing the book you already had is not an acceptable price for a failed re-conversion.
A previous artefact that was itself broken is *not* restored.

`--strict` is the stricter level: content-comparison warnings (text/formulas/tables/
footnotes shrinking) also fail the file.

```bash
uv run ebook-converter "my-book.pdf" -o output --strict
```

</details>

---

## CLI options

```
ebook-converter <file-or-dir>... [-o output-dir] [options]
```

| Option | Description |
| --- | --- |
| `--backend {auto,pymupdf,mineru,paddleocr}` | Force a backend; the default is `auto` |
| `-o, --output DIR` | EPUB output directory, default `output/` |
| `--work DIR` | Intermediate file directory, default `work/` |
| `--retries N` | Retries per file, default 2 |
| `--force` | Ignore the "already done" state and convert again |
| `--clean-disable LIST` | Turn off Markdown cleanup rules (comma separated, repeatable) |
| `--clean-enable LIST` | Turn cleanup rules back on, overriding a `false` written in `config.yaml`. When a key appears in both lists, `--clean-disable` wins |
| `--strict` | Strict mode: content-comparison warnings also fail the file (default is warn only). Fatal check errors fail the file in any mode |
| `--lang LANG` | EPUB language (`zh-CN`, `en`, `ja`, ...); detected from the text by default |
| `--css NAME\|PATH` | EPUB stylesheet: a built-in name (`default`, `novel`, `academic`, `modern`) or a path to your own `.css`; defaults to `config/book.css`. The desktop app exposes the same choice under Settings → EPUB stylesheet |
| `--dry-run` | Preflight only, no files are written |
| `--json` | With `--dry-run`, print the preflight result as JSON |
| `--json-events` | Emit stage events as JSON Lines (used by the desktop app) |
| `--dump-ir` | Write a Markdown-to-IR preview to `<work>/<title>/ir/`; does not build an EPUB |
| `--no-resume` | Parse again: do not reuse a cloud OCR result already saved under `work/` (re-uploads, re-bills) |
| `--log FILE` | Log file, default `logs/batch-<timestamp>.log` |
| `--no-log` | Do not write a log file |
| `--verbose, -v` | DEBUG logging |

Cleanup rules:

| Rule | Description |
| --- | --- |
| `page_numbers` | remove standalone page numbers |
| `running_heads` | remove running heads repeated across pages |
| `front_matter` | drop the cover/title-page text (the cover is already rendered as an image) and the printed TOC that duplicates the nav |
| `join_lines` | join lines broken across pages (line structure such as poetry is preserved where possible) |
| `ocr_spaces` | merge words that OCR split apart |
| `cjk_spaces` | fix stray spaces inside Chinese text |
| `dup_headings` | drop duplicate adjacent headings |
| `headings` | drop empty headings and repair heading levels |
| `bold` | mark emphasised text as bold based on its font (off by default) |
| `images` | check that image references exist |

For example, to turn off line joining:

```bash
--clean-disable join_lines
```

or several rules at once:

```bash
--clean-disable join_lines,cjk_spaces
```

---

## Known limitations

Some problems come from PDF conversion itself and cannot be solved completely.

### Extracted text is not the original layout

A PDF stores a layout, not a structured book. These may need a manual check:

* complex multi-column layouts
* complex tables
* unusual headings
* poetry
* complex footnotes
* content spanning pages
* unusual formulas
* text inside images

### Formulas from local extraction

When PyMuPDF4LLM extracts formulas, some of them are stored as images rather than LaTeX.

Equation numbers can also end up as a separate image from the formula itself.

Books with many formulas are better handled by an OCR backend.

### Poetry and unusual line breaks

Content that must keep its line structure, such as poetry, is recognised by heuristics. Long verses and single-line poems in particular may still need a manual check.

Local extraction also folds line breaks inside a paragraph into spaces; once that information is gone it cannot be recovered, so books that depend on line structure are better handled by an OCR backend.

### Splitting and mixed layouts

After MinerU splits a book, tables and paragraphs that cross a boundary can be cut.

Books with text pages and scanned pages interleaved are merged by real page number; when there are too many scanned ranges, the program merges some of them to limit the number of cloud tasks, and the page order inside a merged range may differ from the original — the log warns about this.

### EPUB checking

The built-in checks prove the container is coherent and no content was lost, but they are not an EPUB 3 conformance checker. To also run [EPUBCheck](https://github.com/w3c/epubcheck) after every conversion (Java 11+ required):

```powershell
uv run python scripts/install_epubcheck.py      # downloads into .tools/epubcheck/ (pinned SHA256)
```

`verify.epubcheck` in `config.yaml` controls it: `auto` (default — run when available, report issues as warnings), `on` (conformance errors fail the conversion), `off` (skip). `PDF2EPUB_EPUBCHECK` overrides it per run. It already caught a real bug: the TOC list was rewritten from `<ol>` to `<ul>` to hide numbering, and EPUBCheck flagged every generated book with `RSC-005`. The list is now kept as `<ol>` and de-numbered with CSS — 0 errors, 0 warnings.

### UI and other

* When cover rendering fails, the library shows a placeholder block.
* The conversion queue is not kept across restarts (the recent-files list is).

### AI proofreading

* Text-level corrections per chapter only: chapters, images and styles are not restructured.
* A chapter larger than 512 KB is skipped (over the single-request context); the chapter row says why.
* A replacement that does not match the source exactly once is skipped, and the workbench reports how many were not applied.
* Quality depends on the model you pick; results differ noticeably between models.

---

## Project layout

If you want to work on the code, these are the folders to start from:

```text
src/
└── pdf2epub/       # engine package (own namespace, so it can't clobber same-named PyPI packages)
    ├── backends/       # PDF / OCR backends
    ├── detector/       # PDF type detection
    ├── clean/          # Markdown cleanup (IR engine: rules → patches → report)
    ├── ir/             # IR (blocks / alignment / round-trip render)
    ├── markdown/       # cleanup predicates, thresholds & footnotes
    ├── epub/           # EPUB generation and checks
    ├── batch.py        # batch orchestration
    ├── artifacts.py    # output paths / name conflicts / failure cleanup
    ├── taskrun.py      # task state / retries / summary
    ├── net.py          # guarded downloads
    ├── cli.py          # CLI
    ├── convert.py      # conversion flow
    └── paths.py        # paths and configuration

config/
├── config.yaml     # default configuration
├── book.css        # default EPUB stylesheet
└── styles/         # built-in stylesheets (novel / academic / modern)

desktop/             # Windows desktop app
docs/                # screenshots, design notes and acceptance material
samples/             # versioned PDF / Markdown test samples
scripts/             # build, release, verification and end-to-end scripts
tests/               # automated tests

# Generated locally while running or building
output/              # completed EPUB files
work/                # resumable and editable intermediate files
logs/                # runtime logs
dist_release/        # local release packages
build_cli/ dist_cli/ # PyInstaller temporary files and CLI build output
```

---

## Running from source

### Python / CLI

```bash
uv sync
uv run ebook-converter "my-book.pdf" -o output
```

### Desktop app

The desktop app is built with:

* Tauri 2
* React 19
* Tailwind CSS 4
* Rust

Install the dependencies:

```bash
cd desktop
npm install
```

Development mode:

```bash
npm run tauri dev
```

Build:

```bash
npx tauri build --no-bundle
```

Building the desktop app needs:

* Node.js ≥ 20
* Rust
* Visual Studio Build Tools
* the Windows C++ toolchain

---

## Development

Tests and builds:

```bash
uv run pytest -q                      # Python tests
cd desktop/src-tauri && cargo test    # Rust tests
cd desktop && npm run build           # frontend type check and build
```

Design notes and the reasoning behind some of the technical choices are in:

[docs/design.md](https://github.com/WanderSu/pdf2epub/blob/main/docs/design.md) (Chinese)

> Uses an absolute URL rather than a relative path: the release archive ships only `README.md`, not `docs/`, so a relative link would be broken inside the download.

Planned work, current status and version planning are tracked in [ROADMAP.md](https://github.com/WanderSu/pdf2epub/blob/main/ROADMAP.md) (Chinese).

---

## Reporting issues

If a conversion goes wrong, an issue is easier to act on with:

* your operating system
* the pdf2epub version
* the PDF type (digital / scanned / mixed)
* the backend used
* the error log
* what is wrong with the layout of that PDF

If the problem is about a specific PDF, mention which page it appears on.

---

## License

[MIT](LICENSE) © 2026 WanderSu

This repository contains no book content, only program code and self-generated test samples.

Make sure you are allowed to convert the books you use. For copyrighted material, follow local law and the terms of the services involved.
