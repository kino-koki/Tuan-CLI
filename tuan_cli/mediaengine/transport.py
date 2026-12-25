"""自研 WebSocket 长连接服务端 (RFC 6455, 纯 stdlib) + 引擎事件实时推送。

对标 ComfyUI ``/ws`` 的实时通信层, 但**实现完全自有**: 不连接外部引擎、
不监听 8188、不做桥接。握手按 RFC 6455 计算 Sec-WebSocket-Accept, 支持
文本帧 / ping-pong / close / 掩码客户端帧 / 分片长度 (7/16/64 bit)。

``MediaEngineWebSocketServer`` 订阅 MediaEngine 的事件流, 把
execution_start / executing / progress / executed / execution_cached /
execution_error / execution_interrupted / execution_success / status
实时广播给所有已连接客户端; 也可用 ``serve_once`` 做离线帧自检。
"""
from __future__ import annotations

import base64
import hashlib
import json
import socket
import struct
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Set

from .engine import ExecutionEvent, MediaEngine

_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def accept_key(key: str) -> str:
    """RFC 6455 Sec-WebSocket-Accept。"""
    return base64.b64encode(hashlib.sha1((key + _GUID).encode()).digest()).decode()


def encode_text_frame(payload: str) -> bytes:
    """服务端 -> 客户端文本帧 (不掩码)。"""
    data = payload.encode("utf-8")
    n = len(data)
    if n < 126:
        head = bytes((0x81, n))
    elif n < 65536:
        head = bytes((0x81, 126)) + struct.pack(">H", n)
    else:
        head = bytes((0x81, 127)) + struct.pack(">Q", n)
    return head + data


def encode_close_frame(code: int = 1000) -> bytes:
    return bytes((0x88, 2)) + struct.pack(">H", code)


def decode_client_frame(sock: socket.socket) -> Optional[Dict[str, Any]]:
    """读取并解析一个客户端帧 (必须掩码), 返回 {opcode, payload, fin}。"""
    b2 = _recv_exact(sock, 2)
    if b2 is None:
        return None
    b0, b1 = b2[0], b2[1]
    fin = bool(b0 & 0x80)
    opcode = b0 & 0x0F
    ln = b1 & 0x7F
    masked = bool(b1 & 0x80)
    if ln == 126:
        ext = _recv_exact(sock, 2)
        if ext is None: return None
        ln = struct.unpack(">H", ext)[0]
    elif ln == 127:
        ext = _recv_exact(sock, 8)
        if ext is None: return None
        ln = struct.unpack(">Q", ext)[0]
    mask = _recv_exact(sock, 4) if masked else None
    if masked and mask is None:
        return None
    data = _recv_exact(sock, ln) if ln else b""
    if data is None:
        return None
    if masked and mask:
        data = bytes(v ^ mask[i % 4] for i, v in enumerate(data))
    return {"opcode": opcode, "payload": data, "fin": fin}


def _recv_exact(sock: socket.socket, n: int) -> Optional[bytes]:
    out = bytearray()
    while len(out) < n:
        try:
            chunk = sock.recv(n - len(out))
        except OSError:
            return None
        if not chunk:
            return None
        out.extend(chunk)
    return bytes(out)


class MediaEngineWebSocketServer:
    """把 MediaEngine 事件实时推给 WS 客户端 (后台线程, 可停止)。"""
    def __init__(self, engine: MediaEngine, *, host: str = "127.0.0.1",
                 port: int = 0) -> None:
        self.engine = engine
        self.host, self.requested_port = host, port
        self._srv: Optional[socket.socket] = None
        self._thread: Optional[threading.Thread] = None
        self._clients: Set[socket.socket] = set()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._unsubscribe: Optional[Callable[[], None]] = None
        self.frames_sent = 0
        self.connections = 0
        self.port = 0

    # -- 生命周期 --
    def start(self) -> int:
        if self._srv is not None:
            return self.port
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((self.host, self.requested_port))
        srv.listen(16)
        srv.settimeout(0.4)
        # v71: getsockname() 元组元素在 typeshed 中是 Any, 显式收窄成 int。
        self.port = int(srv.getsockname()[1])
        self._srv = srv
        self._unsubscribe = self.engine.subscribe(self._broadcast)
        self._thread = threading.Thread(target=self._loop, name="mediaengine-ws",
                                        daemon=True)
        self._thread.start()
        return self.port

    def stop(self) -> None:
        self._stop.set()
        if self._unsubscribe:
            self._unsubscribe()
            self._unsubscribe = None
        if self._srv:
            try: self._srv.close()
            except OSError: pass
            self._srv = None
        with self._lock:
            clients = list(self._clients)
            self._clients.clear()
        for c in clients:
            try: c.sendall(encode_close_frame(1001)); c.close()
            except OSError: pass
        if self._thread:
            self._thread.join(timeout=2)
            self._thread = None

    def __enter__(self) -> "MediaEngineWebSocketServer":
        self.start(); return self

    def __exit__(self, *a: Any) -> None:
        self.stop()

    # -- 内部 --
    def _loop(self) -> None:
        while not self._stop.is_set() and self._srv:
            try:
                conn, _ = self._srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with self._lock:
                self._clients.add(conn)
                self.connections += 1
            threading.Thread(target=self._client, args=(conn,),
                             name="mediaengine-ws-client", daemon=True).start()

    def _client(self, conn: socket.socket) -> None:
        try:
            conn.settimeout(1.0)
            req = b""
            while b"\r\n\r\n" not in req and len(req) < 16384:
                chunk = conn.recv(4096)
                if not chunk: return
                req += chunk
            lines = req.decode("latin-1").split("\r\n")
            if not lines or "/ws" not in lines[0]:
                conn.sendall(b"HTTP/1.1 404 Not Found\r\n\r\n"); return
            headers = {}
            for ln in lines[1:]:
                if ":" in ln:
                    k, v = ln.split(":", 1); headers[k.strip().lower()] = v.strip()
            key = headers.get("sec-websocket-key", "")
            if not key or headers.get("upgrade", "").lower() != "websocket":
                conn.sendall(b"HTTP/1.1 400 Bad Request\r\n\r\n"); return
            resp = ("HTTP/1.1 101 Switching Protocols\r\n"
                    "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                    "Sec-WebSocket-Accept: " + accept_key(key) + "\r\n\r\n")
            conn.sendall(resp.encode("latin-1"))
            # 连接即推当前状态
            self._send(conn, {"type": "status", "data": self.engine.queue_status(),
                              "timestamp": time.time()})
            while not self._stop.is_set():
                try:
                    fr = decode_client_frame(conn)
                except (socket.timeout, OSError):
                    continue
                if fr is None:
                    break
                if fr["opcode"] == 8:
                    try: conn.sendall(encode_close_frame(1000))
                    except OSError: pass
                    break
                if fr["opcode"] == 9:   # ping -> pong
                    try: conn.sendall(bytes((0x8A, len(fr["payload"]))) + fr["payload"])
                    except OSError: break
                elif fr["opcode"] == 1:
                    try:
                        msg = json.loads(fr["payload"].decode("utf-8"))
                        if isinstance(msg, dict) and msg.get("op") == "interrupt":
                            self.engine.interrupt(msg.get("prompt_id"))
                    except (ValueError, UnicodeDecodeError):
                        pass
        finally:
            with self._lock:
                self._clients.discard(conn)
            try: conn.close()
            except OSError: pass

    def _send(self, conn: socket.socket, obj: Dict[str, Any]) -> bool:
        try:
            conn.sendall(encode_text_frame(json.dumps(obj, ensure_ascii=False,
                                                      default=str)))
            with self._lock:
                self.frames_sent += 1
            return True
        except OSError:
            return False

    def _broadcast(self, ev: ExecutionEvent) -> None:
        d = dict(ev.data)
        d["prompt_id"] = ev.prompt_id
        if ev.node_id is not None: d["node"] = ev.node_id
        if ev.node_type is not None: d["node_type"] = ev.node_type
        frame = {"type": ev.event, "data": d, "timestamp": ev.timestamp}
        with self._lock:
            clients = list(self._clients)
        dead: List[socket.socket] = []
        for c in clients:
            if not self._send(c, frame):
                dead.append(c)
        if dead:
            with self._lock:
                for c in dead: self._clients.discard(c)

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            return {"host": self.host, "port": self.port, "clients": len(self._clients),
                    "connections": self.connections, "frames_sent": self.frames_sent,
                    "running": self._srv is not None}
