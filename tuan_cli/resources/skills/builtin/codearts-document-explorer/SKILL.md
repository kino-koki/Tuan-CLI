---
name: document-explorer
description: Parse and answer questions about .docx, .doc, .pptx, .ppt, .xlsx, .xls, .csv, .pdf, and .md files. Use this skill WHENEVER the user uploads, attaches, points to, or asks about a Word document (including legacy .doc), PowerPoint deck (including legacy .ppt), Excel/spreadsheet (including legacy .xls and .csv), PDF, or Markdown file — including requests like "what's in this file", "summarize this deck", "explain this spreadsheet", "what does this PDF say about X", or any follow-up question about a previously parsed document. It extracts text, structure, and all embedded images in one pass, saves the images locally, then analyzes every image with `analyzeImage` to produce a brief content overview for each one. The user receives a document overview that includes image descriptions, so they can immediately ask informed follow-up questions. Trigger this for the listed file types even when the user doesn't say the word "parse" — questions about the contents of such a file are enough.
x-origin: CodeArts Agent (华为)
x-source-path: document-explorer
---

# Document Explorer

Parse `.docx` / `.doc` / `.pptx` / `.ppt` / `.xlsx` / `.xls` / `.csv` / `.pdf` / `.md`, analyze all
embedded images, present a rich overview with image descriptions, then answer
questions.

## Why it works this way

A document's images often carry critical information — charts, diagrams, screenshots, photos — and the user shouldn't have to ask about each one individually just to understand what the file contains. So this skill does a complete pass: it extracts **all** text and structure, saves every image to disk, and then immediately analyzes every image to produce a short content description. The resulting overview tells the user what the document *is* and what each figure *shows*, so they can jump straight to meaningful questions.

## Streaming mode for large files

For documents ≥ 100MB, `--stream` processes **one section at a time** — text, images, and all — and yields immediately. No full document is held in memory.

**Two-phase approach:**

1. **Phase 1 — Fast parse:** Extract text + image metadata only. No `analyzeImage`. Output as soon as parsed.
2. **Phase 2 — On-demand:** Call `analyzeImage` only when the user asks about a specific section's images.

**Why:** Pre-analyzing all images for a 100-slide deck could take 5+ minutes. Users typically ask about only a few sections — analyze on demand instead.

**When all images are analyzed upfront:**

- **Small files (< 100MB):** `analyzeImage` runs for every image right after parsing.
- **Large files (≥ 100MB):** Only if the user explicitly asks to "analyze all images" or "describe all figures."

This is ideal for: large Word reports, enormous PPT decks, Excel files with many sheets, and scanned PDFs that need progressive OCR.

## Workflow

### Check file size
Use `ls -lh <file>` (Unix) or `dir <file>` (Windows) to check the file size. This is an internal routing step and should not be mentioned to the user unless explicitly asked.
- **< 100MB:** non-streaming
- **≥ 100MB:** streaming

### For files < 100MB (non-streaming):

1. **Parse** the file with `scripts/extract.py`. It writes a manifest and saves images locally. Do this once per file.
2. **Analyze all images.** Walk `manifest.json["images"]`, call `analyzeImage` on each image with `analyzed: false`, then **update each entry's `analyzed: true` and `description` field and save `manifest.json` to disk**.
3. **Give a rich overview.** Tell the user the document's structure, size, and — for each image — a one-sentence summary of what it shows.
4. **Answer questions** from the extracted text and cached image descriptions.

### For files ≥ 100MB (streaming):

1. **Stream-parse** with `scripts/extract.py <file> --stream`. Output goes to `manifest.jsonl` — one section per line, immediately readable.
2. **Give a fast overview** based on section headings, text preview, and image metadata (count, dimensions, nearby text). **Do NOT call analyzeImage yet.** Let the user know image descriptions will be generated on-demand.
3. **Answer questions** — for section-specific questions, if images are involved, call `analyzeImage` for only those images, update the section's data, then
   answer.
4. If user asks "describe all images" or "analyze everything", switch to full image analysis for the requested scope.

## Step 1 — Parse

```bash
python scripts/extract.py <file> [--project-root DIR] [--out-dir DIR]
python scripts/extract.py <file> --stream [--project-root DIR] [--out-dir DIR] [--section-level N]
```

`--project-root` accepts an explicit project root directory. **Always pass this argument** — use the workspace/project root folder from the execution environment (e.g. the `Workspace root folder` in `<env>`). When provided, the `.codeartsdoer/document_explorer` output folder is placed directly under this root, avoiding any guesswork. Without it, the script falls back to auto-detection (walking up from the source file for a `.git` directory).

The `--stream` flag enables **progressive/streaming mode**, which yields one logical section at a time as JSON Lines (one JSON object per line). This avoids loading the entire file into memory — suitable for very large documents (100MB+). Each yielded line is immediately usable; the caller can process and present each section before the next one is parsed.

**Section boundaries by type:**

- `docx` / `doc` / `md` — one section per Heading N (controlled by `--section-level`, default 1)
- `pptx` / `ppt` — one section per slide
- `xlsx` / `xls` — one section per sheet
- `csv` — one section (the entire file)
- `pdf` — one section per outline/bookmark chapter (falls back to page-by-page if no outline)

It prints a short JSON summary and writes the full result to `<out-dir>/manifest.json` (default `<project-root>/.codeartsdoer/document_explorer/<filename_stem>/manifest.json`, so each file gets its own sub-directory and multi-file parses won't overwrite each other). Images go
to `<out-dir>/images/`. Read `manifest.json` for the full text and image list — the stdout summary is just a preview.

**Automatic dependency installation.** On first run for a given file type, the script checks whether the required Python packages are importable. Any missing package is auto-installed via `pip install --break-system-packages` before parsing begins. For legacy formats (.doc/.ppt/.xls), LibreOffice is required. The script auto-detects LibreOffice across platforms: on Linux it searches PATH for `libreoffice` and attempts `apt-get install` if missing; on Windows it searches `Program Files` for `soffice.exe` and also checks PATH; on macOS it suggests `brew install --cask libreoffice`. If LibreOffice cannot be found or installed, the script provides clear manual install instructions. You do not need to install anything manually on Linux — just run the script and it handles prerequisites itself. On Windows/macOS, install LibreOffice manually if you need legacy format support.

The script handles all nine types itself — python-docx, python-pptx, openpyxl, pdfplumber + pypdf for PDF, plus a Markdown parser and a CSV parser. Legacy `.doc` files are auto-converted to `.docx` via LibreOffice headless before parsing. Legacy `.ppt` files are auto-converted to `.pptx` via LibreOffice headless before parsing. Legacy `.xls` files are auto-converted to `.xlsx` via LibreOffice headless before parsing. `.csv` files are parsed directly using Python's built-in `csv` module. It always rescues images even if structured parsing of a malformed file partially fails (a zip media sweep for the Office formats, a `pdfimages` sweep for PDF). No need to unpack anything by hand.

### Manifest shape

```json
{
  "file": "report.docx",
  "file_type": "docx",
  "assets_dir": ".codeartsdoer/document_explorer",
  "outline": ["Quarterly Report", "Charts", "..."],
  "stats": { "paragraphs": 142, "headings": 8, "words": 4200, "images": 5 },
  "text": "full extracted text ...",
  "images": [
    {
      "id": "img-001",
      "path": "report_assets/images/img-001.png",
      "format": "png", "width_px": 800, "height_px": 600,
      "source": "after heading 'Charts'",
      "nearby_text": "See the figure below for the regional breakdown.",
      "analyzed": true,
      "description": "Bar chart showing Q3 revenue by region: APAC leads at $4.2M, followed by EMEA at $3.1M and Americas at $2.8M."
    }
  ]
}
```

Type-specific extras: `pptx` and `ppt` add a `slides` array (title/text/notes/image_count per slide; each slide may also include a `tables` array when it contains tables — a list of rows, each a list of cell strings — and the cell text is also folded into the slide `text` so table content is never lost); `.ppt` additionally includes `"converted_from": "ppt"` and a note about auto-conversion; `docx` and `doc` add paragraphs/headings/words stats; `.doc` additionally includes `"converted_from": "doc"` and a note about auto-conversion; `xlsx` and `xls` add a `sheets` array (name, rows, cols, headers, sample_rows, formula_cells, has_unresolved_formulas) and a `note`; sheets with <= 200 rows are extracted in full (sample_rows holds every data row), larger sheets keep the first 50 rows as a sample; each sheet's `formula_cells` lists cells whose formula computed values were filled in (cell ref, formula expression, cached_value from the file, computed_value from resolution); `has_unresolved_formulas` indicates whether any formula cells could not be resolved. The top-level `formula_resolution` field describes the resolution strategy used: `method` (one of `none`, `cached_only`, `formulas_lib`, `libreoffice_csv`, `partial`), `total_formula_cells`, `resolved_count`, and `unresolved_count`. When `unresolved_count > 0`, the `note` includes guidance to use `pandas.read_excel` with an Excel engine for remaining values. `.xls` additionally includes `"converted_from": "xls"` and a note about auto-conversion; `csv` adds a `sheets` array with a single entry (name="CSV", rows, cols, headers, sample_rows) and a `note`; `pdf` adds a `pages` array (per-page char count + image_count) and, when little or no text is found, `"likely_scanned": true` plus a `note`; Markdown images that are remote URLs appear with `"remote": true`, a `url`, and `path: null` (nothing was downloaded). For PDF, each image's `source` is the page it sits on (e.g. `"page 7"`).

### Streaming output (manifest.jsonl)

When `--stream` is used, output goes to `<out-dir>/manifest.jsonl` instead of `manifest.json`. Each line is one of:

```jsonl
{"type": "section", "section_id": "sec-001", "heading": "1. Executive Summary", "level": 1, "text": "...", "images": [...], "stats": {"words": 320, "images": 2}}
{"type": "section", "section_id": "sec-002", "heading": "2. Q1 Results", ...}
{"type": "done", "total_images": 14}
```

Each `section` chunk contains that section's text and images. In streaming mode:
1. Process the section — extract text and image metadata (but **do NOT call analyzeImage yet**)
2. Generate a brief summary of the section based on text only
3. Append to the growing overview (noting image count per section)
4. Continue to the next line (or stop if the user says so)

The `done` chunk signals all sections have been yielded. At that point a final `manifest.json` can be assembled from the `manifest.jsonl` if needed.

## Step 2 — Analyze images (conditional)

**Non-streaming (< 100MB):** Immediately after parsing, walk `manifest.json["images"]` and analyze every image that has `"analyzed": false`.

**Streaming (≥ 100MB):** Skip upfront image analysis. Images will be analyzed on-demand when the user asks about specific sections.

**Important:** 
1. **Before calling `analyzeImage`, tell the user what you're about to do (e.g., "Analyzing images in this section — this may take a moment...").**.  
2. After analyzing each image, set `analyzed: true`, fill in the `description` field, and **save `manifest.json` to disk immediately** — this is the single source of truth for all follow-up questions.

1. For each image with a local `path`, call `analyzeImage` on that path. Ask a generic question like "Briefly describe what this image shows" to get a
   content overview.
4. Write the returned description into that image's `description` field and set `analyzed: true` in the manifest. Save the updated manifest to disk.
3. For a **remote** Markdown image (`path: null`), pass the `url` to `analyzeImage` if it accepts URLs; otherwise fetch the image to a local file
   first, then analyze.
6. For a **scanned PDF** (`likely_scanned: true` in the manifest), the content is locked inside the page images. Analyze each extracted page image and also consider running OCR (`pytesseract` on the page image) to recover the text.

If a file has a very large number of images (more than ~20), briefly note the count and provide descriptions for all of them grouped by section/slide/page. Do not skip any.

## Step 3 — Overview (with or without image descriptions)

### Non-streaming overview:
Open with a tight description so the user knows what they're working with, **including what each image shows**, then invite questions. Tailor it to the type:

- **docx / doc** — title + heading outline, rough length, number of tables, number of images and where they sit, plus a one-line description of each image. For `.doc`, note the auto-conversion.
- **pptx / ppt** — slide count, the slide titles (or a few of them), which slides carry images, and what each image depicts. For `.ppt`, note the auto-conversion.
- **xlsx / xls** — each sheet's name and dimensions, the column headers, any embedded charts/images with their anchor cells and what they show. For `.xls`, note the auto-conversion.
- **csv** — row/column count, column headers, a sample of the first few rows.
- **pdf** — page count, the bookmark outline if the PDF has one, which pages carry images and what each shows. If `likely_scanned` is set, say so and
  include OCR results or image descriptions for key pages.
- **md** — heading outline, length, image count split into local vs remote, and a description of each image.

**Example opening (non-streaming):**

> This is a 12-page Word report, "Q3 Regional Review," with four sections (Summary, Revenue, Charts, Outlook), two tables, and three figures:
> 
>- **Fig 1** (under "Charts"): bar chart of Q3 revenue by region — APAC leads at $4.2M, EMEA $3.1M, Americas $2.8M.
> - **Fig 2** (under "Outlook"): line graph projecting Q4 growth, showing a 15% uptick trend across all regions.
    > - **Fig 3** (under "Outlook"): team photo from the Singapore office opening.
> 
    > What would you like to know?

### Streaming overview (no upfront image analysis):
Give a fast overview based on available metadata. Let the user know images will be analyzed on-demand when they ask specific questions.

**Example opening (streaming):**

> This is a large 120-slide presentation, "Annual Company Overview." I can see the structure across 8 sections: Executive Summary, Financials, Products, Markets, Operations, People, Sustainability, and Appendix.
> 
> The file contains **47 images** distributed across sections. I haven't analyzed them yet — ask me about any specific section and I'll describe the images there.
>
> What would you like to know?

**Example follow-up when user asks about a section with images:**

> Regarding the charts in "Section 3 — Financials":
> - **Fig 1**: Bar chart showing Q3 revenue by region...
> - **Fig 2**: Line graph projecting Q4 growth...
>
> (Images analyzed on-demand)

## Step 4 — Answering questions

- Ground every answer in the manifest `text` (and `slides` / `sheets` / `pages`) and the cached image `description`s; quote sparingly and cite where in the document it came from ("under 'Outlook'…", "Slide 7…", "Sheet 'Q3', column D…", "page 4…").
- If a follow-up question needs deeper analysis of a specific image (e.g. "read the exact numbers off the bar chart"), call `analyzeImage` again with a more targeted prompt and update the cached description.
- **Streaming mode special case:** If the user asks about a section whose images haven't been analyzed yet (for streaming mode), call `analyzeImage` for only those images first, then answer. Don't analyze images preemptively.
- For `xlsx` / `xls` / `csv`, the manifest holds every data row for sheets with <= 200 rows, and the first 50 rows as a sample for larger sheets. For real computation, totals, or filtering on large sheets, run `pandas.read_excel(<file>,
  sheet_name=...)` or `pandas.read_csv(<file>)` against the original file rather than guessing from the sample.
- If asked something the document doesn't cover, say so plainly rather than inventing it.
- Re-run `extract.py` only if the file changes; otherwise reuse the manifest.

## Dependencies

All Python packages are **auto-installed** by `extract.py` on first use — no manual setup required. For reference, the packages per file type are:

- **docx / doc**: `python-docx`, `Pillow` (`.doc` also needs LibreOffice, auto-detected across platforms; auto-installed via apt on Linux, manual install on Windows/macOS)
- **pptx / ppt**: `python-pptx`, `Pillow` (`.ppt` also needs LibreOffice, auto-detected across platforms; auto-installed via apt on Linux, manual install on Windows/macOS)
- **xlsx / xls**: `openpyxl`, `formulas`, `Pillow` (`.xls` also needs LibreOffice, auto-detected across platforms; auto-installed via apt on Linux, manual install on Windows/macOS; `formulas` is used to compute formula cell values when cached values are missing from the file)
- **csv**: no extra packages needed (uses Python built-in `csv` module)
- **pdf**: `pdfplumber`, `pypdf`, `Pillow`
- **md**: `Pillow`

Optional (used for follow-up tasks, not auto-installed):
- `pandas` for xlsx/xls/csv computation queries
- `pytesseract` + `pdf2image` for OCR on scanned PDFs
- poppler CLI (`pdfimages`) as the PDF image-extraction fallback
- The `analyzeImage` tool, provided by the host agent, for image understanding.
