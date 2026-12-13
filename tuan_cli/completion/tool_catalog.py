# -*- coding: utf-8 -*-
"""真实工具清单 tiering (补 BACKENDS.md「375 工具 tiering 属于后续 backlog」)。

上一轮交付了 `org.governance.ToolTiering` **引擎**但明确写着「不是给仓库 375 个
工具逐一打标的清单」。本模块把引擎接到**仓库真实工具名**上:

  1. 用 AST(纯标准库)从真实源码读出工具名与基线风险, 不硬编码 375:
     `core/auto_mode.py::TOOL_BASELINE_RISK` (工具名 -> RiskLevel)
     `core/tool_executor.py::SAFE_TOOLS` / `TOOL_RATE_LIMITS`
  2. RiskLevel -> 显式 effect schema 声明(SAFE/LOW/MODERATE/HIGH 四档),
     交给 ToolTiering 分级; 未声明的 fail-closed 判 t3
  3. 与 effects.parse 对代表命令做交叉核对, 声明低于实测判红
  4. 产出四档计数、缺口清单、矩阵, 全部代码生成

诚实边界: 扫描的是**有真实基线风险声明的工具名**(数量由源码现场读出),
不是仓库全量 375 工具面; 效应声明由风险等级**派生**, 不是逐工具读源码实测。
要覆盖全量工具面, 得给每个工具补 effect schema —— 那是后续独立工作。
"""
from __future__ import annotations

import ast
import json
import os
import re
from dataclasses import dataclass, field
from typing import Any, Iterable

try:
    from tuan_cli.org.governance import ToolTiering, EFFECT_TIER, TIERS_BY_RISK
    from tuan_cli.org.schema import TIER_NAMES
    _HAS_ORG = True
except Exception:
    _HAS_ORG = False
try:
    from tuan_cli.effects.parse import analyze as effect_analyze
    _HAS_EFFECTS = True
except Exception:
    _HAS_EFFECTS = False

# 风险等级 -> 显式 effect schema (派生口径, 不是源码实测)
RISK_TO_EFFECTS = {
    "SAFE": ("exec", "read"),
    "LOW": ("exec", "read", "write"),
    "MODERATE": ("exec", "read", "write", "net", "persist"),
    "HIGH": ("exec", "read", "write", "delete", "persist"),
}
SOURCE_FILES = ("tuan_cli/core/auto_mode.py", "tuan_cli/core/tool_executor.py")
# 用于 effects.parse 交叉核对的代表命令(按工具语义族, 不逐工具伪造)
CROSS_CHECK = (
    ("read_file", "cat README.md", ("read",)),
    ("web_fetch", "curl https://example.com", ("net",)),
    ("write_file", "printf x > out.txt", ("write",)),
    ("delete_file", "rm -f out.txt", ("delete",)),
    ("run_shell", "bash -c 'npm install x'", ("exec", "net", "persist")),
)


def _pkg_root() -> str:
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _source(name: str) -> str:
    p = os.path.join(_pkg_root(), name)
    if os.path.exists(p):
        return open(p, encoding="utf-8", errors="replace").read()
    # 稀疏 checkout 兜底: 从 git HEAD 读(若可用)
    try:
        import subprocess
        return subprocess.check_output(["git", "show", "HEAD:" + name],
                                       cwd=_pkg_root()).decode("utf-8", "replace")
    except Exception:
        return ""


def scan_real_tools() -> dict[str, Any]:
    """AST 读出真实工具名 -> 风险等级; 来源与数量代码生成。"""
    found: dict[str, str] = {}
    sources: list[dict[str, Any]] = []
    auto = _source(SOURCE_FILES[0])
    tree = ast.parse(auto) if auto else None
    if tree:
        for node in ast.walk(tree):
            if not isinstance(node, ast.AnnAssign) or not isinstance(node.target, ast.Name):
                continue
            if node.target.id != "TOOL_BASELINE_RISK" or not isinstance(node.value, ast.Dict):
                continue
            for k, v in zip(node.value.keys, node.value.values):
                if isinstance(k, ast.Constant) and isinstance(k.value, str) and \
                   isinstance(v, ast.Attribute) and isinstance(v.value, ast.Name) and \
                   v.value.id == "RiskLevel":
                    found[k.value] = v.attr
            sources.append({"file": SOURCE_FILES[0], "symbol": "TOOL_BASELINE_RISK",
                            "kind": "工具名->RiskLevel", "tools": len(
                                [k for k in found if found[k] in
                                 ("SAFE", "LOW", "MODERATE", "HIGH")])})
    ex = _source(SOURCE_FILES[1])
    t2 = ast.parse(ex) if ex else None
    extra: set[str] = set()
    if t2:
        for node in ast.walk(t2):
            if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and \
               isinstance(node.value, (ast.Set, ast.Dict)):
                if node.target.id == "SAFE_TOOLS" and isinstance(node.value, ast.Set):
                    extra |= {e.value for e in node.value.elts
                              if isinstance(e, ast.Constant) and isinstance(e.value, str)}
                    for n in extra:
                        found.setdefault(n, "SAFE")
                if node.target.id == "TOOL_RATE_LIMITS" and isinstance(node.value, ast.Dict):
                    for k in node.value.keys:
                        if isinstance(k, ast.Constant) and isinstance(k.value, str):
                            found.setdefault(k.value, "LOW")
        sources.append({"file": SOURCE_FILES[1],
                        "symbol": "SAFE_TOOLS + TOOL_RATE_LIMITS",
                        "kind": "白名单/限流表(补 SAFE/LOW)",
                        "tools": len(extra)})
    return {"tools": dict(sorted(found.items())), "sources": sources,
            "count": len(found), "scanned_by": "ast.parse(真实源码)"}


@dataclass
class CatalogVerdict:
    ok: bool
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "errors": self.errors}


class RealToolCatalog:
    """把真实工具名清单交给 ToolTiering 引擎分级。"""

    def __init__(self, scan: dict[str, Any] | None = None) -> None:
        self.scan = scan or scan_real_tools()
        self.declarations = {name: list(RISK_TO_EFFECTS.get(risk, ("exec",)))
                             for name, risk in self.scan["tools"].items()}
        self.tiering = ToolTiering(self.declarations) if _HAS_ORG else None

    def matrix(self) -> dict[str, dict[str, Any]]:
        if not self.tiering:
            return {}
        m = self.tiering.matrix()
        for name, row in m.items():
            row["baseline_risk"] = self.scan["tools"].get(name, "UNKNOWN")
            row["effects"] = list(self.declarations.get(name, ()))
        return m

    def counts(self) -> dict[str, int]:
        m = self.matrix()
        return {n: sum(1 for x in m.values() if x["tier_name"] == n)
                for n in TIER_NAMES}

    def contract(self) -> CatalogVerdict:
        e: list[str] = []
        m = self.matrix()
        if not m:
            return CatalogVerdict(False, ["CAT-001 无真实工具/引擎不可用"])
        if len(m) != self.scan["count"]:
            e.append("CAT-002 矩阵数量与扫描数量不一致")
        for name, row in m.items():
            if row["baseline_risk"] not in RISK_TO_EFFECTS:
                e.append("CAT-003 %s 风险等级未声明" % name)
            if not row["declared"]:
                e.append("CAT-004 %s 未声明 effect schema" % name)
            if row["tier"] != max(EFFECT_TIER.get(x, 3) for x in row["effects"]):
                e.append("CAT-005 %s tier 与效应不一致" % name)
        if self.tiering and self.tiering.doctor()["gaps"]:
            e.append("CAT-006 存在未声明工具的 gaps")
        return CatalogVerdict(not e, e)

    def cross_checks(self) -> list[dict[str, Any]]:
        out = []
        for tool, cmd, expect in CROSS_CHECK:
            declared = self.declarations.get(tool, ())
            observed: list[str] = []
            opaque = True
            if _HAS_EFFECTS:
                try:
                    es = effect_analyze(cmd)
                    observed = sorted({getattr(x.kind, "value", str(x.kind))
                                       for x in es.effects})
                    opaque = bool(getattr(es, "opaque", False))
                except Exception:
                    pass
            under = sorted(set(observed) - set(declared))
            out.append({"tool": tool, "command": cmd, "declared": declared,
                        "observed": observed, "expected_family": list(expect),
                        "underdeclared": under, "opaque": opaque,
                        "ok": not opaque and not under})
        return out

    def doctor(self) -> dict[str, Any]:
        m, c = self.matrix(), self.contract()
        return {
            "policy_version": "tool-catalog-p0-1",
            "scanned": self.scan,
            "tools": len(m), "counts": self.counts(),
            "contract": c.to_dict(),
            "matrix": m,
            "cross_checks": self.cross_checks(),
            "gaps": self.tiering.doctor()["gaps"] if self.tiering else [],
            "derivation": "RiskLevel -> 显式 effect schema -> ToolTiering 四级",
            "honest": ("扫描的是有真实基线风险声明的工具名(数量现场读出), "
                       "不是仓库全量 375 工具面; 效应由风险等级派生而非逐工具源码实测; "
                       "覆盖全量需为每个工具补 effect schema, 属后续独立工作"),
            "no_hardcoded_375": "375" not in json.dumps(self.scan),
        }


def doctor() -> dict[str, Any]:
    return RealToolCatalog().doctor()
