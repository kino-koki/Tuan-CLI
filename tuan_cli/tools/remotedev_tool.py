"""深度融入 - RemoteDev 远程开发工具 (Python 重写)。"""
from __future__ import annotations

import json
import logging

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

log = logging.getLogger(__name__)


class RemoteDevPlugin(Plugin):
    """CodeArts RemoteDev 远程开发插件。"""

    name = "deep_integration.remotedev"
    requires = ["tool_registry"]

    def activate(self, kernel: Kernel) -> None:
        registry = kernel.require("tool_registry")
        registry.register(Tool(
            name="remotedev_list",
            description="列出远程开发目标 (SSH 主机 / Docker 容器 / WSL 发行版)。",
            parameters={"type": "object", "properties": {}},
            handler=self._list, group="remotedev", read_only=True,
        ))
        registry.register(Tool(
            name="remotedev_connect",
            description=("连接远程开发目标。参数 type=ssh|container|wsl, "
                         "host/username/port (ssh), container_id (docker), distro_id (wsl)。"),
            parameters={"type": "object", "properties": {
                "type": string_prop("类型: ssh|container|wsl"),
                "host": string_prop("SSH 主机名/IP"),
                "username": string_prop("SSH 用户名"),
                "port": string_prop("SSH 端口 (默认22)"),
                "container_id": string_prop("Docker 容器 ID"),
                "distro_id": string_prop("WSL 发行版 ID"),
            }, "required": ["type"]},
            handler=self._connect, group="remotedev",
        ))
        registry.register(Tool(
            name="remotedev_run",
            description="在远程目标执行命令。参数同 connect + command/cwd。",
            parameters={"type": "object", "properties": {
                "type": string_prop("类型: ssh|container|wsl"),
                "host": string_prop("SSH 主机名/IP"),
                "username": string_prop("SSH 用户名"),
                "port": string_prop("SSH 端口 (默认22)"),
                "container_id": string_prop("Docker 容器 ID"),
                "distro_id": string_prop("WSL 发行版 ID"),
                "command": string_prop("要执行的命令"),
                "cwd": string_prop("远程工作目录 (可选)"),
            }, "required": ["type", "command"]},
            handler=self._run, group="remotedev",
        ))

    def _host(self, ctx: ToolContext, **kw):
        from ..integrations.remotedev import RemoteHost
        t = kw.get("type", "ssh")
        if t == "ssh":
            return RemoteHost(type="ssh", host=kw.get("host", ""),
                              username=kw.get("username", ""),
                              port=int(kw.get("port", 22) or 22))
        if t == "container":
            return RemoteHost(type="container", container_id=kw.get("container_id", ""))
        if t == "wsl":
            return RemoteHost(type="wsl", distro_id=kw.get("distro_id", ""))
        raise ValueError(f"未知类型: {t}")

    def _list(self, ctx: ToolContext, **kw) -> str:
        from ..integrations.remotedev import RemoteDev
        try:
            return json.dumps(RemoteDev().list_hosts(), ensure_ascii=False, indent=2)
        except Exception as e:  # noqa: BLE001
            return json.dumps({"error": f"{type(e).__name__}: {e}"}, ensure_ascii=False)

    def _connect(self, ctx: ToolContext, **kw) -> str:
        from ..integrations.remotedev import RemoteDev
        try:
            return RemoteDev().connect(self._host(ctx, **kw))
        except Exception as e:  # noqa: BLE001
            return json.dumps({"error": f"{type(e).__name__}: {e}"}, ensure_ascii=False)

    def _run(self, ctx: ToolContext, command: str = "", cwd: str = "", **kw) -> str:
        from ..integrations.remotedev import RemoteDev
        try:
            r = RemoteDev().run(self._host(ctx, **kw), command, cwd)
            return json.dumps(r, ensure_ascii=False)
        except Exception as e:  # noqa: BLE001
            return json.dumps({"error": f"{type(e).__name__}: {e}"}, ensure_ascii=False)


__all__ = ["RemoteDevPlugin"]
