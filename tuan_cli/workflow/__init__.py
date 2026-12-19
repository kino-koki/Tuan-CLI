"""Coze 式工作流引擎（Python 重写）。

能力参考: H:\\Coze\\versions\\1.1.46\\resources\\app.asar (renderer 的 Coze
web 应用 workflow/chatflow 图模型与执行器)。本包将 Coze 的低代码工作流/聊天流
能力以 Python 真实实现融入 tuan。

用法::

    from tuan_cli.workflow import WorkflowEngine, build_default_engine, workflow_from_dict

    engine = build_default_engine(llm_fn=my_llm, plugin_fn=my_plugin, ...)
    wf = workflow_from_dict({...})
    for ev in engine.run(wf, {"query": "你好"}):
        print(ev.type, ev.data)
"""
from .model import (
    Workflow, Node, Edge, Variable,
    workflow_from_dict, workflow_to_dict,
    NT_START, NT_END, NT_LLM, NT_PLUGIN, NT_KNOWLEDGE, NT_CONDITION, NT_CODE,
    NT_DATABASE, NT_VARIABLE, NT_AGENT, NT_CHATFLOW, NT_QUESTION, NT_ANSWER,
    NT_LOOP, NT_TEMPLATE, NODE_TYPES,
)
from .engine import (
    WorkflowEngine, WorkflowEvent, WorkflowState, WorkflowError,
    interpolate, EV_NODE_START, EV_TEXT_DELTA, EV_TOOL_CALL, EV_TOOL_RESULT,
    EV_NODE_FINISH, EV_ANSWER, EV_QUESTION, EV_ERROR, EV_END,
)
from .nodes import (
    llm_node, plugin_node, knowledge_node, code_node, database_node,
    agent_node, chatflow_node, loop_node, answer_node,
)

__all__ = [
    "Workflow", "Node", "Edge", "Variable",
    "workflow_from_dict", "workflow_to_dict",
    "WorkflowEngine", "WorkflowEvent", "WorkflowState", "WorkflowError",
    "interpolate", "build_default_engine",
    "llm_node", "plugin_node", "knowledge_node", "code_node", "database_node",
    "agent_node", "chatflow_node", "loop_node", "answer_node",
    "EV_NODE_START", "EV_TEXT_DELTA", "EV_TOOL_CALL", "EV_TOOL_RESULT",
    "EV_NODE_FINISH", "EV_ANSWER", "EV_QUESTION", "EV_ERROR", "EV_END",
    "NT_START", "NT_END", "NT_LLM", "NT_PLUGIN", "NT_KNOWLEDGE", "NT_CONDITION",
    "NT_CODE", "NT_DATABASE", "NT_VARIABLE", "NT_AGENT", "NT_CHATFLOW",
    "NT_QUESTION", "NT_ANSWER", "NT_LOOP", "NT_TEMPLATE", "NODE_TYPES",
]


def build_default_engine(
    llm_fn=None,
    plugin_fn=None,
    knowledge_fn=None,
    code_fn=None,
    db_fn=None,
    agent_fn=None,
    chatflow_fn=None,
    loop_fn=None,
    **kwargs,
) -> WorkflowEngine:
    """构建注入业务回调的默认引擎。

    回调签名（与 nodes.py 中对应节点使用的一致）：
      llm_fn(model, messages, stream, temperature) -> str | dict
      plugin_fn(plugin_id, tool_name, parameters) -> Any
      knowledge_fn(query, datasets, top_k) -> list[dict]
      code_fn(code, language, inputs) -> Any
      db_fn(operation, table, query, params) -> Any
      agent_fn(agent_id, inputs, stream) -> Any
      chatflow_fn(workflow_id, inputs) -> Any
      loop_fn(body, count, state, node) -> Any
    """
    from . import nodes as _n
    engine = WorkflowEngine()
    engine.handlers["_llm"] = llm_fn or _not_configured("LLM")
    engine.register("llm", _n.llm_node)
    engine.handlers["_plugin"] = plugin_fn or _not_configured("plugin")
    engine.register("plugin", _n.plugin_node)
    engine.handlers["_knowledge"] = knowledge_fn or _not_configured("knowledge")
    engine.register("knowledge", _n.knowledge_node)
    engine.handlers["_code"] = code_fn or _not_configured("code")
    engine.register("code", _n.code_node)
    engine.handlers["_database"] = db_fn or _not_configured("database")
    engine.register("database", _n.database_node)
    engine.handlers["_agent"] = agent_fn or _not_configured("agent")
    engine.register("agent", _n.agent_node)
    engine.handlers["_chatflow"] = chatflow_fn or _not_configured("chatflow")
    engine.register("chatflow", _n.chatflow_node)
    engine.handlers["_loop"] = loop_fn or _not_configured("loop")
    engine.register("loop", _n.loop_node)
    return engine


def _not_configured(cap: str):
    """返回一个可读的"能力未接入"回调，避免引擎抛'未注册处理器'。

    返回值形态与对应节点期望一致（llm 返回字符串，其余返回 dict），
    便于 Agent 明确感知配置缺失而非静默失败。
    """
    def _fn(*args, **kwargs):
        if cap == "LLM":
            return f"错误：未配置 LLM（注入 llm_fn 或设置 TUAN_LLM_BASE/TUAN_LLM_KEY）"
        return {"status": "not_configured", "capability": cap,
                "error": f"{cap} 未接入（需注入 {cap}_fn 回调）"}
    return _fn
