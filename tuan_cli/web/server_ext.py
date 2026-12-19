"""Web 服务的 **MCP / Skills 扩展管理** 能力 (从 ``server.py`` 拆出的 mixin)。

只承载 MCP server 热插拔 (``mcp_*``) 与技能管理 (``skills_*`` / ``skill_*``)
相关方法: ``_ExtMixin`` 由 ``WebServer`` 继承, 依赖宿主提供的 ``self.kernel``
属性 (mixin 本身不实现 ``__init__``)。

设计口径与原实现完全一致:
- 拿不到 kernel / skill_manager 时一律 **fail-closed** (返回 ``[]`` 或
  ``{"ok": False, ...}``), 不抛异常打断请求循环;
- ``mcp_toggle`` 是 ``mcp_connect`` 的底层 (connect = toggle(name, True))。
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)


class _ExtMixin:
    """MCP 热插拔 + Skills 管理的方法集合。"""

    # 由宿主 WebServer 提供的属性 (注解仅供类型检查, 不产生运行期字段)
    kernel: Any

    def mcp_status(self) -> list[dict[str, Any]]:
        """已接入的 MCP server 状态。"""
        out: list[dict[str, Any]] = []
        try:
            clients = self.kernel.get("mcp_clients") if self.kernel is not None else None
            if isinstance(clients, dict):
                for name, c in clients.items():
                    tools: list[str] = []
                    try:
                        tl = getattr(c, "tools", None)
                        if isinstance(tl, (list, tuple)):
                            tools = [getattr(t, "name", str(t)) for t in tl][:40]
                    except Exception as exc:  # noqa: BLE001
                        log.warning("WebServer.mcp_status(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
                    out.append({"name": str(name), "connected": True,
                                "tool_count": len(tools), "tools": tools})
            elif clients:
                out.append({"name": "mcp_clients", "connected": True, "tool_count": 0, "tools": []})
        except Exception as exc:  # noqa: BLE001
            log.warning("WebServer.mcp_status(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
        return out

    def mcp_toggle(self, name: str, enabled: bool) -> dict[str, Any]:
        """热插拔某个 MCP server —— 断开/重连。"""
        try:
            clients = self.kernel.get("mcp_clients") if self.kernel is not None else None
            if clients is None or name not in clients:
                return {"ok": False, "error": f"MCP server not found: {name}"}
            c = clients[name]
            if enabled:
                connect = getattr(c, "connect", None)
                if callable(connect):
                    connect()
            else:
                disconnect = getattr(c, "disconnect", None)
                if callable(disconnect):
                    disconnect()
            return {"ok": True, "name": name, "enabled": enabled}
        except Exception as exc:  # noqa: BLE001
            log.debug("WebServer.mcp_toggle(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            return {"ok": False, "error": str(exc)}

    def mcp_connect(self, name: str) -> dict[str, Any]:
        return self.mcp_toggle(name, True)

    # ---------------- Skills 管理 ----------------
    def skills_list(self) -> list[dict[str, Any]]:
        """列出所有已安装技能 (含用户级 + 内置仓库 + 工作区本地)。"""
        try:
            sm = self.kernel.require("skill_manager") if self.kernel is not None else None
            if sm is None:
                return []
            skills = sm.list_all()
            return [
                {
                    "name": s.name,
                    "slug": getattr(s, "slug", s.name.lower().replace(" ", "-")),
                    "description": s.description,
                    "origin": getattr(s, "origin", "user"),
                    "use_count": getattr(s, "use_count", 0),
                    "updated_at": getattr(s, "updated_at", None),
                    "body_preview": (s.body or "")[:300],
                }
                for s in skills
            ]
        except Exception as exc:  # noqa: BLE001
            log.debug("WebServer.skills_list(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            return []

    def skill_save(self, name: str, description: str, body: str) -> dict[str, Any]:
        if not name or not body:
            return {"ok": False, "error": "name 和 body 必填"}
        try:
            sm = self.kernel.require("skill_manager")
            sk = sm.save(name, description, body)
            return {"ok": True, "name": sk.name, "slug": getattr(sk, "slug", name)}
        except Exception as exc:  # noqa: BLE001
            log.debug("WebServer.skill_save(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            return {"ok": False, "error": str(exc)}

    def skill_delete(self, name: str) -> dict[str, Any]:
        try:
            sm = self.kernel.require("skill_manager")
            slug = sm.slugify(name) if hasattr(sm, "slugify") else name.lower().replace(" ", "-")
            f = Path(sm.dir) / f"{slug}.md" if hasattr(sm, "dir") else None
            if f is None or not f.exists():
                return {"ok": False, "error": f"skill 不存在: {name}"}
            f.unlink()
            return {"ok": True, "name": name}
        except Exception as exc:  # noqa: BLE001
            log.debug("WebServer.skill_delete(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            return {"ok": False, "error": str(exc)}

    def skill_search(self, query: str, limit: int) -> list[dict[str, Any]]:
        try:
            sm = self.kernel.require("skill_manager")
            results = sm.search(query, limit=max(1, min(limit, 20))) if hasattr(sm, "search") else []
            return [{"name": s.name, "description": s.description} for s in results]
        except Exception as exc:  # noqa: BLE001
            log.debug("WebServer.skill_search(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            return []

    def skill_read(self, name: str) -> dict[str, Any]:
        try:
            sm = self.kernel.require("skill_manager")
            sk = sm.load(name)
            if sk is None:
                return {"ok": False, "error": f"skill 不存在: {name}"}
            return {"ok": True, "name": sk.name, "description": sk.description, "body": sk.body,
                    "use_count": getattr(sk, "use_count", 0), "origin": getattr(sk, "origin", "user")}
        except Exception as exc:  # noqa: BLE001
            log.debug("WebServer.skill_read(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            return {"ok": False, "error": str(exc)}
