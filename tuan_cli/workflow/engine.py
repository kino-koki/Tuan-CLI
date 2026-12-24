"""Coze 式工作流图引擎（Python 重写，真实执行）。

能力参考: H:\\Coze\\versions\\1.1.46\\resources\\app.asar 内 renderer 的 Coze
web 应用 workflow/chatflow 图执行器。核心语义：
  - 图由节点 + 边构成，从 start 节点出发沿边推进；
  - 变量作用域：全局变量 + 节点输出 + 局部作用域，支持 {{var}} 模板插值；
  - 节点执行器表（llm/plugin/knowledge/condition/code/database/variable/agent/
    chatflow/question/answer/loop/template/start/end）；
  - 流式事件：node_start / text_delta / tool_call / node_finish / answer / error / end，
    与 Coze 聊天流 (chat/stream) 事件形态对齐。

本引擎是"纯逻辑核心"：不直接依赖具体 LLM/HTTP 客户端，节点执行所需的能力通过
注入的 `handlers`（回调注册表）提供，便于测试与复用 tuan 现有工具层。
"""
from __future__ import annotations

import re
import time
import traceback
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterator, List, Optional

from .model import (
    Workflow, Node, NT_START, NT_END, NT_LLM, NT_PLUGIN, NT_KNOWLEDGE,
    NT_CONDITION, NT_CODE, NT_DATABASE, NT_VARIABLE, NT_AGENT, NT_CHATFLOW,
    NT_QUESTION, NT_ANSWER, NT_LOOP, NT_TEMPLATE,
)

# 事件类型
EV_NODE_START = "node_start"
EV_TEXT_DELTA = "text_delta"
EV_TOOL_CALL = "tool_call"
EV_TOOL_RESULT = "tool_result"
EV_NODE_FINISH = "node_finish"
EV_ANSWER = "answer"
EV_QUESTION = "question"
EV_ERROR = "error"
EV_END = "end"

_VAR_RE = re.compile(r"\{\{\s*([\w.]+(?:\s*\[\s*\w+\s*\])*)\s*\}\}")


@dataclass
class WorkflowEvent:
    """工作流执行事件（与 Coze 流式事件对齐）。"""
    type: str
    node_id: str = ""
    data: Dict[str, Any] = field(default_factory=dict)


@dataclass
class WorkflowState:
    """一次执行的运行时状态：变量、轨迹、错误。"""
    workflow: Workflow
    variables: Dict[str, Any] = field(default_factory=dict)
    node_outputs: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    visited: List[str] = field(default_factory=list)
    error: Optional[str] = None
    started_at: float = field(default_factory=time.time)
    finished_at: Optional[float] = None
    _user_inputs: Dict[str, str] = field(default_factory=dict)

    def get(self, name: str) -> Any:
        """变量解析：优先节点输出，再全局。"""
        if "." in name:
            node_id, key = name.split(".", 1)
            out = self.node_outputs.get(node_id)
            if out is not None:
                return _deep_get(out, key)
        return self.variables.get(name)

    def set(self, name: str, value: Any) -> None:
        self.variables[name] = value


def _deep_get(obj: Any, key: str) -> Any:
    """路径解析：支持 .key 属性、[idx] 列表索引、['key'] / ["key"] 键访问。

    例: db.rows[0].name 或 data['items'][2].title
    """
    import re as _re
    cur = obj
    # 首个 token 若无前导 . / [ ，按裸标识符处理
    if key and not key.startswith((".", "[")):
        key = "." + key
    # 把路径切分成 token： .name  /  [0]  /  ['key']  /  ["key"]
    tokens = _re.findall(r"\.([A-Za-z_][\w]*)|\[\s*(\d+)\s*\]|\[\s*['\"]([^'\"]+)['\"]\s*\]", key)
    for attr, idx, qkey in tokens:
        if attr:
            if isinstance(cur, dict):
                cur = cur.get(attr)
            else:
                return None
        elif idx is not None:
            if isinstance(cur, (list, tuple)):
                try:
                    cur = cur[int(idx)]
                except (ValueError, IndexError):
                    return None
            else:
                return None
        elif qkey:
            if isinstance(cur, dict):
                cur = cur.get(qkey)
            else:
                return None
        else:
            return None
    return cur


def interpolate(text: str, state: WorkflowState) -> str:
    """{{var}} / {{node_id.key}} 模板插值。

    变量缺失时**保留 {{var}} 原文** (而非替换为空), 让未解析变量可见,
    便于排查工作流配置错误 (变量名写错/上游节点未产出); 静默变空会掩盖问题。
    """
    def _repl(m: "re.Match[str]") -> str:
        v = state.get(m.group(1))
        return m.group(0) if v is None else str(v)
    return _VAR_RE.sub(_repl, text)


# ---------- 节点执行器处理器注册表 ----------

NodeHandler = Callable[[Node, WorkflowState, "WorkflowEngine"], Dict[str, Any]]


class WorkflowEngine:
    """工作流图引擎。

    handlers: 节点类型 -> 回调(node, state, engine) -> dict（节点输出）。
    未注册的节点类型走 `default_handler`（若提供），否则抛错。
    """

    # v66: build_runtime_engine() 注入的运行时扩展槽。类级注解**不创建运行期
    # 属性**, 只把「这些名字由后端注入」写进类型契约, 消除 7 项 attr-defined。
    _llm_ref: Any
    db_backend: Any
    _loop: Any
    _chatflow_registry: Any

    def __init__(
        self,
        handlers: Optional[Dict[str, NodeHandler]] = None,
        default_handler: Optional[NodeHandler] = None,
        max_steps: int = 1000,
    ) -> None:
        self.handlers: Dict[str, NodeHandler] = dict(handlers or {})
        self.default_handler = default_handler
        self.max_steps = max_steps
        # 内置通用节点处理器始终可用（start/end/variable/template/condition）
        self.handlers.setdefault(NT_START, _start_handler)
        self.handlers.setdefault(NT_END, _end_handler)
        self.handlers.setdefault(NT_VARIABLE, _variable_handler)
        self.handlers.setdefault(NT_TEMPLATE, _template_handler)
        self.handlers.setdefault(NT_CONDITION, _condition_handler)
        self.stream_cb: Optional[Callable[[str], None]] = None
        self.handlers.setdefault(NT_ANSWER, _answer_handler)
        self.handlers.setdefault(NT_QUESTION, _question_handler)

    def register(self, ntype: str, fn: NodeHandler) -> "WorkflowEngine":
        self.handlers[ntype] = fn
        return self

    def resolve_handler(self, ntype: str) -> Optional[NodeHandler]:
        return self.handlers.get(ntype, self.default_handler)

    def run(
        self,
        workflow: Workflow,
        inputs: Optional[Dict[str, Any]] = None,
        user_input_fn: Optional[Callable[[str, List[str]], str]] = None,
        interrupt: Optional[Callable[[], bool]] = None,
        stream_cb: Optional[Callable[[str], None]] = None,
    ) -> Iterator[WorkflowEvent]:
        """执行工作流，产出流式事件。

        stream_cb: 可选回调，LLM 节点流式输出时逐 token 调用 (Coze 聊天流行为)。
        """
        self.stream_cb = stream_cb
        state = WorkflowState(workflow=workflow,
                              variables=dict(workflow.variables and
                                             {v.name: v.value for v in workflow.variables} or {}))
        state.variables.update(inputs or {})
        state._user_inputs = {}
        steps = 0
        start = workflow.start_node()
        if start is None:
            yield WorkflowEvent(EV_ERROR, data={"error": "缺少 start 节点"})
            return
        # BFS/DFS 沿边推进；用队列保证顺序，记录已执行避免环
        queue: List[Node] = [start]
        while queue and steps < self.max_steps:
            if interrupt and interrupt():
                yield WorkflowEvent(EV_ERROR, data={"error": "interrupted"})
                return
            node = queue.pop(0)
            if node.id in state.visited:
                continue
            state.visited.append(node.id)
            steps += 1
            yield WorkflowEvent(EV_NODE_START, node.id, {"ntype": node.ntype})
            node_tokens: List[str] = []
            if self.stream_cb is not None:
                outer = self.stream_cb
                self.stream_cb = lambda tok, _buf=node_tokens, _o=outer: (_buf.append(tok), _o(tok))[1]
            try:
                outputs = self._exec_node(node, state)
            except WorkflowError as e:
                state.error = str(e)
                yield WorkflowEvent(EV_ERROR, node.id, {"error": str(e)})
                return
            except Exception as e:  # noqa: BLE001
                state.error = f"{type(e).__name__}: {e}"
                yield WorkflowEvent(EV_ERROR, node.id, {"error": state.error,
                                                         "trace": traceback.format_exc()})
                return
            state.node_outputs[node.id] = outputs or {}
            if node_tokens:
                yield WorkflowEvent(EV_TEXT_DELTA, node.id,
                                    {"text": "".join(node_tokens)})
            yield WorkflowEvent(EV_NODE_FINISH, node.id,
                                {"ntype": node.ntype, "outputs": outputs})
            # question 节点：等待用户输入（挂起/恢复语义）
            if node.ntype == NT_QUESTION:
                prompt = interpolate(str(node.data.get("prompt", "")), state)
                options = node.data.get("options") or []
                answer = None
                if user_input_fn:
                    answer = user_input_fn(prompt, options)
                elif node.data.get("default"):
                    answer = str(node.data.get("default"))
                if answer is not None:
                    state.variables[node.data.get("var", "question_answer")] = answer
                    yield WorkflowEvent(EV_ANSWER, node.id, {"text": answer})
            # answer 节点：产出流式文本事件
            if node.ntype == NT_ANSWER:
                text = (outputs or {}).get("text", (outputs or {}).get("answer", ""))
                yield WorkflowEvent(EV_ANSWER, node.id, {"text": str(text)})
            # end 节点：产出最终输出并终止
            if node.ntype == NT_END:
                final = state.node_outputs.get(node.id, {})
                state.finished_at = time.time()
                yield WorkflowEvent(EV_END, node.id, {"outputs": final})
                return
            # 条件节点：仅沿命中的分支边推进
            if node.ntype == NT_CONDITION:
                hit_port = outputs.get("_branch", "default")
                next_edges = workflow.outgoing(node.id, hit_port)
            else:
                next_edges = workflow.outgoing(node.id)
            for edge in next_edges:
                nxt = workflow.node(edge.target)
                if nxt is not None and nxt.id not in state.visited:
                    queue.append(nxt)
        if steps >= self.max_steps:
            yield WorkflowEvent(EV_ERROR, data={"error": f"超过 max_steps={self.max_steps}"})
            return

    def _exec_node(self, node: Node, state: WorkflowState) -> Dict[str, Any]:
        handler = self.resolve_handler(node.ntype)
        if handler is None:
            raise WorkflowError(f"节点类型未注册处理器: {node.ntype}")
        # 内置通用处理：start/end/variable/template/condition/answer
        if node.ntype == NT_START:
            return _start_handler(node, state, self)
        if node.ntype == NT_END:
            return _end_handler(node, state, self)
        if node.ntype == NT_VARIABLE:
            return _variable_handler(node, state, self)
        if node.ntype == NT_TEMPLATE:
            return _template_handler(node, state, self)
        if node.ntype == NT_CONDITION:
            return _condition_handler(node, state, self)
        if node.ntype == NT_ANSWER:
            return _answer_handler(node, state, self)
        if node.ntype == NT_QUESTION:
            return _question_handler(node, state, self)
        return handler(node, state, self)


class WorkflowError(Exception):
    """工作流执行错误。"""


# ---------- 内置节点处理器 ----------

def _start_handler(node: Node, state: WorkflowState, engine: WorkflowEngine) -> Dict[str, Any]:
    inputs = node.data.get("inputs") or []
    result = {}
    for v in inputs:
        name = v.get("name") if isinstance(v, dict) else str(v)
        result[str(name)] = state.variables.get(str(name))
    return result


def _end_handler(node: Node, state: WorkflowState, engine: WorkflowEngine) -> Dict[str, Any]:
    outputs = node.data.get("outputs") or []
    result = {}
    for v in outputs:
        name = v.get("name") if isinstance(v, dict) else str(v)
        src = (v.get("value") if isinstance(v, dict) else None) or name
        result[str(name)] = state.get(str(src))
    return result


def _variable_handler(node: Node, state: WorkflowState, engine: WorkflowEngine) -> Dict[str, Any]:
    """变量聚合/赋值：data.variables = [{name, value, type}]。"""
    result = {}
    for v in node.data.get("variables") or []:
        name = v.get("name")
        val = v.get("value")
        if isinstance(val, str) and "{{" in val:
            val = interpolate(val, state)
        state.variables[name] = val
        result[name] = val
    return result


def _template_handler(node: Node, state: WorkflowState, engine: WorkflowEngine) -> Dict[str, Any]:
    """文本模板：data.template 或 data.text，输出 data.output（默认 'content'）。"""
    template = node.data.get("template") or node.data.get("text") or ""
    out_name = node.data.get("output", "content")
    rendered = interpolate(str(template), state)
    state.variables[out_name] = rendered
    return {out_name: rendered}


def _answer_handler(node: Node, state: WorkflowState, engine: WorkflowEngine) -> Dict[str, Any]:
    """回答输出：data.content/text/prompt 模板渲染，输出 data.output（默认 'answer'）。

    与 Coze answer 节点对齐；run() 会在 node_finish 后额外产出 EV_ANSWER 事件。
    """
    template = node.data.get("content") or node.data.get("text") or node.data.get("prompt") or ""
    out_name = node.data.get("output", "answer")
    rendered = interpolate(str(template), state)
    state.variables[out_name] = rendered
    return {out_name: rendered, "text": rendered}


def _question_handler(node: Node, state: WorkflowState, engine: WorkflowEngine) -> Dict[str, Any]:
    """question 节点占位执行器：无计算，真实提问/等待逻辑在 run() 中处理。

    仅保证节点能通过 _exec_node 成功执行，随后 run() 的提问块负责读取
    user_input_fn 并写入 data.var（默认 question_answer）。
    """
    return {}


def _condition_handler(node: Node, state: WorkflowState, engine: WorkflowEngine) -> Dict[str, Any]:
    """条件分支：data.cases=[{port, condition, value, operator}]，命中首个真分支。

    返回 {'_branch': port}；未命中返回 {'_branch': 'default'}。
    """
    expr = node.data.get("expr")
    if expr is None:
        expr = node.data.get("variable", "")
    actual = state.get(expr) if isinstance(expr, str) else expr
    cases = node.data.get("cases") or []
    for case in cases:
        port = case.get("port", case.get("branch", "default"))
        op = case.get("operator", case.get("condition", "eq"))
        expected = case.get("value")
        if isinstance(expected, str) and "{{" in expected:
            expected = interpolate(expected, state)
        if _compare(actual, op, expected):
            return {"_branch": port, "matched": port, "value": actual}
    return {"_branch": node.data.get("default", "default"), "matched": None, "value": actual}


def _compare(actual: Any, op: str, expected: Any) -> bool:
    try:
        if op in ("eq", "==", "equals"):
            return bool(actual == expected)
        if op in ("neq", "!=", "not_equals"):
            return bool(actual != expected)
        if op in ("gt", ">"):
            return float(actual) > float(expected)
        if op in ("gte", ">="):
            return float(actual) >= float(expected)
        if op in ("lt", "<"):
            return float(actual) < float(expected)
        if op in ("lte", "<="):
            return float(actual) <= float(expected)
        if op in ("contains", "in"):
            return str(expected) in str(actual)
        if op in ("not_contains", "not_in"):
            return str(expected) not in str(actual)
        if op == "is_empty":
            return not actual
        if op == "is_not_empty":
            return bool(actual)
        if op == "regex":
            return re.search(str(expected), str(actual)) is not None
        if op == "starts_with":
            return str(actual).startswith(str(expected))
        if op == "ends_with":
            return str(actual).endswith(str(expected))
    except (TypeError, ValueError):
        return False
    return bool(actual == expected)
