# -*- coding: utf-8 -*-
"""静态质量门禁：AST 扫描，对齐 Tuan-CLI 的 fail-open / 静默异常治理。

检查项：
  1. 未使用 import
  2. 静默异常（except: pass / except Exception: pass / bare except）
  3. 硬编码密钥字面量
  4. print 泄漏（库代码不应直接 stdout）
  5. TODO/FIXME 标记
  6. 模块可导入性（由外部 test 覆盖，这里只做语法编译）
  7. 每个模块必须有模块级 docstring
"""
from __future__ import annotations

import ast
import json
import os
import re
import sys
from dataclasses import dataclass, field, asdict
from pathlib import Path

CLI_MODULES = {"cli.py", "quality_gate.py", "structure_check.py"}
SECRET_PAT = re.compile(r"(sk-[A-Za-z0-9]{16,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,}|"
                        r"-----BEGIN (RSA |EC )?PRIVATE KEY-----)")

@dataclass
class Finding:
    file: str
    line: int
    rule: str
    severity: str       # error | warn
    detail: str

@dataclass
class GateReport:
    files: int = 0
    findings: list[dict] = field(default_factory=list)
    errors: int = 0
    warnings: int = 0
    passed: bool = False

    def to_dict(self) -> dict: return asdict(self)

def _silent_except(node: ast.ExceptHandler) -> bool:
    if node.type is None: return True
    body = node.body
    if len(body) == 1 and isinstance(body[0], ast.Pass): return True
    # except Exception: ... 且 body 只有 pass / 常量表达式
    if all(isinstance(x, (ast.Pass, ast.Constant)) for x in body): return True
    return False

def scan_file(path: Path) -> list[Finding]:
    src = path.read_text(encoding="utf-8")
    tree = ast.parse(src, filename=str(path))
    out: list[Finding] = []
    if ast.get_docstring(tree) is None:
        out.append(Finding(path.name, 1, "module_docstring", "warn", "缺少模块级 docstring"))
    imported: dict[str, int] = {}
    used: set[str] = set()
    # __all__ 里的字符串是真实「使用」（导出），不算未使用 import
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "__all__" for t in n.targets):
            if isinstance(n.value, (ast.List, ast.Tuple)):
                for e in n.value.elts:
                    if isinstance(e, ast.Constant) and isinstance(e.value, str):
                        used.add(e.value)
    # from __future__ import annotations 下，注解以字符串常量存在；
    # 从注解节点里提取标识符，避免把 Any/Optional/Callable 误判为未使用。
    def _ann_names(node):
        if node is None: return
        for sub in ast.walk(node):
            if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                used.update(re.findall(r"\b[A-Za-z_][A-Za-z0-9_]*\b", sub.value))
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            _ann_names(n.returns)
            for a in list(n.args.args) + list(n.args.kwonlyargs): _ann_names(a.annotation)
        elif isinstance(n, ast.AnnAssign):
            _ann_names(n.annotation)
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names: imported[a.asname or a.name.split(".")[0]] = n.lineno
        elif isinstance(n, ast.ImportFrom):
            for a in n.names:
                if a.name != "*": imported[a.asname or a.name] = n.lineno
        elif isinstance(n, ast.Name):
            used.add(n.id)
        elif isinstance(n, ast.Attribute):
            pass
        elif isinstance(n, ast.ExceptHandler) and _silent_except(n):
            out.append(Finding(path.name, n.lineno, "silent_except", "error",
                               "静默吞异常（fail-open 风险）"))
        elif isinstance(n, ast.Constant) and isinstance(n.value, str):
            if SECRET_PAT.search(n.value):
                out.append(Finding(path.name, n.lineno, "hardcoded_secret", "error",
                                   "疑似硬编码密钥"))
        elif (isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
              and n.func.id == "print" and path.name not in CLI_MODULES):
            out.append(Finding(path.name, n.lineno, "print_leak", "warn",
                               "库代码直接 print（应走日志/返回值）"))
    src_lines = src.splitlines()
    for name, line in imported.items():
        if name not in used and name not in ("annotations",):
            raw = src_lines[line-1] if line <= len(src_lines) else ""
            if "noqa" in raw.lower() or path.name == "__init__.py":
                continue
            out.append(Finding(path.name, line, "unused_import", "warn", f"未使用 import: {name}"))
    for i, ln in enumerate(src.splitlines(), 1):
        if re.search(r"\b(TODO|FIXME|XXX)\b", ln) and not path.name.startswith("quality_gate"):
            out.append(Finding(path.name, i, "todo_marker", "warn", ln.strip()[:80]))

    # --- 迭代化命名禁令（vNN / _vNN / VNN_FINAL 等） ---
    stem = os.path.splitext(os.path.basename(path))[0]
    if re.search(r'(?:^|[_.-])[vV]\d{1,3}(?:$|[_.-])', stem) or re.search(r'_FINAL', stem):
        out.append({"file": path, "line": 1, "rule": "iterative_naming",
                    "severity": "error",
                    "detail": "禁止数字+字母迭代化命名（如 vNN/_vNN/VNN_FINAL）；请按职责语义命名"})
    return out

def run_gate(root: str | Path | None = None, strict: bool = False) -> GateReport:
    p = Path(root) if root else Path(__file__).parent
    files = sorted(p.glob("*.py"))
    rep = GateReport(files=len(files))
    for f in files:
        try:
            rep.findings.extend(asdict(x) for x in scan_file(f))
        except SyntaxError as e:
            rep.findings.append(asdict(Finding(f.name, e.lineno or 0,
                                               "syntax_error", "error", str(e))))
    rep.errors = sum(1 for x in rep.findings if x["severity"] == "error")
    rep.warnings = sum(1 for x in rep.findings if x["severity"] == "warn")
    rep.passed = rep.errors == 0 and (not strict or rep.warnings == 0)
    return rep

if __name__ == "__main__":
    r = run_gate(sys.argv[1] if len(sys.argv) > 1 else None,
                 strict="--strict" in sys.argv)
    print(json.dumps(r.to_dict(), ensure_ascii=False, indent=2))
    raise SystemExit(0 if r.passed else 1)
