"""深度融入 - Coze 式工作流引擎工具 (Python 重写)。

能力参考: H:\\Coze\\versions\\1.1.46\\resources\\app.asar -> renderer 中 Coze
web 应用的 workflow/chatflow 图引擎。将 Coze 低代码工作流/聊天流能力以 Python
真实实现接入 tuan Agent 工具面。

工具:
  workflow_run      —— 执行一个 Coze 风格 workflow JSON，返回流式/汇总事件
  workflow_validate —— 校验 workflow JSON（节点/边/引用完整性）
  workflow_schema   —— 返回引擎支持的节点类型清单（LLM/插件/知识库/条件/代码/...）
"""
from __future__ import annotations

import json
import logging
from typing import Any, Callable, Dict, List, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

log = logging.getLogger(__name__)

# chatflow 会话缓存 (conversation_id / graph hash -> Chatflow)
_CHATFLOWS: dict = {}


def _default_llm(model: str, messages: list, stream: bool, temperature: float = 0.7,
                 on_token=None):
    """默认 LLM 回调：优先读环境变量，走 OpenAI 兼容 /chat/completions。

    未配置时返回可读错误，便于 Agent 明确感知配置缺失。
    on_token: 可选回调，SSE 流式时逐 token 调用 (Coze 聊天流行为)。
    """
    import os
    import urllib.request
    base = os.environ.get("TUAN_LLM_BASE", "").rstrip("/")
    key = os.environ.get("TUAN_LLM_KEY", "")
    if not base or not key:
        return "错误：未配置 LLM（设置 TUAN_LLM_BASE / TUAN_LLM_KEY，例如 https://api.deepseek.com 与 sk-xxx）"
    want_stream = bool(on_token) or bool(stream)
    payload = json.dumps({"model": model, "messages": messages,
                          "temperature": temperature, "stream": want_stream}).encode("utf-8")
    req = urllib.request.Request(
        f"{base}/chat/completions", data=payload,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
        method="POST")
    with urllib.request.urlopen(req, timeout=120) as resp:
        if not want_stream:
            data = json.loads(resp.read().decode("utf-8"))
            try:
                return data["choices"][0]["message"]["content"]
            except (KeyError, IndexError):
                return json.dumps(data, ensure_ascii=False)
        # SSE 流式: 逐 data: 行解析 delta.content
        acc = []
        for raw in resp:
            line = raw.decode("utf-8", errors="replace").strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                delta = json.loads(data)["choices"][0]["delta"].get("content", "")
            except (KeyError, IndexError, json.JSONDecodeError):
                continue
            if delta:
                acc.append(delta)
                if on_token:
                    on_token(delta)
        return "".join(acc)


class WorkflowEnginePlugin(Plugin):
    """Coze 式工作流引擎插件。"""

    name = "deep_integration.workflow_engine"
    requires = ["tool_registry"]

    def activate(self, kernel: Kernel) -> None:
        registry = kernel.require("tool_registry")
        registry.register(Tool(
            name="workflow_run",
            description=("执行一个 Coze 风格工作流 (chatflow/workflow)。"
                         "参数 workflow_json 为 graph JSON（nodes/edges/variables），"
                         "inputs 为输入变量映射，返回节点执行轨迹与最终输出。"),
            parameters={
                "type": "object",
                "properties": {
                    "workflow_json": string_prop("工作流 graph JSON 字符串或对象"),
                    "inputs": string_prop("输入变量 JSON 字符串或对象"),
                    "user_inputs": string_prop("question 节点预填回答 JSON 字符串"),
                },
                "required": ["workflow_json"],
            },
            handler=self._workflow_run,
            group="workflow",
            read_only=False,
        ))
        registry.register(Tool(
            name="workflow_chat",
            description=("Coze 对话流 (chatflow) 多轮会话。参数 workflow_json/message/"
                         "conversation_id(可选续聊)，会话变量与消息历史跨轮持久化。"),
            parameters={"type": "object", "properties": {
                "workflow_json": string_prop("工作流 graph JSON 字符串或对象"),
                "message": string_prop("用户消息"),
                "conversation_id": string_prop("可选会话 ID (续聊)"),
            }, "required": ["workflow_json", "message"]},
            handler=self._workflow_chat,
            group="workflow",
            read_only=False,
            long_running=True,
        ))
        registry.register(Tool(
            name="workflow_validate",
            description="校验一个 Coze 风格工作流 JSON 的结构与引用完整性。",
            parameters={
                "type": "object",
                "properties": {"workflow_json": string_prop("工作流 JSON 字符串或对象")},
                "required": ["workflow_json"],
            },
            handler=self._workflow_validate,
            group="workflow",
            read_only=True,
        ))
        registry.register(Tool(
            name="workflow_schema",
            description="返回工作流引擎支持的节点类型清单与说明（用于编写/校验 workflow）。",
            parameters={"type": "object", "properties": {}},
            handler=self._workflow_schema,
            group="workflow",
            read_only=True,
        ))

    # ---------------- handlers (ctx, **kwargs) ----------------

    def _workflow_run(self, ctx: ToolContext, workflow_json: Any = None,
                      inputs: Any = None, user_inputs: Any = None, **kw) -> str:
        from ..workflow import workflow_from_dict
        from ..workflow.backends import build_runtime_engine
        try:
            wf_dict = workflow_json
            if isinstance(wf_dict, str):
                wf_dict = json.loads(wf_dict)
            wf = workflow_from_dict(wf_dict)
            in_dict = _coerce(inputs)
            user_map = _coerce(user_inputs) or {}
            engine = build_runtime_engine(llm_fn=_default_llm)
            events = []
            last_outputs = {}
            def user_input_fn(prompt: str, options: List[str]) -> str:
                if prompt in user_map:
                    return str(user_map[prompt])
                if options:
                    return options[0]
                return ""
            for ev in engine.run(wf, inputs=in_dict, user_input_fn=user_input_fn):
                events.append({"type": ev.type, "node_id": ev.node_id, "data": ev.data})
                if ev.type == "end":
                    last_outputs = ev.data.get("outputs", {})
            return json.dumps({"events": events, "outputs": last_outputs,
                               "visited": [e["node_id"] for e in events
                                           if e["type"] == "node_finish"]},
                              ensure_ascii=False, indent=2)
        except Exception as e:  # noqa: BLE001
            log.warning("workflow_run failed: %s", e)
            return json.dumps({"status": "error", "error": f"{type(e).__name__}: {e}"},
                              ensure_ascii=False)

    def _workflow_chat(self, ctx: ToolContext, workflow_json: Any = None,
                       message: str = "", conversation_id: str = "", **kw) -> str:
        from ..workflow import workflow_from_dict
        from ..workflow.chatflow import Chatflow
        from ..workflow.backends import build_runtime_engine
        try:
            wf_dict = workflow_json
            if isinstance(wf_dict, str):
                wf_dict = json.loads(wf_dict)
            wf = workflow_from_dict(wf_dict)
            cid = conversation_id or ""
            key = cid or json.dumps(wf_dict, sort_keys=True)
            session = _CHATFLOWS.get(key)
            if session is None:
                engine = build_runtime_engine(llm_fn=_default_llm)
                pf = None
                if cid:
                    import os as _os
                    _d = _os.path.join(_os.getcwd(), "_work", "chatflows")
                    _os.makedirs(_d, exist_ok=True)
                    pf = _os.path.join(_d, f"{cid}.json")
                session = Chatflow(wf, engine, conversation_id=cid or None,
                                   persist_path=pf)
                _CHATFLOWS[key] = session
            reply = session.send(message)
            return json.dumps({"conversation_id": session.conversation_id,
                               "reply": reply,
                               "history": session.history(10)}, ensure_ascii=False)
        except Exception as e:  # noqa: BLE001
            log.warning("workflow_chat failed: %s", e)
            return json.dumps({"status": "error", "error": f"{type(e).__name__}: {e}"},
                              ensure_ascii=False)

    def _workflow_validate(self, ctx: ToolContext, workflow_json: Any = None, **kw) -> str:
        from ..workflow import workflow_from_dict, NODE_TYPES
        try:
            wf_dict = workflow_json
            if isinstance(wf_dict, str):
                wf_dict = json.loads(wf_dict)
            wf = workflow_from_dict(wf_dict)
            problems = []
            ids = {n.id for n in wf.nodes}
            if not ids:
                problems.append("无节点")
            for n in wf.nodes:
                if n.ntype not in NODE_TYPES:
                    problems.append(f"节点 {n.id} 未知类型 {n.ntype}")
            for e in wf.edges:
                if e.source not in ids:
                    problems.append(f"边起点 {e.source} 不存在")
                if e.target not in ids:
                    problems.append(f"边终点 {e.target} 不存在")
            if not any(n.ntype == "start" for n in wf.nodes):
                problems.append("缺少 start 节点")
            return json.dumps({"valid": not problems, "problems": problems,
                               "nodes": len(wf.nodes), "edges": len(wf.edges)},
                              ensure_ascii=False)
        except Exception as e:  # noqa: BLE001
            return json.dumps({"valid": False, "problems": [f"{type(e).__name__}: {e}"]},
                              ensure_ascii=False)

    def _workflow_schema(self, ctx: ToolContext, **kw) -> str:
        from ..workflow import NODE_TYPES
        desc = {
            "start": "工作流入口，声明输入变量",
            "end": "工作流出口，声明输出变量",
            "llm": "大模型调用（data.model/prompt）",
            "plugin": "插件/工具调用（data.plugin_id/tool_name/parameters）",
            "knowledge": "知识库检索（data.query/datasets/top_k）",
            "condition": "条件分支（data.cases[{port,operator,value}]）",
            "code": "内联代码执行（data.code/language）",
            "database": "数据库操作（data.operation/table/query）",
            "variable": "变量聚合/赋值（data.variables）",
            "agent": "子智能体调用（data.agent_id）",
            "chatflow": "子工作流调用（data.workflow_id）",
            "question": "向用户提问并等待输入（data.prompt/options）",
            "answer": "回答输出",
            "loop": "循环/迭代（data.loop_count/body）",
            "template": "文本模板插值（data.template）",
        }
        return json.dumps({"node_types": sorted(NODE_TYPES), "descriptions": desc},
                          ensure_ascii=False, indent=2)


def _coerce(v: Any) -> Optional[Dict[str, Any]]:
    if v is None:
        return None
    if isinstance(v, dict):
        return v
    if isinstance(v, str):
        try:
            parsed: dict[str, Any] | None = json.loads(v)
            return parsed
        except json.JSONDecodeError:
            return None
    return None


__all__ = ["WorkflowEnginePlugin"]
