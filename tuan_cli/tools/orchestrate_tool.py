"""任务编排工具 —— 把休眠的 Orchestrator (DAG+故障恢复+checkpoint) 变成 agent 可调用的
原生能力, 用于复杂/长任务的编排执行。

能力:
- ``orchestrate_plan``   定义任务 DAG (节点带任务描述 + 依赖), 校验无环。
- ``orchestrate_run``    执行 DAG: 拓扑序推进, 每个节点经 SubAgentPool 作为子任务跑
  (隔离工作目录, 不污染主工作区); 失败自动重试 + 退避, 上游失败触发依赖子树回滚;
  全程 checkpoint 持久化, 可断点恢复。
- ``orchestrate_status`` 查看编排状态 (各节点 state/result/attempts)。
- ``orchestrate_resume`` 从 checkpoint 恢复执行 (已完成节点复用结果)。

设计: Orchestrator 管 DAG 拓扑 + 故障恢复 + checkpoint; SubAgentPool 并发/隔离执行
每个节点。二者互补 —— 编排层只关心拓扑与故障恢复, 节点执行交给子 agent。

节点任务描述存在模块级注册表 (group_id -> {node_id -> task}), 因 OrchestrationNode
本身无描述字段。executor 据此取任务派发子 agent。
"""

from __future__ import annotations

import json
import logging
from typing import Any, TypedDict, Callable, Dict, Optional

from ..core.kernel import Kernel, Plugin
from ..core.orchestrator import Orchestrator
from ..core.subagents import SubAgentPool, SubTask
from .base import Tool, ToolContext, string_prop

log = logging.getLogger(__name__)

# 活跃编排会话: group_id -> 会话状态 (orchestrator + 节点任务 + 依赖)
_SESSIONS: Dict[str, Dict[str, Any]] = {}


def _get_session(group_id: str) -> Optional[Dict[str, Any]]:
    return _SESSIONS.get(group_id)


class NodeSpec(TypedDict):
    """节点真实形状: deps 是 list[str], 不是 str。

    v72: 旧注解 ``list[dict[str, str]]`` 与第 60 行实际写入的
    ``"deps": [str(d) for d in deps]`` 自相矛盾, 导致下游
    ``orch.plan(gid, dag)`` 被推成 list[tuple[str, str]] 误报 arg-type。
    """
    id: str
    task: str
    deps: list[str]


def _parse_nodes(nodes_json: str) -> Optional[list[NodeSpec]]:
    """解析节点定义 JSON: [{id, task, deps?}]。非法返回 None。"""
    try:
        raw = json.loads(nodes_json)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(raw, list) or not raw:
        return None
    nodes: list[NodeSpec] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        nid = str(item.get("id", "")).strip()
        task = str(item.get("task", "")).strip()
        if not nid or not task:
            continue
        deps = item.get("deps", []) or []
        if not isinstance(deps, list):
            deps = []
        nodes.append({"id": nid, "task": task,
                      "deps": [str(d) for d in deps]})
    return nodes or None


def _make_executor(ctx: ToolContext, node_tasks: Dict[str, str],
                   group_id: str):
    """构造 Orchestrator 的 executor: 把节点作为子任务经 SubAgentPool 执行。"""
    kernel = getattr(ctx, "kernel", None)
    workspace = str(getattr(ctx, "workspace", "."))
    config = kernel.get("config") if kernel is not None else {}
    confirm = getattr(ctx, "confirm", None)

    def _executor(node, blackboard: Dict[str, Any]) -> Any:
        task = node_tasks.get(node.node_id, node.node_id)
        # 把上游节点产物摘要并入 prompt, 让本节点能看到依赖产出
        upstream = ""
        for d in node.deps:
            dep_result = blackboard.get(d)
            if dep_result:
                upstream += f"\n[上游 {d} 产出] {str(dep_result)[:500]}"
        prompt = task + (f"\n\n依赖节点产出 (供参考):\n{upstream}" if upstream else "")
        pool = SubAgentPool(
            kernel=kernel, config=config, workspace=workspace,
            confirm=confirm,
        )
        results = pool.dispatch([SubTask(task_id=node.node_id, prompt=prompt)])
        if results and results[0].ok:
            return results[0].output
        err = results[0].error if results else "no result"
        raise RuntimeError(f"节点 {node.node_id} 执行失败: {err}")

    return _executor


def orchestrate_plan(ctx: ToolContext, group_id: str, nodes_json: str) -> str:
    """定义任务 DAG (节点带任务描述 + 依赖), 校验无环并持久化。

    group_id: 编排会话 id; nodes_json: [{"id","task","deps":[...]}] 数组。
    """
    gid = (group_id or "").strip()
    if not gid:
        return "[错误] 请提供 group_id (编排会话 id)。"
    nodes = _parse_nodes(nodes_json)
    if nodes is None:
        return "[错误] nodes_json 需为非空数组 [{id, task, deps?}]。"
    ids = [n["id"] for n in nodes]
    if len(ids) != len(set(ids)):
        return "[错误] 存在重复的节点 id。"

    node_tasks = {n["id"]: n["task"] for n in nodes}
    dag = [(n["id"], n["deps"]) for n in nodes]
    persist_dir = str(getattr(ctx, "workspace", "."))
    try:
        orch = Orchestrator(executor=lambda node, bb: None,  # 占位, run 时替换
                            persist_dir=f"{persist_dir}/.tuan/groups")
        orch.plan(gid, dag)
    except ValueError as exc:
        return f"[错误] DAG 非法: {exc}"
    except Exception as exc:  # noqa: BLE001
        return f"[错误] 编排计划失败: {type(exc).__name__}: {exc}"
    _SESSIONS[gid] = {"orch": orch, "node_tasks": node_tasks,
                      "nodes": nodes, "persist_dir": persist_dir}
    lines = "\n".join(
        f"  {n['id']} (依赖: {', '.join(n['deps']) or '无'}): {n['task']}"
        for n in nodes
    )
    return f"[编排计划] group={gid}, {len(nodes)} 节点已校验 (无环) 并持久化:\n{lines}\n" \
           f"下一步: 调用 orchestrate_run 执行。"


def _run_group(ctx: ToolContext, group_id: str, orch: Orchestrator,
               node_tasks: Dict[str, str]) -> str:
    executor = _make_executor(ctx, node_tasks, group_id)
    orch._executor = executor  # 注入真实 executor (plan 时为占位)
    summary = orch.execute(group_id)
    # 汇总各节点结果
    details = []
    for nid, node in orch._nodes.items():
        state = node.state.value
        result = str(node.result)[:300] if node.result is not None else ""
        details.append(f"  [{state}] {nid}: {result}")
    return (f"[编排完成] group={group_id}: {summary}\n" + "\n".join(details))


def orchestrate_run(ctx: ToolContext, group_id: str) -> str:
    """执行编排 DAG (拓扑序推进, 每节点经 SubAgentPool 子任务跑, 失败重试+回滚,
    全程 checkpoint)。已完成的节点复用结果 (断点恢复)。"""
    gid = (group_id or "").strip()
    sess = _get_session(gid)
    if sess is None:
        return f"[错误] 未找到编排会话 {gid} (先调用 orchestrate_plan)。"
    try:
        return _run_group(ctx, gid, sess["orch"], sess["node_tasks"])
    except Exception as exc:  # noqa: BLE001
        return f"[错误] 编排执行失败: {type(exc).__name__}: {exc}"


def orchestrate_status(ctx: ToolContext, group_id: str) -> str:
    """查看编排状态 (各节点 state/attempts/result 摘要)。"""
    gid = (group_id or "").strip()
    sess = _get_session(gid)
    if sess is None:
        return f"[错误] 未找到编排会话 {gid}。"
    orch = sess["orch"]
    lines = []
    for nid, node in orch._nodes.items():
        result = str(node.result)[:120] if node.result is not None else ""
        lines.append(f"  [{node.state.value}] {nid} (attempts={node.attempts}): {result}")
    return f"[编排状态] group={gid}:\n" + "\n".join(lines)


def orchestrate_resume(ctx: ToolContext, group_id: str) -> str:
    """从 checkpoint 恢复执行 (已完成节点复用结果, 未完成的重跑)。"""
    gid = (group_id or "").strip()
    sess = _get_session(gid)
    if sess is None:
        return f"[错误] 未找到编排会话 {gid}。"
    try:
        return _run_group(ctx, gid, sess["orch"], sess["node_tasks"])
    except Exception as exc:  # noqa: BLE001
        return f"[错误] 恢复执行失败: {type(exc).__name__}: {exc}"


# v70: 显式写出工具规格元组的真实形状, 让 handler 保持 Callable[..., str]
# 契约 (mypy 否则把混合签名的函数 join 成 "function" 而误报 26 项 arg-type)。
_TOOL_SPECS: list[tuple[str, Callable[..., str], str, dict[str, str], bool]] = [
    ("orchestrate_plan", orchestrate_plan,
     "定义任务编排 DAG (节点带任务描述 + 依赖), 校验无环并持久化。适合可分解为"
     "多个有依赖关系的子任务、需要故障恢复/断点恢复的复杂长任务。",
     {"group_id": "编排会话 id", "nodes_json": "节点数组 JSON [{id, task, deps?}]"}, False),
    ("orchestrate_run", orchestrate_run,
     "执行编排 DAG (拓扑序推进, 每节点经隔离子 agent 跑, 失败重试+依赖回滚, 全程 checkpoint)。",
     {"group_id": "编排会话 id"}, True),
    ("orchestrate_status", orchestrate_status,
     "查看编排状态 (各节点 state/attempts/result 摘要)。",
     {"group_id": "编排会话 id"}, False),
    ("orchestrate_resume", orchestrate_resume,
     "从 checkpoint 恢复执行编排 (已完成节点复用结果)。",
     {"group_id": "编排会话 id"}, True),
]


class OrchestratePlugin(Plugin):
    """任务编排工具 (DAG + 故障恢复 + checkpoint, 唤醒休眠的 Orchestrator)。"""

    name = "deep_integration.orchestrate"
    requires = ["tool_registry"]

    def activate(self, kernel: Kernel) -> None:
        registry = kernel.require("tool_registry")
        for tool_name, handler, desc, props, dangerous in _TOOL_SPECS:
            registry.register(Tool(
                name=tool_name,
                description=desc,
                parameters={
                    "type": "object",
                    "properties": {k: string_prop(v) for k, v in props.items()},
                    "required": [],
                },
                handler=handler, group="orchestrate", dangerous=dangerous,
            ))


__all__ = [
    "OrchestratePlugin",
    "orchestrate_plan", "orchestrate_run", "orchestrate_status", "orchestrate_resume",
]