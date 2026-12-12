"""
Excel Formula Recalculation Script

openpyxl 写入的公式只是字符串、不带缓存值，未重算前任何读取缓存值的程序
（load_workbook(data_only=True)、pandas、微信/邮件等附件预览器）都会读到 None。
本脚本用本机 editor_sdk（腾讯文档同一套公式引擎）补齐缓存值：

  1. 把工作簿复制进临时目录，POST /localapi/sheet/check_formula 让引擎算一遍；
  2. 从引擎写出的结果文件里读回每个公式格的缓存值；
  3. 把这些值作为 <v> 注回**原文件**，公式文本、样式、图表、文档标题一律不动。

之所以不直接交付引擎写出的文件：它会给 <f> 加上前导 "="（ECMA-376 里 <f> 不带等号）、
丢掉 docProps 标题、并规范化公式文本。只注缓存值，产物就还是 build.py 写出来的那一份。

对外契约：成功返回 status/total_errors/total_formulas/engine；引擎报出公式错误时
status=errors_found 并给 error_cells（位置 + 该格公式原文）；任何拿不到完整缓存值的
情况返回 error，调用方必须按失败处理。
"""

import contextlib
import json
import os
import re
import shutil
import sys
import tempfile
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from io import BytesIO
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.formula import ArrayFormula

# 本机 editor_sdk 的地址沿用插件既有约定（hooks/save-on-subagent-stop.mjs、mcp/start.mjs）：
# 宿主注入的是 MCP 端点，重算走同一进程的 localapi。
DEFAULT_LOCAL_MCP_URL = "http://127.0.0.1:39099/mcp"
CHECK_FORMULA_PATH = "/localapi/sheet/check_formula"

# 单个列表最多返回的坐标数量，避免响应过大。
MAX_LOCATIONS = 100

# 匹配外部工作簿引用，如 [1]Sheet1!A1 或 '[1]Sheet 1'!A1。
EXTERNAL_REF_RE = re.compile(r"""(?<![\w"\[])'?\[\d+\][^!"\[\]]*'?!""")

EXCEL_ERRORS = (
    "#VALUE!",
    "#DIV/0!",
    "#REF!",
    "#NAME?",
    "#NULL!",
    "#NUM!",
    "#N/A",
)

# spreadsheetml 主命名空间，读写 <c>/<f>/<v> 节点时定位用。
SML_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
PKG_RELS_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
DOC_RELS_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def editor_sdk_base_url():
    """返回 editor_sdk 的 origin（不含路径）。"""
    raw = (
        os.environ.get("TENCENT_DOCS_LOCAL_MCP", "").strip()
        or os.environ.get("SHEET_LOCAL_UPSTREAM_URL", "").strip()
        or DEFAULT_LOCAL_MCP_URL
    )
    matched = re.match(r"^(https?://[^/]+)", raw)
    return matched.group(1) if matched else None


def external_links_at_risk(filename):
    """探测工作簿中引用外部工作簿、且缓存值已丢失的公式单元格。

    openpyxl 存盘会剥离外部链接的缓存值，而公式引擎解析不到外部工作簿，
    把它算出来的值注回去等于写入错值。返回存在数据损坏风险的单元格坐标列表。
    """
    try:
        with zipfile.ZipFile(filename) as archive:
            names = archive.namelist()
    except (zipfile.BadZipFile, OSError):
        return []
    if not any(n.startswith("xl/externalLinks/") for n in names):
        return []

    with contextlib.ExitStack() as stack:
        formulas = load_workbook(filename, data_only=False)
        stack.callback(formulas.close)
        values = load_workbook(filename, data_only=True)
        stack.callback(values.close)

        external_names = [
            name
            for name, dn in formulas.defined_names.items()
            if isinstance(getattr(dn, "value", None), str)
            and EXTERNAL_REF_RE.search(dn.value)
        ]
        name_re = (
            re.compile(r"\b(" + "|".join(re.escape(n) for n in external_names) + r")\b")
            if external_names
            else None
        )

        at_risk = []
        for sheet in formulas.sheetnames:
            ws = formulas[sheet]
            if not hasattr(ws, "iter_rows"):
                continue
            cached = values[sheet]
            for row in ws.iter_rows():
                for cell in row:
                    formula = _formula_text(cell)
                    if formula is None:
                        continue
                    reaches_out = EXTERNAL_REF_RE.search(formula) or (
                        name_re and name_re.search(formula)
                    )
                    if reaches_out and cached[cell.coordinate].value is None:
                        at_risk.append(f"{sheet}!{cell.coordinate}")
        return at_risk


def _register_namespaces(xml_bytes):
    """注册文档中出现的所有命名空间前缀，避免 ElementTree 改写为 ns0。"""
    for _event, (prefix, uri) in ET.iterparse(BytesIO(xml_bytes), events=["start-ns"]):
        with contextlib.suppress(ValueError):
            ET.register_namespace(prefix, uri)


def _sheet_xml_paths(contents):
    """返回 {sheet 名大写: sheet XML 在包内的路径}。

    经 workbook.xml + rels 解析真实映射，而非假定 sheetN.xml 的序号顺序
    （删除/重排 sheet 后序号与顺序并不一致）。
    """
    wb_path, rels_path = "xl/workbook.xml", "xl/_rels/workbook.xml.rels"
    if wb_path not in contents or rels_path not in contents:
        return {}

    _register_namespaces(contents[wb_path])
    sheets_el = ET.fromstring(contents[wb_path]).find(f"{{{SML_NS}}}sheets")
    if sheets_el is None:
        return {}

    sheet_rid = {}
    for el in sheets_el.findall(f"{{{SML_NS}}}sheet"):
        name = el.get("name")
        rid = el.get(f"{{{PKG_RELS_NS}}}id") or el.get(f"{{{DOC_RELS_NS}}}id")
        if name and rid:
            sheet_rid[name] = rid

    _register_namespaces(contents[rels_path])
    rid_target = {}
    for rel in ET.fromstring(contents[rels_path]):
        rid, target = rel.get("Id"), rel.get("Target")
        if rid and target:
            rid_target[rid] = (
                target.lstrip("/") if target.startswith("/") else f"xl/{target}"
            )

    return {
        name.upper(): rid_target[rid]
        for name, rid in sheet_rid.items()
        if rid in rid_target
    }


def _read_package(filename):
    with zipfile.ZipFile(filename) as zin:
        names = zin.namelist()
        return names, {name: zin.read(name) for name in names}


def _shared_strings(contents):
    """返回 sharedStrings 表；公式结果一般不用它，取值时兜底。"""
    raw = contents.get("xl/sharedStrings.xml")
    if raw is None:
        return []
    _register_namespaces(raw)
    root = ET.fromstring(raw)
    return ["".join(t.text or "" for t in si.iter(f"{{{SML_NS}}}t")) for si in root]


def _cached_formula_values(filename):
    """读回引擎算好的工作簿，返回 ``{(SHEET_NAME_UPPER, COORD): value}``。

    只取带 <f> 的单元格。引擎把空文本结果（如 IF(...,"",...)）写成 ``t="str"`` + 空 ``<v/>``，
    而 openpyxl 给未重算的公式格留的占位也是空 ``<v/>``、但**不带 t**——靠这一点区分：
    没有 t 的空 <v> 视为"没算"，不进结果，调用方据此判定引擎漏算。
    """
    _names, contents = _read_package(filename)
    sheet_paths = _sheet_xml_paths(contents)
    strings = _shared_strings(contents)

    values = {}
    for sheet_upper, xml_path in sheet_paths.items():
        raw = contents.get(xml_path)
        if raw is None:
            continue
        _register_namespaces(raw)
        sheet_data = ET.fromstring(raw).find(f"{{{SML_NS}}}sheetData")
        if sheet_data is None:
            continue
        for row_el in sheet_data.findall(f"{{{SML_NS}}}row"):
            for cell_el in row_el.findall(f"{{{SML_NS}}}c"):
                coord = cell_el.get("r")
                if not coord or cell_el.find(f"{{{SML_NS}}}f") is None:
                    continue
                v_el = cell_el.find(f"{{{SML_NS}}}v")
                if v_el is None:
                    continue
                cell_type = cell_el.get("t")
                text = v_el.text or ""
                if not text and cell_type is None:
                    continue
                values[(sheet_upper, coord)] = _decode_cell_value(
                    cell_type, text, strings
                )
    return values


def _decode_cell_value(cell_type, text, strings):
    """按 <c t="..."> 把 <v> 文本还原成 Python 值。"""
    if cell_type == "e":
        return text
    if cell_type == "b":
        return text == "1"
    if cell_type == "s":
        with contextlib.suppress(ValueError, IndexError):
            return strings[int(text)]
        return text
    if cell_type in ("str", "inlineStr"):
        return text
    if text == "":
        return ""
    try:
        return float(text)
    except ValueError:
        return text


def _inject_cached_values(filename, cache_map):
    """把求值结果作为缓存值写入公式单元格，公式本身保持不变。

    直接改写 sheet XML，在 <f> 旁补齐 <v>，使读取缓存值的程序能拿到数值；
    同时保留 <f>，Excel/WPS 打开后仍可编辑并自动重算。
    返回成功写入的 ``{(SHEET_NAME_UPPER, COORD)}`` 集合。
    """
    if not cache_map:
        return set()

    names, contents = _read_package(filename)
    sheet_paths = _sheet_xml_paths(contents)
    if not sheet_paths:
        return set()

    by_sheet = {}
    for (sheet_name, coord), value in cache_map.items():
        by_sheet.setdefault(sheet_name.upper(), {})[coord] = value

    modified_keys = set()
    for sheet_upper, cell_values in by_sheet.items():
        xml_path = sheet_paths.get(sheet_upper)
        if not xml_path or xml_path not in contents:
            continue

        raw = contents[xml_path]
        _register_namespaces(raw)
        root = ET.fromstring(raw)
        sheet_data = root.find(f"{{{SML_NS}}}sheetData")
        if sheet_data is None:
            continue

        modified = False
        for row_el in sheet_data.findall(f"{{{SML_NS}}}row"):
            for cell_el in row_el.findall(f"{{{SML_NS}}}c"):
                coord = cell_el.get("r")
                if coord not in cell_values:
                    continue
                # 只回填公式单元格；无 <f> 说明是常量，不应改写。
                if cell_el.find(f"{{{SML_NS}}}f") is None:
                    continue

                value = cell_values[coord]
                v_el = cell_el.find(f"{{{SML_NS}}}v")
                if v_el is None:
                    v_el = ET.SubElement(cell_el, f"{{{SML_NS}}}v")

                if isinstance(value, str) and value in EXCEL_ERRORS:
                    cell_el.set("t", "e")
                    v_el.text = value
                elif isinstance(value, bool):
                    cell_el.set("t", "b")
                    v_el.text = "1" if value else "0"
                elif isinstance(value, (int, float)):
                    cell_el.attrib.pop("t", None)
                    v_el.text = repr(float(value))
                else:
                    cell_el.set("t", "str")
                    v_el.text = str(value)
                modified = True
                modified_keys.add((sheet_upper, coord))

        if modified:
            buf = BytesIO()
            ET.ElementTree(root).write(buf, xml_declaration=True, encoding="UTF-8")
            contents[xml_path] = buf.getvalue()

    if not modified_keys:
        return set()

    # 先写临时文件再原子替换，避免中途失败留下损坏的 xlsx。
    out = BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for name in names:
            zout.writestr(name, contents[name])

    tmp_path = f"{filename}.recalc-tmp"
    try:
        with open(tmp_path, "wb") as fh:
            fh.write(out.getvalue())
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, filename)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_path)
        raise
    return modified_keys


def _formula_text(cell):
    """返回单元格公式文本；兼容普通公式字符串与 OOXML ArrayFormula。"""
    value = cell.value
    if isinstance(value, ArrayFormula):
        text = value.text
        return text if isinstance(text, str) and text.startswith("=") else None
    if isinstance(value, str) and value.startswith("="):
        return value
    return None


def _formula_cells(filename):
    """返回 ``[(sheet_name, coordinate, formula_text), ...]``。"""
    wb = load_workbook(filename, data_only=False)
    try:
        cells = []
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            if not hasattr(ws, "iter_rows"):
                continue
            for row in ws.iter_rows():
                for cell in row:
                    formula = _formula_text(cell)
                    if formula is not None:
                        cells.append((sheet_name, cell.coordinate, formula))
        return cells
    finally:
        wb.close()


def _sheet_names(filename):
    wb = load_workbook(filename, data_only=False, read_only=True)
    try:
        return list(wb.sheetnames)
    finally:
        wb.close()


def _call_check_formula(src_path, dst_path, timeout):
    """调用 editor_sdk 的 check_formula。返回 (payload, error_or_None)。"""
    base_url = editor_sdk_base_url()
    if base_url is None:
        return None, (
            "TENCENT_DOCS_LOCAL_MCP / SHEET_LOCAL_UPSTREAM_URL 不是 http(s):// 开头的 URL，"
            "无法定位本机 editor_sdk"
        )
    url = base_url + CHECK_FORMULA_PATH
    body = json.dumps({"src_path": src_path, "dst_path": dst_path}).encode("utf-8")
    request = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        # 打不开文件时 editor_sdk 用 500 + JSON body 描述原因。
        raw = exc.read()
    except urllib.error.URLError as exc:
        return None, (
            f"连不上本机 editor_sdk（{url}）：{exc.reason}。"
            "确认 editor_sdk 正在运行；端口不是默认值时用 TENCENT_DOCS_LOCAL_MCP 指定"
        )
    except OSError as exc:
        return None, f"调用 editor_sdk 失败（{url}）：{exc}"

    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None, f"editor_sdk 返回的不是 JSON：{raw[:200]!r}"
    if not isinstance(payload, dict):
        return None, f"editor_sdk 返回的 JSON 不是对象：{payload!r}"
    return payload, None


def _error_cells_from_ranges(err_ranges, sheet_names, formula_by_cell):
    """把 err_ranges 翻成 ``[{"cell": "Sheet!A1", "formula": "=..."}]``。

    engine 的 sheet_id 是工作簿顺序的 1-based 序号，行列 0-based；错误**类型**当前不可信
    （engine 把 value_id 当错误码用了），所以只取位置，另配上该格公式原文。
    """
    cells = []
    seen = set()
    for item in err_ranges:
        if not isinstance(item, dict):
            continue
        sheet_name = _sheet_name_of(item.get("sheet_id"), sheet_names)
        start_row, start_col = item.get("start_row"), item.get("start_col")
        end_row = item.get("end_row", start_row)
        end_col = item.get("end_col", start_col)
        if not isinstance(start_row, int) or not isinstance(start_col, int):
            continue
        if not isinstance(end_row, int) or not isinstance(end_col, int):
            end_row, end_col = start_row, start_col
        for row in range(start_row, max(start_row, end_row) + 1):
            for col in range(start_col, max(start_col, end_col) + 1):
                location = f"{sheet_name}!{get_column_letter(col + 1)}{row + 1}"
                if location in seen:
                    continue
                seen.add(location)
                cells.append(
                    {"cell": location, "formula": formula_by_cell.get(location, "")}
                )
    return cells


def _sheet_name_of(sheet_id, sheet_names):
    """engine 的 sheet_id 是 "000001" 这样的 1-based 序号；越界时原样返回。"""
    try:
        index = int(str(sheet_id))
    except (TypeError, ValueError):
        return str(sheet_id)
    if 1 <= index <= len(sheet_names):
        return sheet_names[index - 1]
    return str(sheet_id)


def _truncate(cells):
    """错误格太多时截断，并说明还有多少条。"""
    if len(cells) <= MAX_LOCATIONS:
        return cells, 0
    return cells[:MAX_LOCATIONS], len(cells) - MAX_LOCATIONS


def recalc(filename, timeout=30, force=False):
    """用本机 editor_sdk 算一遍公式，把缓存值注回原文件。"""
    if not Path(filename).exists():
        return {"error": f"File {filename} does not exist"}
    if timeout <= 0:
        return {"error": "Timeout must be greater than zero"}

    abs_path = str(Path(filename).absolute())

    if not os.access(abs_path, os.W_OK):
        return {
            "error": f"{filename} is not writable; recalculation rewrites the file in place"
        }

    if not force:
        try:
            at_risk = external_links_at_risk(abs_path)
        except Exception as exc:  # noqa: BLE001 - 探测失败不应阻断，交由调用方处理
            return {"error": f"Could not inspect {filename} for external links: {exc}"}
        if at_risk:
            shown = at_risk[:MAX_LOCATIONS]
            return {
                "error": (
                    "Refusing to recalculate: this workbook links to another workbook, and "
                    f"{len(at_risk)} linked cell(s) have lost their cached value (openpyxl strips "
                    "these on save). The formula engine cannot reach the other workbook, so "
                    "recalculating would write wrong values into those cells. Copy those cells' "
                    "values from the original file before saving, or pass --force to accept the "
                    "loss. Charts and conditional formats can hold external references too, so "
                    "this list may not be exhaustive."
                ),
                "external_link_cells": shown,
                "external_link_cells_truncated": max(0, len(at_risk) - len(shown)),
            }

    try:
        formula_cells = _formula_cells(abs_path)
    except Exception as exc:  # noqa: BLE001
        return {"error": f"Failed to read workbook: {exc}"}

    if not formula_cells:
        return {
            "status": "success",
            "total_errors": 0,
            "total_formulas": 0,
            "engine": "none",
        }

    formula_by_cell = {
        f"{sheet_name}!{coord}": formula for sheet_name, coord, formula in formula_cells
    }
    expected = {
        (sheet_name.upper(), coord): f"{sheet_name}!{coord}"
        for sheet_name, coord, _formula in formula_cells
    }

    # 在临时目录里跑：engine 会在源文件旁留一个 <src>.tmp，让它落在临时目录里随手清掉。
    with tempfile.TemporaryDirectory(prefix="sheetagent-recalc-") as work_dir:
        src_copy = str(Path(work_dir) / "input.xlsx")
        dst_path = str(Path(work_dir) / "output.xlsx")
        try:
            shutil.copyfile(abs_path, src_copy)
        except OSError as exc:
            return {"error": f"Failed to stage workbook for recalculation: {exc}"}

        payload, transport_error = _call_check_formula(src_copy, dst_path, timeout)
        if transport_error:
            return {"error": transport_error, "engine": "editor_sdk"}

        if payload.get("code") != 0:
            err_ranges = payload.get("err_ranges")
            message = str(payload.get("message", "")).strip()
            if not isinstance(err_ranges, list) or not err_ranges:
                # 打不开文件 / 计算超时 —— 没有任何缓存值，按失败处理。
                return {
                    "error": (
                        "editor_sdk 没有完成重算，公式单元格仍然没有缓存值："
                        f"{message or payload}"
                    ),
                    "engine": "editor_sdk",
                }
            cells = _error_cells_from_ranges(
                err_ranges, _sheet_names(abs_path), formula_by_cell
            )
            shown, truncated = _truncate(cells)
            result = {
                "status": "errors_found",
                "total_errors": len(cells),
                "total_formulas": len(formula_cells),
                "error_cells": shown,
                "engine": "editor_sdk",
            }
            if truncated:
                result["error_cells_truncated"] = truncated
            return result

        if not Path(dst_path).exists():
            return {
                "error": "editor_sdk 报成功但没有写出结果文件，无法取得缓存值",
                "engine": "editor_sdk",
            }

        try:
            cached = _cached_formula_values(dst_path)
        except Exception as exc:  # noqa: BLE001
            return {
                "error": f"Failed to read recalculated workbook: {exc}",
                "engine": "editor_sdk",
            }

    cache_map = {key: value for key, value in cached.items() if key in expected}
    missing = [location for key, location in expected.items() if key not in cache_map]
    if missing:
        shown, truncated = _truncate(missing)
        return {
            "error": (
                "editor_sdk 没有给出全部公式的缓存值，这些单元格在预览器里仍会空白："
                + ", ".join(shown)
                + (f" (+{truncated} more)" if truncated else "")
            ),
            "engine": "editor_sdk",
        }

    try:
        injected = _inject_cached_values(abs_path, cache_map)
    except Exception as exc:  # noqa: BLE001 - 回填失败等同于没重算
        return {"error": f"Failed to write cached values: {exc}", "engine": "editor_sdk"}

    not_injected = [
        location for key, location in expected.items() if key not in injected
    ]
    if not_injected:
        shown, truncated = _truncate(not_injected)
        return {
            "error": (
                "缓存值没能写进工作簿："
                + ", ".join(shown)
                + (f" (+{truncated} more)" if truncated else "")
            ),
            "engine": "editor_sdk",
        }

    # engine 的 err_ranges 会漏报一部分错误（例如未知函数），回填后的值里再扫一遍错误码。
    error_cells = [
        {"cell": location, "formula": formula_by_cell.get(location, "")}
        for key, location in sorted(expected.items(), key=lambda item: item[1])
        if isinstance(cache_map.get(key), str) and cache_map[key] in EXCEL_ERRORS
    ]
    shown, truncated = _truncate(error_cells)
    result = {
        "status": "success" if not error_cells else "errors_found",
        "total_errors": len(error_cells),
        "total_formulas": len(formula_cells),
        "engine": "editor_sdk",
    }
    if error_cells:
        result["error_cells"] = shown
        if truncated:
            result["error_cells_truncated"] = truncated
    return result


def main():
    flags = {"--force"}
    args = [a for a in sys.argv[1:] if a not in flags]
    force = "--force" in sys.argv[1:]

    if not args:
        print("Usage: python recalc.py <excel_file> [timeout_seconds] [--force]")
        print("\nRecalculates all formulas with the local editor_sdk and writes the")
        print("cached values back into the file (formulas and styles untouched).")
        print("\nReturns JSON:")
        print("  - status: 'success' or 'errors_found'")
        print("  - total_errors: number of formula cells the engine flagged")
        print("  - total_formulas: number of formulas in the file")
        print("  - error_cells: [{cell, formula}] for every flagged cell")
        print("  - engine: 'editor_sdk' ('none' when the workbook has no formula)")
        print("\nOn any failure the JSON has an 'error' key and no 'status'. That")
        print("includes an unreachable editor_sdk: without cached values the formula")
        print("cells render blank in previewers, so it is a failure, not a warning.")
        print("--force recalculates even when it would write wrong values into cells")
        print("that reference another workbook.")
        sys.exit(1)

    filename = args[0]
    if len(args) > 1:
        try:
            timeout = int(args[1])
        except ValueError:
            print(json.dumps({"error": f"Invalid timeout: {args[1]!r}"}, indent=2))
            sys.exit(1)
    else:
        timeout = 30

    result = recalc(filename, timeout, force=force)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    sys.exit(1 if "error" in result else 0)


if __name__ == "__main__":
    main()
