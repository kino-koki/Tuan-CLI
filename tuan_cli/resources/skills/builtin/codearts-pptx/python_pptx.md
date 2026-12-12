# python-pptx Fallback Guide

Use when Node.js/PptxGenJS is unavailable. Generates PPTX via pure Python — no external runtime required.

## Setup

```bash
pip install python-pptx lxml
```

## Basic Structure

```python
from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE

prs = Presentation()
prs.slide_width = Inches(10)
prs.slide_height = Inches(5.625)

slide = prs.slides.add_slide(prs.slide_layouts[6])  # Blank layout
prs.save("output.pptx")
```

## Layout Dimensions

- 16:9 → `Inches(10)` × `Inches(5.625)` (default)
- 4:3 → `Inches(10)` × `Inches(7.5)`

---

## Text & Formatting

```python
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN

txBox = slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(9), Inches(0.6))
tf = txBox.text_frame
tf.word_wrap = True

p = tf.paragraphs[0]
p.text = "Slide Title"
p.font.size = Pt(36)
p.font.bold = True
p.font.color.rgb = RGBColor(0x1A, 0x1A, 0x2E)
p.alignment = PP_ALIGN.LEFT
```

### Rich Text (Multiple Runs)

```python
p = tf.paragraphs[0]
run1 = p.add_run()
run1.text = "Bold part"
run1.font.bold = True
run1.font.size = Pt(16)

run2 = p.add_run()
run2.text = " Normal part"
run2.font.size = Pt(16)
```

### Bullets

```python
from pptx.enum.text import PP_ALIGN

items = ["First item", "Second item", "Third item"]
for i, item in enumerate(items):
    if i == 0:
        p = tf.paragraphs[0]
    else:
        p = tf.add_paragraph()
    p.text = item
    p.level = 0
    p.font.size = Pt(14)
```

---

## Shapes

```python
from pptx.enum.shapes import MSO_SHAPE

shape = slide.shapes.add_shape(
    MSO_SHAPE.RECTANGLE,
    Inches(0.5), Inches(1), Inches(3), Inches(2)
)
shape.fill.solid()
shape.fill.fore_color.rgb = RGBColor(0x06, 0x5A, 0x82)
shape.line.fill.background()  # No border

# Rounded rectangle
shape = slide.shapes.add_shape(
    MSO_SHAPE.ROUNDED_RECTANGLE,
    Inches(1), Inches(1), Inches(3), Inches(2)
)
```

---

## Tables

```python
rows, cols = 3, 2
table = slide.shapes.add_table(rows, cols, Inches(1), Inches(1), Inches(8), Inches(2)).table

table.cell(0, 0).text = "Header 1"
table.cell(0, 1).text = "Header 2"
table.cell(1, 0).text = "Cell 1"
table.cell(1, 1).text = "Cell 2"

for cell in table.rows[0].cells:
    for paragraph in cell.text_frame.paragraphs:
        paragraph.font.bold = True
        paragraph.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    cell.fill.solid()
    cell.fill.fore_color.rgb = RGBColor(0x06, 0x5A, 0x82)
```

---

## Charts

```python
from pptx.chart.data import CategoryChartData

chart_data = CategoryChartData()
chart_data.categories = ["Q1", "Q2", "Q3", "Q4"]
chart_data.add_series("Sales", (4500, 5500, 6200, 7100))

chart_frame = slide.shapes.add_chart(
    1,  # XL_CHART_TYPE.COLUMN_CLUSTERED
    Inches(0.5), Inches(1), Inches(9), Inches(4),
    chart_data
)
chart = chart_frame.chart
chart.has_legend = False
```

Chart type constants:
- `1` — Column clustered
- `4` — Line
- `5` — Pie
- `27` — Doughnut
- `-4169` — Bar clustered

---

## Slide Background

```python
background = slide.background
fill = background.fill
fill.solid()
fill.fore_color.rgb = RGBColor(0x1A, 0x1A, 0x2E)
```

---

## Images

```python
slide.shapes.add_picture(
    "image.png",
    Inches(1), Inches(1), Inches(5), Inches(3)
)
```

---

## Common Pitfalls

1. **NEVER use `#` prefix in RGBColor** — use hex integers: `RGBColor(0xFF, 0x00, 0x00)`, not `RGBColor("#FF0000")`
2. **Always set `slide_width` and `slide_height`** before adding slides — default is 10"×7.5" (4:3)
3. **Use layout index 6** for blank slides — `prs.slide_layouts[6]`
4. **`add_paragraph()` vs `paragraphs[0]`** — first paragraph already exists, use `paragraphs[0]` for it, `add_paragraph()` for subsequent ones
5. **Shape IDs are auto-assigned** — never manually set shape IDs
6. **Save before validation** — always `prs.save()` then run structural validation

---

## Post-Generation Validation (MANDATORY)

After saving the PPTX, run structural validation to ensure the file can be opened:

```bash
python scripts/office/unpack.py output.pptx unpacked/
python scripts/office/validate.py unpacked/ -v
python scripts/validate_slides.py unpacked/
```

If validation fails, fix the script and regenerate. Do NOT deliver a file that fails validation.