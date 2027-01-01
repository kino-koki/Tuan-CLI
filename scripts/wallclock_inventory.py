"""绝对墙钟断言登记门禁 (棘轮式, 不改判定语义)。

背景: ``pytest_baseline_gate`` 抓到过一次真 flaky ——
``tests/test_subagent_parallel.py`` 的 ``assert elapsed < 2.5`` 被 CI 负载
抖动顶破, 同 commit 重跑转绿。修法是改成同进程实测串行基准的比值判据,
但仓库里还有一批同类绝对墙钟断言, 它们各自是否脆弱属于实现语义, 不该由
本门禁擅自改写。

所以这里采用项目一贯的「如实登记 + 棘轮」做法:
  * 用 AST 扫 ``tests/test_*.py`` 中 ``< 数字常量`` 且左侧是时间量/耗时字段
    的比较, 分成 ``wallclock`` (真实耗时测量) 与 ``data`` (数据字段/容差);
  * 逐项登记进 ``bench/wallclock-inventory.json``;
  * ``--check`` 只允许**新增未登记**判红 (要求显式确认并写理由), 减少只提示;
  * ``--emit`` 重生成 ``docs/wallclock-assertion-inventory.md``, 附判据准则。

不禁止写绝对墙钟断言: 宽松上界 (如「错误路径 <10s」) 抖动影响很小, 合理。
真正需要改用比值判据的是「并行 vs 串行」「优化前后」这类相对性证明。
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"
BASELINE = ROOT / "bench" / "wallclock-inventory.json"
DOC = ROOT / "docs" / "wallclock-assertion-inventory.md"

TIME_WORD = re.compile(
    r"elapsed|wall|monotonic|perf_counter|time\.time|_ms\b|duration|耗时",
    re.I,
)
# 数据字段/容差比较, 不是墙钟测量: 字典取值 / 属性字段 / abs(...) 容差
DATA_HINT = re.compile(r'\[["\']|\.duration|abs\(', re.I)


def _kind(expr: str) -> str | None:
    if not TIME_WORD.search(expr):
        return None
    return "data" if DATA_HINT.search(expr) else "wallclock"


def scan() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for p in sorted(TESTS.rglob("test_*.py")):
        src = p.read_text(encoding="utf-8")
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        for n in ast.walk(tree):
            if not isinstance(n, ast.Compare) or len(n.ops) != 1:
                continue
            if not isinstance(n.ops[0], (ast.Lt, ast.LtE)):
                continue
            c = n.comparators[0]
            if not isinstance(c, ast.Constant) or not isinstance(c.value, (int, float)):
                continue  # 右边是表达式 (如 serial * 0.75) -> 已是相对判据
            expr = (ast.get_source_segment(src, n.left) or ast.unparse(n.left)).strip()
            kind = _kind(expr)
            if kind:
                out.append({"file": p.relative_to(ROOT).as_posix(),
                            "line": n.lineno, "expr": expr[:120],
                            "threshold": c.value, "kind": kind})
    return sorted(out, key=lambda d: (d["file"], d["line"]))


def key(d: dict[str, Any]) -> str:
    return "%s:%d:%s" % (d["file"], d["line"], d["expr"])


def load() -> list[dict[str, Any]]:
    if not BASELINE.exists():
        return []
    return json.loads(BASELINE.read_text(encoding="utf-8"))["items"]


def drift(items: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    cur = items if items is not None else scan()
    registered = {key(d) for d in load()}
    current = {key(d) for d in cur}
    new = [d for d in cur if key(d) not in registered]
    dropped = [d for d in load() if key(d) not in current]
    return {"ok": not new, "total": len(cur), "registered": len(registered),
            "new": new, "dropped": dropped,
            "wallclock": sum(1 for d in cur if d["kind"] == "wallclock"),
            "data": sum(1 for d in cur if d["kind"] == "data")}


def emit() -> str:
    items = scan()
    d = drift(items)
    payload = {
        "note": "绝对墙钟/耗时字段断言登记; 新增未登记判红, 减少需显式 --update 推进",
        "items": items,
    }
    BASELINE.parent.mkdir(parents=True, exist_ok=True)
    BASELINE.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")
    lines = [
        "# 绝对墙钟断言清单",
        "",
        "> 由 `python scripts/wallclock_inventory.py --emit` 生成, 请勿手改。",
        "> 真值来自 AST 扫描 `tests/test_*.py`；登记基线在 "
        "`bench/wallclock-inventory.json`。",
        "",
        "## 为什么登记而不是全改",
        "",
        "`pytest_baseline_gate` 曾如实抓到一次 flaky：`assert elapsed < 2.5` "
        "被 CI 负载抖动顶破，同 commit 重跑转绿。该处已改为**同进程实测串行"
        "基准**的比值判据 `parallel_ok`（见 `tests/test_subagent_parallel.py` "
        "与 `tests/test_subagent_parallel_timing.py`）。",
        "",
        "但「哪些绝对上界会受负载抖动影响」属于各测试的实现语义，本门禁不"
        "擅自改写它们。做法是**显式登记 + 棘轮**：新增一条绝对断言必须"
        "`--update` 入库并接受评审，减少项同样需人工 `--update` 推进。",
        "",
        "**准则**：",
        "- 宽松上界型（如「错误路径 <10s」「不应等满 20s」）抖动余量很大，"
        "绝对断言合理；",
        "- 相对性证明型（并行 vs 串行、优化前后、缓存命中前后）应改用同机"
        "实测基准的比值判据，共同负载会同比例作用于两组，比值稳定，且"
        "真回归（比值≈1）仍判红 —— 抗抖动不等于放宽检出能力；",
        "- 数据字段/容差比较（下表 `data` 类）不是墙钟测量，不受负载影响。",
        "",
        "## 现场真值",
        "",
        "| 项 | 值 |",
        "|---|---:|",
        "| 登记总数 | %d |" % len(items),
        "| wallclock（真实耗时测量） | %d |" % d["wallclock"],
        "| data（字段/容差） | %d |" % d["data"],
        "",
        "## 明细",
        "",
        "| 文件 | 行 | 类别 | 表达式 | 上界 |",
        "|---|---:|---|---|---:|",
    ]
    for x in items:
        lines.append("| `%s` | %d | %s | `%s` | %s |" %
                     (x["file"], x["line"], x["kind"],
                      x["expr"].replace("|", "\\|"), x["threshold"]))
    lines += ["", "新增未登记项由 `verify_doc_numbers.check_wallclock_inventory()` "
              "在 CI 里判红。"]
    text = "\n".join(lines) + "\n"
    DOC.parent.mkdir(parents=True, exist_ok=True)
    DOC.write_text(text, encoding="utf-8")
    return text


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="绝对墙钟断言登记门禁")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--update", action="store_true", help="人工确认后重生成基线+文档")
    ap.add_argument("--emit", action="store_true", help="仅重生成文档 (用于本地查看)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if a.update:
        emit()
        print("WALLCLOCK_INVENTORY_UPDATED items=%d" % len(load()))
        return 0
    if a.emit:
        emit()
        print("WALLCLOCK_INVENTORY_DOC_EMITTED items=%d" % len(scan()))
        return 0
    d = drift()
    if a.json:
        print(json.dumps(d, ensure_ascii=False, indent=2))
    if not d["ok"]:
        print("WALLCLOCK_GATE_FAIL: 新增未登记的绝对墙钟断言 %s"
              % json.dumps(d["new"], ensure_ascii=False)[:800])
        print("::error::新增绝对墙钟断言需 `python scripts/wallclock_inventory.py "
              "--update` 显式登记并评审 (相对性证明应改用同机比值判据)")
        return 1
    print("WALLCLOCK_GATE_OK: %d 项已登记 (wallclock=%d data=%d), 0 新增 (减少 %d 项)"
          % (d["total"], d["wallclock"], d["data"], len(d["dropped"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
