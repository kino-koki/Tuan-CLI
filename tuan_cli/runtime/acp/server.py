"""ACP server：把注入的 ``agent_provider`` 暴露为 IDE 可驱动的 Agent Client Protocol 服务。

自研实现 —— ACP server 主入口（NDJSON-JSON-RPC over stdio）。

关键差异 / 简化：
- 单进程可服务多 session（client 通过 ``session/new`` 显式建 session），但同一时刻只
  串行处理一个请求（stdio 主循环逐帧 await，天然串行，故 prompt 不会并发重叠）。
- 所有 I/O = newline-delimited JSON-RPC over 任意字节/文本流；stdout 是协议通道，
  console/日志必须重定向 stderr（见 ``run_acp_server_stdio``）。
- server 自身实现 :class:`~tuan_cli.runtime.acp.protocol.AcpConn`：既是入站帧的
  路由方，也是出站 ``session/update`` 通知与 ``session/request_permission`` 反向 RPC
  的发送方（``request_permission`` 阻塞等待客户端回响应）。
- elicitation / fs / terminal 反向 RPC 在精简版中仅保留 ``request_permission`` 入口，
  其余标 TODO（见 ``AcpServer`` 注释），不影响主链路。
"""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import sys
import uuid
from typing import Any, AsyncIterator, Callable, Dict, List, Optional

from . import version as _version
from .codec import (
    CANCEL_REQUEST_NOTIFICATION,
    encode_cancel_request,
    encode_error,
    encode_notification,
    encode_request,
    encode_response,
    is_notification,
    is_request,
    parse_frame,
)
from .protocol import (
    AcpConn,
    AUTHENTICATE,
    ELICITATION_CREATE,
    INITIALIZE,
    LOGOUT,
    SESSION_CANCEL,
    SESSION_CLOSE,
    SESSION_DELETE,
    SESSION_FORK,
    SESSION_LIST,
    SESSION_LOAD,
    SESSION_NEW,
    SESSION_PROMPT,
    SESSION_RESUME,
    SESSION_REQUEST_PERMISSION,
    SESSION_SET_MODE,
    SESSION_SET_MODEL,
    SESSION_UPDATE,
)
from .session import AcpSession
import logging
log = logging.getLogger(__name__)


# JSON-RPC 标准错误码
METHOD_NOT_FOUND = -32601
INTERNAL_ERROR = -32000
INVALID_PARAMS = -32602
AUTH_REQUIRED = -32002

# 鉴权方法类型（对齐 ACP 的 AuthMethod 语义）
AUTH_TYPE_INTERNAL = "internal"
AUTH_TYPE_TERMINAL = "terminal"

# 受鉴权保护的方法（必须在 authenticate 成功后才能调用）
_AUTH_PROTECTED = frozenset({
    SESSION_NEW, SESSION_LOAD, SESSION_RESUME, SESSION_FORK,
    SESSION_LIST, SESSION_CLOSE, SESSION_DELETE,
    SESSION_SET_MODE, SESSION_SET_MODEL, SESSION_PROMPT, LOGOUT,
})


class AcpServer(AcpConn):
    """Agent Client Protocol server（NDJSON-JSON-RPC over 任意流）。

    ``agent_provider`` 注入（DIP）：server 不 new agent。需提供
    ``prompt(session_id, input_text, signal) -> AsyncIterator[dict]`` 与
    ``cancel(session_id, turn_id)``；可选 ``new_session/load_session/resume_session/
    list_sessions/close_session/delete_session/set_mode/set_model/available_commands``。
    """

    # 失败留痕（写 stderr，不污染 stdout 协议通道）。
    log = logging.getLogger("tuan.acp.server")

    def __init__(
        self,
        agent_provider: Any,
        *,
        agent_info: Optional[dict[str, str]] = None,
        auth_methods: Optional[list[dict[str, Any]]] = None,
        workspace: str = ".",
        auth_secret: Optional[str] = None,
        rpc_timeout: float = 300.0,
    ) -> None:
        self._agent_provider = agent_provider
        self._agent_info = agent_info or {"name": "tuan_cli", "version": "0.0.0"}
        self._auth_methods = auth_methods
        self._workspace = workspace
        # 内部鉴权密钥（来自配置/env）。None = 未开启内部鉴权，保持旧行为直接放行。
        self._auth_secret = auth_secret
        self._authenticated = False

        self._sessions: dict[str, AcpSession] = {}
        self._req_id = 0
        self._pending: dict[Any, asyncio.Future[dict[str, Any]]] = {}
        self._writer: Any = None
        # 反向 RPC (request_permission / elicitation_create) 不能无限等:
        # 客户端丢响应会让 prompt 协程永久挂住。超时按失败抛出, 由
        # interaction_bridge 兜底为 rejected, 并向客户端发 $/cancel_request。
        try:
            self._rpc_timeout = max(0.01, float(rpc_timeout))
        except (TypeError, ValueError):
            self._rpc_timeout = 300.0
        self._rpc_timeouts = 0
        self._rpc_released = 0
        # rid -> sessionId: session/cancel 只释放该会话的悬挂反向 RPC
        self._pending_sessions: dict[Any, str] = {}

        # server 自身即AcpConn（反向 RPC 的对端是 client）。把它交给 bridge，
        # 权限请求才能真正下发到 IDE 客户端 —— 否则 bridge 拿不到连接，
        # confirm回调返回 None，whitelist 会fail-closed 拒绝所有高危命令。
        binder = getattr(agent_provider, "bind_conn", None)
        if callable(binder):
            try:
                binder(self, "")
            except Exception as exc:  # noqa: BLE001 - 绑定失败不阻断启动（权限将走拒绝）
                log.warning("AcpServer.__init__(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)

    # ============================================================ 反向 RPC 有界等待
    async def _await_reverse_rpc(self, rid: Any, fut: asyncio.Future,
                                 method: str) -> dict[str, Any]:
        """等客户端回执, 带墙钟上限; 超时显式通知客户端取消并抛错。"""
        try:
            # v72: 方法契约是 dict[str, Any] (超时走 except 抛错, 不返回 None)。
            out: dict[str, Any] = await asyncio.wait_for(fut, self._rpc_timeout)
            return out
        except asyncio.TimeoutError as exc:
            self._rpc_timeouts += 1
            try:
                await self._write(encode_cancel_request(rid))
            except Exception as write_exc:  # noqa: BLE001 - 通知失败不掩盖超时事实
                self.log.debug("cancel_request 通知失败: %s", write_exc)
            raise RuntimeError(
                f"{method} timed out after {self._rpc_timeout:g}s") from exc
        finally:
            self._pending.pop(rid, None)
            self._pending_sessions.pop(rid, None)

    def _release_all_pending(self, reason: str,
                             session_id: Optional[str] = None) -> int:
        """释放等待中的反向 RPC, 不留悬挂 future。

        ``session_id`` 给定时只释放该会话的 (session/cancel); 不给定时
        全释放 (EOF / 主循环退出)。
        """
        if session_id is None:
            pending = list(self._pending.items())
            self._pending.clear()
            self._pending_sessions.clear()
        else:
            pending = [(rid, fut) for rid, fut in self._pending.items()
                       if self._pending_sessions.get(rid) == session_id]
            for rid, _ in pending:
                self._pending.pop(rid, None)
                self._pending_sessions.pop(rid, None)
        self._rpc_released += len(pending)
        for rid, fut in pending:
            if not fut.done():
                fut.set_result({
                    "jsonrpc": "2.0", "id": rid,
                    "error": {"code": -32800, "message": reason},
                })
        return len(pending)

    def rpc_stats(self) -> dict[str, int]:
        """反向 RPC 可诊断统计 (不参与裁决)。"""
        return {"timeouts": self._rpc_timeouts,
                "released": self._rpc_released,
                "pending": len(self._pending)}

    # ============================================================ AcpConn 实现
    async def session_update(self, notification: dict[str, Any]) -> None:
        """发送一条 ``session/update`` 通知。"""
        await self._write(encode_notification(SESSION_UPDATE, notification))

    async def request_permission(
        self, *, session_id: str, options: list[dict[str, Any]], tool_call: dict[str, Any]
    ) -> dict[str, Any]:
        """发起 ``session/request_permission`` 反向 RPC，阻塞等客户端响应。

        RPC 失败（异常或客户端回 error）时由调用方（interaction_bridge）兜底为 rejected。
        """
        rid = self._next_req_id()
        loop = asyncio.get_event_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending[rid] = fut
        self._pending_sessions[rid] = session_id
        await self._write(
            encode_request(
                rid, SESSION_REQUEST_PERMISSION,
                {"sessionId": session_id, "options": list(options), "toolCall": tool_call},
            )
        )
        resp = await self._await_reverse_rpc(rid, fut, SESSION_REQUEST_PERMISSION)
        if resp.get("error") is not None:
            raise RuntimeError(f"request_permission error: {resp['error']}")
        return resp.get("result", {}) or {}

    async def elicitation_create(
        self, *, session_id: str, message: str, options: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """发起 ``elicitation/create`` 反向 RPC：向 IDE 用户提问（带选项）。

        这是「模型给选项让用户选」在 IDE 侧的出口 —— 与 TUI 的
        ``QxtTUI.ask_user`` 卡片是同一能力的两个宿主实现。缺了它, IDE 里
        模型只能自问自答, 用户全程看不到问题, 只在最终回复里读到模型的"假设"。

        ``options`` 形如 ``[{"value": "裸机 systemd", "label": "..."}]``；
        为空时退化为自由文本输入（客户端按schema 渲染文本框）。
        """
        rid = self._next_req_id()
        loop = asyncio.get_event_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending[rid] = fut
        self._pending_sessions[rid] = session_id
        schema: dict[str, Any] = (
            {
                "type": "object",
                "properties": {
                    "choice": {
                        "type": "string",
                        "title": message,
                        "enum": [str(o.get("value", "")) for o in options],
                    }
                },
                "required": ["choice"],
            }
            if options else
            {"type": "object", "properties": {"answer": {"type": "string",
                                                    "title": message}},
             "required": ["answer"]}
        )
        await self._write(
            encode_request(
                rid, ELICITATION_CREATE,
                {"sessionId": session_id, "message": message, "schema": schema},
            )
        )
        resp = await self._await_reverse_rpc(rid, fut, ELICITATION_CREATE)
        if resp.get("error") is not None:
            raise RuntimeError(f"elicitation_create error: {resp['error']}")
        return resp.get("result", {}) or {}

    # ============================================================ 主循环
    async def serve(self, reader: Any, writer: Any) -> None:
        """逐帧读 NDJSON、路由 request/notification/response。"""
        self._writer = writer
        try:
            async for raw in _iter_lines(reader):
                line = raw.strip() if isinstance(raw, str) else raw.decode("utf-8", "replace").strip()
                if not line:
                    continue
                frame = parse_frame(line)
                if frame.get("jsonrpc") is None and frame.get("error") is not None:
                    # 解析失败帧
                    continue
                # 客户端回给我们的响应（针对 server 发起的反向 RPC）
                if (
                    frame.get("method") is None
                    and frame.get("id") is not None
                    and (frame.get("result") is not None or frame.get("error") is not None)
                ):
                    fut = self._pending.pop(frame["id"], None)
                    self._pending_sessions.pop(frame["id"], None)
                    if fut is not None and not fut.done():
                        fut.set_result(frame)
                    continue
                if is_request(frame):
                    await self._handle_request(frame)
                elif is_notification(frame):
                    self._handle_notification(frame)
        finally:
            self._writer = None
            self._release_all_pending("server_exit")

    async def serve_stdio(self) -> None:
        """通过真正的 stdin/stdout 运行（asyncio 管道 + console 重定向 stderr）。"""
        _redirect_console_to_stderr()
        loop = asyncio.get_event_loop()
        reader = asyncio.StreamReader()
        await loop.connect_read_pipe(
            lambda: asyncio.StreamReaderProtocol(reader), sys.stdin
        )
        w_transport, w_protocol = await loop.connect_write_pipe(
            asyncio.streams.FlowControlMixin, sys.stdout
        )
        writer = asyncio.StreamWriter(w_transport, w_protocol, None, loop)
        await self.serve(reader, writer)

    # ============================================================ 请求路由
    async def _handle_request(self, frame: dict[str, Any]) -> None:
        method = frame["method"]
        req_id = frame["id"]
        params = frame.get("params") or {}
        handler = self._request_handlers.get(method)
        if handler is None:
            await self._write(encode_error(req_id, METHOD_NOT_FOUND, f"Method not found: {method}"))
            return
        if method in _AUTH_PROTECTED and not self._is_authenticated():
            await self._write(encode_error(
                req_id, AUTH_REQUIRED,
                "Not authenticated: 请先调用 authenticate 完成终端/内部鉴权",
            ))
            return
        try:
            result = await handler(params)
        except Exception as exc:  # noqa: BLE001
            await self._write(encode_error(req_id, INTERNAL_ERROR, str(exc)))
            return
        await self._write(encode_response(req_id, result if result is not None else {}))

    def _handle_notification(self, frame: dict[str, Any]) -> None:
        method = frame["method"]
        params = frame.get("params") or {}
        handler = self._notification_handlers.get(method)
        if handler is None:
            return
        try:
            handler(params)
        except Exception as exc:
            # 通知不回响应, 但留日志 —— 否则 handler bug 全静默
            self.log.warning("notification %s handler failed: %s", method, exc)

    # ============================================================ method handlers
    async def _h_initialize(self, params: dict[str, Any]) -> dict[str, Any]:
        negotiated = _version.negotiate_version(params.get("protocolVersion", 1))
        agent_capabilities = {
            "loadSession": True,
            "promptCapabilities": {"image": True, "audio": False, "embeddedContext": True},
            "sessionCapabilities": {
                "list": {}, "resume": {}, "close": {}, "delete": {}, "fork": {},
            },
            "mcpCapabilities": {"http": True, "sse": True},
            "auth": {"logout": {}},
        }
        auth_methods = list(self._auth_methods or [
            {"type": "terminal", "command": ["tuan", "setup"]}
        ])
        # 已配置内部密钥时额外提供 internal 鉴权方法，供 authenticate 校验。
        if self._auth_secret is not None and not any(
            m.get("type") == AUTH_TYPE_INTERNAL for m in auth_methods if isinstance(m, dict)
        ):
            auth_methods.insert(0, {
                "type": AUTH_TYPE_INTERNAL,
                "message": "青小团 ACP 需鉴权：客户端应提示用户输入共享密钥后调用 authenticate",
            })
        return {
            "protocolVersion": negotiated,
            "agentCapabilities": agent_capabilities,
            "authMethods": auth_methods,
            "agentInfo": self._agent_info,
        }

    async def _h_session_new(self, params: dict[str, Any]) -> dict[str, Any]:
        session_id = await self._call_new_session(params)
        acp = AcpSession(self, session_id, self._agent_provider)
        self._sessions[session_id] = acp
        self._schedule_available_commands(acp)
        return {"sessionId": session_id, "configOptions": [], "modes": []}

    async def _h_session_load(self, params: dict[str, Any]) -> dict[str, Any]:
        # 精简版：load/resume 与 new 同构（真正重载历史由 agent_provider 负责）。
        session_id = params.get("sessionId") or str(uuid.uuid4().hex)
        acp = self._sessions.get(session_id) or AcpSession(self, session_id, self._agent_provider)
        self._sessions[session_id] = acp
        self._schedule_available_commands(acp)
        return {"sessionId": session_id, "configOptions": [], "modes": []}

    async def _h_session_resume(self, params: dict[str, Any]) -> dict[str, Any]:
        return await self._h_session_load(params)

    async def _h_session_fork(self, params: dict[str, Any]) -> dict[str, Any]:
        # 优先接 agent_provider.fork_session（引擎 fork）；缺省时降级为 new。
        fn = getattr(self._agent_provider, "fork_session", None)
        new_sid = None
        if callable(fn):
            try:
                sid = fn(params)
                if isinstance(sid, str) and sid:
                    new_sid = sid
            except Exception:  # noqa: BLE001 - fork 失败降级
                new_sid = None
        if not new_sid:
            new_sid = await self._call_new_session({"cwd": self._workspace})
        acp = AcpSession(self, new_sid, self._agent_provider)
        self._sessions[new_sid] = acp
        self._schedule_available_commands(acp)
        return {"sessionId": new_sid, "configOptions": [], "modes": []}

    async def _h_session_list(self, params: dict[str, Any]) -> dict[str, Any]:
        fn = getattr(self._agent_provider, "list_sessions", None)
        if callable(fn):
            try:
                sessions = list(fn())
                return {"sessions": [{"sessionId": s} for s in sessions]}
            except Exception as exc:
                log.warning("AcpServer._h_session_list(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
        return {"sessions": [{"sessionId": s} for s in self._sessions.keys()]}

    async def _h_session_close(self, params: dict[str, Any]) -> dict[str, Any]:
        sid = params.get("sessionId")
        await self._call_void("close_session", sid)
        self._sessions.pop(sid, None)  # type: ignore[arg-type]  # sid 缺失时无操作
        return {}

    async def _h_session_delete(self, params: dict[str, Any]) -> dict[str, Any]:
        sid = params.get("sessionId")
        await self._call_void("delete_session", sid)
        self._sessions.pop(sid, None)  # type: ignore[arg-type]  # sid 缺失时无操作
        return {}

    async def _h_session_set_mode(self, params: dict[str, Any]) -> dict[str, Any]:
        sid = params.get("sessionId")
        mode = params.get("modeId") or params.get("mode")
        await self._call_void("set_mode", sid, mode)
        return {}

    async def _h_session_set_model(self, params: dict[str, Any]) -> dict[str, Any]:
        sid = params.get("sessionId")
        model_id = params.get("modelId")
        await self._call_void("set_model", sid, model_id)
        return {}

    async def _h_session_prompt(self, params: dict[str, Any]) -> dict[str, Any]:
        session_id = params.get("sessionId")
        if not session_id:
            raise ValueError("session/prompt requires a sessionId")
        acp = self._sessions.get(session_id) or self._get_or_create_session(session_id)
        blocks = params.get("prompt") or []
        return await acp.prompt(blocks)

    async def _h_authenticate(self, params: dict[str, Any]) -> dict[str, Any]:
        """内部鉴权握手：校验客户端提交的密钥，成功后置 authenticated。

        未配置 ``auth_secret`` 时保持旧行为直接放行（authenticated=True）。
        校验使用常量时间比较，避免时序侧信道。
        """
        auth_type = params.get("type") or AUTH_TYPE_INTERNAL
        expected = self._auth_secret
        if expected is None:
            self._authenticated = True
            return {"authenticated": True}

        ok = False
        if auth_type == AUTH_TYPE_INTERNAL:
            meta = params.get("metadata") or {}
            secret = meta.get("secret") or meta.get("token") or meta.get("key")
            ok = bool(secret) and isinstance(secret, str) and hmac.compare_digest(str(secret), str(expected))

        self._authenticated = ok
        if ok:
            return {"authenticated": True}
        return {
            "authenticated": False,
            "error": {"type": "invalid_credentials", "message": "鉴权密钥错误或缺失"},
        }

    async def _h_logout(self, params: dict[str, Any]) -> dict[str, Any]:
        fn = getattr(self._agent_provider, "logout", None)
        if callable(fn):
            try:
                fn()
            except Exception as exc:
                log.warning("AcpServer._h_logout(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
        self._authenticated = False
        return {}

    # ============================================================ 鉴权门禁
    def _is_authenticated(self) -> bool:
        """是否允许访问受保护方法。未配置密钥时始终允许（向后兼容）。"""
        if self._auth_secret is None:
            return True
        return self._authenticated

    # ============================================================ notification handlers
    def _h_session_cancel(self, params: dict[str, Any]) -> None:
        sid = params.get("sessionId")
        acp = self._sessions.get(sid)  # type: ignore[arg-type]  # sid 缺失时返回 None
        if acp is not None:
            acp.cancel()
        # 同时放开该会话正在等 IDE 回执的权限/elicitation, 否则协程仍挂住
        if sid is not None:
            self._release_all_pending("cancelled", session_id=sid)

    def _h_cancel_request(self, params: dict[str, Any]) -> None:
        rid = params.get("requestId")
        fut = self._pending.pop(rid, None) if rid is not None else None
        self._pending_sessions.pop(rid, None)
        if fut is not None and not fut.done():
            fut.set_result({
                "jsonrpc": "2.0", "id": rid,
                "error": {"code": -32800, "message": "cancelled"},
            })

    # ============================================================ 内部工具
    @property
    def _request_handlers(self) -> dict[str, Callable[[dict[str, Any]], Any]]:
        return {
            INITIALIZE: self._h_initialize,
            SESSION_NEW: self._h_session_new,
            SESSION_LOAD: self._h_session_load,
            SESSION_RESUME: self._h_session_resume,
            SESSION_FORK: self._h_session_fork,
            SESSION_LIST: self._h_session_list,
            SESSION_CLOSE: self._h_session_close,
            SESSION_DELETE: self._h_session_delete,
            SESSION_SET_MODE: self._h_session_set_mode,
            SESSION_SET_MODEL: self._h_session_set_model,
            SESSION_PROMPT: self._h_session_prompt,
            AUTHENTICATE: self._h_authenticate,
            LOGOUT: self._h_logout,
        }

    @property
    def _notification_handlers(self) -> dict[str, Callable[[dict[str, Any]], None]]:
        return {
            SESSION_CANCEL: self._h_session_cancel,
            CANCEL_REQUEST_NOTIFICATION: self._h_cancel_request,
        }

    def _get_or_create_session(self, session_id: str) -> AcpSession:
        acp = self._sessions.get(session_id)
        if acp is None:
            acp = AcpSession(self, session_id, self._agent_provider)
            self._sessions[session_id] = acp
        return acp

    def _schedule_available_commands(self, acp: AcpSession) -> None:
        """响应 settle 后用 asyncio 延迟一拍再推 available_commands_update。

        避免客户端在注册 session 之前丢弃早期通知（Zed 行为；青小团侧延迟一拍
        广播 available_commands_update）。
        """
        loop = asyncio.get_event_loop()
        loop.call_soon(lambda: asyncio.ensure_future(acp.emit_available_commands_update()))

    async def _call_new_session(self, params: dict[str, Any]) -> str:
        fn = getattr(self._agent_provider, "new_session", None)
        if callable(fn):
            try:
                sid = fn(params)
                if isinstance(sid, str) and sid:
                    return sid
            except Exception as exc:
                log.warning("AcpServer._call_new_session(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
        return str(uuid.uuid4().hex)

    async def _call_void(self, name: str, *args: Any) -> None:
        fn = getattr(self._agent_provider, name, None)
        if callable(fn):
            try:
                fn(*args)
            except Exception as exc:  # noqa: BLE001 - void RPC 失败不中断主循环，但留痕
                self.log.warning("acp server: void RPC %s failed: %s", name, exc)

    def _next_req_id(self) -> int:
        self._req_id += 1
        return self._req_id

    async def _write(self, frame: dict[str, Any]) -> None:
        if self._writer is None:
            return
        s = json.dumps(frame, ensure_ascii=False) + "\n"
        w = self._writer
        if isinstance(w, asyncio.StreamWriter):
            w.write(s.encode("utf-8"))
            try:
                await w.drain()
            except Exception as exc:
                log.warning("AcpServer._write(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
        else:
            w.write(s)
            flush = getattr(w, "flush", None)
            if callable(flush):
                try:
                    flush()
                except Exception as exc:
                    log.warning("AcpServer._write(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)


# ============================================================ 流/重定向辅助
async def _iter_lines(reader: Any) -> Any:
    """统一产出逐行文本：asyncio.StreamReader 走 readline，同步文件走 executor。"""
    if isinstance(reader, asyncio.StreamReader):
        while True:
            line = await reader.readline()
            if not line:
                break
            yield line.decode("utf-8", "replace") if isinstance(line, bytes) else line
    else:
        loop = asyncio.get_event_loop()
        while True:
            line = await loop.run_in_executor(None, reader.readline)
            if line == "":
                break
            yield line


def _redirect_console_to_stderr() -> None:
    """stdout 是协议通道，任何 console.* 写会破坏 NDJSON 流 —— 全部重定向 stderr。"""
    # 必须接受 print 的所有关键字参数 (file/sep/end/flush),
    # 否则 print(x, file=sys.stdout) / print(..., flush=True) 会抛 TypeError。
    sink = lambda *a, **kw: sys.stderr.write(
        "".join(str(x) for x in a) + kw.get("end", "\n")
    )
    import builtins
    builtins.print = sink  # type: ignore[assignment]  # 仅覆盖本进程 print；logging 由调用方配置


# ============================================================ 顶层入口
async def run_acp_server_stdio(server: AcpServer) -> None:
    """以 stdin/stdout 运行一个 AcpServer。"""
    await server.serve_stdio()
