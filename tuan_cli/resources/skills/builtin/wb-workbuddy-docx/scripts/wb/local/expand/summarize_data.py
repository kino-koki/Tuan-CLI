#!/usr/bin/env python3
# Copyright (c) 2026, Tencent Inc.
"""内容扩写 Stage 1 数据类资料摘要：csv / xlsx / json → 数据摘要 md + 取值 / 计算。

对应 expand_writing.md 硬约束 6：正文引用的数值必须能追溯到源文件具体位置；合计 / 占比 / 同比等
计算由脚本完成，不让 AI 心算。文件小可 AI 直接读；文件大先用本脚本生成摘要。

依赖策略（见 expand_writing.md §2.1 数据类表格）：csv / json 用标准库；xlsx 需 openpyxl，
缺失时跳过该份并在结果里说明，不强塞依赖。

子命令：
  digest     --file <path> --out <md> [--sample-rows 5]
             → 生成数据摘要 <名>.data.md，stdout 返回统计 JSON
  value      --file <path> [--sheet <名>] --col <列名或序号> --row <行号(1基,表头后)>
             → 取单个值并给出出处串，供 digest 引用
  agg        --file <path>... [--sheet <名>] --col <列名或序号> --op sum|mean|min|max|count
             [--group-by <列名或序号>]
             → 对一列做聚合计算（可按列分组），返回结果 + 计算口径
  distinct   --file <path>... [--sheet <名>] --key <列,列...>
             → 按键去重：总行数、去重后数、重复数与重复样例
  reconcile  --left <path>... --left-key <列,列...> --right <path>... --right-key <列,列...>
             [--left-sheet <名>] [--right-sheet <名>] [--sample 20]
             → 两侧按键对账：两侧共有、仅左侧、仅右侧的数量与样例

  --file / --left / --right 可传多个文件（如多个分片），按同一表头合并后计算。
  支持 csv / tsv / xlsx / json（对象数组）/ jsonl。

用法示例：
  python3 summarize_data.py digest --file sales.csv --out sources/sales.data.md
  python3 summarize_data.py agg --file sales.xlsx --sheet 2025Q3 --col 销量 --op sum
  python3 summarize_data.py agg --file invoices.csv --col 价税合计 --op sum --group-by 票据类型
  python3 summarize_data.py distinct --file invoices.csv --key 发票代码,发票号码
  python3 summarize_data.py reconcile --left manifest.csv --left-key attachment_id \
      --right shard-0.jsonl shard-1.jsonl --right-key attachment_id
"""
from __future__ import annotations

import argparse
import csv as csv_mod
import io
import json
import os
import sys
from typing import Any, List, Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from expand_common import emit_result, read_text_detect, write_text  # noqa: E402


def _is_number(value: str) -> bool:
    try:
        float(str(value).replace(",", "").replace("%", ""))
        return True
    except (ValueError, TypeError):
        return False


def _to_number(value: str) -> float:
    return float(str(value).replace(",", "").replace("%", ""))


def _sniff_delim(sample: str) -> str:
    try:
        return csv_mod.Sniffer().sniff(sample, delimiters=",\t;").delimiter
    except csv_mod.Error:
        for delim in ("\t", ";", ","):
            if delim in sample:
                return delim
        return ","


# ── csv ───────────────────────────────────────────────────────────────────────
def load_csv(path: str) -> "tuple[List[str], List[List[str]]]":
    text = read_text_detect(path)
    delim = _sniff_delim(text[:4096])
    reader = csv_mod.reader(io.StringIO(text), delimiter=delim)
    rows = [r for r in reader]
    if not rows:
        return [], []
    header = [str(c).strip() for c in rows[0]]
    return header, rows[1:]


# ── xlsx（借 openpyxl；缺失则报缺依赖）────────────────────────────────────────
def load_xlsx_sheets(path: str):
    try:
        import openpyxl  # noqa: F401
    except ImportError:
        return None
    from openpyxl import load_workbook
    wb = load_workbook(path, data_only=True, read_only=True)
    sheets = {}
    for ws in wb.worksheets:
        rows = [[("" if c is None else c) for c in row] for row in ws.iter_rows(values_only=True)]
        if not rows:
            sheets[ws.title] = ([], [], ws.sheet_state)
            continue
        header = [str(c).strip() for c in rows[0]]
        sheets[ws.title] = (header, rows[1:], ws.sheet_state)
    return sheets


# ── 列摘要 ─────────────────────────────────────────────────────────────────────
def column_summary(header: List[str], rows: List[List[Any]], sample_rows: int) -> List[str]:
    lines = ["- 行数：%d，列数：%d" % (len(rows), len(header))]
    lines.append("- 列名：%s" % ", ".join(header))
    for ci, name in enumerate(header):
        values = [r[ci] if ci < len(r) else "" for r in rows]
        nonempty = [v for v in values if str(v).strip() != ""]
        empty = len(values) - len(nonempty)
        nums = [v for v in nonempty if _is_number(v)]
        if nonempty and len(nums) == len(nonempty):
            arr = [_to_number(v) for v in nums]
            lines.append("- 列「%s」（第%d列，数值）：空值 %d，min %.4g，max %.4g，mean %.4g"
                         % (name, ci + 1, empty, min(arr), max(arr), sum(arr) / len(arr)))
        else:
            uniq = len(set(str(v) for v in nonempty))
            lines.append("- 列「%s」（第%d列，文本）：空值 %d，去重 %d" % (name, ci + 1, empty, uniq))
    if rows:
        lines.append("")
        lines.append("前 %d 行样例：" % min(sample_rows, len(rows)))
        lines.append("| " + " | ".join(header) + " |")
        lines.append("|" + "|".join(["---"] * len(header)) + "|")
        for r in rows[:sample_rows]:
            cells = [str(r[ci]) if ci < len(r) else "" for ci in range(len(header))]
            lines.append("| " + " | ".join(cells) + " |")
    return lines


# ── json ───────────────────────────────────────────────────────────────────────
def json_summary(data: Any, prefix: str = "$", depth: int = 0, out: Optional[List[str]] = None) -> List[str]:
    if out is None:
        out = []
    if depth > 4:
        return out
    if isinstance(data, dict):
        out.append("- %s：对象，键 %s" % (prefix, ", ".join(list(data.keys())[:20])))
        for k, v in list(data.items())[:20]:
            json_summary(v, "%s.%s" % (prefix, k), depth + 1, out)
    elif isinstance(data, list):
        out.append("- %s：数组，长度 %d" % (prefix, len(data)))
        if data:
            json_summary(data[0], "%s[0]" % prefix, depth + 1, out)
    else:
        sample = str(data)
        if len(sample) > 40:
            sample = sample[:40] + "…"
        out.append("- %s：%s（样例 %s）" % (prefix, type(data).__name__, sample))
    return out


def do_digest(args) -> int:
    ext = os.path.splitext(args.file)[1].lower()
    name = os.path.basename(args.file)
    lines = ["# 数据摘要：%s" % name, ""]
    stats = {"format": ext}
    if ext == ".csv" or ext == ".tsv":
        header, rows = load_csv(args.file)
        lines += column_summary(header, rows, args.sample_rows)
        stats.update({"rows": len(rows), "cols": len(header)})
    elif ext in (".xlsx", ".xlsm"):
        sheets = load_xlsx_sheets(args.file)
        if sheets is None:
            emit_result({"success": False, "error": "缺少 openpyxl，无法读取 xlsx；请复用 xlsx skill 环境或安装 openpyxl",
                         "skipped": True})
            return 1
        stats["sheets"] = {}
        for title, (header, rows, state) in sheets.items():
            lines.append("## sheet：%s%s" % (title, "（隐藏）" if state != "visible" else ""))
            lines += column_summary(header, rows, args.sample_rows)
            lines.append("")
            stats["sheets"][title] = {"rows": len(rows), "cols": len(header), "state": state}
    elif ext == ".json":
        data = json.loads(read_text_detect(args.file))
        lines += json_summary(data)
        stats["json"] = True
    else:
        emit_result({"success": False, "error": "不支持的数据格式: %s" % ext, "skipped": True})
        return 1
    write_text(args.out, "\n".join(lines) + "\n")
    emit_result({"success": True, "out_path": os.path.abspath(args.out), **stats})
    return 0


def _resolve_sheet(args):
    if args.file.lower().endswith((".csv", ".tsv")):
        header, rows = load_csv(args.file)
        return header, rows
    sheets = load_xlsx_sheets(args.file)
    if sheets is None:
        return None, None
    if args.sheet and args.sheet in sheets:
        header, rows, _ = sheets[args.sheet]
    else:
        header, rows, _ = next(iter(sheets.values()))
    return header, rows


# ── 通用表加载（多文件合并；csv / tsv / xlsx / json / jsonl）────────────────
class TableError(Exception):
    pass


def _records_to_table(records: List[Any]) -> "tuple[List[str], List[List[Any]]]":
    header: List[str] = []
    for rec in records:
        if not isinstance(rec, dict):
            raise TableError("json 须为对象数组（或 jsonl 每行一个对象）")
        for k in rec.keys():
            if k not in header:
                header.append(k)
    rows = [[rec.get(k, "") for k in header] for rec in records]
    return header, rows


def load_table(path: str, sheet: str = "") -> "tuple[List[str], List[List[Any]]]":
    ext = os.path.splitext(path)[1].lower()
    if ext in (".csv", ".tsv"):
        return load_csv(path)
    if ext in (".xlsx", ".xlsm"):
        sheets = load_xlsx_sheets(path)
        if sheets is None:
            raise TableError("缺少 openpyxl，无法读取 xlsx：%s" % os.path.basename(path))
        if sheet:
            if sheet not in sheets:
                raise TableError("%s 中不存在 sheet「%s」" % (os.path.basename(path), sheet))
            header, rows, _ = sheets[sheet]
        else:
            header, rows, _ = next(iter(sheets.values()))
        return header, rows
    if ext == ".jsonl":
        records = [json.loads(line) for line in read_text_detect(path).splitlines() if line.strip()]
        return _records_to_table(records)
    if ext == ".json":
        data = json.loads(read_text_detect(path))
        if isinstance(data, dict):
            arrays = [v for v in data.values() if isinstance(v, list)]
            if len(arrays) != 1:
                raise TableError("%s 顶层不是数组，且无法唯一定位记录数组" % os.path.basename(path))
            data = arrays[0]
        if not isinstance(data, list):
            raise TableError("%s 不是对象数组" % os.path.basename(path))
        return _records_to_table(data)
    raise TableError("不支持的数据格式: %s" % ext)


def load_tables(paths: List[str], sheet: str = "") -> "tuple[List[str], List[List[Any]]]":
    """按第一个文件的表头合并多个文件；后续文件按列名对齐，缺列补空。"""
    merged_header: List[str] = []
    merged_rows: List[List[Any]] = []
    for path in paths:
        header, rows = load_table(path, sheet)
        if not merged_header:
            merged_header = list(header)
        for name in header:
            if name not in merged_header:
                merged_header.append(name)
        pos = {name: i for i, name in enumerate(header)}
        for r in rows:
            merged_rows.append([r[pos[n]] if n in pos and pos[n] < len(r) else "" for n in merged_header])
    return merged_header, merged_rows


def _key_indexes(header: List[str], key: str) -> List[int]:
    cols = [c.strip() for c in key.split(",") if c.strip()]
    if not cols:
        raise TableError("--key 不能为空")
    out = []
    for c in cols:
        if c.isdigit():
            out.append(int(c) - 1)
        elif c in header:
            out.append(header.index(c))
        else:
            raise TableError("列「%s」不存在，可用列：%s" % (c, ", ".join(header)))
    return out


def _row_key(row: List[Any], idxs: List[int]) -> "tuple":
    return tuple(str(row[i]).strip() if i < len(row) else "" for i in idxs)


def _files_label(paths: List[str]) -> str:
    names = [os.path.basename(p) for p in paths]
    return names[0] if len(names) == 1 else "%s 等 %d 个文件" % (names[0], len(names))


def _col_index(header, col) -> int:
    if col.isdigit():
        return int(col) - 1
    return header.index(col)


def do_value(args) -> int:
    header, rows = _resolve_sheet(args)
    if header is None:
        emit_result({"success": False, "error": "缺少 openpyxl"})
        return 1
    ci = _col_index(header, args.col)
    ri = args.row - 1
    value = rows[ri][ci] if 0 <= ri < len(rows) and ci < len(rows[ri]) else None
    loc = "%s / %s / 第%d行 第%d列" % (os.path.basename(args.file), args.sheet or "sheet1", args.row, ci + 1)
    emit_result({"success": True, "value": value, "location": loc, "column": header[ci]})
    return 0


def _aggregate(values: List[Any], op: str):
    nums = [_to_number(v) for v in values if _is_number(v)]
    if op == "count":
        return len(nums), len(nums)
    if not nums:
        return None, 0
    if op == "sum":
        return sum(nums), len(nums)
    if op == "mean":
        return sum(nums) / len(nums), len(nums)
    if op == "min":
        return min(nums), len(nums)
    return max(nums), len(nums)


def do_agg(args) -> int:
    header, rows = load_tables(args.file, args.sheet)
    ci = _col_index(header, args.col)
    label = _files_label(args.file)
    if args.group_by:
        gi = _key_indexes(header, args.group_by)
        groups: dict = {}
        for r in rows:
            groups.setdefault(_row_key(r, gi), []).append(r[ci] if ci < len(r) else "")
        results = []
        for key, vals in groups.items():
            value, n = _aggregate(vals, args.op)
            results.append({"group": " / ".join(key), "result": value, "n": n, "rows": len(vals)})
        results.sort(key=lambda x: (x["result"] is None, -(x["result"] or 0)))
        total, total_n = _aggregate([r[ci] if ci < len(r) else "" for r in rows], args.op)
        emit_result({"success": True, "op": args.op, "groups": results, "total": total, "n": total_n,
                     "basis": "%s 列「%s」按「%s」分组 %s（共 %d 行）"
                              % (label, header[ci], args.group_by, args.op, len(rows))})
        return 0
    result, n = _aggregate([r[ci] if ci < len(r) else "" for r in rows], args.op)
    if result is None:
        emit_result({"success": False, "error": "列无数值可计算"})
        return 1
    emit_result({"success": True, "op": args.op, "result": result, "n": n,
                 "basis": "%s 列「%s」%s（%d 个数值）" % (label, header[ci], args.op, n)})
    return 0


def do_distinct(args) -> int:
    header, rows = load_tables(args.file, args.sheet)
    idxs = _key_indexes(header, args.key)
    counts: dict = {}
    for r in rows:
        k = _row_key(r, idxs)
        counts[k] = counts.get(k, 0) + 1
    empty_key = tuple("" for _ in idxs)
    empty_keys = counts.pop(empty_key, 0)
    dup_keys = [(k, c) for k, c in counts.items() if c > 1]
    emit_result({
        "success": True,
        "total_rows": len(rows),
        "empty_key_rows": empty_keys,
        "distinct": len(counts),
        "duplicate_rows": len(rows) - empty_keys - len(counts),
        "duplicate_keys": len(dup_keys),
        "duplicate_samples": [{"key": " / ".join(k), "count": c} for k, c in dup_keys[:args.sample]],
        "basis": "%s 按「%s」去重（键全空的行单独计数，不参与去重）" % (_files_label(args.file), args.key),
    })
    return 0


def do_reconcile(args) -> int:
    lh, lrows = load_tables(args.left, args.left_sheet)
    rh, rrows = load_tables(args.right, args.right_sheet)
    lidx = _key_indexes(lh, args.left_key)
    ridx = _key_indexes(rh, args.right_key)
    lkeys = {_row_key(r, lidx) for r in lrows} - {tuple("" for _ in lidx)}
    rkeys = {_row_key(r, ridx) for r in rrows} - {tuple("" for _ in ridx)}
    only_left = sorted(lkeys - rkeys)
    only_right = sorted(rkeys - lkeys)
    emit_result({
        "success": True,
        "left": {"files": _files_label(args.left), "rows": len(lrows), "distinct_keys": len(lkeys)},
        "right": {"files": _files_label(args.right), "rows": len(rrows), "distinct_keys": len(rkeys)},
        "both": len(lkeys & rkeys),
        "only_left": len(only_left),
        "only_right": len(only_right),
        "only_left_samples": [" / ".join(k) for k in only_left[:args.sample]],
        "only_right_samples": [" / ".join(k) for k in only_right[:args.sample]],
        "basis": "左「%s」按「%s」 ↔ 右「%s」按「%s」对账"
                 % (_files_label(args.left), args.left_key, _files_label(args.right), args.right_key),
    })
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="数据类资料摘要 / 取值 / 计算")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_d = sub.add_parser("digest")
    p_d.add_argument("--file", required=True)
    p_d.add_argument("--out", required=True)
    p_d.add_argument("--sample-rows", type=int, default=5)
    p_d.set_defaults(func=do_digest)

    p_v = sub.add_parser("value")
    p_v.add_argument("--file", required=True)
    p_v.add_argument("--sheet", default="")
    p_v.add_argument("--col", required=True)
    p_v.add_argument("--row", type=int, required=True)
    p_v.set_defaults(func=do_value)

    p_a = sub.add_parser("agg")
    p_a.add_argument("--file", required=True, nargs="+")
    p_a.add_argument("--sheet", default="")
    p_a.add_argument("--col", required=True)
    p_a.add_argument("--op", choices=["sum", "mean", "min", "max", "count"], required=True)
    p_a.add_argument("--group-by", default="", help="分组列，多列用逗号分隔")
    p_a.set_defaults(func=do_agg)

    p_u = sub.add_parser("distinct")
    p_u.add_argument("--file", required=True, nargs="+")
    p_u.add_argument("--sheet", default="")
    p_u.add_argument("--key", required=True, help="去重键，多列用逗号分隔")
    p_u.add_argument("--sample", type=int, default=20)
    p_u.set_defaults(func=do_distinct)

    p_r = sub.add_parser("reconcile")
    p_r.add_argument("--left", required=True, nargs="+")
    p_r.add_argument("--left-key", required=True)
    p_r.add_argument("--left-sheet", default="")
    p_r.add_argument("--right", required=True, nargs="+")
    p_r.add_argument("--right-key", required=True)
    p_r.add_argument("--right-sheet", default="")
    p_r.add_argument("--sample", type=int, default=20)
    p_r.set_defaults(func=do_reconcile)

    args = parser.parse_args()
    try:
        return args.func(args)
    except Exception as exc:  # noqa: BLE001
        emit_result({"success": False, "error": str(exc)})
        return 1


if __name__ == "__main__":
    sys.exit(main())
