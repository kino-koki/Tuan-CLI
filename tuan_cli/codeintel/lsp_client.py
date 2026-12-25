"""零依赖 LSP client (B7 ``lsp`` 真补齐)。

此前 `ide/vscode` 只是编辑器扩展, 没有宿主侧 LSP client: 拿不到
documentSymbol / definition / publishDiagnostics, 自然也没有符号级导航与
实时类型错误。本模块用 stdlib 实现 stdio JSON-RPC (LSP 的 Content-Length
帧), 只做协议与请求编排:

- `encode_frame` / `decode_frames`: 纯函数帧编解码 (可独立测试);
- `LspClient`: initialize / initialized / documentSymbol / definition /
  publishDiagnostics 收集 / shutdown, 超时与失败闭合;
- 进程创建复用 `core.proc.popen_new_session` (受 child_guard 统一覆盖),
  **导入时不启动任何进程**; 可注入 `transport` 做协议级真跑测试。

设计纪律: 不解析/执行 LSP server 返回的内容, 只转结构化数据;
未 initialize 的请求一律拒绝; 坏帧 / 超时 / 进程退出收敛为可诊断状态,
不掀翻调用方。
"""
from __future__ import annotations

import json
import logging
import queue
import threading
import time
from typing import Any, Dict, List, Optional

log = logging.getLogger(__name__)

MAX_FRAME_BYTES = 8 * 1024 * 1024
DEFAULT_TIMEOUT = 5.0


def encode_frame(obj: Dict[str, Any]) -> bytes:
    """LSP Content-Length 帧编码 (纯函数)。"""
    body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    if len(body) > MAX_FRAME_BYTES:
        raise ValueError("LSP 帧超过大小上限")
    return b"Content-Length: " + str(len(body)).encode("ascii") + b"\r\n\r\n" + body


def decode_frames(buf: bytes) -> tuple[List[Dict[str, Any]], bytes]:
    """从字节缓冲解出完整帧, 返回 (消息列表, 剩余缓冲)。

    坏 Content-Length / 超大帧 / 非 JSON 一律跳过该帧并继续 (不抛),
    解析出的消息保证是 dict。
    """
    out: List[Dict[str, Any]] = []
    rest = bytes(buf or b"")
    while True:
        idx = rest.find(b"\r\n\r\n")
        if idx < 0:
            break
        head = rest[:idx].decode("ascii", "replace")
        length = None
        for line in head.split("\r\n"):
            if line.lower().startswith("content-length:"):
                try:
                    length = int(line.split(":", 1)[1].strip())
                except (ValueError, IndexError):
                    length = None
                break
        if length is None or length < 0 or length > MAX_FRAME_BYTES:
            # 坏头: 跳过其 body (未知长度), 从下一个合法 Content-Length 头继续,
            # 不让残留的垃圾字节把后面的合法帧一起吞掉。
            tail = rest[idx + 4:]
            nxt = tail.find(b"Content-Length: ")
            rest = tail[nxt:] if nxt >= 0 else b""
            continue
        start = idx + 4
        if len(rest) < start + length:
            break                      # 半包, 等下次
        body = rest[start:start + length]
        rest = rest[start + length:]
        try:
            msg = json.loads(body.decode("utf-8"))
            if isinstance(msg, dict):
                out.append(msg)
        except (ValueError, UnicodeError):
            continue
    return out, rest


class Transport:
    """可注入的 LSP 传输接口: send(obj) / recv(timeout) / close()。"""


class StdioTransport(Transport):
    """默认 stdio 传输; 读线程把帧放进有界队列, 不阻塞请求方。"""

    def __init__(self, command: List[str], workspace: str,
                 timeout: float = DEFAULT_TIMEOUT) -> None:
        from ..core.proc import popen_new_session
        self._proc = popen_new_session(
            command, cwd=workspace, stdin=-1, stdout=-1, stderr=-1)
        self._q: "queue.Queue[Optional[Dict[str, Any]]]" = queue.Queue(maxsize=256)
        self._buf = b""
        self._closed = False
        self._reader = threading.Thread(target=self._read_loop, daemon=True,
                                        name="tuan-lsp-reader")
        self._reader.start()

    def _read_loop(self) -> None:
        try:
            assert self._proc.stdout is not None
            while True:
                chunk = self._proc.stdout.read1(65536) if hasattr(
                    self._proc.stdout, "read1") else self._proc.stdout.read(65536)
                if not chunk:
                    break
                msgs, self._buf = decode_frames(self._buf + chunk)
                for m in msgs:
                    try:
                        self._q.put_nowait(m)
                    except queue.Full:
                        pass
        except (OSError, ValueError, AttributeError) as exc:
            log.debug("StdioTransport 读线程退出: %s", type(exc).__name__)
        finally:
            try:
                self._q.put_nowait(None)
            except queue.Full:
                pass

    def send(self, obj: Dict[str, Any]) -> None:
        if self._closed or self._proc.stdin is None:
            raise OSError("LSP transport 已关闭")
        self._proc.stdin.write(encode_frame(obj))
        self._proc.stdin.flush()

    def recv(self, timeout: float = DEFAULT_TIMEOUT) -> Optional[Dict[str, Any]]:
        try:
            return self._q.get(timeout=max(0.01, float(timeout)))
        except queue.Empty:
            return None

    def close(self) -> None:
        self._closed = True
        try:
            if self._proc.stdin:
                self._proc.stdin.close()
        except (OSError, ValueError):
            pass
        try:
            self._proc.terminate()
        except (OSError, ValueError):
            pass


class LspClient:
    """同步 LSP 请求编排; transport 可注入 (协议级真跑测试用)。"""

    def __init__(self, transport: Any = None, *,
                 timeout: float = DEFAULT_TIMEOUT,
                 workspace: str = "") -> None:
        self.transport = transport
        self.workspace = str(workspace or "")
        self.timeout = float(timeout)
        self._req_id = 0
        self._initialized = False
        self.notifications: List[Dict[str, Any]] = []
        self.failed = 0
        self.closed = False

    @property
    def available(self) -> bool:
        return self.transport is not None and not self.closed

    def _send(self, obj: Dict[str, Any]) -> None:
        if not self.available:
            raise OSError("LSP client 不可用 (未接 transport 或已关闭)")
        self.transport.send(obj)

    def _drain_notifications(self, msg: Dict[str, Any]) -> None:
        if "method" in msg and "id" not in msg:
            self.notifications.append(msg)
            if len(self.notifications) > 512:
                self.notifications = self.notifications[-256:]

    def request(self, method: str, params: Optional[Dict[str, Any]] = None,
                *, wait: bool = True) -> Optional[Dict[str, Any]]:
        """发一条请求并等对应 id 的响应; 期间的通知进 notifications。"""
        if not self.available or self.closed:
            return None
        self._req_id += 1
        rid = self._req_id
        try:
            self._send({"jsonrpc": "2.0", "id": rid, "method": method,
                        "params": params or {}})
            if not wait:
                return None
            deadline = time.time() + self.timeout
            while time.time() < deadline:
                msg = self.transport.recv(min(self.timeout, max(0.01, deadline - time.time())))
                if msg is None:
                    break
                self._drain_notifications(msg)
                if msg.get("id") == rid:
                    reply: dict[str, Any] | None = msg
                    return reply
        except (OSError, ValueError, TypeError, AttributeError, RuntimeError) as exc:
            self.failed += 1
            log.debug("LspClient.request(%s): 失败已收敛: %s", method,
                      type(exc).__name__)
        return None

    def initialize(self) -> Dict[str, Any]:
        """initialize + initialized; 失败如实返回 ok=False, 不假装可用。"""
        if not self.available:
            return {"ok": False, "status": "no_transport"}
        resp = self.request("initialize", {
            "processId": None, "rootUri": _path_to_uri(self.workspace),
            "capabilities": {"textDocument": {
                "documentSymbol": {"hierarchicalDocumentSymbolSupport": True},
                "definition": {"linkSupport": False},
                "publishDiagnostics": {"relatedInformation": True}}},
        })
        if resp is None or "error" in resp:
            return {"ok": False, "status": "initialize_failed"}
        self._send({"jsonrpc": "2.0", "method": "initialized", "params": {}})
        self._initialized = True
        return {"ok": True, "status": "initialized",
                "capabilities": (resp.get("result") or {}).get("capabilities", {})}

    def document_symbols(self, uri: str) -> List[Dict[str, Any]]:
        if not self._initialized:
            return []
        r = self.request("textDocument/documentSymbol",
                         {"textDocument": {"uri": uri}})
        res = (r or {}).get("result")
        return res if isinstance(res, list) else []

    def definition(self, uri: str, line: int, character: int) -> List[Dict[str, Any]]:
        if not self._initialized:
            return []
        r = self.request("textDocument/definition", {
            "textDocument": {"uri": uri},
            "position": {"line": int(line), "character": int(character)}})
        res = (r or {}).get("result")
        if res is None:
            return []
        return res if isinstance(res, list) else [res]

    def diagnostics(self, uri: str) -> List[Dict[str, Any]]:
        """收集已收到的 publishDiagnostics; 顺带读一次 transport 里的新通知。"""
        if self.available:
            for _ in range(8):
                try:
                    msg = self.transport.recv(0.01)
                except (OSError, ValueError, TypeError, AttributeError):
                    break
                if msg is None:
                    break
                self._drain_notifications(msg)
        out: List[Dict[str, Any]] = []
        for n in self.notifications:
            if n.get("method") == "textDocument/publishDiagnostics":
                p = n.get("params") or {}
                if p.get("uri") == uri and isinstance(p.get("diagnostics"), list):
                    out.extend(p["diagnostics"])
        return out

    def shutdown(self) -> None:
        if not self.available:
            return
        try:
            self.request("shutdown", wait=False)
            self._send({"jsonrpc": "2.0", "method": "exit", "params": {}})
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        try:
            self.transport.close()
        except (OSError, ValueError, AttributeError, TypeError):
            pass
        self._initialized = False
        self.closed = True

    def status(self) -> Dict[str, Any]:
        return {"available": self.available, "initialized": self._initialized,
                "workspace": self.workspace, "requests": self._req_id,
                "notifications": len(self.notifications), "failed": self.failed,
                "closed": self.closed, "network": False}


def _path_to_uri(path: str) -> str:
    from pathlib import Path
    if not path:
        return ""
    return Path(path).resolve().as_uri()


__all__ = ["LspClient", "StdioTransport", "Transport", "encode_frame",
           "decode_frames"]
