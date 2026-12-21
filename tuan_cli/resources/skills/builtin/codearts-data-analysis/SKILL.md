---
name: data-analysis
description: Analyze Excel (.xlsx/.xls) and CSV files using DuckDB SQL engine. Activate on (1) file upload prompts ("User uploaded file paths are:"), or (2) .xlsx/.xls/.csv file references combined with analysis requests (queries, statistics, aggregation, joins, export).
allowed-tools: Bash, Read
x-origin: CodeArts Agent (华为)
x-source-path: data-analysis
---

# Data Analysis

Analyze structured data (Excel/CSV) using DuckDB SQL engine. Supports schema inspection, statistical analysis, SQL querying, and multi-format export.

## Overview

This skill provides data analysis capabilities for user-uploaded files:

| Capability | Description |
|------------|-------------|
| **Schema Inspection** | View sheets, columns, data types, row counts |
| **SQL Queries** | Full DuckDB SQL support (joins, CTEs, window functions) |
| **Statistics** | Numeric and categorical summaries |
| **Multi-file Analysis** | Cross-file joins across different sources |
| **Export** | Automatically export query/summary results to CSV, JSON, or Markdown after analysis |

## Prerequisites

- **File path from prompt (preferred)**: Extract file path directly from user's prompt (absolute path, relative path, or filename)
- **Fallback to default directories**: If no path specified in prompt, check `/tmp/inputs/` (preferred) and `/mnt/user-data/uploads/`
- **Supported formats** (required): `.xlsx`, `.xls`, `.csv` only
- **File validation**: If no file provided or unsupported format given, skill will notify user
- Python script available at `{{current_skill_dir_path}}/scripts/analyze.py`

### Supported File Formats

| Format | Extension | Description |
|--------|-----------|-------------|
| Excel Workbook | `.xlsx` | Modern Excel format (Excel 2007+) |
| Excel 97-2003 | `.xls` | Legacy Excel format |
| CSV | `.csv` | Comma-separated values |

> [!WARNING]
> Only `.xlsx`, `.xls`, and `.csv` files are supported. Other formats (`.json`, `.parquet`, `.txt`, etc.) will be rejected with a clear error message.

## Inputs

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `files` | string[] | Yes | Paths to Excel/CSV files. Priority: 1) Path from user's prompt (absolute/relative/filename), 2) Default upload directories if not specified in prompt |
| `action` | enum | Yes | `inspect`, `query`, or `summary` |
| `sql` | string | Conditional | SQL query (required for `query` action) |
| `table` | string | Conditional | Table name (required for `summary` action) |
| `output-file` | string | No | Export path (format auto-detected from extension) |

> [!NOTE]
> **Placeholders used below:**
> - `{{file_path}}` — the resolved path to the first input file when multiple files are provided

## Workflow

### Step 1: Extract File Path from Prompt

**Objective**: Get the file path from user's request

**Process Flow:**
1. Extract file path directly from user's prompt (look for paths like `D:/data.xlsx`, `./file.csv`, or `data.xlsx`)
2. If no path found in prompt, check default directories (`/tmp/inputs/`, `/mnt/user-data/uploads/`)
3. Validate file exists and format is supported (`.xlsx`, `.xls`, `.csv`)
4. If no file provided or format unsupported, notify user immediately

> [!IMPORTANT]
> **Always check user's prompt first for file path.** If user mentions a specific file but the path is unclear, ask for clarification.

### Step 2: Inspect File Structure

**Objective**: Understand schema before analysis

**Process Flow:**
1. Execute inspect action with validated file path
2. Parse returned schema information
3. Present schema to user

**Execution Command:**

```bash
python {{current_skill_dir_path}}/scripts/analyze.py \
  --files {{file_path}} \
  --action inspect
```

**Expected Response:**
- Sheet names (Excel) or filename (CSV)
- Column names with data types
- Non-null counts per column
- Row count per sheet/file
- Sample data (first 5 rows)

---

### Step 2: Execute Analysis

**Objective**: Perform SQL query or statistical summary

#### Option A: SQL Query

**Use for**: Custom filtering, aggregation, joins, complex analysis

```bash
python {{current_skill_dir_path}}/scripts/analyze.py \
  --files {{file_path}} \
  --action query \
  --sql "{{sql_query}}" \
  --output-file output/query-result.csv
```

**Example Queries:**

| Use Case | SQL Pattern |
|----------|-------------|
| Aggregation | `SELECT category, COUNT(*), AVG(amount) FROM table GROUP BY category` |
| Filtering | `SELECT * FROM table WHERE amount > 1000` |
| Joins | `SELECT a.*, b.name FROM orders a JOIN customers b ON a.cid = b.id` |
| Window functions | `SELECT *, RANK() OVER (ORDER BY amount DESC) FROM sales` |

#### Option B: Statistical Summary

**Use for**: Quick data profiling without writing SQL

```bash
python {{current_skill_dir_path}}/scripts/analyze.py \
  --files {{file_path}} \
  --action summary \
  --table {{table_name}} \
  --output-file output/summary-result.md
```

**Expected Response:**

| Column Type | Statistics Provided |
|-------------|---------------------|
| Numeric | count, mean, std, min, 25%, 50%, 75%, max, nulls |
| String | count, unique, top value, frequency, nulls |

> [!IMPORTANT]
> Do NOT read the Python file directly. Always invoke it with parameters.

**Supported Export Formats:**

| Extension | Format |
|-----------|--------|
| `.csv` | Comma-separated values |
| `.json` | JSON array of records |
| `.md` | Markdown table |

---

### Step 4: Export and Present Results

**Objective**: Export analysis results to file, then communicate findings clearly to user

**Output Directory (MANDATORY):** Save all exported files to `{workspace_root}/output/`. Workspace root = the current working directory of the runtime environment. Create `output/` if not exists. Always use absolute path. If user explicitly specifies an output file path, use the user's path as-is.

**Process Flow:**
1. After `query` or `summary` analysis completes, export results to a file via `--output-file`
2. Read the exported file to present contents to the user
3. Explain key findings in plain language
4. Suggest follow-up analyses for interesting patterns

**Output Requirements:**
- **Export** `query` and `summary` results to a file using `--output-file` **only when the output contains formatted data** (tables, multiple rows/columns, or structured content that benefits from a downloadable file).
- **Do NOT export** when the result is a single scalar, a short sentence, or a simple one-line answer (e.g., `SELECT COUNT(*)`, `SELECT MAX(amount)`).
- Supported formats: `.csv`, `.json`, `.md`
- Present query results as formatted tables when not exported
- Include the exported file path in your response **only when a file is actually created**

**Output Path Checklist (verify before completing):**
- [ ] Exported file is saved under `{workspace_root}/output/` (not the current root directory)
- [ ] `output/` directory exists; if not, it was created before writing
- [ ] File path returned to user is an absolute path under `output/`

## File Path Resolution

The skill resolves file paths using the following priority:

### Priority 1: Path from User's Prompt (Preferred)

First, attempt to extract the file path directly from the user's request:

| Path Type | Example | Resolution |
|-----------|---------|------------|
| **Absolute path** | `D:/excel_test/sales_data.xlsx` | Used as-is if exists |
| **Relative path** | `./data/sales.xlsx` | Resolved relative to current working directory |
| **Filename only** | `sales_data.xlsx` | If user mentions a specific filename |

> [!IMPORTANT]
> Always check the user's prompt first for file path information before falling back to default directories.

### Priority 2: Default Upload Directories (Fallback)

If no path is specified in the prompt, check these default locations:

| Path Type | Example | Resolution |
|-----------|---------|------------|
| **`/tmp/inputs/`** (preferred) | `data.xlsx` → `/tmp/inputs/data.xlsx` | OpenCode default upload path |
| **`/mnt/user-data/uploads/`** (legacy) | `data.xlsx` → `/mnt/user-data/uploads/data.xlsx` | Legacy path |

> [!TIP]
> When a user uploads files without specifying paths, ask them for the file location or check the default upload directories.

## Table Naming

- **Excel**: Each sheet becomes a table named after the sheet (e.g., `Sheet1`, `Sales`)
- **CSV**: Table name is filename without extension (e.g., `data.csv` → `data`)
- **Multi-file**: All tables available in same query context, enabling cross-file joins
- **Special chars**: Auto-sanitized (spaces → underscores). Use double quotes for names starting with numbers: `"2024_Sales"`

## Analysis Patterns

### Pattern 1: Basic Exploration

| Task | SQL |
|------|-----|
| Row count | `SELECT COUNT(*) FROM {{table}}` |
| Distinct values | `SELECT DISTINCT {{column}} FROM {{table}}` |
| Value distribution | `SELECT {{column}}, COUNT(*) FROM {{table}} GROUP BY {{column}}` |
| Date range | `SELECT MIN({{date_col}}), MAX({{date_col}}) FROM {{table}}` |

### Pattern 2: Aggregation & Grouping

```sql
-- Revenue by category and month
SELECT category, DATE_TRUNC('month', order_date) as month,
       SUM(revenue) as total_revenue
FROM Sales
GROUP BY category, month
ORDER BY month, total_revenue DESC

-- Top N customers by spend
SELECT customer_name, SUM(amount) as total_spend
FROM Orders GROUP BY customer_name
ORDER BY total_spend DESC LIMIT {{n}}
```

### Pattern 3: Cross-file Joins

```bash
# Using filenames (assumes files in default upload directory /tmp/inputs/)
python {{current_skill_dir_path}}/scripts/analyze.py \
  --files orders.csv customers.xlsx \
  --action query \
  --sql "SELECT c.region, AVG(o.amount) as avg_order_value
         FROM orders o
         JOIN Customers c ON o.customer_id = c.id
         GROUP BY c.region" \
  --output-file output/region-avg-order.csv

# Or using full paths
python {{current_skill_dir_path}}/scripts/analyze.py \
  --files /tmp/inputs/orders.csv /tmp/inputs/customers.xlsx \
  --action query \
  --sql "SELECT c.region, AVG(o.amount) as avg_order_value
         FROM orders o
         JOIN Customers c ON o.customer_id = c.id
         GROUP BY c.region" \
  --output-file output/region-avg-order.csv
```

### Pattern 4: Window Functions

```sql
-- Running total and rank
SELECT order_date, amount,
       SUM(amount) OVER (ORDER BY order_date) as running_total,
       RANK() OVER (ORDER BY amount DESC) as amount_rank
FROM Sales
```

### Pattern 5: Pivot-style Analysis

```sql
-- Monthly revenue by category
SELECT category,
       SUM(CASE WHEN MONTH(date) = 1 THEN revenue END) as Jan,
       SUM(CASE WHEN MONTH(date) = 2 THEN revenue END) as Feb,
       SUM(CASE WHEN MONTH(date) = 3 THEN revenue END) as Mar
FROM Sales
GROUP BY category
```

## Examples

### Example 1: Sales Data Analysis

**Scenario**: User uploads `sales_2024.xlsx` (sheets: `Orders`, `Products`, `Customers`) and asks: "Show top products by revenue and monthly trends."

**Execution:**

```markdown
Step 1: Inspect schema
→ analyze.py --action inspect

Step 2: Top products by revenue (exported to CSV)
→ analyze.py --action query --sql "SELECT p.product_name, SUM(o.quantity * o.unit_price) as revenue FROM Orders o JOIN Products p ON o.product_id = p.id GROUP BY p.product_name ORDER BY revenue DESC LIMIT 10" --output-file output/top-products.csv

Step 3: Monthly revenue trends (exported to CSV)
→ analyze.py --action query --sql "SELECT DATE_TRUNC('month', order_date) as month, SUM(quantity * unit_price) as revenue FROM Orders GROUP BY month ORDER BY month" --output-file output/monthly-trends.csv

Step 4: Statistical summary of Orders table (exported to Markdown)
→ analyze.py --action summary --table Orders --output-file output/orders-summary.md
```

### Example 2: Multi-file Analysis

**Scenario**: User uploads `orders.csv` and `customers.xlsx`, asks: "Which region has highest average order value?"

```bash
# Using default upload directory (/tmp/inputs/)
python {{current_skill_dir_path}}/scripts/analyze.py \
  --files orders.csv customers.xlsx \
  --action query \
  --sql "SELECT c.region, AVG(o.amount) as avg_order_value, COUNT(*) as order_count
         FROM orders o
         JOIN Customers c ON o.customer_id = c.id
         GROUP BY c.region
         ORDER BY avg_order_value DESC" \
  --output-file output/region-order-value.csv

# Or with full paths
python {{current_skill_dir_path}}/scripts/analyze.py \
  --files /tmp/inputs/orders.csv /tmp/inputs/customers.xlsx \
  --action query \
  --sql "SELECT c.region, AVG(o.amount) as avg_order_value, COUNT(*) as order_count
         FROM orders o
         JOIN Customers c ON o.customer_id = c.id
         GROUP BY c.region
         ORDER BY avg_order_value DESC" \
  --output-file output/region-order-value.csv
```

## Error Handling

| Error Scenario | Cause | Solution |
|---------------|-------|----------|
| No file provided | User didn't specify any file | Ask user to provide a file path or upload a file |
| Unsupported file format | File is not `.xlsx`, `.xls`, or `.csv` | Notify user that only Excel (.xlsx/.xls) and CSV files are supported; ask them to convert the file |
| File not found | Path incorrect or file not uploaded | First, check user's prompt for file path. If not specified, verify file exists in `/tmp/inputs/` or `/mnt/user-data/uploads/`, or ask user for the full path |
| Invalid SQL | Syntax error in query | Check SQL syntax; validate table/column names from inspect |
| Table not found | Wrong sheet/table name | Run inspect action to see available tables |
| Out of memory | File too large | DuckDB handles 100MB+ efficiently; check available disk space |
| Export format error | Unsupported extension | Use `.csv`, `.json`, or `.md` only |

## Notes

| Topic | Details |
|-------|---------|
| **SQL Support** | Full DuckDB: window functions, CTEs, subqueries, aggregations |
| **Date Handling** | Excel dates auto-parsed; use `DATE_TRUNC`, `EXTRACT` |
| **Large Files** | 100MB+ handled efficiently without full memory load |
| **Column Names** | Use double quotes for names with spaces: `"Column Name"`. Single quotes `'Column Name'` and brackets `[Column Name]` are also supported and will be auto-converted. |
