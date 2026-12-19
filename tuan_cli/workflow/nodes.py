"""Coze 式工作流业务节点执行器（Python 重写）。

每个执行器是一个 `NodeHandler` 签名：`(node, state, engine) -> dict`。
对外部能力的调用通过 engine.handlers 中注入的回调完成，从而复用 tuan 现有的
LLM 客户端、工具注册表、MCP 客户端、知识库等；本模块只做参数装配 + 模板插值 +
输出变量写回。

节点语义（对齐 Coze 节点）：
  - llm       : data.model/prompt/system + 输入变量；调用 llm_fn
  - plugin    : data.plugin_id/tool_name/parameters；调用 plugin_fn（OpenAPI/MCP）
  - knowledge : data.datasets/query/top_k；调用 knowledge_fn（RAG 检索）
  - code      : data.code/language/input_variables/outputs；调用 code_fn（沙箱执行）
  - database  : data.operation/table/query；调用 db_fn
  - agent     : data.agent_id/input_variables/outputs；调用 agent_fn（子智能体）
  - chatflow  : data.workflow_id/input_variables；调用 chatflow_fn（子工作流）
  - loop      : data.loop_count/iterations；对子图逐次执行（调用 loop_fn）
"""
from __future__ import annotations

from typing import Any, Dict

from .engine import WorkflowState, WorkflowError, interpolate
from .model import Node


def llm_node(node: Node, state: WorkflowState, engine) -> Dict[str, Any]:
    data = node.data
    llm_fn = engine.handlers.get("_llm")
    if llm_fn is None:
        raise WorkflowError("llm 节点需要注册 '_llm' 处理器")
    prompt = interpolate(str(data.get("prompt", data.get("content", ""))), state)
    system = interpolate(str(data.get("system", "")), state)
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    kwargs: Dict[str, Any] = {
        "model": data.get("model", "deepseek-chat"),
        "messages": messages,
        "stream": data.get("stream", False),
        "temperature": data.get("temperature", 0.7),
    }
    if getattr(engine, "stream_cb", None) is not None:
        kwargs["on_token"] = engine.stream_cb
    result = llm_fn(**kwargs)
    if isinstance(result, dict):
        text = result.get("content", result.get("text", ""))
    else:
        text = str(result)
    out_name = data.get("output", "content")
    state.variables[out_name] = text
    return {out_name: text, "message": text, "model": data.get("model", "")}


def plugin_node(node: Node, state: WorkflowState, engine) -> Dict[str, Any]:
    data = node.data
    plugin_fn = engine.handlers.get("_plugin")
    if plugin_fn is None:
        raise WorkflowError("plugin 节点需要注册 '_plugin' 处理器")
    params = _resolve_params(data.get("parameters", {}), state)
    result = plugin_fn(plugin_id=data.get("plugin_id", ""),
                       tool_name=data.get("tool_name", ""),
                       parameters=params)
    out_name = data.get("output", "result")
    state.variables[out_name] = result
    return {out_name: result}


def knowledge_node(node: Node, state: WorkflowState, engine) -> Dict[str, Any]:
    data = node.data
    kb_fn = engine.handlers.get("_knowledge")
    if kb_fn is None:
        raise WorkflowError("knowledge 节点需要注册 '_knowledge' 处理器")
    query = interpolate(str(data.get("query", data.get("question", ""))), state)
    hits = kb_fn(query=query,
                 datasets=data.get("datasets") or [],
                 top_k=int(data.get("top_k", 5)))
    out_name = data.get("output", "chunks")
    state.variables[out_name] = hits
    return {out_name: hits, "query": query}


def code_node(node: Node, state: WorkflowState, engine) -> Dict[str, Any]:
    data = node.data
    code_fn = engine.handlers.get("_code")
    if code_fn is None:
        raise WorkflowError("code 节点需要注册 '_code' 处理器")
    inputs = {}
    for v in data.get("input_variables") or []:
        name = v if isinstance(v, str) else v.get("name")
        src = v if isinstance(v, str) else v.get("value", name)
        inputs[name] = state.get(src)
    result = code_fn(code=data.get("code", ""),
                     language=data.get("language", "python"),
                     inputs=inputs)
    outputs = result if isinstance(result, dict) else {"result": result}
    for name, val in outputs.items():
        state.variables[name] = val
    return outputs


def database_node(node: Node, state: WorkflowState, engine) -> Dict[str, Any]:
    data = node.data
    db_fn = engine.handlers.get("_database")
    if db_fn is None:
        raise WorkflowError("database 节点需要注册 '_database' 处理器")
    query = interpolate(str(data.get("query", "")), state)
    result = db_fn(operation=data.get("operation", "select"),
                   table=data.get("table", ""),
                   query=query,
                   params=_resolve_params(data.get("params", {}), state))
    out_name = data.get("output", "rows")
    state.variables[out_name] = result
    return {out_name: result}


def agent_node(node: Node, state: WorkflowState, engine) -> Dict[str, Any]:
    data = node.data
    agent_fn = engine.handlers.get("_agent")
    if agent_fn is None:
        raise WorkflowError("agent 节点需要注册 '_agent' 处理器")
    inputs = {}
    for v in data.get("input_variables") or []:
        name = v if isinstance(v, str) else v.get("name")
        src = v if isinstance(v, str) else v.get("value", name)
        inputs[name] = state.get(src)
    result = agent_fn(agent_id=data.get("agent_id", ""),
                      inputs=inputs,
                      stream=data.get("stream", False))
    outputs = result if isinstance(result, dict) else {"result": result}
    for name, val in outputs.items():
        state.variables[name] = val
    return outputs


def chatflow_node(node: Node, state: WorkflowState, engine) -> Dict[str, Any]:
    data = node.data
    cf_fn = engine.handlers.get("_chatflow")
    if cf_fn is None:
        raise WorkflowError("chatflow 节点需要注册 '_chatflow' 处理器")
    inputs = {}
    for v in data.get("input_variables") or []:
        name = v if isinstance(v, str) else v.get("name")
        src = v if isinstance(v, str) else v.get("value", name)
        inputs[name] = state.get(src)
    result = cf_fn(workflow_id=data.get("workflow_id", ""), inputs=inputs)
    outputs = result if isinstance(result, dict) else {"result": result}
    for name, val in outputs.items():
        state.variables[name] = val
    return outputs


def answer_node(node: Node, state: WorkflowState, engine) -> Dict[str, Any]:
    """回答输出节点：渲染 data.content/text/prompt 并写入输出变量。

    与 Coze 的 answer 节点对齐：输出流式文本。引擎在 node_finish 后额外产出
    EV_ANSWER 事件，便于聊天流 (chat/stream) 形态直接消费。
    """
    from .engine import _answer_handler  # 单一实现源
    return _answer_handler(node, state, engine)


def loop_node(node: Node, state: WorkflowState, engine) -> Dict[str, Any]:
    data = node.data
    loop_fn = engine.handlers.get("_loop")
    if loop_fn is None:
        raise WorkflowError("loop 节点需要注册 '_loop' 处理器")
    count = int(data.get("loop_count", data.get("iterations", 1)))
    body = data.get("body") or {}      # 子图定义 {nodes, edges}
    result = loop_fn(body=body, count=count, state=state, node=node)
    out_name = data.get("output", "results")
    state.variables[out_name] = result
    return {out_name: result}


def _resolve_params(params: Any, state: WorkflowState) -> Dict[str, Any]:
    """递归模板插值参数。"""
    if isinstance(params, dict):
        return {k: _resolve_params(v, state) for k, v in params.items()}
    if isinstance(params, list):
        return [_resolve_params(v, state) for v in params]
    if isinstance(params, str):
        if "{{" in params:
            return interpolate(params, state)
        return params
    return params
