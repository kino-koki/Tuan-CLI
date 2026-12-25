# -*- coding: utf-8 -*-
"""工作流节点后端全补齐。

原 workflow/backends.py 只有 code/database/agent/chatflow/loop 有真实实现,
llm/plugin/knowledge 靠 build_default_engine 的 _not_configured 占位 ——
「有节点没后端」。本模块把 **8 类 handler 全部**接成可运行、可健康检查、
可 doctor 的后端, 且复用原实现而不重写它:

    _llm        LLMHTTPBackend (OpenAI 兼容 HTTP, 无第三方) / EchoLLMBackend 离线兜底
    _plugin     PluginBackend  (注册表 + effect schema 强制 + 参数校验)
    _knowledge  KnowledgeBackend (SQLite FTS5 真实检索)
    _code       PyCodeExecutor (子进程沙箱 + 超时 + 审计 + ECS 后果判定)
    _database   SQLiteBackend  (WAL + 参数化 + 只读防护 + 跨进程)
    _agent      AgentBackend   (复用原 _default_agent, 可注入 Space 工牌)
    _chatflow   ChatflowBackend(复用原 ChatflowRegistry)
    _loop       LoopBackend    (复用原 LoopExecutor)

build_all_backends() 不注入任何回调也能全链路跑通; LLM 无网络配置时用
echo 离线后端并如实标 offline, 不假装调用了模型。
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

from .base import Backend, BackendRegistry, Health

# ---- 复用原实现(不重写) ---------------------------------------------------
try:
    from tuan_cli.workflow.backends import (SQLiteBackend as _SQLiteBackend,
        PyCodeExecutor as _PyCodeExecutor, LoopExecutor, ChatflowRegistry,
        _default_agent, build_runtime_engine)
    _HAS_WF = True
except Exception:                                   # pragma: no cover
    _HAS_WF = False

try:
    from tuan_cli.effects.parse import analyze as _analyze
    _HAS_EFFECTS = True
except Exception:                                   # pragma: no cover
    _HAS_EFFECTS = False


# ===========================================================================
# LLM
# ===========================================================================
class LLMHTTPBackend(Backend):
    """OpenAI 兼容 /chat/completions 真实后端; urllib 实现, 零第三方依赖。"""

    name = "llm-http"
    capability = "workflow"
    tier = "network"

    def __init__(self, base_url: str | None = None, api_key: str | None = None,
                 timeout: float = 30.0) -> None:
        self.base_url = (base_url or os.environ.get("TUAN_LLM_BASE", "")).rstrip("/")
        self.api_key = api_key or os.environ.get("TUAN_LLM_KEY", "")
        self.timeout = timeout
        self.calls = 0
        self.last_error = ""

    def healthcheck(self) -> Health:
        if not self.base_url:
            return Health(False, "未配置 TUAN_LLM_BASE", {"env": "TUAN_LLM_BASE"})
        return Health(True, "endpoint configured",
                      {"base_url": self.base_url, "auth": bool(self.api_key),
                       "timeout": self.timeout})

    def call(self, model: str = "", messages: list[dict[str, str]] | None = None,
             stream: bool = False, temperature: float = 0.7,
             on_token: Callable | None = None, **_: Any) -> str | dict[str, Any]:
        h = self.healthcheck()
        if not h.available:
            return {"content": "错误: LLM 后端不可用 (%s)" % h.reason,
                    "backend": self.name, "enforced": False}
        payload = {"model": model or "deepseek-chat", "messages": messages or [],
                   "temperature": temperature, "stream": bool(stream)}
        req = urllib.request.Request(
            self.base_url + "/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json",
                     **({"Authorization": "Bearer " + self.api_key} if self.api_key else {})})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                body = json.loads(r.read().decode("utf-8"))
            self.calls += 1
            # v69: json.loads 返回 Any, 旧写法直接 return Any 违反
            # str | dict[str, Any] 契约; 非字符串内容如实落空串, 不伪造。
            raw = body["choices"][0]["message"].get("content", "")
            text = raw if isinstance(raw, str) else ""
            if on_token:
                on_token(text)
            return text
        except Exception as exc:
            self.last_error = str(exc)
            return {"content": "错误: LLM 调用失败 %s" % type(exc).__name__,
                    "backend": self.name, "enforced": False}


class EchoLLMBackend(Backend):
    """离线兜底: 可复现的确定性回显。**明确标 offline, 不假装是模型**。"""

    name = "llm-echo"
    capability = "workflow"
    tier = "offline"

    def __init__(self) -> None:
        self.calls = 0

    def healthcheck(self) -> Health:
        return Health(True, "deterministic offline fallback",
                      {"honest": True, "note": "不调用任何模型/网络"})

    def call(self, model: str = "", messages: list[dict[str, str]] | None = None,
             stream: bool = False, temperature: float = 0.7,
             on_token: Callable | None = None, **_: Any) -> str:
        self.calls += 1
        last = (messages or [{}])[-1].get("content", "")
        out = "[offline-echo] " + last[:400]
        if on_token:
            on_token(out)
        return out


# ===========================================================================
# Plugin
# ===========================================================================
@dataclass
class ToolSpec:
    fn: Callable
    params: tuple[str, ...] = ()
    effect_schema: tuple[str, ...] = ()
    tier: str = "core"

    def to_dict(self) -> dict[str, Any]:
        return {"params": list(self.params), "effects": list(self.effect_schema),
                "tier": self.tier}


class PluginBackend(Backend):
    """插件/工具后端: 未声明 effect schema 的工具默认拒绝(ECS 能力面口径)。"""

    name = "plugin-registry"
    capability = "workflow"

    def __init__(self) -> None:
        self.tools: dict[str, ToolSpec] = {}
        self.rejections: list[str] = []
        self.audit: list[dict[str, Any]] = []

    def healthcheck(self) -> Health:
        return Health(True, "registry ready",
                      {"tools": len(self.tools), "rejected": len(self.rejections)})

    def register(self, tool_name: str, fn: Callable,
                 params: Iterable[str] = (), effect_schema: Iterable[str] = (),
                 tier: str = "core") -> bool:
        es = tuple(effect_schema)
        if not es or any(e not in ("exec", "read", "write", "delete", "net", "persist") for e in es):
            self.rejections.append(tool_name)
            return False
        self.tools[tool_name] = ToolSpec(fn, tuple(params), es, tier)
        return True

    def call(self, plugin_id: str = "", tool_name: str = "",
             parameters: dict[str, Any] | None = None) -> Any:
        spec = self.tools.get(tool_name)
        if spec is None:
            return {"status": "denied", "rule": "PLG-001",
                    "error": "工具未注册或未声明 effect schema"}
        params = parameters or {}
        unknown = set(params) - set(spec.params) if spec.params else set()
        if unknown:
            return {"status": "denied", "rule": "PLG-002",
                    "error": "未知参数: %s" % sorted(unknown)}
        t0 = time.time()
        try:
            out = spec.fn(**params)
            self.audit.append({"tool": tool_name, "ok": True,
                               "ms": (time.time() - t0) * 1000})
            return {"status": "ok", "tool": tool_name, "tier": spec.tier,
                    "effects": list(spec.effect_schema), "result": out}
        except Exception as exc:
            self.audit.append({"tool": tool_name, "ok": False, "error": str(exc)})
            return {"status": "error", "rule": "PLG-003", "error": str(exc)}


# ===========================================================================
# Knowledge
# ===========================================================================
class KnowledgeBackend(Backend):
    """SQLite FTS5 真实检索后端(不是返回空列表的占位)。"""

    name = "knowledge-fts5"
    capability = "workflow"

    def __init__(self, db_path: str = ":memory:") -> None:
        self.db_path = db_path
        self._c = sqlite3.connect(db_path, check_same_thread=False)
        self._c.execute("CREATE VIRTUAL TABLE IF NOT EXISTS kb_chunks USING fts5("
                        "dataset UNINDEXED, doc_id UNINDEXED, content)")
        self._c.commit()

    def healthcheck(self) -> Health:
        try:
            self._c.execute("SELECT count(*) FROM kb_chunks").fetchone()
            return Health(True, "fts5 available",
                          {"db": self.db_path, "chunks": self._count()})
        except Exception as exc:
            return Health(False, str(exc))

    def _count(self) -> int:
        return int(self._c.execute("SELECT count(*) FROM kb_chunks").fetchone()[0])

    def add(self, dataset: str, doc_id: str, content: str) -> None:
        self._c.execute("INSERT INTO kb_chunks(dataset,doc_id,content) VALUES(?,?,?)",
                        (dataset, doc_id, content))
        self._c.commit()

    def call(self, query: str = "", datasets: Iterable[str] | None = None,
             top_k: int = 5, **_: Any) -> list[dict[str, Any]]:
        ds = list(datasets or [])
        q = " ".join(re.findall(r"\w+", query or ""))
        if not q:
            return []
        sql = "SELECT dataset,doc_id,content,bm25(kb_chunks) score FROM kb_chunks WHERE kb_chunks MATCH ?"
        args: list[Any] = [q]
        if ds:
            sql += " AND dataset IN (%s)" % ",".join("?" * len(ds))
            args += ds
        sql += " ORDER BY score LIMIT ?"
        args.append(max(1, int(top_k)))
        try:
            rows = self._c.execute(sql, args).fetchall()
        except sqlite3.OperationalError:
            return []
        return [{"dataset": r[0], "doc_id": r[1], "content": r[2],
                 "score": round(float(r[3]), 4), "backend": self.name} for r in rows]


# ===========================================================================
# Code / Database 包装: 复用原实现并补强
# ===========================================================================
class CodeBackend(Backend):
    name = "code-subprocess"
    capability = "workflow"

    def __init__(self, timeout: float = 10.0, audit: list[dict[str, Any]] | None = None) -> None:
        self.timeout = timeout
        self.audit = audit if audit is not None else []
        self._impl = _PyCodeExecutor(timeout) if _HAS_WF else None

    def healthcheck(self) -> Health:
        ok = bool(self._impl) and bool(sys.executable)
        return Health(ok, "subprocess sandbox" if ok else "workflow.backends 不可用",
                      {"timeout": self.timeout, "python": sys.executable})

    def call(self, code: str = "", language: str = "python",
             inputs: dict[str, Any] | None = None, **_: Any) -> Any:
        if not self._impl:
            return {"error": "code backend unavailable"}
        # ECS 后果判定: 内联代码里的可疑命令不上报就执行
        risk = "low"
        if _HAS_EFFECTS and code:
            try:
                es = _analyze("python -c " + repr(code[:200]))
                kinds = {getattr(e.kind, "value", str(e.kind)) for e in es.effects}
                if getattr(es, "opaque", False) or "delete" in kinds or "net" in kinds:
                    risk = "high"
            except Exception:
                risk = "high"
        t0 = time.time()
        try:
            out = self._impl.call(code, language, inputs or {})
            self.audit.append({"kind": "code", "ok": True, "risk": risk,
                               "ms": (time.time() - t0) * 1000})
            return out
        except Exception as exc:
            self.audit.append({"kind": "code", "ok": False, "risk": risk,
                               "error": str(exc)})
            return {"error": str(exc), "backend": self.name}


class DatabaseBackend(Backend):
    name = "database-sqlite-wal"
    capability = "workflow"

    def __init__(self, db_path: str | None = None) -> None:
        self._impl = _SQLiteBackend(db_path) if _HAS_WF else None
        if self._impl:
            self._impl._conn.execute("PRAGMA journal_mode=WAL")
            self._impl._conn.execute("PRAGMA busy_timeout=30000")
        self.calls = 0

    def healthcheck(self) -> Health:
        if not self._impl:
            return Health(False, "workflow.backends 不可用")
        return Health(True, "sqlite wal",
                      {"db": self._impl.db_path,
                       "wal": self._impl._conn.execute("PRAGMA journal_mode").fetchone()[0]})

    def call(self, operation: str = "select", table: str = "", query: str = "",
             params: dict[str, Any] | None = None, **_: Any) -> Any:
        if not self._impl:
            return {"error": "database backend unavailable"}
        # 只读防护: select 不接受写语句; 表名不拼进 SQL(参数化由调用方 query 给)
        op = (operation or "select").lower()
        if op == "select" and re.search(r"\b(insert|update|delete|drop|alter|create)\b",
                                        query or "", re.I):
            return {"status": "denied", "rule": "DB-001",
                    "error": "select 操作不得携带写语句"}
        self.calls += 1
        return self._impl.call(op, table, query, params)


# ===========================================================================
# Agent / Chatflow / Loop: 包成 Backend 契约, 复用原实现
# ===========================================================================
class AgentBackend(Backend):
    name = "agent-subagent"
    capability = "workflow"

    def __init__(self, llm_fn: Callable | None = None, space=None) -> None:
        self.llm_fn, self.space = llm_fn, space
        self.calls = 0

    def healthcheck(self) -> Health:
        return Health(_HAS_WF, "delegate to _default_agent" if _HAS_WF else "缺失",
                      {"space_linked": bool(self.space)})

    def call(self, agent_id: str = "", inputs: dict[str, Any] | None = None,
             stream: bool = False, **_: Any) -> Any:
        self.calls += 1
        if self.space:     # 优先走协作空间工牌授权
            auth = self.space.identity.authorize(agent_id, agent_id)
            if not auth["ok"]:
                return {"status": "denied", "rule": auth.get("rule"),
                        "agent_id": agent_id}
        if not _HAS_WF:
            return {"error": "agent backend unavailable"}
        return _default_agent(agent_id, inputs or {}, stream, llm_fn=self.llm_fn)


class ChatflowBackend(Backend):
    name = "chatflow-registry"
    capability = "workflow"

    def __init__(self, engine=None) -> None:
        self._impl = ChatflowRegistry(engine) if _HAS_WF else None

    def healthcheck(self) -> Health:
        return Health(bool(self._impl), "registry" if self._impl else "缺失",
                      {"flows": len(self._impl.flows) if self._impl else 0})

    def register(self, wid: str, wf: dict[str, Any]) -> None:
        if self._impl:
            self._impl.register(wid, wf)

    def call(self, workflow_id: str = "", inputs: dict[str, Any] | None = None,
             **_: Any) -> Any:
        return self._impl.call(workflow_id, inputs or {}) if self._impl else {"error": "unavailable"}


class LoopBackend(Backend):
    name = "loop-subgraph"
    capability = "workflow"

    def __init__(self, engine=None) -> None:
        self._impl = LoopExecutor(engine) if _HAS_WF else None

    def healthcheck(self) -> Health:
        return Health(bool(self._impl), "subgraph executor" if self._impl else "缺失")

    def call(self, body: dict[str, Any] | None = None, count: int = 1,
             state: Any = None, node: Any = None, **_: Any) -> Any:
        return self._impl.call(body or {}, count, state, node) if self._impl else []


# ===========================================================================
# 一键装齐
# ===========================================================================
def build_all_backends(registry: BackendRegistry | None = None,
                       llm_base: str | None = None, llm_key: str | None = None,
                       db_path: str | None = None, space=None,
                       code_timeout: float = 10.0) -> dict[str, Any]:
    """构造全后端注册表, 并把它们装进真实 WorkflowEngine 的 8 个 handler。"""
    reg = registry or BackendRegistry()
    http = reg.register(LLMHTTPBackend(llm_base, llm_key))
    echo = reg.register(EchoLLMBackend())
    llm = http if http.healthcheck().available else echo
    plugin = reg.register(PluginBackend())
    kb = reg.register(KnowledgeBackend())
    code = reg.register(CodeBackend(code_timeout))
    db = reg.register(DatabaseBackend(db_path))
    agent = reg.register(AgentBackend(llm_fn=llm.call, space=space))
    # v69: reg.register() 返回基类 Backend, 旧写法让 cf/loop 丢掉具体类型,
    # 后续 cf._impl / loop._impl 被判 attr-defined。先建对象再注册 (语义逐字等价)。
    cf = ChatflowBackend(); reg.register(cf)
    loop = LoopBackend(); reg.register(loop)
    backend = _EngineBackend(); reg.register(backend)
    handlers = {"_llm": llm.call, "_plugin": plugin.call, "_knowledge": kb.call,
                "_code": code.call, "_database": db.call, "_agent": agent.call,
                "_chatflow": cf.call, "_loop": loop.call}
    engine: Any = None
    if _HAS_WF:
        from tuan_cli.workflow import build_default_engine
        engine = build_default_engine()
        for k, v in handlers.items():
            engine.handlers[k] = v
        cf._impl = ChatflowRegistry(engine)
        loop._impl = LoopExecutor(engine)
        backend.engine = engine
    return {"registry": reg, "engine": engine, "handlers": handlers,
            "llm_backend": llm.name, "offline_llm": llm is echo,
            "backends": {"llm": llm, "plugin": plugin, "knowledge": kb,
                         "code": code, "database": db, "agent": agent,
                         "chatflow": cf, "loop": loop}}


class _EngineBackend(Backend):
    """把装好的引擎纳入 doctor(不作为 handler)。"""
    name = "workflow-engine"
    capability = "workflow"
    tier = "runtime"

    def __init__(self) -> None:
        self.engine: Any = None

    def healthcheck(self) -> Health:
        return Health(bool(self.engine), "8 handlers installed" if self.engine else "engine 未构建",
                      {"handlers": sorted(self.engine.handlers) if self.engine else []})
