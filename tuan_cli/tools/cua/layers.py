# -*- coding: utf-8 -*-
"""CUA 升级层的项目结构单一真值源：8 层依赖契约 + 静态架构校验。

61+ 个模块平铺在一个目录里，"优化项目结构"不能靠把文件搬来搬去
（相对导入会成片断裂），而是把**结构本身变成可机器校验的事实**：

  * 每个 .py 必须归属且仅归属一层（新增模块忘了注册立即报错）；
  * 只允许高层依赖低层，低层反向引用高层必须显式登记为例外；
  * 检测循环依赖（强连通分量）、孤立模块、入口白名单；
  * 输出可读的层报告，供 CLI / MCP / ACP / CI 消费。

层号越大越高。L0 是最底层（无业务依赖），L7 是入口/网关（可依赖所有下层）。
校验只统计**模块级导入**（真实启动依赖）；函数内延迟导入是刻意的运行时
接线，单独出报告不计入方向/循环违规，避免把 Python 惯用的解耦手段误判成环。
"""
from __future__ import annotations

import ast
from dataclasses import dataclass, field
from pathlib import Path

# 层号 -> (名称, 职责, 模块集合)
LAYERS: dict[int, tuple[str, str, frozenset[str]]] = {
    0: ("foundation", "诊断/契约/协议/配置：无业务依赖的最底层", frozenset({
        "diag", "api_contract", "protocol", "config", "bus", "timeline",
        "queues", "interrupt", "override", "ledger", "policy",
    })),
    1: ("perception", "感知与表征：帧、控件树、OCR、音频/视频 token、跨帧事件", frozenset({
        "perception", "frame_diff", "continuous_vision", "audio_token",
        "vad", "video_token_pipeline", "activation_probe",
    })),
    2: ("execution", "命令执行、覆盖层、撤销、输入钩子与平台后端", frozenset({
        "executor", "overlay", "input_hooks", "platform_backends",
        "vision_fallback", "safety_gate", "router", "planner_providers",
        "text_observation",
    })),
    3: ("runtime", "主运行时：抢占状态机、四队列消费、逐行流式循环", frozenset({
        "runtime", "agent", "runtime_policy", "stream_plan",
    })),
    4: ("adaptation", "模型能力适配：视觉探测、混合策略、热切换、预算与桥接", frozenset({
        "adaptive", "vision_capability", "probe_stability", "model_switch",
        "hybrid_runtime", "vision_task_bridge", "blocked_alternatives",
        "audio_input_gateway", "temporal_reasoner",
        "action_effect", "parallel_scheduler",
    })),
    5: ("assembly", "组装器、审计/评测/基准与共享夹具：被入口层依赖", frozenset({
        "backends", "hybrid_audit", "action_ledger", "eval_harness",
        "desktop_eval", "text_only_eval", "skydive_benchmark",
        "readme_contract", "adaptive_smoke", "parallel_runtime",
    })),
    6: ("drills", "一键演练与 smoke：组合真实对象产出证据链", frozenset({
        "provider_smoke", "budget_drill", "switch_drill",
        "cache_coexistence_drill", "action_ledger_drill",
        "voice_preemption_drill", "structure_check", "parallel_drill",
        "parallel_runtime_drill",
        "temporal_drill", "effect_drill", "layers",
    })),
    7: ("entry", "对外入口与协议网关（最高层，可依赖所有下层）", frozenset({
        "__init__", "mcp_server", "acp_bridge", "cli", "plugin",
        "quality_gate", "packaging_check",
    })),
}

# 显式例外：低层引用高层只在必要时允许，必须在注释里给出理由
ALLOWED_UPWARD: dict[tuple[str, str], str] = {
    # 低层引用高层的真实启动依赖，逐条给理由；空表是目标状态
}

# 允许无人 import 的入口/独立脚本
ENTRY_WHITELIST = frozenset({
    "__init__", "cli", "plugin", "quality_gate", "packaging_check",
    "layers",
})

# 已知历史遗留：早期 StreamEngine 实现，主链路已由 runtime._run_stream 取代。
# 不删除、不假装不存在，单独出报告并要求在文档中说明。
KNOWN_LEGACY = frozenset({"stream_plan"})

@dataclass
class StructureReport:
    ok: bool = False
    modules: int = 0
    edges: int = 0
    layers: dict = field(default_factory=dict)
    unregistered: list = field(default_factory=list)
    duplicated: list = field(default_factory=list)
    upward_violations: list = field(default_factory=list)
    cycles: list = field(default_factory=list)
    deferred_edges: int = 0
    deferred: dict = field(default_factory=dict)
    isolated: list = field(default_factory=list)
    legacy_unwired: list = field(default_factory=list)
    missing_declared: list = field(default_factory=list)
    checks: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {"ok": self.ok, "modules": self.modules, "edges": self.edges,
                "layers": self.layers, "unregistered": self.unregistered,
                "duplicated": self.duplicated,
                "upward_violations": self.upward_violations,
                "cycles": self.cycles, "deferred_edges": self.deferred_edges,
                "deferred": self.deferred, "isolated": self.isolated,
                "legacy_unwired": self.legacy_unwired,
                "missing_declared": self.missing_declared, "checks": self.checks}

def _module_dir() -> Path:
    return Path(__file__).resolve().parent

def module_of(stem: str) -> int | None:
    for n, (_name, _desc, mods) in LAYERS.items():
        if stem in mods:
            return n
    return None

def dependency_graph() -> tuple[dict[str, set[str]], dict[str, int], dict[str, set[str]]]:
    """返回 (模块级依赖图, 入度, 函数内延迟导入图)。"""
    d = _module_dir()
    mods = {p.stem: p for p in d.glob("*.py")}
    g: dict[str, set[str]] = {k: set() for k in mods}
    deferred: dict[str, set[str]] = {k: set() for k in mods}

    def _edges(nodes, out: set[str]) -> None:
        for n in nodes:
            if isinstance(n, ast.ImportFrom) and n.level == 1:
                if n.module and n.module in mods: out.add(n.module)
                elif not n.module:
                    for a in n.names:
                        if a.name in mods: out.add(a.name)
            elif isinstance(n, ast.Import):
                for a in n.names:
                    x = a.name.split(".")[0]
                    if x in mods: out.add(x)

    for k, p in mods.items():
        tree = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
        _edges(tree.body, g[k])
        for n in ast.walk(tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                _edges([x for x in ast.walk(n)
                        if isinstance(x, (ast.Import, ast.ImportFrom))], deferred[k])
    indeg = {k: 0 for k in mods}
    for _k, v in g.items():
        for x in v: indeg[x] += 1
    return g, indeg, deferred

def _sccs(g: dict[str, set[str]]) -> list[list[str]]:
    """Tarjan 强连通分量，只保留大小 >1 的真循环。"""
    index = {}; low = {}; stack: list[str] = []; on = set(); out = []
    counter = [0]
    def visit(v: str) -> None:
        index[v] = low[v] = counter[0]; counter[0] += 1
        stack.append(v); on.add(v)
        for w in g.get(v, ()):
            if w not in index:
                visit(w); low[v] = min(low[v], low[w])
            elif w in on:
                low[v] = min(low[v], index[w])
        if low[v] == index[v]:
            comp = []
            while True:
                w = stack.pop(); on.discard(w); comp.append(w)
                if w == v: break
            if len(comp) > 1: out.append(sorted(comp))
    for v in g:
        if v not in index: visit(v)
    return out

def validate() -> StructureReport:
    rep = StructureReport()
    g, indeg, deferred = dependency_graph()
    rep.deferred_edges = sum(len(v) for v in deferred.values())
    rep.deferred = {k: sorted(v) for k, v in deferred.items() if v}
    actual = set(g)
    registered: list[str] = []
    for n, (name, desc, mods) in sorted(LAYERS.items()):
        for m in mods: registered.append(m)
        rep.layers[str(n)] = {"name": name, "description": desc,
                              "modules": sorted(mods),
                              "declared": len(mods),
                              "present": len([m for m in mods if m in actual])}
    rep.modules = len(actual)
    rep.edges = sum(len(v) for v in g.values())
    rep.unregistered = sorted(actual - set(registered))
    rep.missing_declared = sorted(set(registered) - actual)
    dup = [m for m in set(registered) if registered.count(m) > 1]
    rep.duplicated = sorted(dup)
    # 依赖方向：低层 -> 高层是违规（允许例外）
    for k in sorted(g):
        lk = module_of(k)
        if lk is None: continue
        for x in sorted(g[k]):
            lx = module_of(x)
            if lx is None or lx <= lk: continue
            if (k, x) in ALLOWED_UPWARD: continue
            rep.upward_violations.append({"from": k, "from_layer": lk,
                                          "to": x, "to_layer": lx})
    rep.cycles = _sccs(g)
    # 总入度 = 模块级 + 函数内延迟导入；只被延迟引用的模块不算孤立
    total_indeg = {k: indeg[k] for k in g}
    for k, v in deferred.items():
        for x in v: total_indeg[x] += 1
    rep.isolated = sorted(k for k, v in total_indeg.items()
                          if v == 0 and k not in ENTRY_WHITELIST
                          and k not in KNOWN_LEGACY and k != "__init__")
    rep.legacy_unwired = sorted(k for k, v in total_indeg.items()
                                if v == 0 and k in KNOWN_LEGACY)
    rep.checks = {
        "all_modules_registered": not rep.unregistered and not rep.duplicated,
        "declared_modules_exist": not rep.missing_declared,
        "no_upward_dependencies": not rep.upward_violations,
        "no_cycles": not rep.cycles,
        "no_isolated_modules": not rep.isolated,
        "layer_coverage": all(v["present"] > 0 for v in rep.layers.values()),
    }
    rep.ok = all(rep.checks.values())
    return rep

def report() -> dict:
    return validate().to_dict()
