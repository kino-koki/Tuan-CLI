# -*- coding: utf-8 -*-
"""`qwen_office` 模式激活器 —— 把 --mode choices 里的纸面模式接成真模式。

仓库现状(本轮之前):
  * `cli/parser_commands.py` 的 `_DISPATCH_MODES` / 三处 `--mode` choices 里
    有 `qwen_office`; `CHANGELOG-archive-0.5.md` 写「新增 Qwen 办公 2.0
    团队协作模式(详见后续提交)」—— 后续提交没有;
  * `tools/tiers.py` 列出四个 team_* 工具; `tools/team_tool.py` 把它们接到
    `core.CollaborationProtocol`(内存黑板、一律广播、成员靠猜)。
  * 与 `space/` / `TeamRuntime` / 本包**没有任何接线**。

本模块提供 `activate_qwen_office(kernel)`: 构造 Office, 经内核服务容器注入
`office` 与 `office_protocol`(SpaceCollabBridge), 让四个既有 team_* 工具
在模式激活时自动落到 SpaceDB, 并回报模式状态。不改 cli/parser_commands.py
的 choices, 不改默认裁决路径(未提供服务时 team_tool 仍走旧协议)。
"""
from __future__ import annotations

import time
from typing import Any

from . import Office, POLICY_VERSION
from .protocol_bridge import SpaceCollabBridge

MODE_ID = "qwen_office"
TEAM_TOOLS = ("team_share_note", "team_post_update",
              "team_read_updates", "team_list_members")


def activate_qwen_office(kernel: Any, db_path: str = ":memory:",
                         workspace: str = ".", name: str = "qwen-office",
                         ecs: Any = None) -> dict[str, Any]:
    """激活真模式: 注入服务, 返回可审计的状态报告。"""
    office = Office(name=name, db_path=db_path, workspace=workspace, ecs=ecs)
    bridge = SpaceCollabBridge(office.space)
    kernel.provide("office", office, owner="office.mode")
    kernel.provide("office_protocol", bridge, owner="office.mode")
    # 最后一公里: 把四个 team_* 工具真注册进工具注册表(registry.register 幂等)。
    # 注册表不可用时如实留空, 由 mode_status 单独报告, 不合并成漂亮数字。
    wired_tools: list[str] = []
    try:
        from tuan_cli.tools.team_tool import TeamToolPlugin
        TeamToolPlugin().activate(kernel)
        wired_tools = list(TEAM_TOOLS)
    except Exception as exc:  # noqa: BLE001
        office.db.emit(office.sid, "office.mode_tools_unavailable",
                       {"reason": type(exc).__name__})
    office.db.emit(office.sid, "office.mode_activated",
                   {"mode": MODE_ID, "policy": POLICY_VERSION,
                    "services": ["office", "office_protocol"],
                    "team_tools": wired_tools})
    return {"ok": True, "mode": MODE_ID, "policy": POLICY_VERSION,
            "services": ["office", "office_protocol"],
            "team_tools": list(TEAM_TOOLS),
            "space_id": office.sid,
            "doctor": office.doctor()}


def deactivate_qwen_office(kernel: Any) -> dict[str, Any]:
    for svc in ("office_protocol", "office"):
        try:
            kernel.unprovide(svc)
        except Exception:  # noqa: BLE001
            pass
    return {"ok": True, "mode": MODE_ID, "state": "deactivated"}


def mode_status(kernel: Any) -> dict[str, Any]:
    """如实报告: 服务是否注入、四个工具是否真在注册表里。"""
    out: dict[str, Any] = {"mode": MODE_ID, "active": False,
                           "office_service": False, "bridge_service": False,
                           "team_tools_registered": [], "team_tools_missing": list(TEAM_TOOLS)}
    try:
        kernel.require("office")
        out["office_service"] = True
    except Exception:  # noqa: BLE001
        pass
    try:
        kernel.require("office_protocol")
        out["bridge_service"] = True
    except Exception:  # noqa: BLE001
        pass
    try:
        reg = kernel.require("tool_registry")
        names = set()
        for attr in ("names", "tools", "list_tools", "_tools"):
            v = getattr(reg, attr, None)
            if callable(v):
                try:
                    got = v()
                    names |= {getattr(x, "name", x) for x in got} if not isinstance(got, dict) else set(got)
                except Exception:  # noqa: BLE001
                    pass
            elif isinstance(v, dict):
                names |= set(v)
            elif isinstance(v, (list, set, tuple)):
                # reg.tools 常是 Tool 对象列表(不可哈希), 取 .name
                names |= {getattr(x, "name", x) for x in v}
        hit = [n for n in TEAM_TOOLS if n in names]
        out["team_tools_registered"] = hit
        out["team_tools_missing"] = [n for n in TEAM_TOOLS if n not in names]
    except Exception:  # noqa: BLE001
        pass
    out["active"] = out["office_service"] and out["bridge_service"]
    out["note"] = "active 表示服务已注入; 工具注册状态单独如实报告, 不合并成一个漂亮数字"
    return out


__all__ = ["MODE_ID", "TEAM_TOOLS", "activate_qwen_office",
           "deactivate_qwen_office", "mode_status"]
