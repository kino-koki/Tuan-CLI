"""深度融入 - ZCode 原生 Windows CUA 助手检测工具 (Python 重写)。

能力参考: G:\\ZCODE\\resources\\tools\\cua-helper\\runtime-manifest.json
  (@zcode/zcode-cua v0.6.5, platform win32, arch x64, electron 44.7.0):
      entry = dist/windows-helper.js  (1.35MB, Node 服务)
      addon = build/Release/ax_native.node  (原生 Windows 采集/输入加速)

ZCode 用它做 computer-use 的原生 Windows 后端 (屏幕采集 / 输入注入, 经
ax_native.node 加速)。tuan 的 computer_use.py 是通用 Python 实现, 本工具
检测该原生助手是否可用, 并报告其版本/平台/条目与 addon 存在性, 供 Agent
决定是否走原生加速后端。
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

log = logging.getLogger(__name__)

# ZCode 安装内 cua-helper 根目录 (含 runtime-manifest.json); 可用环境变量覆盖。
_DEFAULT_CUA_ROOT = Path(r"G:\ZCODE\resources\tools\cua-helper")


def _cua_root() -> Optional[Path]:
    """定位 ZCode cua-helper 根目录 (环境变量优先, 再探测默认路径)。"""
    import os
    env = os.environ.get("TUAN_ZCODE_CUA_HELPER")
    if env:
        p = Path(env).expanduser()
        if p.exists():
            return p
    if _DEFAULT_CUA_ROOT.exists():
        return _DEFAULT_CUA_ROOT
    return None


def zcode_cua_status(ctx: ToolContext, verbose: bool = True) -> str:
    """报告 ZCode 原生 Windows CUA 助手 (参考 runtime-manifest) 可用状态。"""
    root = _cua_root()
    if root is None:
        return json.dumps({"available": False, "reason": "cua-helper 目录未找到"},
                          ensure_ascii=False, indent=2 if verbose else None)
    manifest_path = root / "runtime-manifest.json"
    report: dict[str, Any] = {"root": str(root), "available": False}
    if not manifest_path.exists():
        report["reason"] = "runtime-manifest.json 不存在"
        return json.dumps(report, ensure_ascii=False, indent=2 if verbose else None)
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        report["reason"] = f"manifest 解析失败: {exc}"
        return json.dumps(report, ensure_ascii=False, indent=2 if verbose else None)

    report["package"] = manifest.get("packageName")
    report["version"] = manifest.get("packageVersion")
    report["platform"] = manifest.get("platform")
    report["arch"] = manifest.get("arch")
    report["electron"] = manifest.get("electronVersion")
    entry = manifest.get("entry")
    addon = manifest.get("addon")
    report["entry"] = str(root / entry) if entry else None
    report["addon"] = str(root / addon) if addon else None
    report["entry_exists"] = bool(entry and (root / entry).exists())
    report["addon_exists"] = bool(addon and (root / addon).exists())
    # 可用性: 条目与 addon 都在, 且平台匹配 win32。
    report["available"] = bool(
        report["entry_exists"] and report["addon_exists"]
        and manifest.get("platform") in ("win32", "windows")
    )
    if verbose:
        return json.dumps(report, ensure_ascii=False, indent=2)
    return json.dumps(report, ensure_ascii=False)


def zcode_cua_available(ctx: ToolContext) -> str:
    """是否可用 ZCode 原生 Windows CUA 助手 (布尔 JSON)。"""
    data = json.loads(zcode_cua_status(ctx, verbose=False))
    return json.dumps({"available": bool(data.get("available"))}, ensure_ascii=False)


# ---------------------------------------------------------------- 工具注册

_TOOL_SPECS = [
    ("zcode_cua_status", zcode_cua_status,
     "ZCode 原生 Windows CUA 助手状态 (参考 runtime-manifest @zcode/zcode-cua): 报告版本/平台/条目与 addon 存在性。",
     {"verbose": "是否缩进美化输出 (默认 true)"}),
    ("zcode_cua_available", zcode_cua_available,
     "ZCode 原生 Windows CUA 助手是否可用 (参考 @zcode/zcode-cua): 返回 {\"available\": bool}。",
     {}),
]


class ZCodeCuaHelperPlugin(Plugin):
    """参考 ZCode 原生 Windows CUA 助手检测 (Python 重写)。"""

    name = "deep_integration.zcode_cua_helper"
    requires = ["tool_registry"]

    def activate(self, kernel: Kernel) -> None:
        registry = kernel.require("tool_registry")
        for tool_name, handler, desc, props in _TOOL_SPECS:
            registry.register(Tool(
                name=tool_name,
                description=desc,
                parameters={
                    "type": "object",
                    "properties": {k: string_prop(v) for k, v in props.items()},
                    "required": [],
                },
                handler=handler, group="zcode_cua_helper",
            ))


__all__ = [
    "ZCodeCuaHelperPlugin",
    "zcode_cua_status", "zcode_cua_available",
]
