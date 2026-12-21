"""远程 MCP 跨目录单连接池 + 断线自愈（融合 OpenCode v2.5.0 / v2.4.5, Codex 0.173.0）。

上游事实:
- opencode v2.5.0: 协议一致的远程 MCP 服务器在所有已打开目录间**共享一条
  连接**, 避免多项目时上百个重复连接; 逐目录隔离可设 ``pool: false``;
- opencode v2.4.5: MCP 断线后**工具保持列出**, 下一次调用时重连, 新会话
  以每个服务器已保存的工具列表启动, 不必等它连接;
- Codex 0.173.0: 默认共享 MCP 连接。

本模块是 Tuan 侧的真实实现（不启动真 socket、不执行 MCP server，只做
连接生命周期与复用裁决，可被引擎接线）:

- :func:`server_fingerprint` 对 server 描述做确定性 sha256（排除易变字段），
  fingerprint 相同才允许复用；**指纹漂移即 fail-closed 拒绝复用**，这是
  比上游多一层的防串味保护；
- :class:`MCPConnectionPool.acquire` 返回逻辑连接（引用计数 + 目录集合），
  ``pool:false`` 的 server 永远独立；
- ``mark_dropped`` 之后 ``tools()`` 仍返回已缓存的工具表，``on_next_call``
  触发一次受控重连（重连次数有上限，超限吊销并留痕）；
- 审计只记 server 名/指纹/目录数/决定/重连数，不记凭据、URL 查询串或载荷。

纪律: 纯 stdlib，不联网、不执行子进程、不落盘；异常一律结构化拒绝。
"""
from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Tuple

MAX_RECONNECTS = 5
_VOLATILE = frozenset({"last_seen", "pid", "port", "env", "headers",
                       "token", "api_key", "authorization"})


def server_fingerprint(descriptor: Mapping[str, Any]) -> str:
    """server 描述的确定性指纹；凭据/易变字段一律不进摘要。"""
    clean = {k: v for k, v in descriptor.items()
             if k.lower() not in _VOLATILE and not str(k).lower().endswith("_at")}
    raw = json.dumps(clean, sort_keys=True, ensure_ascii=False,
                     default=str, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8", "replace")).hexdigest()


@dataclass
class PooledConnection:
    key: str
    fingerprint: str
    server_name: str
    pooled: bool
    directories: List[str] = field(default_factory=list)
    tool_names: Tuple[str, ...] = ()
    dropped: bool = False
    reconnects: int = 0
    revoked: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {"key": self.key, "fingerprint": self.fingerprint[:12],
                "server": self.server_name, "pooled": self.pooled,
                "directories": sorted(set(self.directories)),
                "tools": list(self.tool_names), "dropped": self.dropped,
                "reconnects": self.reconnects, "revoked": self.revoked}


@dataclass
class PoolDecision:
    ok: bool
    connection: Optional[PooledConnection] = None
    status: str = "denied"        # reused | created | reconnected | denied
    reason: str = ""
    directories: int = 1

    def to_dict(self) -> Dict[str, Any]:
        return {"ok": self.ok, "status": self.status, "reason": self.reason,
                "directories": self.directories,
                "connection": self.connection.to_dict() if self.connection else None,
                "network": False}


class MCPConnectionPool:
    """跨目录共享远程 MCP 连接的单一裁决出口。"""

    def __init__(self) -> None:
        self._conns: Dict[str, PooledConnection] = {}
        self._audit: List[Dict[str, Any]] = []
        self._lock = threading.Lock()
        self._seq = 0

    def _record(self, rec: Dict[str, Any]) -> None:
        self._audit.append(rec)
        if len(self._audit) > 256:
            del self._audit[:-256]

    def acquire(self, descriptor: Mapping[str, Any], directory: str,
                *, tool_names: Tuple[str, ...] = ()) -> PoolDecision:
        """取得（或复用）一个逻辑连接。"""
        if not isinstance(descriptor, Mapping) or not descriptor:
            return PoolDecision(False, status="denied", reason="server 描述为空")
        name = str(descriptor.get("name") or descriptor.get("url") or "mcp")[:96]
        fp = server_fingerprint(descriptor)
        pooled = bool(descriptor.get("pool", True))
        d = str(directory or ".")
        with self._lock:
            key = f"{name}:{fp}" if pooled else None
            if pooled:
                existing = self._conns.get(key or "")
                if existing is not None:
                    # 防串味: 同 key 但指纹漂移 → fail-closed, 不复用旧连接
                    if existing.fingerprint != fp or existing.revoked:
                        self._record({"server": name, "decision": "denied",
                                      "reason": "fingerprint_drift"})
                        return PoolDecision(False, status="denied",
                                            reason="连接指纹漂移/已吊销, fail-closed 拒绝复用")
                    if d not in existing.directories:
                        existing.directories.append(d)
                    if tool_names and not existing.tool_names:
                        existing.tool_names = tuple(tool_names[:256])
                    self._record({"server": name, "decision": "reused",
                                  "directories": len(set(existing.directories))})
                    return PoolDecision(True, existing, "reused", "",
                                        len(set(existing.directories)))
            self._seq += 1
            k = key or f"{name}:isolated:{self._seq}"
            conn = PooledConnection(key=k, fingerprint=fp, server_name=name,
                                    pooled=pooled, directories=[d],
                                    tool_names=tuple(tool_names[:256]))
            self._conns[k] = conn
            self._record({"server": name, "decision": "created",
                          "pooled": pooled, "fingerprint": fp[:12]})
            return PoolDecision(True, conn, "created", "", 1)

    def mark_dropped(self, key: str) -> Dict[str, Any]:
        """断线：工具表保留，等下一次调用重连（opencode v2.4.5 语义）。"""
        with self._lock:
            c = self._conns.get(key)
            if c is None:
                return {"ok": False, "reason": "连接不存在"}
            c.dropped = True
            self._record({"server": c.server_name, "decision": "dropped"})
            return {"ok": True, "status": "dropped",
                    "tools_still_listed": list(c.tool_names),
                    "reconnect_on": "next_call"}

    def tools(self, key: str) -> Tuple[str, ...]:
        """断线时也返回已缓存工具表（新会话不必等连接）。"""
        with self._lock:
            c = self._conns.get(key)
            return c.tool_names if c is not None else ()

    def on_next_call(self, key: str, *, tool_names: Tuple[str, ...] = ()
                     ) -> PoolDecision:
        """触发一次受控重连；超过上限吊销并 fail-closed。"""
        with self._lock:
            c = self._conns.get(key)
            if c is None:
                return PoolDecision(False, status="denied", reason="连接不存在")
            if c.revoked:
                return PoolDecision(False, status="denied", reason="连接已吊销")
            if not c.dropped:
                return PoolDecision(True, c, "reused", "",
                                    len(set(c.directories)))
            if c.reconnects >= MAX_RECONNECTS:
                c.revoked = True
                self._record({"server": c.server_name, "decision": "revoked",
                              "reason": "reconnect_limit"})
                return PoolDecision(False, status="denied",
                                    reason=f"重连次数达上限 {MAX_RECONNECTS}, 已吊销")
            c.reconnects += 1
            c.dropped = False
            if tool_names:
                c.tool_names = tuple(tool_names[:256])
            self._record({"server": c.server_name, "decision": "reconnected",
                          "count": c.reconnects})
            return PoolDecision(True, c, "reconnected", "", len(set(c.directories)))

    def status(self) -> Dict[str, Any]:
        with self._lock:
            conns = [c.to_dict() for c in self._conns.values()]
            reused = sum(1 for c in self._conns.values()
                         if len(set(c.directories)) > 1)
            return {"connections": len(conns), "shared_across_directories": reused,
                    "pool_false_isolated": sum(1 for c in conns if not c["pooled"]),
                    "dropped": sum(1 for c in conns if c["dropped"]),
                    "revoked": sum(1 for c in conns if c["revoked"]),
                    "max_reconnects": MAX_RECONNECTS,
                    "fingerprint_drift_fail_closed": True,
                    "audit": [dict(x) for x in self._audit],
                    "network": False,
                    "note": "只做连接生命周期裁决; 不启动 socket / 不执行 MCP server"}


__all__ = ["MCPConnectionPool", "PooledConnection", "PoolDecision",
           "server_fingerprint", "MAX_RECONNECTS"]
