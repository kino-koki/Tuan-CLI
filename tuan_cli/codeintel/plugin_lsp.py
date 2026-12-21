"""插件声明的 LSP server 接线 (B7 ``plugin_lsp`` 真补齐)。

CC 插件可在清单里声明 LSP server, 由宿主拉起并共享给代码智能层。Tuan 的
``PluginManifest`` 已有 ``metadata`` 任意字典, 本模块读
``metadata.lsp`` (不改数据类签名、不动 API 冻结候选面), 把它变成
``LspSpec`` 并构造 LspClient:

- ``command``: str (shlex 拆成 argv, **绝不经过 shell**) 或 argv 数组;
- ``languages``: 可选语言 id 列表 (用于按需拉起);
- ``initializationOptions``: 透传 (只做结构化校验, 不执行)。

纪律: 只读清单、只构造 spec; **导入/校验阶段不启动任何进程**,
``build_client()`` 才显式拉起 (并复用 core.proc 的受覆盖子进程出口);
坏声明/越界命令一律拒绝并留结构化原因, 不静默忽略。
"""
from __future__ import annotations

import json
import logging
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

log = logging.getLogger(__name__)

MAX_ARGV = 16
MAX_ARGV_ITEM = 512


@dataclass
class LspSpec:
    plugin: str
    command: List[str] = field(default_factory=list)
    languages: List[str] = field(default_factory=list)
    initialization_options: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {"plugin": self.plugin, "command": list(self.command),
                "languages": list(self.languages),
                "initializationOptions": dict(self.initialization_options)}


def lsp_spec_from_manifest(data: Dict[str, Any], *, plugin: str = "") -> Dict[str, Any]:
    """从 plugin.json/toml 解析结构 (metadata.lsp); 返回 (ok, spec, reason)。"""
    if not isinstance(data, dict):
        return {"ok": False, "spec": None, "reason": "manifest 不是对象"}
    meta = data.get("metadata") or {}
    if not isinstance(meta, dict):
        meta = {}
    raw = meta.get("lsp")
    if raw is None:
        return {"ok": False, "spec": None, "reason": "未声明 metadata.lsp"}
    if isinstance(raw, str):
        raw = {"command": raw}
    if not isinstance(raw, dict):
        return {"ok": False, "spec": None, "reason": "metadata.lsp 不是对象"}
    cmd = raw.get("command")
    if isinstance(cmd, str):
        try:
            argv = shlex.split(cmd)
        except ValueError as exc:
            return {"ok": False, "spec": None, "reason": "command 不可解析: " + str(exc)}
    elif isinstance(cmd, list):
        argv = [str(x) for x in cmd]
    else:
        return {"ok": False, "spec": None, "reason": "command 需为字符串或 argv 数组"}
    if not argv or len(argv) > MAX_ARGV:
        return {"ok": False, "spec": None, "reason": "command 为空或 argv 过长"}
    if any(not x or len(x) > MAX_ARGV_ITEM or "\x00" in x for x in argv):
        return {"ok": False, "spec": None, "reason": "argv 含非法项"}
    langs = raw.get("languages") or []
    if not isinstance(langs, list):
        langs = []
    opts = raw.get("initializationOptions") or {}
    if not isinstance(opts, dict):
        opts = {}
    spec = LspSpec(plugin=str(plugin or data.get("name") or ""),
                   command=argv,
                   languages=[str(x) for x in langs][:32],
                   initialization_options=opts)
    return {"ok": True, "spec": spec, "reason": "ok"}


def list_plugin_lsp(plugins_dir: Path) -> List[Dict[str, Any]]:
    """扫描已安装插件的 LSP 声明; 坏清单只跳过并留痕, 不掀翻扫描。"""
    out: List[Dict[str, Any]] = []
    root = Path(plugins_dir)
    if not root.is_dir():
        return out
    for mf in sorted(root.glob("*/plugin.json")):
        try:
            data = json.loads(mf.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError, UnicodeError) as exc:
            log.debug("list_plugin_lsp: 坏清单跳过 %s: %s", mf.name,
                      type(exc).__name__)
            continue
        r = lsp_spec_from_manifest(data, plugin=mf.parent.name)
        if r["ok"]:
            out.append({"path": str(mf), "spec": r["spec"].to_dict(),
                        "status": "declared"})
        else:
            out.append({"path": str(mf), "spec": None, "status": r["reason"]})
    return out


def build_client(spec: LspSpec, *, workspace: str,
                 timeout: float = 5.0) -> Dict[str, Any]:
    """显式拉起一个插件声明的 LSP server; 失败收敛为结构化状态。"""
    from .lsp_client import LspClient, StdioTransport
    if not isinstance(spec, LspSpec) or not spec.command:
        return {"ok": False, "status": "bad_spec", "client": None}
    try:
        tr = StdioTransport(spec.command, workspace, timeout=timeout)
    except (OSError, ValueError, TypeError, AttributeError, RuntimeError) as exc:
        return {"ok": False, "status": "spawn_failed", "client": None,
                "reason": type(exc).__name__}
    client = LspClient(tr, timeout=timeout, workspace=workspace)
    init = client.initialize()
    if not init.get("ok"):
        client.shutdown()
        return {"ok": False, "status": "initialize_failed", "client": None}
    return {"ok": True, "status": "running", "client": client,
            "spec": spec.to_dict(), "capabilities": init.get("capabilities", {})}


__all__ = ["LspSpec", "lsp_spec_from_manifest", "list_plugin_lsp",
           "build_client"]
