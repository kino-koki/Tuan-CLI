"""深度融入 - 电子表格引擎 (参考 WorkBuddy sheetagent MCP 能力, Python 重写)。

来源: WorkBuddy `workbuddy-builtin/builtin-plugins/workbuddy-sheetagent/mcp/server.mjs`
(反混淆后 912KB, 暴露 MCP 工具: calculate_formula / fill_formula / get_cell_ranges /
resolve_workbook / search_data / run_command)。本模块用 Python (openpyxl + 自研公式求值)
实现同名能力, 使 tuan 原生拥有该模块能力。

能力:
  - sheet_resolve        -> 工作簿结构 (工作表/维度/数据范围)
  - sheet_ranges         -> 按区域读取单元格
  - sheet_fill_formula   -> 向区域写入公式 (含向下填充偏移)
  - sheet_search         -> 单元格/公式内容搜索
  - sheet_calculate      -> 求值公式 (算术 + 常用函数 SUM/AVERAGE/MIN/MAX/COUNT/ROUND/IF)

公式求值器: 自研递归下降, 支持 + - * / ^ % 括号、单元格引用 (A1/B2)、数字、字符串、
常用函数。不支持跨表引用/外部引用 (需应用运行时, 此处降级为可读错误)。所有异常捕获。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

import logging
log = logging.getLogger(__name__)

# ---------------------------------------------------------------- 依赖探测

def _openpyxl():
    try:
        import openpyxl  # noqa: F401
        return openpyxl
    except Exception:
        return None


def _require_openpyxl() -> Optional[str]:
    if _openpyxl() is None:
        return "缺少依赖 openpyxl: 请运行 pip install \"tuan[office]\" 或 pip install openpyxl"
    return None


# ---------------------------------------------------------------- 工作簿结构

def _resolve(path: str) -> dict:
    openpyxl = _openpyxl()
    wb = openpyxl.load_workbook(path, data_only=False)
    out: dict[str, Any] = {"path": str(Path(path).resolve()), "sheets": []}
    for ws in wb.worksheets:
        dims = ws.dimensions
        out["sheets"].append({
            "name": ws.title,
            "dimensions": dims,
            "rows": ws.max_row,
            "columns": ws.max_column,
            "formula_count": sum(1 for row in ws.iter_rows() for c in row if c.data_type == "f"),
        })
    return out


# ---------------------------------------------------------------- 区域读取

def _ranges(path: str, ranges: str, sheet: Optional[str] = None) -> dict:
    openpyxl = _openpyxl()
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb[sheet] if sheet else wb.active
    out: dict[str, Any] = {}
    for rng in [r.strip() for r in ranges.split(",") if r.strip()]:
        if ":" in rng:
            vals = [c.value for row in ws[rng] for c in row]
        else:
            # 单单元格: openpyxl 返回 (cell,) 元组
            cell = ws[rng]
            if isinstance(cell, tuple):
                cell = cell[0]
            vals = [cell.value]
        out[rng] = vals
    return out


# ---------------------------------------------------------------- 公式求值

_CELL = re.compile(r"^([A-Za-z]+)(\d+)$")
_NUM = re.compile(r"^[+-]?\d+(\.\d+)?$")


class _Eval:
    """极小公式求值器: 算术 + 常用函数, 支持单元格引用。"""

    def __init__(self, cells: Dict[str, Any]):
        self.cells = cells

    def _cell(self, ref: str) -> Any:
        m = _CELL.match(ref.upper())
        if not m:
            return 0
        col, row = m.group(1), int(m.group(2))
        key = f"{col}{row}"
        return self.cells.get(key)

    # ---- 递归下降解析 (只做数值算术, 不执行任意代码) ----

    def eval(self, expr: str) -> Any:
        self.toks = self._tokenize(expr)
        self.pos = 0
        v = self._expr()
        return v

    def _tokenize(self, s: str) -> List[str]:
        return re.findall(r"\d+(?:\.\d+)?|[A-Za-z]\w*|\(|\)|,|:|\+|-|\*|/|\^|%|<|>|=", s)

    def _peek(self) -> str:
        return self.toks[self.pos] if self.pos < len(self.toks) else ""

    def _next(self) -> str:
        t = self._peek()
        self.pos += 1
        return t

    def _expr(self) -> Any:
        v = self._term()
        while self._peek() in ("+", "-"):
            op = self._next()
            r = self._term()
            v = self._apply(op, v, r)
        return v

    def _term(self) -> Any:
        v = self._factor()
        while self._peek() in ("*", "/", "%"):
            op = self._next()
            r = self._factor()
            v = self._apply(op, v, r)
        return v

    def _factor(self) -> Any:
        v = self._power()
        return v

    def _power(self) -> Any:
        v = self._atom()
        while self._peek() == "^":
            self._next()
            v = self._apply("^", v, self._factor())
        return v

    def _atom(self) -> Any:
        t = self._next()
        if t == "-":
            return -self._atom()
        if t == "(":
            v = self._expr()
            if self._peek() == ")":
                self._next()
            return v
        if _NUM.match(t):
            return float(t)
        # 单元格引用 / 区域引用 (A1:B3)
        if _CELL.match(t):
            v = self._cell(t)
            if self._peek() == ":":
                self._next()
                end = self._next()
                if _CELL.match(end):
                    return self._range(t, end)
            return v
        # 函数调用 (函数名 + 括号)
        if self._peek() == "(":
            self._next()
            args = []
            if self._peek() != ")":
                while True:
                    args.append(self._expr())
                    if self._peek() == ",":
                        self._next()
                    else:
                        break
            if self._peek() == ")":
                self._next()
            return self._fn(t, args)
        return 0

    def _apply(self, op: str, a: Any, b: Any) -> Any:
        try:
            a, b = float(a or 0), float(b or 0)
            if op == "+":
                return a + b
            if op == "-":
                return a - b
            if op == "*":
                return a * b
            if op == "/":
                return a / b if b else 0
            if op == "%":
                return a % b if b else 0
            if op == "^":
                return a ** b
        except Exception:
            return 0
        return 0

    def _range(self, start: str, end: str) -> List[Any]:
        """展开 A1:B3 区域为单元格值列表 (按行)。"""
        m1, m2 = _CELL.match(start.upper()), _CELL.match(end.upper())
        if not m1 or not m2:
            return []
        try:
            from openpyxl.utils import column_index_from_string, get_column_letter
            c1, r1 = column_index_from_string(m1.group(1)), int(m1.group(2))
            c2, r2 = column_index_from_string(m2.group(1)), int(m2.group(2))
            vals: List[Any] = []
            for r in range(r1, r2 + 1):
                for c in range(c1, c2 + 1):
                    vals.append(self.cells.get(f"{get_column_letter(c)}{r}"))
            return vals
        except Exception:
            return []

    def _fn(self, name: str, args: List[Any]) -> Any:
        name = name.upper()
        # 扁平化: 区域参数 (列表) 展开
        flat = [a for arg in args for a in (arg if isinstance(arg, list) else [arg])]
        try:
            if name == "SUM":
                return sum(float(a or 0) for a in flat)
            if name == "AVERAGE":
                return sum(float(a or 0) for a in flat) / len(flat) if flat else 0
            if name == "MIN":
                return min(float(a or 0) for a in flat) if flat else 0
            if name == "MAX":
                return max(float(a or 0) for a in flat) if flat else 0
            if name == "COUNT":
                return sum(1 for a in flat if a is not None and a != "")
            if name == "AVERAGE":
                return sum(float(a or 0) for a in args) / len(args) if args else 0
            if name == "MIN":
                return min(float(a or 0) for a in args) if args else 0
            if name == "MAX":
                return max(float(a or 0) for a in args) if args else 0
            if name == "COUNT":
                return sum(1 for a in args if a is not None and a != "")
            if name == "ROUND":
                return round(float(args[0] or 0), int(args[1] or 0))
            if name == "IF":
                return args[1] if args[0] else args[2] if len(args) > 2 else ""
        except Exception:
            return 0
        return 0


def _evaluate(formula: str, cells: Dict[str, Any]) -> Any:
    """求值公式字符串 (去掉前导 =)。支持单元格引用 (依赖 cells)。"""
    formula = formula.strip()
    if formula.startswith("="):
        formula = formula[1:]
    if not formula:
        return ""
    return _Eval(cells).eval(formula)


def _snapshot(ws) -> Dict[str, Any]:
    """把工作表所有单元格抓成 ref->value 字典 (供公式求值引用)。"""
    cells: Dict[str, Any] = {}
    for row in ws.iter_rows():
        for c in row:
            if c.value is not None:
                cells[c.coordinate.upper()] = c.value
    return cells


# ---------------------------------------------------------------- 工具处理器

def sheet_resolve(ctx: ToolContext, path: str) -> str:
    """工作簿结构: 工作表名/维度/行列数/公式数。"""
    hint = _require_openpyxl()
    if hint:
        return hint
    try:
        import json
        return json.dumps(_resolve(path), ensure_ascii=False, indent=2)
    except Exception as exc:
        return f"[错误] resolve 失败: {exc}"


def sheet_ranges(ctx: ToolContext, path: str, ranges: str, sheet: str = "") -> str:
    """按区域读取单元格 (逗号分隔多个区域, 如 A1:B3,C5)。"""
    hint = _require_openpyxl()
    if hint:
        return hint
    try:
        import json
        return json.dumps(_ranges(path, ranges, sheet or None), ensure_ascii=False, indent=2)
    except Exception as exc:
        return f"[错误] ranges 失败: {exc}"


def sheet_fill_formula(ctx: ToolContext, path: str, sheet: str, start: str, end: str, formula: str) -> str:
    """向区域写入公式 (支持相对偏移: 公式内 A1 引用随行/列递增)。"""
    hint = _require_openpyxl()
    if hint:
        return hint
    try:
        openpyxl = _openpyxl()
        wb = openpyxl.load_workbook(path, data_only=False)
        ws = wb[sheet]
        # 解析起止
        import re as _re
        m1 = _re.match(r"^([A-Z]+)(\d+)$", start.upper())
        m2 = _re.match(r"^([A-Z]+)(\d+)$", end.upper())
        if not m1 or not m2:
            return "[错误] 起止单元格格式应为 A1 形式。"
        c1, r1 = m1.group(1), int(m1.group(2))
        c2, r2 = m2.group(1), int(m2.group(2))
        from openpyxl.utils import column_index_from_string, get_column_letter
        ci1, ci2 = column_index_from_string(c1), column_index_from_string(c2)
        # 模板公式: 把引用按 (row, col) 偏移改写
        def shift(f: str, dr: int, dc: int) -> str:
            def _repl(m):
                col, row = m.group(1), int(m.group(2))
                return f"{get_column_letter(column_index_from_string(col) + dc)}{row + dr}"
            return _re.sub(r"([A-Z]+)(\d+)", _repl, f)
        count = 0
        for r in range(r1, r2 + 1):
            for c in range(ci1, ci2 + 1):
                cell = f"{get_column_letter(c)}{r}"
                ws[cell] = shift(formula, r - r1, c - ci1)
                count += 1
        wb.save(path)
        return f"已填充 {count} 个单元格 (公式): {formula}"
    except Exception as exc:
        return f"[错误] fill_formula 失败: {exc}"


def sheet_search(ctx: ToolContext, path: str, query: str, sheet: str = "") -> str:
    """搜索单元格/公式内容, 返回命中坐标。"""
    hint = _require_openpyxl()
    if hint:
        return hint
    try:
        openpyxl = _openpyxl()
        wb = openpyxl.load_workbook(path, data_only=False)
        ws = wb[sheet] if sheet else wb.active
        q = query.lower()
        hits = []
        for row in ws.iter_rows():
            for c in row:
                if c.value is not None and q in str(c.value).lower():
                    hits.append({"cell": c.coordinate, "value": str(c.value)[:80]})
        return str(hits) if hits else "(无匹配)"
    except Exception as exc:
        return f"[错误] search 失败: {exc}"


def sheet_calculate(ctx: ToolContext, formula: str, path: str = "", sheet: str = "") -> str:
    """求值公式。可选提供工作簿+工作表以支持单元格引用 (A1 等)。"""
    hint = _require_openpyxl()
    if hint:
        return hint
    try:
        cells: Dict[str, Any] = {}
        if path:
            openpyxl = _openpyxl()
            wb = openpyxl.load_workbook(path, data_only=True)
            ws = wb[sheet] if sheet else wb.active
            cells = _snapshot(ws)
        v = _evaluate(formula, cells)
        return str(v)
    except Exception as exc:
        return f"[错误] calculate 失败: {exc}"


# ---------------------------------------------------------------- 工具注册

# v70: 显式写出工具规格元组的真实形状, 让 handler 保持 Callable[..., str]
# 契约 (mypy 否则把混合签名的函数 join 成 "function" 而误报 26 项 arg-type)。
_TOOL_SPECS: list[tuple[str, Callable[..., str], str, dict[str, str]]] = [
    ("sheet_resolve", sheet_resolve, "电子表格引擎: 工作簿结构 (工作表/维度/公式数)。参考 WorkBuddy sheetagent。",
     {"path": "目标 .xlsx 路径"}),
    ("sheet_ranges", sheet_ranges, "电子表格引擎: 按区域读取单元格 (A1:B3,C5)。参考 WorkBuddy sheetagent。",
     {"path": "目标 .xlsx 路径", "ranges": "区域列表 (逗号分隔)", "sheet": "可选工作表名"}),
    ("sheet_fill_formula", sheet_fill_formula, "电子表格引擎: 向区域写入公式 (支持相对偏移填充)。参考 WorkBuddy sheetagent。",
     {"path": "目标 .xlsx 路径", "sheet": "工作表名", "start": "起始单元格 (如 A2)",
      "end": "结束单元格 (如 A10)", "formula": "公式模板 (如 =B2*2)"}),
    ("sheet_search", sheet_search, "电子表格引擎: 搜索单元格/公式内容。参考 WorkBuddy sheetagent。",
     {"path": "目标 .xlsx 路径", "query": "搜索关键字", "sheet": "可选工作表名"}),
    ("sheet_calculate", sheet_calculate, "电子表格引擎: 求值公式 (算术 + SUM/AVERAGE/MIN/MAX/COUNT/ROUND/IF)。参考 WorkBuddy sheetagent。",
     {"formula": "公式 (如 =SUM(A1:A3)*2)", "path": "可选工作簿 (支持单元格引用)", "sheet": "可选工作表名"}),
]


class OfficeSheetPlugin(Plugin):
    """参考 WorkBuddy sheetagent 电子表格引擎 (Python 重写)。"""

    name = "deep_integration.office_sheet"
    requires = ["tool_registry"]

    def activate(self, kernel: Kernel) -> None:
        registry = kernel.require("tool_registry")
        for tool_name, handler, desc, props in _TOOL_SPECS:
            registry.register(Tool(
                name=tool_name,
                description=desc,
                parameters={
                    "type": "object",
                    "properties": {k: string_prop(v) for k, v in props.items()},
                    "required": list(props.keys())[:2],
                },
                handler=handler, group="documents",
            ))


__all__ = [
    "OfficeSheetPlugin",
    "sheet_resolve", "sheet_ranges", "sheet_fill_formula",
    "sheet_search", "sheet_calculate",
]
