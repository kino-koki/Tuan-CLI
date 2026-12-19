"""深度融入 - CodeArts RemoteDev 远程开发连接器 (Python 重写)。

能力参考: F:\\CodeArts Agent\\resources\\app\\extensions\\remotedev-codearts-agent
  types\\remotedev.d.ts (RemoteDevAPI: connect/list/listProxyServers) 与
  out\\extension.js。RemoteHost = SSH | Docker Container | WSL distro。

本模块实现真实远程连接器：
  - SSH   : OpenSSH 客户端 (ssh.exe), ~/.ssh/config 主机发现;
  - Docker: docker exec, docker ps 容器发现;
  - WSL   : wsl -d <distro>, wsl -l -q 发行版发现。
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

log = logging.getLogger(__name__)

SSH_CONFIG = Path.home() / ".ssh" / "config"


def _decode(b: bytes) -> str:
    """稳健解码子进程字节输出 (Windows 可能为 GBK/UTF-16)。"""
    if not b:
        return ""
    for enc in ("utf-8", "utf-16", "gbk"):
        try:
            return b.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return b.decode("utf-8", errors="replace")


@dataclass
class RemoteHost:
    type: str  # ssh | container | wsl
    host: str = ""
    username: str = ""
    port: int = 22
    name: str = ""
    auth_method: str = "Password"
    private_key_path: str = ""
    container_id: str = ""
    distro_id: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {k: v for k, v in self.__dict__.items() if v not in ("", None)}

    def authority(self) -> str:
        if self.type == "ssh":
            u = f"{self.username}@" if self.username else ""
            return f"{u}{self.host}:{self.port}"
        if self.type == "container":
            return self.container_id or self.name
        return self.distro_id or self.name


class RemoteDev:
    """远程开发连接器 (SSH / Docker / WSL)。"""

    def __init__(self, ssh_config: Path = SSH_CONFIG, timeout: float = 15.0) -> None:
        self.ssh_config = ssh_config
        self.timeout = timeout
        self._current: Optional[RemoteHost] = None

    # ---------- 发现 ----------

    def list_hosts(self) -> List[Dict[str, Any]]:
        hosts: List[RemoteHost] = []
        hosts.extend(self._ssh_hosts())
        hosts.extend(self._docker_hosts())
        hosts.extend(self._wsl_hosts())
        return [h.to_dict() for h in hosts]

    def _ssh_hosts(self) -> List[RemoteHost]:
        hosts: List[RemoteHost] = []
        if not self.ssh_config.exists():
            return hosts
        text = self.ssh_config.read_text(encoding="utf-8", errors="replace")
        current: Dict[str, str] = {}
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split(None, 1)
            if len(parts) < 2:
                continue
            key, val = parts[0].lower(), parts[1].strip()
            if key == "host":
                if current:
                    hosts.append(self._host_from(current))
                current = {"host": val}
            else:
                current[key] = val
        if current:
            hosts.append(self._host_from(current))
        return [h for h in hosts if h.host]

    def _host_from(self, d: Dict[str, str]) -> RemoteHost:
        hname = d.get("host", "")
        if hname.startswith("!"):
            return RemoteHost(type="ssh", name=hname)
        user = d.get("user", "")
        port = d.get("port", "22")
        return RemoteHost(
            type="ssh", name=hname, host=d.get("hostname", hname),
            username=user, port=int(port) if port.isdigit() else 22,
            private_key_path=d.get("identityfile", ""),
            auth_method="KeyBased" if d.get("identityfile") else "Password",
        )

    def _docker_hosts(self) -> List[RemoteHost]:
        if shutil.which("docker") is None:
            return []
        try:
            out = subprocess.run(["docker", "ps", "--format", "{{.ID}} {{.Names}}"],
                                 capture_output=True, text=True, timeout=self.timeout).stdout
        except Exception:  # noqa: BLE001
            return []
        return [RemoteHost(type="container", container_id=cid, name=name)
                for cid, name in (line.split(None, 1) for line in out.splitlines()
                                  if line.strip())]

    def _wsl_hosts(self) -> List[RemoteHost]:
        if shutil.which("wsl") is None:
            return []
        try:
            r = subprocess.run(["wsl", "-l", "-q"], capture_output=True, timeout=self.timeout)
            out = _decode(r.stdout)
        except Exception:  # noqa: BLE001
            return []
        out = _decode(r.stdout)
        distros = []
        for d in out.splitlines():
            name = d.strip()
            # 真实发行版是短 ASCII 名 (Ubuntu/Debian)，排除帮助文本 (含 CJK/标点/长串)
            if not name or name.startswith("-") or len(name) > 40:
                continue
            if " " in name or "--" in name:
                continue
            if any(ord(c) > 127 for c in name):
                continue
            distros.append(RemoteHost(type="wsl", distro_id=name, name=name))
        return distros

    # ---------- 连接 / 执行 ----------

    def connect(self, host: RemoteHost) -> str:
        self._current = host
        if host.type == "ssh":
            r = self._exec(host, ["true"])
            if r["returncode"] != 0:
                raise RuntimeError(f"SSH 连接失败: {r['stderr']}")
            return f"connected ssh {host.authority()}"
        if host.type == "container":
            return f"connected container {host.container_id}"
        if host.type == "wsl":
            r = self._exec(host, ["echo", "ok"])
            if r["returncode"] != 0:
                raise RuntimeError(f"WSL 连接失败: {r['stderr']}")
            return f"connected wsl {host.distro_id}"
        raise ValueError(f"未知远程类型: {host.type}")

    def run(self, host: RemoteHost, command: str, cwd: str = "") -> Dict[str, Any]:
        return self._exec(host, ["bash", "-lc", f"cd {cwd} && {command}" if cwd else command])

    def _exec(self, host: RemoteHost, args: List[str]) -> Dict[str, Any]:
        if host.type == "ssh":
            cmd = ["ssh", "-o", "BatchMode=yes", "-o", f"ConnectTimeout={int(self.timeout)}",
                   "-p", str(host.port)]
            if host.private_key_path:
                cmd += ["-i", host.private_key_path]
            cmd.append(f"{host.username}@{host.host}")
            cmd += args
        elif host.type == "container":
            cmd = ["docker", "exec", host.container_id] + args
        elif host.type == "wsl":
            cmd = ["wsl", "-d", host.distro_id, "--"] + args
        else:
            raise ValueError(f"未知远程类型: {host.type}")
        try:
            r = subprocess.run(cmd, capture_output=True, timeout=max(self.timeout, 30))
            return {"returncode": r.returncode, "stdout": _decode(r.stdout),
                    "stderr": _decode(r.stderr)}
        except subprocess.TimeoutExpired:
            return {"returncode": -1, "stdout": "", "stderr": "timeout"}
        except FileNotFoundError:
            return {"returncode": -1, "stdout": "", "stderr": f"找不到命令: {cmd[0]}"}


__all__ = ["RemoteDev", "RemoteHost"]
