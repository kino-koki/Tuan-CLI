---
name: pptx
description: "Use this skill any time a .pptx file is involved in any way — as input, output, or both. IMPORTANT: Before generating any slides, you MUST first check if the user has provided enough substantive content. If the user only gives a topic/title with little detail (e.g., just a title + 1-2 sentences, no data, no structure), do NOT auto-generate slides — instead, ask the user to provide more content. If content exceeds 2000 words, auto-summarize and notify the user. This skill covers creating slide decks, pitch decks, or presentations; reading, parsing, or extracting text from any .pptx file; editing, modifying, or updating existing presentations; combining or splitting slide files; working with templates, layouts, speaker notes, or comments. The skill can also extract content from Excel/CSV, PDF, Word documents, text files (markdown/txt), and images (via OCR) to generate presentation content. Trigger whenever the user mentions 'deck', 'slides', 'presentation' or references a .pptx filename."
x-origin: CodeArts Agent (华为)
x-source-path: pptx
---

## Workflow (Follow Steps in Order)

**🔴 CORE PRINCIPLE: PptxGenJS (npm) is the PRIMARY method for creating presentations from scratch. python-pptx is a FALLBACK only — use it ONLY when npm installation fails AND the user explicitly agrees to downgrade. Do NOT skip the npm installation step or default to python-pptx without attempting npm first.**

### Step 0: Dependency Check — MUST PASS FIRST

**⚠️ CRITICAL: PptxGenJS (npm) is the PRIMARY method for creating presentations from scratch. You MUST attempt npm installation FIRST before considering any fallback.**

Follow this **strict order**:

**Phase 1 — Install npm/PptxGenJS dependencies (PRIMARY, MUST attempt first):**

```bash
npm install -g pptxgenjs
```

- If npm install succeeds → proceed to Phase 2 (python utilities), then go to Step 1
- If npm install fails after **3 retries** → ask the user via `question` tool:

> **npm/PptxGenJS 安装失败，无法使用首选方法生成 PPT。**
>
> 请选择处理方式：

Options:
1. **自行安装 npm 依赖后再次执行** — 安装完成后告知我，我将重新执行
2. **降级为纯Python生成** — 使用 python-pptx 替代 PptxGenJS，无需 Node.js 依赖
3. **其他** — 请输入您的需求

If user chooses option 2, set `FALLBACK_MODE=python-pptx` and proceed to Phase 2.

**Phase 2 — Install Python utility dependencies (required for ALL methods):**

```bash
pip install "markitdown[pptx]" Pillow python-pptx lxml defusedxml
```

If python-pptx dependencies also fail to install after **3 retries** (in fallback mode), **stop the task immediately** and inform the user:

> **python-pptx 依赖安装失败，无法继续生成 PPT。**
> 
> 请先手动安装以下依赖后再次尝试：
> - `pip install python-pptx lxml defusedxml`
> 
> 安装完成后重新执行即可。

**Do NOT proceed to Step 1** if python-pptx dependencies fail in fallback mode. The task must end here until the user resolves the dependency issue.

**Dependencies by creation method:**

| Method | Dependencies | Priority |
|--------|-------------|----------|
| PptxGenJS (from scratch) | `npm install -g pptxgenjs` | **PRIMARY** — must attempt first |
| All methods (utility) | `pip install "markitdown[pptx]" Pillow python-pptx lxml defusedxml` | Required for reading/QA |
| OCR | `pip install pytesseract` + Tesseract engine | Optional, only when OCR needed |

### Step 1: Content Gate — STOP HERE FIRST

**Do nothing else until this check is complete.**

**Step 1A — Word Count (MUST complete before anything else)**

Count total words across ALL user inputs before classifying:

- **If user provides text directly in chat:** Count words in that message (Chinese characters + English words + numbers)
- **If user uploads file** (.docx/.pdf/.txt/.md/.xlsx/.csv): Run `python scripts/extract.py <filename>`. Count words in extracted text.
  - If extraction fails (no output / error / empty): Classify as **Case B** immediately
- **If multiple messages/files:** Sum total word count across all sources

Then classify into ONE of the following cases. Write the classification in your response before taking any other action.

---

**Case A — Insufficient raw input**
- Condition: Only a topic/title, or title + 1-2 vague sentences, no data/details/structure.
- Action: Reply to user: "我可以帮你生成 PPT，但还需要补充一些信息，例如受众或页数要求"
- Offer: suggest an outline template, ask about audience, page count expectations, or key points to cover.
- Wait for user input. Do not proceed to Step 2 until user responds.

**Case B — File parse failure**
- Condition: Uploaded file is corrupted, unsupported format, or extraction yields zero usable text.
- Action: Reply to user: "当前无法从该文件中提取足够内容生成 PPT，请确认文件格式或重新上传"
- Offer: suggest re-uploading in a supported format (.docx, .pdf, .txt, .md) or pasting content directly into the chat.
- Wait for user input. Do not proceed to Step 2 until user responds.

**Case C — Extracted content too sparse**
- Condition: Parsed content is fewer than ~100 meaningful words.
- Action: Reply to user: "当前输入内容较少，我可以先帮你生成一个简版大纲"
- Offer: generate a minimal structural outline with section headings for user to review and expand upon.
- Wait for user input. Do not proceed to Step 2 until user responds.

**Case D — Content overflow**
- Condition: Raw input exceeds 2000 words.
- Action: AUTO-SUMMARIZE first (extract core points, key data, conclusions; remove repetition). Generate structured outline from summary.
- Reply to user: "当前内容较多，建议先生成摘要版 PPT 或限定主题范围"
- Present options: (1) generate summary version PPT now, (2) user narrows scope first.
- Wait for user confirmation or scope narrowing. Do not proceed to Step 2 until user responds.

**Case E — Sufficient**
- Condition: None of A-D apply.
- Action: Proceed to Step 2.

---

**Gate rules:**

- If Cases A, B, C, or D apply, do not proceed to Step 2. Your response must include both the reply message AND actionable suggestions/options. Wait for user input.
- Always state which case (A-E) matched in your response.

### Step 2: Choose Creation Method

**⚠️ IMPORTANT: PptxGenJS is the PRIMARY method for creating from scratch. Do NOT default to python-pptx unless FALLBACK_MODE is set.**

Decision flow (evaluate in order):
1. `FALLBACK_MODE=python-pptx`? → Read [python_pptx.md](python_pptx.md) (fallback only, no Node.js)
2. Has template PPTX? → Read [editing.md](editing.md) (unpack → edit → pack)
3. No template AND npm available? → Read [pptxgenjs.md](pptxgenjs.md) (PRIMARY — create from scratch)
4. No template AND npm NOT available (but not in FALLBACK_MODE)? → Ask user: "npm 不可用，是否降级为纯 Python 生成？" If yes, set `FALLBACK_MODE=python-pptx` and read [python_pptx.md](python_pptx.md)

### Step 3: Generate Slides

**Output directory:** Save to `{workspace_root}/output/`. Workspace root = the current working directory of the runtime environment. Create `output/` if not exists. Always use absolute path.

Follow the Design Ideas and Content Constraints below.

**During generation:** If rendering or slide generation exceeds time limits:
- Reply to user: "PPT 内容较多，正在继续生成，完成后会通知你"
- Continue processing in the background. Deliver the completed file when ready.

### Step 4: QA (Required)

Run Content QA before delivering. See QA Procedures section for detailed steps.

### Step 5: Return File Path (REQUIRED)

After successful generation and QA, **return the absolute path** to the generated PPTX file:

**Format:**
```
PPT 已生成完成！文件路径：/absolute/path/to/output.pptx
```

**Rules:**
- Use the **absolute file path** (no `file:///` prefix, no hyperlink formatting)
- Return the path as the **final message** after all other content

### Step 6: Cleanup (MANDATORY)

**Delete ALL files and directories created during this task, EXCEPT the final `.pptx` output file.**


## Content Constraints & Specifications

### Slide Quantity Control

- **Default**: Generate 5-10 pages PPT
- **Maximum**: 20 pages unless user explicitly requests more

### Page Content Requirements

- Each slide must contain a clear **page title**
- Each slide must have **key points** that are concise and clear
- Avoid large blocks of text on any slide

### Content Prioritization

- Ensure **core information** is fully presented
- Secondary information may be appropriately trimmed to meet page limits

## Presentation Templates (Guidance Only)

These templates serve as guidance for structuring presentations. Each page should include: **page title**, **key points**, and **visual component**.

#### 1. 通用汇报模板

| Page  | Title   | Key Points | Visual Component |
| ----- | ------- | ---------- | ---------------- |
| 封面页   | \[汇报主题] | 汇报人、日期     | Logo/主题相关图片      |
| 背景/目标 | 项目背景与目标 | 背景概述、核心目标  | 目标示意图/流程图        |
| 核心结论  | 核心发现与结论 | 3-5条关键结论   | 结论摘要卡片           |
| 数据分析  | 关键数据展示  | 数据指标、对比分析  | 图表(柱状图/折线图)      |
| 风险问题  | 风险与问题   | 风险清单、问题分类  | 风险矩阵/热力图         |
| 行动计划  | 下一步行动   | 行动项、责任人、时间 | 甘特图/行动清单         |
| 结束页   | 感谢      | 总结、联系方式    | 简洁背景图            |

#### 2. Bug分析模板

| Page  | Title   | Key Points | Visual Component |
| ----- | ------- | ---------- | ---------------- |
| 封面    | Bug分析报告 | 版本、分析周期    | 产品Logo           |
| 总体情况  | Bug总体概况 | 总数、新增、已修复  | 统计仪表盘            |
| 趋势分析  | Bug趋势   | 环比变化、趋势走向  | 折线图              |
| 模块分布  | 模块分布情况  | 各模块Bug数量占比 | 饼图/条形图           |
| 高优先级  | 高优先级问题  | P0/P1问题列表  | 优先级矩阵            |
| 风险判断  | 风险评估    | 影响范围、严重程度  | 风险雷达图            |
| 改进建议  | 改进措施    | 优化建议、预防措施  | 措施清单             |
| 下阶段计划 | 下一步计划   | 计划内容、时间节点  | 时间轴              |

#### 3. 故障复盘模板

| Page | Title | Key Points | Visual Component |
| ---- | ----- | ---------- | ---------------- |
| 事故概述 | 事件概述  | 事件类型、严重级别  | 事件标签             |
| 时间线  | 事件时间线 | 关键时间节点、动作  | 时间轴图表            |
| 影响范围 | 影响范围  | 受影响模块、用户数  | 影响范围示意图          |
| 根因分析 | 根本原因  | 原因分析、因果链   | 鱼骨图/因果图          |
| 处置过程 | 处置措施  | 响应步骤、决策点   | 流程图              |
| 改进计划 | 改进措施  | 预防措施、优化项   | 改进清单             |
| 后续跟踪 | 跟踪计划  | 跟踪项、责任人    | 跟踪表              |

#### 4. 项目进展模板

| Page  | Title | Key Points | Visual Component |
| ----- | ----- | ---------- | ---------------- |
| 项目背景  | 项目概述  | 项目目标、范围    | 项目简介图            |
| 当前进展  | 当前状态  | 进度百分比、完成情况 | 进度条/仪表盘          |
| 里程碑   | 关键里程碑 | 达成情况、状态    | 里程碑时间线           |
| 风险阻塞  | 风险与阻塞 | 风险项、阻塞点    | 风险热力图            |
| 下阶段计划 | 下一阶段  | 计划内容、目标    | 甘特图              |
| 需要支持  | 需要的支持 | 资源需求，协调事项  | 需求清单             |

## Quick Reference

| Task                         | Guide                                    | Method |
| ---------------------------- | ---------------------------------------- | ------ |
| Read/analyze content         | `python -m markitdown presentation.pptx` | Python |
| Extract content from files   | `python scripts/extract.py input.docx`   | Python |
| Edit or create from template | Read [editing.md](editing.md)            | Python |
| **Create from scratch**      | **Read [pptxgenjs.md](pptxgenjs.md)**    | **npm (PRIMARY)** |
| Create from scratch (no Node.js) | Read [python_pptx.md](python_pptx.md) | Python (fallback) |
| Validate PPTX structure      | `python scripts/office/validate.py unpacked/ -v` | Python |

***

## Supported Input Sources

This skill can extract content from multiple file types to generate presentations:

### Text Documents

| File Type          | Extensions | Capabilities                           |
| ------------------ | ---------- | -------------------------------------- |
| **Microsoft Word** | `.docx`    | Full text extraction, tables, headings |
| **Markdown**       | `.md`      | Structured text, headings, lists       |
| **Plain Text**     | `.txt`     | Raw text content                       |

### Data Files

| File Type             | Extensions      | Capabilities                       |
| --------------------- | --------------- | ---------------------------------- |
| **Excel Spreadsheet** | `.xlsx`, `.xls` | Table extraction, charts, formulas |
| **CSV**               | `.csv`          | Simple table data extraction       |

### Documents

| File Type | Extensions | Capabilities                   |
| --------- | ---------- | ------------------------------ |
| **PDF**   | `.pdf`     | Text extraction, page analysis |

### Images

| File Type         | Extensions             | Capabilities                               |
| ----------------- | ---------------------- | ------------------------------------------ |
| **Raster Images** | `.jpg`, `.png`, `.gif` | Visual content, OCR text extraction        |
| **Vector Images** | `.svg`                 | Scalable graphics (modern PowerPoint only) |

***

## Reading Content

```bash
# Text extraction from PPTX
python -m markitdown presentation.pptx

# Extract content from Word document
python scripts/extract.py document.docx

# Extract content from PDF
python scripts/extract.py report.pdf

# Extract data from Excel/CSV
python scripts/extract.py data.xlsx

# Extract text from images (OCR)
python scripts/extract.py chart.png --ocr

# Visual overview
python scripts/thumbnail.py presentation.pptx

# Raw XML
python scripts/office/unpack.py presentation.pptx unpacked/
```

***

## Editing Workflow

**Read** **[editing.md](editing.md)** **for full details.**

1. Analyze template with `thumbnail.py`
2. Unpack → manipulate slides → edit content → clean → pack

***

## Creating from Scratch

**Read** **[pptxgenjs.md](pptxgenjs.md)** **for full details.**

**⚠️ PptxGenJS (npm) is the PRIMARY method for creating from scratch.** Use when no template or reference presentation is available. Only fall back to python-pptx if npm/PptxGenJS installation fails and user agrees to downgrade.

***

## Design Ideas

**Don't create boring slides.** Plain bullets on a white background won't impress anyone. Consider ideas from this list for each slide.

### Before Starting

- **Pick a bold, content-informed color palette**: The palette should feel designed for THIS topic. If swapping your colors into a completely different presentation would still "work," you haven't made specific enough choices.
- **Dominance over equality**: One color should dominate (60-70% visual weight), with 1-2 supporting tones and one sharp accent. Never give all colors equal weight.
- **Dark/light contrast**: Dark backgrounds for title + conclusion slides, light for content ("sandwich" structure). Or commit to dark throughout for a premium feel.
- **Commit to a visual motif**: Pick ONE distinctive element and repeat it — rounded image frames, icons in colored circles, thick single-side borders. Carry it across every slide.

### Color Palettes

Choose colors that match your topic — don't default to generic blue. Use these palettes as inspiration. All palettes meet WCAG AA contrast standards (≥4.5:1) for text readability.

| Theme      | Cover/Dark BG | Content BG | Primary  | Secondary | Accent   | Dark Text | Light Text | Success  | Warning  | Danger   |
| ---------- | ------------- | ---------- | -------- | --------- | -------- | --------- | ---------- | -------- | -------- | -------- |
| **Ocean**  | `1A1A2E`      | `F8F7F4`   | `065A82` | `E0F2FE`  | `FFFFFF` | `1A1A2E`  | `FFFFFF`   | `059669` | `D97706` | `DC2626` |
| **Sage**   | `1A1A2E`      | `F8F7F4`   | `5D737E` | `84B59F`  | `FFFFFF` | `1A1A2E`  | `FFFFFF`   | `059669` | `D97706` | `DC2626` |
| **Berry**  | `1A1A2E`      | `F8F7F4`   | `6D2E46` | `ECE2D0`  | `FFFFFF` | `1A1A2E`  | `FFFFFF`   | `059669` | `D97706` | `DC2626` |
| **Cherry** | `1A1A2E`      | `F8F7F4`   | `990011` | `FCF6F5`  | `FFFFFF` | `1A1A2E`  | `FFFFFF`   | `059669` | `D97706` | `DC2626` |

**Color Usage Guidelines:**

- **Cover/Dark BG**: Used for title slides, section dividers, and conclusion slides
- **Content BG**: Used for main content slides
- **Primary**: Main brand color, used for headers, accents, and important highlights
- **Secondary**: Supporting color for charts, icons, and secondary elements
- **Accent**: Highlight color for CTAs and important callouts
- **Dark Text**: Used on light backgrounds
- **Light Text**: Used on dark backgrounds
- **Success/Warning/Danger**: Status indicators for data visualization

### For Each Slide

**Every slide needs a visual element** — image, chart, icon, or shape. Text-only slides are forgettable.

**Layout options:**

- Two-column (text left, illustration on right)
- Icon + text rows (icon in colored circle, bold header, description below)
- 2x2 or 2x3 grid (image on one side, grid of content blocks on other)
- Half-bleed image (full left or right side) with content overlay

**Data display:**

- **Use native PowerPoint charts** (BAR, LINE, PIE, etc.) — fully editable, scalable, no distortion
- Large stat callouts (big numbers 60-72pt with small labels below)
- Comparison columns (before/after, pros/cons, side-by-side options)
- Timeline or process flow (numbered steps, arrows)

**⚠️ AVOID static chart images** — charts exported as PNG/JPG cannot be edited and will appear distorted when resized. Always use `pres.charts.*` methods for data visualization.

**Visual polish:**

- Icons in small colored circles next to section headers
- Italic accent text for key stats or taglines

### Typography

**Choose an interesting font pairing** — don't default to Arial. Pick a header font with personality and pair it with a clean body font.

| Header Font  | Body Font     |
| ------------ | ------------- |
| Georgia      | Calibri       |
| Arial Black  | Arial         |
| Calibri      | Calibri Light |
| Cambria      | Calibri       |
| Trebuchet MS | Calibri       |
| Impact       | Arial         |
| Palatino     | Garamond      |
| Consolas     | Calibri       |

| Element        | Size          |
| -------------- | ------------- |
| Slide title    | 36-44pt bold  |
| Section header | 20-24pt bold  |
| Body text      | 14-16pt       |
| Captions       | 10-12pt muted |

### Spacing

- 0.5" minimum margins
- 0.3-0.5" between content blocks
- Leave breathing room—don't fill every inch

### Visual Hierarchy & Overlap Prevention

**Critical Rule:** Ensure all text elements are fully visible and never overlap with other elements.

**Text-to-Text Spacing:**

- Minimum 0.15" (10-12pt) between lines of text
- Minimum 0.2" (14-16pt) between paragraphs
- Minimum 0.3" between text blocks (headers, body, captions)

**Text-to-Shape/Image Spacing:**

- Minimum 0.2" between text boxes and shapes
- Minimum 0.25" between text boxes and images
- Text must never overlay shapes, lines, or image content
- Use layering order: background → shapes/images → text

**Implementation Guidelines:**

- Always verify text does not extend beyond text box boundaries
- Ensure text boxes have sufficient width to prevent unexpected wrapping
- When overlaying text on images, use semi-transparent text boxes or shadow effects for readability
- Use PowerPoint's "Selection Pane" to verify layer order

### Avoid (Common Mistakes)

- **Don't repeat the same layout** — vary columns, cards, and callouts across slides
- **Don't center body text** — left-align paragraphs and lists; center only titles
- **Don't skimp on size contrast** — titles need 36pt+ to stand out from 14-16pt body
- **Don't default to blue** — pick colors that reflect the specific topic
- **Don't mix spacing randomly** — choose 0.3" or 0.5" gaps and use consistently
- **Don't style one slide and leave the rest plain** — commit fully or keep it simple throughout
- **Don't create text-only slides** — add images, icons, charts, or visual elements; avoid plain title + bullets
- **Don't forget text box padding** — when aligning lines or shapes with text edges, set `margin: 0` on the text box or offset the shape to account for padding
- **Don't use low-contrast elements** — icons AND text need strong contrast against the background; avoid light text on light backgrounds or dark text on dark backgrounds
- **NEVER use accent lines under titles** — these are a hallmark of AI-generated slides; use whitespace or background color instead
- **NEVER use static images for charts** — charts as PNG/JPG cannot be edited and will distort. Use native PowerPoint charts via `pres.charts.BAR`, `pres.charts.LINE`, etc.

***

## QA (Required)

**Assume there are problems. Your job is to find them.**

Your first render is almost never correct. Approach QA as a bug hunt, not a confirmation step. If you found zero issues on first inspection, you weren't looking hard enough.

### Structural Validation (MANDATORY for all methods)

**Must pass before content QA.** Run after generating the PPTX file:

```bash
python scripts/office/unpack.py output.pptx unpacked/
python scripts/office/validate.py unpacked/ -v
python scripts/validate_slides.py unpacked/
```

If `validate.py` reports FAILED, **fix the errors and regenerate** — do not deliver a broken file. Common fixes:
- Broken references → remove or fix the reference target
- Missing Content_Types → add the missing Override/Default entry
- Duplicate IDs → renumber the conflicting ID

After fixing, repack:
```bash
python scripts/office/pack.py unpacked/ output.pptx
```

### Slide Count Validation

```bash
python scripts/validate_slides.py unpacked/
```

**Validation targets** (see Content Constraints for definitions):

- Below minimum or above recommended: warning
- Exceeding hard limit: error

### Content QA

```bash
python -m markitdown output.pptx
python scripts/validate_slides.py unpacked/
```

Check for missing content, typos, wrong order.

**When using templates, check for leftover placeholder text:**

```bash
python -m markitdown output.pptx | grep -iE "xxxx|lorem|ipsum|this.*(page|slide).*layout"
```

If grep returns results, fix them before declaring success.

***

## Dependencies

- `npm install -g pptxgenjs` - **PRIMARY** for creating from scratch (must attempt first)
- `pip install "markitdown[pptx]"` - text extraction (PPTX)
- `pip install Pillow` - thumbnail grids
- `pip install python-pptx` - pure Python PPTX generation (fallback only)
- `pip install lxml defusedxml` - XML validation
- `pip install python-docx` - Word document extraction
- `pip install PyPDF2` - PDF extraction
- `pip install pandas openpyxl xlrd` - Excel/CSV extraction
- `pip install pytesseract` - OCR text extraction from images
- Tesseract OCR engine - required for image text extraction
