"""Coze 工作流节点真实后端 (Python 重写)。

为 workflow 引擎的 code / database / knowledge / llm 节点提供**真实可运行**后端：
  - SQLiteBackend : database 节点 -> 真实 SQLite (select/insert/update/delete)；
  - PyCodeExecutor: code 节点 -> 沙箱子进程执行 Python (超时 + JSON 输入输出)；
  - build_runtime_engine: 把所有真实后端接进 WorkflowEngine。
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
import subprocess
import sys
import tempfile
import textwrap
from typing import Any, Callable, Dict, List, Optional

from .engine import EV_END
log = logging.getLogger(__name__)


class SQLiteBackend:
    """database 节点后端：真实 SQLite 操作。"""

    def __init__(self, db_path: Optional[str] = None) -> None:
        if db_path is None:
            db_path = os.path.join(tempfile.gettempdir(), "tuan_workflow.db")
        self.db_path = db_path
        self._conn = sqlite3.connect(db_path)
        self._conn.row_factory = sqlite3.Row

    def call(self, operation: str, table: str, query: str,
             params: Optional[Dict[str, Any]] = None) -> Any:
        op = (operation or "select").lower()
        params = params or {}
        if op == "select":
            sql = query or f"SELECT * FROM {table}"
            rows = self._conn.execute(sql, params).fetchall()
            return [dict(r) for r in rows]
        if op in ("insert", "update", "delete", "create", "ddl"):
            sql = query
            cur = self._conn.execute(sql, params)
            self._conn.commit()
            if op in ("insert", "create", "ddl"):
                return {"lastrowid": cur.lastrowid, "rowcount": cur.rowcount}
            return {"rowcount": cur.rowcount}
        raise ValueError(f"未知 database 操作: {operation}")

    def close(self) -> None:
        try:
            self._conn.close()
        except Exception:  # noqa: BLE001
            pass


class PyCodeExecutor:
    """code 节点后端：沙箱子进程执行 Python。

    通过子进程 + JSON(stdin/stdout) 实现隔离与超时；限制内置可用性与执行时间。
    """

    def __init__(self, timeout: float = 10.0) -> None:
        self.timeout = timeout

    def call(self, code: str, language: str, inputs: Dict[str, Any]) -> Any:
        lang = (language or "python").lower()
        if lang not in ("python", "py"):
            raise ValueError(f"code 节点仅支持 python (got {language})")
        runner = (
            "import sys, json\n"
            "inputs = json.loads(sys.stdin.read() or '{}')\n"
            "ns = {'inputs': inputs, 'result': None}\n"
            "exec(" + repr(code) + ", {'__builtins__': {\n"
            "  'print': print, 'len': len, 'str': str, 'int': int, 'float': float,\n"
            "  'bool': bool, 'list': list, 'dict': dict, 'set': set, 'range': range,\n"
            "  'enumerate': enumerate, 'zip': zip, 'sum': sum, 'min': min, 'max': max,\n"
            "  'abs': abs, 'round': round, 'sorted': sorted, 'reversed': reversed,\n"
            "  'any': any, 'all': all, 'Exception': Exception, 'ValueError': ValueError,\n"
            "  'TypeError': TypeError, 'KeyError': KeyError, 'IndexError': IndexError,\n"
            "  'isinstance': isinstance, 'hasattr': hasattr, 'getattr': getattr,\n"
            "  'setattr': setattr, 'len': len}}, ns)\n"
            "out = ns.get('result', {})\n"
            "print(json.dumps(out, ensure_ascii=False, default=str))\n"
        )
        proc = subprocess.run([sys.executable, "-c", runner],
                              input=json.dumps(inputs), capture_output=True,
                              text=True, timeout=self.timeout)
        if proc.returncode != 0:
            raise RuntimeError(f"code 节点执行失败: {proc.stderr.strip()[:300]}")
        return json.loads(proc.stdout.strip() or "{}")


def _default_agent(agent_id: str, inputs: Dict[str, Any], stream: bool = False,
                   llm_fn: Optional[Callable[..., Any]] = None) -> Dict[str, Any]:
    """agent 节点默认实现：LLM 驱动子智能体 (agent_id 作为系统角色提示)。"""
    if llm_fn is None:
        from . import build_default_engine
        eng = build_default_engine()
        # v66: handlers 注解是 Dict[str, NodeHandler] (node,state,engine)->dict,
        # 但 "_llm" 槽实际存的是业务回调 (model,messages,stream,temperature)。
        # 用 cast 显式标注这处真实契约差异, 而不是假装类型一致或放宽全局注解。
        from typing import cast as _cast
        llm_fn = _cast(Callable[..., Any], eng.handlers["_llm"])
    context = json.dumps(inputs, ensure_ascii=False, default=str)
    messages = [{"role": "system", "content": f"你是子智能体 {agent_id}，根据输入完成任务。"},
                {"role": "user", "content": f"任务输入: {context}"}]
    try:
        result = llm_fn(model="deepseek-chat", messages=messages, stream=stream,
                        temperature=0.7)
        if isinstance(result, dict):
            result = result.get("content", "")
        return {"result": str(result), "agent_id": agent_id}
    except Exception as e:  # noqa: BLE001
        return {"result": f"错误：{type(e).__name__}: {e}", "agent_id": agent_id}


class LoopExecutor:
    """loop 节点实现：把 body 子图执行 count 次，收集每次结果。

    body 为子图定义 {nodes, edges, variables?}；迭代变量 i (0-based) 注入。
    """

    def __init__(self, engine) -> None:
        self.engine = engine

    def call(self, body: Dict[str, Any], count: int, state, node) -> List[Any]:
        from . import workflow_from_dict
        if not body or not body.get("nodes"):
            return []
        body = dict(body)
        nodes = list(body.get("nodes") or [])
        edges = list(body.get("edges") or [])
        # 子图缺 start 节点时自动注入入口 start (Coze loop body 通常自带 start)
        if not any(n.get("ntype") == "start" for n in nodes):
            entry_ids = {e.get("target") for e in edges}
            first = next((n for n in nodes if n.get("id") not in entry_ids), nodes[0])
            nodes = [{"id": "__start", "ntype": "start", "data": {"inputs": []}}] + nodes
            edges = [{"source": "__start", "target": first.get("id")}] + edges
            body = {"nodes": nodes, "edges": edges}
        sub = workflow_from_dict({"id": "loop_body", "graph": body})
        results = []
        for i in range(max(0, int(count))):
            inputs = dict(getattr(state, "variables", {}) or {})
            inputs["i"] = i
            last = {}
            for ev in self.engine.run(sub, inputs=inputs):
                if ev.type == EV_END:
                    last = ev.data.get("outputs", {})
            results.append(last)
        return results


class ChatflowRegistry:
    """chatflow 节点实现：按 workflow_id 注册并执行子对话流。"""

    def __init__(self, engine=None) -> None:
        self.engine = engine
        self.flows: Dict[str, Any] = {}

    def register(self, workflow_id: str, wf_dict: Dict[str, Any]) -> None:
        self.flows[workflow_id] = wf_dict

    def call(self, workflow_id: str, inputs: Dict[str, Any]) -> Dict[str, Any]:
        from .chatflow import Chatflow
        wf_dict = self.flows.get(workflow_id)
        if wf_dict is None:
            return {"result": f"chatflow 未注册: {workflow_id}",
                    "workflow_id": workflow_id}
        from . import workflow_from_dict
        cf = Chatflow(workflow_from_dict(wf_dict), self.engine)
        reply = cf.send(inputs.get("query", ""), **inputs)
        return {"result": reply, "workflow_id": workflow_id}


def build_runtime_engine(
    llm_fn: Optional[Callable] = None,
    plugin_fn: Optional[Callable] = None,
    knowledge_fn: Optional[Callable] = None,
    db_path: Optional[str] = None,
    code_timeout: float = 10.0,
    **kwargs,
):
    """构建带真实后端 (code/database/agent/chatflow/loop) 的工作流引擎。

    llm_fn / plugin_fn / knowledge_fn 可注入；其余节点使用本模块真实后端。
    """
    from . import build_default_engine
    db = SQLiteBackend(db_path)
    code = PyCodeExecutor(code_timeout)
    engine = build_default_engine(
        llm_fn=llm_fn, plugin_fn=plugin_fn, knowledge_fn=knowledge_fn,
        code_fn=code.call, db_fn=db.call, **kwargs)
    engine._llm_ref = llm_fn or engine.handlers["_llm"]
    engine.db_backend = db
    # agent / loop / chatflow 真实后端
    engine.handlers["_agent"] = lambda agent_id, inputs, stream=False: _default_agent(  # type: ignore[misc]
        agent_id, inputs, stream, llm_fn=engine._llm_ref)
    engine._loop = LoopExecutor(engine)
    engine.handlers["_loop"] = engine._loop.call
    engine._chatflow_registry = ChatflowRegistry(engine)
    engine.handlers["_chatflow"] = engine._chatflow_registry.call
    return engine


__all__ = ["SQLiteBackend", "PyCodeExecutor", "LoopExecutor", "ChatflowRegistry",
           "build_runtime_engine", "_default_agent"]
