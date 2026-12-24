# -*- coding: utf-8 -*-
"""Tuan 自有 · 多语言分模块一级菜单 (main menu)。

设计目标
--------
把 96 条 slash 命令从"一长串扁平列表"升级为**分模块的一级菜单**: 一级是
"功能模块"(如 会话/模型/安全/协作/扩展...), 二级才是该模块下的命令。这是
Tuan 自己的信息架构, 不照搬任何上游——上游只有 core/expert 两层扁平分层,
没有"按功能模块分组 + 多语言模块名"的一级菜单。

特性:
- **分模块**: MODULES 定义一级菜单模块(有序), 每模块挂若干命令; 命令→模块
  自动归组, 未登记命令落入"其他/other"。
- **多语言**: 模块名与简介走 i18n (key `menu.module.<id>` / `menu.module.<id>.desc`),
  缺译回退中文→英文→key, 永不抛异常(复用 tuan_cli.i18n.t)。
- **Tuan 独有标识**: 含 CUA / 安全闸门 / 供应商热切换等 Tuan 独有能力的模块
  打 `tuan_only` 标记, 渲染时给出徽标, 凸显差异化。
- **美观渲染**: render() 产出带分组标题、对齐、徽标的文本菜单; render_table()
  产出适配宽度的紧凑表; 均可直接进 TUI / --help / README。

本模块纯数据 + 纯函数, 无副作用, 便于单测与 CI 校验(模块覆盖、无重复归属、
i18n key 齐全)。
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from ..i18n import t as _t

# ----------------------------------------------------------------------
# 一级菜单模块定义(有序 = 展示顺序)。id 稳定, 用于 i18n key 与归属判定。
# commands: 归到该模块的 slash 命令(不含前导 "/")。
# tuan_only: 是否 Tuan 独有差异化能力(渲染徽标)。
# ----------------------------------------------------------------------
MODULES: list[dict[str, Any]] = [
    {"id": "session", "icon": "▸", "tuan_only": False, "commands": [
        "new", "clear", "resume", "session", "branch", "fork", "rewind",
        "handoff", "compact", "context", "export", "copy",
    ]},
    {"id": "model", "icon": "◈", "tuan_only": True, "commands": [
        "model", "provider", "mode", "auto-mode-setup", "effort", "route",
        "offline", "images", "clear-images", "image",
    ]},
    {"id": "safety", "icon": "🛡", "tuan_only": True, "commands": [
        "blast", "impact", "undo", "sandbox", "permissions", "approvals",
        "security-review", "verify", "audit", "budget",
    ]},
    {"id": "cua", "icon": "🖱", "tuan_only": True, "commands": [
        # v48: 此前挂的 watch(视频观看)/reach(联网读取)/web/webphone 都不是
        # computer use 入口, 用户进「Computer Use」模块看不到任何 CUA 能力。
        # 改为真实主 CLI 入口 /cua; 工作台入口归入扩展模块。
        "cua",
    ]},
    {"id": "build", "icon": "⚙", "tuan_only": False, "commands": [
        "plan", "code", "review", "code-review", "diff", "simplify",
        "distill", "workflow", "workflow-authoring", "batch",
    ]},
    {"id": "collab", "icon": "⁂", "tuan_only": False, "commands": [
        "swarm", "subagent", "superagent", "agents", "team", "teamlead",
        "worktree", "gh-borrow",
    ]},
    {"id": "memory", "icon": "▤", "tuan_only": False, "commands": [
        "memory", "skills", "hooks", "mcp", "mcp-tools",
    ]},
    {"id": "observe", "icon": "📊", "tuan_only": False, "commands": [
        "status", "stats", "cost", "usage", "log", "doctor", "debug",
    ]},
    {"id": "extend", "icon": "＋", "tuan_only": False, "commands": [
        "plugin", "config", "theme", "color", "output-style", "vim",
        "keybindings", "statusline", "personality", "language", "init",
        "import", "add-dir", "cd", "dataviz", "design", "artifacts",
        "deep-research", "loop", "drive", "tasks", "background", "bg",
        "goal", "more", "help",
        "watch", "reach", "web", "webphone",
    ]},
]

# 兜底模块: 未登记命令归入此处(保证任何命令都可见, 不丢)。
FALLBACK_MODULE_ID = "other"

# Tuan 独有差异化能力徽标(渲染用, 走 i18n)
TUAN_ONLY_BADGE_KEY = "menu.badge.tuan_only"


def _module_meta(mid: str) -> tuple[str, str]:
    """取模块名/简介(走 i18n, 缺译回退)。"""
    name = _t(f"menu.module.{mid}")
    desc = _t(f"menu.module.{mid}.desc")
    # 回退链未命中时 t() 返回 key 本身; 这里给个可读兜底
    if name == f"menu.module.{mid}":
        name = mid
    return name, ("" if desc == f"menu.module.{mid}.desc" else desc)


def build_index() -> dict[str, str]:
    """命令(含前导 /)→ 模块 id 的索引。后定义覆盖先定义, 但我们在 MODULES
    里保证无重复归属(由 cross_check 把关); 兜底模块不进索引。"""
    idx: dict[str, str] = {}
    for m in MODULES:
        if m["id"] == FALLBACK_MODULE_ID:
            continue
        for c in m["commands"]:
            idx["/" + c.lstrip("/")] = m["id"]
    return idx


def module_of(command: str) -> str:
    """返回命令所属模块 id; 未登记 → 兜底模块。"""
    return build_index().get(command if command.startswith("/") else "/" + command,
                             FALLBACK_MODULE_ID)


def group_commands(commands: Sequence[str]) -> Dict[str, List[str]]:
    """把命令列表按模块归组, 保持 MODULES 顺序, 兜底模块垫底。"""
    idx = build_index()
    grouped: dict[str, list[str]] = {m["id"]: [] for m in MODULES}
    grouped.setdefault(FALLBACK_MODULE_ID, [])

    def _order_key(item: tuple[str, list[str]]) -> int:
        mid = item[0]
        for i, m in enumerate(MODULES):
            if m["id"] == mid:
                return i
        return len(MODULES)  # 兜底垫底

    for c in commands:
        mid = idx.get(c if c.startswith("/") else "/" + c, FALLBACK_MODULE_ID)
        grouped.setdefault(mid, []).append(c)
    return {k: v for k, v in sorted(grouped.items(), key=_order_key) if v}


def list_modules() -> list[dict[str, Any]]:
    """返回一级菜单模块(含 i18n 名/简介), 供 TUI/命令面板渲染。"""
    out: list[dict[str, Any]] = []
    for m in MODULES:
        name, desc = _module_meta(m["id"])
        out.append({"id": m["id"], "name": name, "desc": desc,
                    "icon": m.get("icon", ""),
                    "tuan_only": bool(m.get("tuan_only")),
                    "commands": list(m["commands"])})
    return out


def render(commands: Optional[Sequence[str]] = None) -> str:
    """渲染分模块一级菜单(美观文本)。commands=None 时用各模块登记全集。"""
    badge = _t(TUAN_ONLY_BADGE_KEY)
    if badge == TUAN_ONLY_BADGE_KEY:
        badge = "Tuan 独有"
    lines: list[str] = []
    title = _t("menu.title")
    if title == "menu.title":
        title = "Tuan · 命令一览(分模块)"
    lines += [title, "=" * 44, ""]
    if commands is None:
        for m in list_modules():
            _render_module_block(lines, m, badge)
    else:
        grouped = group_commands(commands)
        idx = {m["id"]: m for m in list_modules()}
        for mid, cmds in grouped.items():
            meta = idx.get(mid) or {"id": mid, "name": mid, "desc": "",
                                    "icon": "·", "tuan_only": False,
                                    "commands": []}
            _render_module_block(lines, {**meta, "commands": cmds}, badge)
    return "\n".join(lines).rstrip()


def _render_module_block(lines: list[str], m: dict[str, Any], badge: str) -> None:
    icon = m.get("icon") or "·"
    tag = f"  〔{badge}〕" if m.get("tuan_only") else ""
    lines.append(f"{icon} {m.get('name', m.get('id'))}{tag}")
    if m.get("desc"):
        lines.append(f"    {m['desc']}")
    cmds = m.get("commands") or []
    # 每行 4 个命令, 对齐排布
    row: list[str] = []
    for c in cmds:
        row.append("/" + c.lstrip("/"))
        if len(row) == 4:
            lines.append("    " + "  ".join(f"{x:<16}" for x in row).rstrip())
            row = []
    if row:
        lines.append("    " + "  ".join(f"{x:<16}" for x in row).rstrip())
    lines.append("")


def render_table(commands: Optional[Sequence[str]] = None,
                 width: int = 100) -> str:
    """紧凑表渲染: 模块 | 命令数 | 命令预览。适配给定宽度。"""
    rows: list[str] = []
    header = f"{'模块':<18}{'数':>3}  命令"
    rows += [header, "-" * min(width, 100)]
    badge = "★"  # Tuan 独有角标(表内用符号, 省宽)
    if commands is None:
        for m in list_modules():
            name = m["name"] + (" " + badge if m.get("tuan_only") else "")
            cmds = m["commands"]
            preview = " ".join("/" + c for c in cmds[:6])
            if len(cmds) > 6:
                preview += f" …(+{len(cmds)-6})"
            rows.append(f"{name:<18}{len(cmds):>3}  {preview[:max(20, width-26)]}")
    else:
        grouped = group_commands(commands)
        idx = {m["id"]: m for m in list_modules()}
        for mid, cmds in grouped.items():
            meta = idx.get(mid) or {"name": mid, "tuan_only": False}
            name = meta["name"] + (" " + badge if meta.get("tuan_only") else "")
            preview = " ".join(cmds[:6])
            if len(cmds) > 6:
                preview += f" …(+{len(cmds)-6})"
            rows.append(f"{name:<18}{len(cmds):>3}  {preview[:max(20, width-26)]}")
    return "\n".join(rows)


def cross_check(known_commands: Optional[Sequence[str]] = None) -> dict[str, Any]:
    """菜单自身一致性校验(可进 CI):
    - duplicate: 同一命令登记到多个模块 (error)
    - unknown_module_command: 模块里出现未知命令(给了 known_commands 才查) (warn)
    - empty_module: 空模块 (warn)
    - i18n 覆盖由测试层用 i18n key 存在性校验(此处只标需要哪些 key)
    """
    issues: list[dict] = []
    seen: dict[str, list[str]] = {}
    for m in MODULES:
        for c in m["commands"]:
            seen.setdefault(c, []).append(m["id"])
        if not m["commands"]:
            issues.append({"level": "warn", "type": "empty_module",
                           "module": m["id"]})
    for c, mods in seen.items():
        if len(mods) > 1:
            issues.append({"level": "error", "type": "duplicate",
                           "command": c, "modules": mods})
    if known_commands:
        known = {x.lstrip("/") for x in known_commands}
        for m in MODULES:
            for c in m["commands"]:
                if c.lstrip("/") not in known:
                    issues.append({"level": "warn", "type": "unknown_module_command",
                                   "module": m["id"], "command": c})
    errors = [i for i in issues if i.get("level") == "error"]
    # 重复命令检测: 同一命令登记到多个模块时告警(以首个为准)
    first_seen: dict[str, str] = {}
    dup: list[dict[str, str]] = []
    for m in MODULES:
        for c in m.get("commands", []):
            key = c if c.startswith("/") else "/" + c
            if key in first_seen:
                dup.append({"command": key, "first": first_seen[key],
                            "also_in": m["id"]})
            else:
                first_seen[key] = m["id"]

    need_i18n = [f"menu.module.{m['id']}" for m in MODULES] + \
                [f"menu.module.{m['id']}.desc" for m in MODULES] + \
                ["menu.title", TUAN_ONLY_BADGE_KEY]
    return {"ok": len(errors) == 0, "issues": issues,
            "error_count": len(errors),
            "warn_count": len([i for i in issues if i.get("level") == "warn"]),
            "module_count": len(MODULES),
            "duplicate_commands": dup,
            "duplicate_count": len(dup),
            "command_count": len(seen),
            "required_i18n_keys": need_i18n}


__all__ = ["MODULES", "FALLBACK_MODULE_ID", "TUAN_ONLY_BADGE_KEY",
           "build_index", "module_of", "group_commands", "list_modules",
           "render", "render_table", "cross_check"]
