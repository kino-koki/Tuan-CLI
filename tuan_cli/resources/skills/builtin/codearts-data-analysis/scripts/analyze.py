"""
Data Analysis Script using DuckDB.

Analyzes Excel (.xlsx/.xls) and CSV files using DuckDB's in-process SQL engine.
Supports schema inspection, SQL queries, statistical summaries, and result export.
"""

import argparse
import csv
import json
import logging
import os
import re
import subprocess
import sys

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger(__name__)

# Default upload directories (in order of preference)
DEFAULT_UPLOAD_DIRS = [
    "/tmp/inputs/",  # OpenCode and other AI tools default
    "/mnt/user-data/uploads/",  # Legacy/Claude Code default
]

SUPPORTED_EXTENSIONS = {".xlsx", ".xls", ".csv"}


def resolve_file_path(file_path: str) -> str:
    """
    Resolve file path, supporting both absolute paths and relative paths.

    If the path is absolute and exists, return it as-is.
    If the path is relative, try to find it in default upload directories.
    """
    # If it's already an absolute path that exists, use it
    if os.path.isabs(file_path) and os.path.exists(file_path):
        return file_path

    # If it's a relative path, try default upload directories
    for upload_dir in DEFAULT_UPLOAD_DIRS:
        # Normalize the directory path to use OS-specific separator
        normalized_dir = os.path.normpath(upload_dir)
        full_path = os.path.join(normalized_dir, file_path)
        if os.path.exists(full_path):
            return full_path

    # Return original path if not found (will be handled later with error)
    return file_path


try:
    import duckdb
except ImportError:
    logger.error("duckdb is not installed. Installing...")
    # 走 subprocess 工厂 (child_guard.install() patch 的 Popen.__init__ 覆盖),
    # 不用 os.system 绕过进程级出网强制层。
    subprocess.run([sys.executable, "-m", "pip", "install", "duckdb", "openpyxl", "-q"],
                   check=False)
    import duckdb

try:
    import openpyxl  # noqa: F401
except ImportError:
    logger.error("openpyxl is not installed. Installing...")
    subprocess.run([sys.executable, "-m", "pip", "install", "openpyxl", "-q"],
                   check=False)

try:
    import pandas  # noqa: F401
except ImportError:
    logger.error("pandas is not installed. Installing...")
    subprocess.run([sys.executable, "-m", "pip", "install", "pandas", "-q"],
                   check=False)


def validate_files(files: list[str]) -> tuple[list[str], list[str], list[str]]:
    """
    Validate file list and categorize files.

    Returns:
        Tuple of (valid_files, not_found_files, unsupported_files)
    """
    valid_files = []
    not_found_files = []
    unsupported_files = []

    for file_path in files:
        if not os.path.exists(file_path):
            not_found_files.append(file_path)
            continue

        ext = os.path.splitext(file_path)[1].lower()
        if ext in SUPPORTED_EXTENSIONS:
            valid_files.append(file_path)
        else:
            unsupported_files.append((file_path, ext))

    return valid_files, not_found_files, unsupported_files


def sanitize_table_name(name: str) -> str:
    """Sanitize a sheet/file name into a valid SQL table name."""
    sanitized = re.sub(r"[^\w]", "_", name)
    if sanitized and sanitized[0].isdigit():
        sanitized = f"t_{sanitized}"
    return sanitized


# Dangerous DuckDB functions/patterns that can access the filesystem or system
_BLOCKED_SQL_PATTERNS = [
    # File-reading functions
    r"\bread_csv_auto\s*\(",
    r"\bread_csv_defaults\s*\(",
    r"\bread_csv\s*\(",
    r"\bread_parquet\s*\(",
    r"\bread_json_auto\s*\(",
    r"\bread_json\s*\(",
    r"\bread_xlsx\s*\(",
    r"\bread_text\s*\(",
    r"\bread_blob\s*\(",
    # File writing
    r"\bCOPY\b.*\bTO\b",
    # System access
    r"\bshell\s*\(",
    r"\bgetenv\s*\(",
    # External connections
    r"\bATTACH\s",
    r"\bDETACH\s",
    # Extension loading
    r"\bINSTALL\s",
    r"\bLOAD\s",
]

_BLOCKED_SQL_REGEX = re.compile(
    "|".join(_BLOCKED_SQL_PATTERNS), re.IGNORECASE | re.DOTALL
)


def _validate_sql_safety(sql: str) -> str | None:
    """Validate that SQL does not contain dangerous function calls.

    Returns an error message string if unsafe, or None if safe.
    """
    match = _BLOCKED_SQL_REGEX.search(sql)
    if match:
        return (
            f"SQL query contains disallowed function/pattern: '{match.group()}'"
            "\nOnly SELECT queries against loaded tables are permitted."
        )
    return None


def _quote_identifier(name: str) -> str:
    """Safely quote a SQL identifier (table/column name) by escaping internal double quotes."""
    # Escape any double quotes by doubling them (SQL standard)
    escaped = name.replace('"', '""')
    return f'"{escaped}"'


def _quote_string(s: str) -> str:
    """Safely quote a SQL string literal by escaping internal single quotes."""
    escaped = s.replace("'", "''")
    return f"'{escaped}'"


def load_files(con: duckdb.DuckDBPyConnection, files: list[str]) -> dict[str, str]:
    """
    Load Excel/CSV files into DuckDB tables.

    Returns a mapping of original_name -> sanitized_table_name.
    """
    table_map: dict[str, str] = {}

    # Check if any files provided
    if not files:
        logger.error("No files provided. Please specify at least one file.")
        logger.error("Supported formats: .xlsx, .xls, .csv")
        return table_map

    # Validate files
    valid_files, not_found_files, unsupported_files = validate_files(files)

    # Report not found files
    for file_path in not_found_files:
        logger.error(f"File not found: {file_path}")

    # Report unsupported files
    for file_path, ext in unsupported_files:
        logger.error(f"Unsupported file format '{ext}': {file_path}")

    # If there are unsupported files, show supported formats
    if unsupported_files:
        logger.error("\nThis skill only supports the following file formats:")
        logger.error("  - .xlsx (Excel workbook)")
        logger.error("  - .xls  (Excel 97-2003 workbook)")
        logger.error("  - .csv  (Comma-separated values)")

    # If no valid files, return empty map
    if not valid_files:
        if not_found_files and not unsupported_files:
            logger.error("\nNo valid files found. Please check the file paths.")
        elif unsupported_files:
            logger.error(
                "\nPlease convert your file to one of the supported formats and try again."
            )
        return table_map

    logger.info("Loading files...")

    # Load valid files
    for file_path in valid_files:
        ext = os.path.splitext(file_path)[1].lower()

        if ext in (".xlsx", ".xls"):
            _load_excel(con, file_path, table_map)
        elif ext == ".csv":
            _load_csv(con, file_path, table_map)

    return table_map


def _load_excel(
    con: duckdb.DuckDBPyConnection, file_path: str, table_map: dict[str, str]
) -> None:
    """Load all sheets from an Excel file into DuckDB tables."""
    import pandas as pd

    # Read all sheets using pandas
    try:
        xls = pd.ExcelFile(file_path)
        sheet_names = xls.sheet_names
    except Exception as e:
        logger.error(f"  Failed to read Excel file: {e}")
        return

    for sheet_name in sheet_names:
        table_name = sanitize_table_name(sheet_name)

        # Handle duplicate table names
        original_table_name = table_name
        counter = 1
        while table_name in table_map.values():
            table_name = f"{original_table_name}_{counter}"
            counter += 1

        try:
            # Read sheet into pandas DataFrame
            df = pd.read_excel(file_path, sheet_name=sheet_name)

            # Create table from DataFrame
            con.register("temp_df", df)
            con.execute(f'CREATE TABLE {_quote_identifier(table_name)} AS SELECT * FROM temp_df')
            con.unregister("temp_df")

            table_map[sheet_name] = table_name
            row_count = con.execute(f'SELECT COUNT(*) FROM {_quote_identifier(table_name)}').fetchone()[
                0
            ]
            logger.info(
                f"  Loaded sheet '{sheet_name}' -> table '{table_name}' ({row_count} rows)"
            )
        except Exception as e:
            logger.warning(f"  Failed to load sheet '{sheet_name}': {e}")


def _load_csv(
    con: duckdb.DuckDBPyConnection, file_path: str, table_map: dict[str, str]
) -> None:
    """Load a CSV file into a DuckDB table."""
    base_name = os.path.splitext(os.path.basename(file_path))[0]
    table_name = sanitize_table_name(base_name)

    # Handle duplicate table names
    original_table_name = table_name
    counter = 1
    while table_name in table_map.values():
        table_name = f"{original_table_name}_{counter}"
        counter += 1

    try:
        con.execute(
            f"""
            CREATE TABLE {_quote_identifier(table_name)} AS
            SELECT * FROM read_csv_auto({_quote_string(file_path)})
        """
        )
        table_map[base_name] = table_name
        row_count = con.execute(f'SELECT COUNT(*) FROM {_quote_identifier(table_name)}').fetchone()[0]
        logger.info(
            f"  Loaded CSV '{base_name}' -> table '{table_name}' ({row_count} rows)"
        )
    except Exception as e:
        logger.warning(f"  Failed to load CSV '{base_name}': {e}")


def action_inspect(con: duckdb.DuckDBPyConnection, table_map: dict[str, str]) -> str:
    """Inspect the schema of all loaded tables."""
    output_parts = []

    for original_name, table_name in table_map.items():
        output_parts.append(f"\n{'=' * 60}")
        output_parts.append(f'Table: {original_name} (SQL name: "{table_name}")')
        output_parts.append(f"{'=' * 60}")

        # Get row count
        row_count = con.execute(f'SELECT COUNT(*) FROM {_quote_identifier(table_name)}').fetchone()[0]
        output_parts.append(f"Rows: {row_count}")

        # Get column info
        columns = con.execute(f'DESCRIBE {_quote_identifier(table_name)}').fetchall()
        output_parts.append(f"\nColumns ({len(columns)}):")
        output_parts.append(f"{'Name':<30} {'Type':<15} {'Nullable'}")
        output_parts.append(f"{'-' * 30} {'-' * 15} {'-' * 8}")
        for col in columns:
            col_name, col_type, nullable = col[0], col[1], col[2]
            output_parts.append(f"{col_name:<30} {col_type:<15} {nullable}")

        # Get non-null counts per column
        col_names = [col[0] for col in columns]
        non_null_parts = []
        for c in col_names:
            non_null_parts.append(f'COUNT({_quote_identifier(c)}) as {_quote_identifier(c)}')
        non_null_sql = f'SELECT {", ".join(non_null_parts)} FROM {_quote_identifier(table_name)}'
        try:
            non_null_counts = con.execute(non_null_sql).fetchone()
            output_parts.append(f"\nNon-null counts:")
            for i, c in enumerate(col_names):
                output_parts.append(f"  {c}: {non_null_counts[i]} / {row_count}")
        except Exception:
            pass

        # Sample data (first 5 rows)
        output_parts.append(f"\nSample data (first 5 rows):")
        try:
            sample = con.execute(f'SELECT * FROM {_quote_identifier(table_name)} LIMIT 5').fetchdf()
            output_parts.append(sample.to_string(index=False))
        except Exception:
            sample = con.execute(f'SELECT * FROM {_quote_identifier(table_name)} LIMIT 5').fetchall()
            header = [col[0] for col in columns]
            output_parts.append("  " + " | ".join(header))
            for row in sample:
                output_parts.append("  " + " | ".join(str(v) for v in row))

    result = "\n".join(output_parts)
    print(result)
    return result


def normalize_sql(sql: str, column_names: list[str] | None = None) -> str:
    """
    Normalize SQL to DuckDB standard syntax, handling shell quote issues.

    Converts:
    - 'Column Name' -> "Column Name" (single-quoted column names to DuckDB double quotes)
    - [Column Name] -> "Column Name" (SQL Server style to DuckDB)
    - "string" -> 'string' (double-quoted strings when not matching known columns)
    """
    result = sql

    # Build set of known column names for smart quote detection
    known_columns = {c.lower() for c in (column_names or [])}

    # SQL keywords that should never be treated as column names
    sql_keywords = {'select', 'from', 'where', 'and', 'or', 'not', 'null', 'true', 'false',
                    'order', 'group', 'by', 'asc', 'desc', 'limit', 'offset', 'join',
                    'inner', 'outer', 'left', 'right', 'full', 'on', 'as', 'having',
                    'union', 'all', 'distinct', 'between', 'in', 'is', 'like', 'exists',
                    'case', 'when', 'then', 'else', 'end', 'if', 'cast', 'with', 'values'}

    date_format_pattern = re.compile(r'%[YmdHMSaAbBwpWjUI]')

    def is_likely_string_value(content: str) -> bool:
        """Determine if content looks like a string value rather than identifier."""
        content_lower = content.lower()

        # Empty
        if not content:
            return False

        # Known column name -> identifier
        if content_lower in known_columns:
            return False

        # SQL keyword -> neither (will be handled specially)
        if content_lower in sql_keywords:
            return False

        # Contains date format specifiers -> string value
        if date_format_pattern.search(content):
            return True

        # Contains CJK characters (Chinese, Japanese, Korean) -> likely string value
        # CJK range: U+4E00 - U+9FFF
        if any('\u4e00' <= c <= '\u9fff' for c in content):
            return True

        # Contains spaces and is short -> likely descriptive label, string value
        if ' ' in content and len(content) <= 30:
            return True

        # Short phrase with common label words -> string value
        label_words = ['only', 'both', 'diff', 'same', 'new', 'old', 'add', 'del',
                       'modified', 'unchanged', 'added', 'removed', 'left', 'right']
        if any(word in content_lower for word in label_words):
            return True

        # All uppercase short word -> likely an abbreviation/enum value
        if content.isupper() and len(content) <= 10 and content.isalpha():
            return True

        # Capitalized single word -> could be enum value
        if content[0].isupper() and content[1:].islower() and len(content) <= 20:
            return True

        return False

    # Phase 1: Handle "content" - convert to 'content' if it looks like string value
    def replace_double_quoted(match):
        content = match.group(1)
        content_lower = content.lower()

        # Keep as identifier if it's a known column
        if content_lower in known_columns:
            return f'"{content}"'

        # Keep SQL keywords as-is (though unlikely to be quoted)
        if content_lower in sql_keywords:
            return f'"{content}"'

        # Check if it looks like a string value
        if is_likely_string_value(content):
            return f"'{content}'"

        # Default: keep as identifier
        return f'"{content}"'

    # Replace double-quoted strings, but be careful not to replace already-correct identifiers
    result = re.sub(r'"([^"]+)"', replace_double_quoted, result)

    # Phase 2: Handle 'content' - convert to "content" if it looks like column name
    def replace_single_quoted(match):
        content = match.group(1)
        content_lower = content.lower()

        # If it's a known column name, convert to double quotes
        if content_lower in known_columns:
            return f'"{content}"'

        # If it contains special characters or spaces, likely a column name
        if ' ' in content or any(c in content for c in '-_/'):
            return f'"{content}"'

        # Keep as string literal
        return f"'{content}'"

    result = re.sub(r"'([^']+)'", replace_single_quoted, result)

    # Phase 3: Convert [Column Name] to "Column Name"
    result = re.sub(r'\[([^\]]+)\]', r'"\1"', result)

    return result


def action_query(
    con: duckdb.DuckDBPyConnection,
    sql: str,
    table_map: dict[str, str],
    output_file: str | None = None,
) -> str:
    """Execute a SQL query and return/export results."""
    # Collect all column names from all tables for smart quote detection
    all_columns = set()
    for table_name in table_map.values():
        try:
            cols = con.execute(f'DESCRIBE {_quote_identifier(table_name)}').fetchall()
            all_columns.update(c[0] for c in cols)
        except Exception:
            pass

    # Normalize SQL with column name awareness
    modified_sql = normalize_sql(sql, list(all_columns))

    # Validate SQL safety - block dangerous functions
    safety_error = _validate_sql_safety(modified_sql)
    if safety_error:
        print(safety_error)
        return safety_error

    # Replace original sheet/file names with sanitized table names in SQL
    for original_name, table_name in sorted(
        table_map.items(), key=lambda x: len(x[0]), reverse=True
    ):
        if original_name != table_name:
            # First, replace double-quoted original names: "2024 Sales" -> "t_2024_Sales"
            modified_sql = re.sub(
                rf'"{re.escape(original_name)}"',
                f'"{table_name}"',
                modified_sql,
            )
            # Then, replace unquoted original names: 2024 Sales -> "t_2024_Sales"
            modified_sql = re.sub(
                rf"\b{re.escape(original_name)}\b",
                f'"{table_name}"',
                modified_sql,
            )

    try:
        result = con.execute(modified_sql)
        columns = [desc[0] for desc in result.description]
        rows = result.fetchall()
    except Exception as e:
        error_msg = f"SQL Error: {e}\n\nAvailable tables:\n"
        for orig, tbl in table_map.items():
            cols = con.execute(f'DESCRIBE {_quote_identifier(tbl)}').fetchall()
            col_names = [c[0] for c in cols]
            error_msg += f'  "{tbl}" ({orig}): {", ".join(col_names)}\n'
        print(error_msg)
        return error_msg

    # Format output
    if output_file:
        return _export_results(columns, rows, output_file)

    # Print as table
    return _format_table(columns, rows)


def _format_table(columns: list[str], rows: list[tuple]) -> str:
    """Format query results as a readable table."""
    if not rows:
        msg = "Query returned 0 rows."
        print(msg)
        return msg

    # Calculate column widths
    col_widths = [len(str(c)) for c in columns]
    for row in rows:
        for i, val in enumerate(row):
            col_widths[i] = max(col_widths[i], len(str(val)))

    # Cap column width
    max_width = 40
    col_widths = [min(w, max_width) for w in col_widths]

    # Build table
    parts = []
    header = " | ".join(str(c).ljust(col_widths[i]) for i, c in enumerate(columns))
    separator = "-+-".join("-" * col_widths[i] for i in range(len(columns)))
    parts.append(header)
    parts.append(separator)
    for row in rows:
        row_str = " | ".join(
            str(v)[:max_width].ljust(col_widths[i]) for i, v in enumerate(row)
        )
        parts.append(row_str)

    parts.append(f"\n({len(rows)} rows)")
    result = "\n".join(parts)
    print(result)
    return result


def _export_results(columns: list[str], rows: list[tuple], output_file: str) -> str:
    """Export query results to a file (CSV, JSON, or Markdown)."""
    output_dir = os.path.dirname(output_file)
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)
    ext = os.path.splitext(output_file)[1].lower()

    if ext == ".csv":
        with open(output_file, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(columns)
            writer.writerows(rows)

    elif ext == ".json":
        records = []
        for row in rows:
            record = {}
            for i, col in enumerate(columns):
                val = row[i]
                # Handle non-JSON-serializable types
                if hasattr(val, "isoformat"):
                    val = val.isoformat()
                elif isinstance(val, (bytes, bytearray)):
                    val = val.hex()
                record[col] = val
            records.append(record)
        with open(output_file, "w", encoding="utf-8") as f:
            json.dump(records, f, indent=2, ensure_ascii=False, default=str)

    elif ext == ".md":
        with open(output_file, "w", encoding="utf-8") as f:
            # Header
            f.write("| " + " | ".join(columns) + " |\n")
            f.write("| " + " | ".join("---" for _ in columns) + " |\n")
            # Rows
            for row in rows:
                f.write(
                    "| " + " | ".join(str(v).replace("|", "\\|") for v in row) + " |\n"
                )
    else:
        msg = f"Unsupported output format: {ext}. Use .csv, .json, or .md"
        print(msg)
        return msg

    abs_path = os.path.abspath(output_file)
    msg = f"Results exported to {abs_path} ({len(rows)} rows)"
    print(msg)
    return msg


def action_summary(
    con: duckdb.DuckDBPyConnection,
    table_name: str,
    table_map: dict[str, str],
    output_file: str | None = None,
) -> str:
    """Generate statistical summary for a table."""
    # Resolve table name
    resolved = table_map.get(table_name, table_name)

    try:
        columns = con.execute(f'DESCRIBE {_quote_identifier(resolved)}').fetchall()
    except Exception:
        available = ", ".join(f'"{t}" ({o})' for o, t in table_map.items())
        msg = f"Table '{table_name}' not found. Available tables: {available}"
        print(msg)
        return msg

    row_count = con.execute(f'SELECT COUNT(*) FROM {_quote_identifier(resolved)}').fetchone()[0]

    output_parts = []
    output_parts.append(f"\nStatistical Summary: {table_name}")
    output_parts.append(f"Total rows: {row_count}")
    output_parts.append(f"{'=' * 70}")

    numeric_types = {
        "BIGINT",
        "INTEGER",
        "SMALLINT",
        "TINYINT",
        "DOUBLE",
        "FLOAT",
        "DECIMAL",
        "HUGEINT",
        "REAL",
        "NUMERIC",
    }

    for col in columns:
        col_name, col_type = col[0], col[1].upper()
        output_parts.append(f"\n--- {col_name} ({col[1]}) ---")

        # Check base type (strip parameterized parts)
        base_type = re.sub(r"\(.*\)", "", col_type).strip()

        if base_type in numeric_types:
            try:
                stats = con.execute(f"""
                    SELECT
                        COUNT({_quote_identifier(col_name)}) as count,
                        AVG({_quote_identifier(col_name)})::DOUBLE as mean,
                        STDDEV({_quote_identifier(col_name)})::DOUBLE as std,
                        MIN({_quote_identifier(col_name)}) as min,
                        QUANTILE_CONT({_quote_identifier(col_name)}, 0.25) as q25,
                        MEDIAN({_quote_identifier(col_name)}) as median,
                        QUANTILE_CONT({_quote_identifier(col_name)}, 0.75) as q75,
                        MAX({_quote_identifier(col_name)}) as max,
                        COUNT(*) - COUNT({_quote_identifier(col_name)}) as null_count
                    FROM {_quote_identifier(resolved)}
                """).fetchone()
                labels = [
                    "count",
                    "mean",
                    "std",
                    "min",
                    "25%",
                    "50%",
                    "75%",
                    "max",
                    "nulls",
                ]
                for label, val in zip(labels, stats):
                    if isinstance(val, float):
                        output_parts.append(f"  {label:<8}: {val:,.4f}")
                    else:
                        output_parts.append(f"  {label:<8}: {val}")
            except Exception as e:
                output_parts.append(f"  Error computing stats: {e}")
        else:
            try:
                stats = con.execute(f"""
                    SELECT
                        COUNT({_quote_identifier(col_name)}) as count,
                        COUNT(DISTINCT {_quote_identifier(col_name)}) as unique_count,
                        MODE({_quote_identifier(col_name)}) as mode_val,
                        COUNT(*) - COUNT({_quote_identifier(col_name)}) as null_count
                    FROM {_quote_identifier(resolved)}
                """).fetchone()
                output_parts.append(f"  count   : {stats[0]}")
                output_parts.append(f"  unique  : {stats[1]}")
                output_parts.append(f"  top     : {stats[2]}")
                output_parts.append(f"  nulls   : {stats[3]}")

                # Show top 5 values
                top_vals = con.execute(f"""
                    SELECT {_quote_identifier(col_name)}, COUNT(*) as freq
                    FROM {_quote_identifier(resolved)}
                    WHERE {_quote_identifier(col_name)} IS NOT NULL
                    GROUP BY {_quote_identifier(col_name)}
                    ORDER BY freq DESC
                    LIMIT 5
                """).fetchall()
                if top_vals:
                    output_parts.append(f"  top values:")
                    for val, freq in top_vals:
                        pct = (freq / row_count * 100) if row_count > 0 else 0
                        output_parts.append(f"    {val}: {freq} ({pct:.1f}%)")
            except Exception as e:
                output_parts.append(f"  Error computing stats: {e}")

    result = "\n".join(output_parts)
    print(result)

    if output_file:
        return _export_results(["Summary"], [(result,)], output_file)

    return result


def main():
    parser = argparse.ArgumentParser(description="Analyze Excel/CSV files using DuckDB")
    parser.add_argument(
        "--files",
        nargs="+",
        required=True,
        help="Paths to Excel (.xlsx/.xls) or CSV files. Supports absolute paths or relative paths in default upload directories",
    )
    parser.add_argument(
        "--action",
        required=True,
        choices=["inspect", "query", "summary"],
        help="Action to perform: inspect, query, or summary",
    )
    parser.add_argument(
        "--sql",
        type=str,
        default=None,
        help="SQL query to execute (required for 'query' action if --sql-file not provided)",
    )
    parser.add_argument(
        "--sql-file",
        type=str,
        default=None,
        help="Path to a file containing SQL query (alternative to --sql, avoids shell quote issues)",
    )
    parser.add_argument(
        "--table",
        type=str,
        default=None,
        help="Table name for summary (required for 'summary' action)",
    )
    parser.add_argument(
        "--output-file",
        type=str,
        default=None,
        help="Path to export results (CSV/JSON/MD)",
    )
    args = parser.parse_args()

    # Handle --sql-file: read SQL from file
    if args.sql_file:
        if not os.path.exists(args.sql_file):
            parser.error(f"SQL file not found: {args.sql_file}")
        with open(args.sql_file, "r", encoding="utf-8") as f:
            args.sql = f.read().strip()

    # Validate arguments
    if args.action == "query" and not args.sql:
        parser.error("--sql or --sql-file is required for 'query' action")
    if args.action == "summary" and not args.table:
        parser.error("--table is required for 'summary' action")

    # Resolve file paths (support both absolute and relative paths)
    resolved_files = [resolve_file_path(f) for f in args.files]

    # Log resolved paths for debugging
    for original, resolved in zip(args.files, resolved_files):
        if original != resolved:
            logger.info(f"Resolved '{original}' -> '{resolved}'")

    # Load files into in-memory DuckDB
    con = duckdb.connect(":memory:")
    table_map = load_files(con, resolved_files)

    if not table_map:
        logger.error("No tables were loaded. Check file paths and formats.")
        con.close()
        sys.exit(1)

    logger.info(f"\nLoaded {len(table_map)} table(s): {', '.join(table_map.keys())}")

    # Perform action
    if args.action == "inspect":
        action_inspect(con, table_map)
    elif args.action == "query":
        action_query(con, args.sql, table_map, args.output_file)
    elif args.action == "summary":
        action_summary(con, args.table, table_map, args.output_file)

    con.close()


if __name__ == "__main__":
    main()
