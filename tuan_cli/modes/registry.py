"""四模式注册表 —— ID → 元数据的单一来源。

模式体系（§3 四模式完整切换 + §5 能力矩阵）：
    chat  L0 受限陪伴，仅对话与记忆沙箱
    sync  L2 工作区读写 + 审计，Shell 禁用
    auto  L3 通用自动模式（多模态 + 代码开发合并）
    yolo  L4 全能力，桌面白名单，Android 物理禁用

历史旧名（standard/plan/gantong/lingma/collaboration/boundless）已全部
删除，不再是合法模式 ID；调用方传入旧名将抛 ValueError。
"""

from __future__ import annotations

from typing import Any, Dict, Tuple

# =====================================================================
# 常量
# =====================================================================

MODE_IDS: tuple[str, ...] = (
    "chat",
    "sync",
    "auto",
    "yolo",
)

MODE_NAMES: dict[str, str] = {
    "chat": "chat",
    "sync": "sync",
    "auto": "auto",
    "yolo": "yolo",
}

MODE_LEVELS: dict[str, str] = {
    "chat": "L0",
    "sync": "L2",
    "auto": "L3",
    "yolo": "L4",
}

MODE_RISK: dict[str, str] = {
    "chat": "低",
    "sync": "中",
    "auto": "高",
    "yolo": "极高",
}

# 历史别名映射（旧名 → 新四模式 ID）
# 保留向后兼容：旧配置 mode.current: standard/boundless/plan/gantong/lingma/
# collaboration 均可正常解析，不丢失用户配置。
MODE_ALIASES: dict[str, str] = {
    "standard": "sync",
    "boundless": "yolo",
    "plan": "chat",
    "gantong": "auto",
    "lingma": "auto",
    "collaboration": "sync",
}

# 权限等级数值序（用于比较升级/降级）
_LEVEL_ORDER: dict[str, int] = {
    "L0": 0, "L1": 1, "L2": 2, "L3": 3, "L4": 4,
}

# =====================================================================
# 完整注册表
# =====================================================================

# 每个模式的 capabilities 字典描述该模式允许的基础能力。
# tool_allowlist 列出该模式下模型可调用的高权限工具名称子集。
# platform_restrictions 描述 yolo 在非桌面平台的物理禁用策略（§5.6）。

MODE_REGISTRY: dict[str, dict[str, Any]] = {
    # ---- chat (L0) ----
    "chat": {
        "id": "chat",
        "name": "chat",
        "level": "L0",
        "risk": "低",
        "description": "受限陪伴模式，仅对话与记忆沙箱，文件/Shell/MCP/网络物理禁用",
        "loop": {"enabled": False, "max_iterations": 1},
        "capabilities": {
            "tools": [
                "memory_read",
                "memory_note_append",
            ],
            "shell": False,
            "mcp": False,
            "network": False,
            "file_write": False,
            "memory_write": True,
            "tts": True,
        },
    },

    # ---- sync (L2) ----
    "sync": {
        "id": "sync",
        "name": "sync",
        "level": "L2",
        "risk": "中",
        "description": "工作区读写 + 审计；Shell 禁用；MCP 仅办公类白名单（文档转换/日历/项目看板）",
        "loop": {"enabled": True, "max_iterations": 6},
        "capabilities": {
            "tools": [
                "read_file", "write_file", "edit_file",
                "list_files", "glob", "move_file", "delete_file",
                "memory_read", "memory_note_append",
                "web_search", "web_fetch",
            ],
            "shell": False,
            "mcp": True,
            "network": True,
            "file_write": True,
            "memory_write": True,
            "tts": True,
        },
    },

    # ---- auto (L3) ----
    "auto": {
        "id": "auto",
        "name": "auto",
        "level": "L3",
        "risk": "高",
        "description": "通用自动模式（多模态 + 代码开发合并）+ 认证 MCP + 文件读写 + 审计；Shell 受限白名单",
        "loop": {"enabled": True, "max_iterations": 20},
        "capabilities": {
            "tools": [
                "read_file", "write_file", "edit_file",
                "list_files", "glob", "move_file", "delete_file",
                "run_shell",
                "memory_read", "memory_note_append",
                "web_search", "web_fetch",
            ],
            "shell": True,
            "mcp": True,
            "network": True,
            "file_write": True,
            "memory_write": True,
            "tts": True,
        },
    },

    # ---- yolo (L4) ----
    "yolo": {
        "id": "yolo",
        "name": "yolo",
        "level": "L4",
        "risk": "极高",
        "description": "全能力但需平台白名单 + 二次确认 + 审计 + 快照；Android 物理禁用（对齐 Claude-Code/OpenCode yolo 口径）",
        "loop": {"enabled": True, "max_iterations": 30},
        "capabilities": {
            "tools": [
                "read_file", "write_file", "edit_file",
                "list_files", "glob", "move_file", "delete_file",
                "run_shell",
                "memory_read", "memory_note_append",
                "web_search", "web_fetch",
            ],
            "shell": True,
            "mcp": True,
            "network": True,
            "file_write": True,
            "memory_write": True,
            "tts": True,
        },
    },
}

# yolo 在各平台的物理禁用/受限策略（§5.6）
# 键: 平台名, 值: {能力名: 是否允许}
YOLO_PLATFORM_RESTRICTIONS: dict[str, dict[str, bool]] = {
    # Android 物理禁用全部能力
    "android": {
        "shell": False,
        "mcp": False,
        "network": False,
        "file_write": False,
        "memory_write": False,
    },
    # iOS 受限/禁用
    "ios": {
        "shell": False,
        "mcp": False,
        "file_write": False,
    },
    # Web 受限/禁用
    "web": {
        "shell": False,
        "mcp": False,
        "file_write": False,
    },
    # 桌面平台无限制
    "desktop": {},
    "windows": {},
    "mac": {},
    "linux": {},
}

# 桌面平台白名单（yolo 仅允许在桌面平台启用）
DESKTOP_PLATFORMS: frozenset[str] = frozenset({"desktop", "windows", "mac", "linux"})


def level_order(level: str) -> int:
    """将权限等级字符串转为可比较的整数。未知等级返回 -1。"""
    return _LEVEL_ORDER.get(level, -1)


def resolve_mode_id(mode_id: str) -> str:
    """解析模式 ID，返回标准 ID。

    参数:
        mode_id: 模式 ID（四模式正名 chat/sync/auto/yolo）。

    返回:
        标准模式 ID（如 "sync" / "yolo" / "chat"）。

    异常:
        ValueError: 未知模式 ID（含已删除的旧名）。
    """
    resolved = MODE_ALIASES.get(mode_id, mode_id)
    if resolved not in MODE_REGISTRY:
        raise ValueError(
            f"未知模式 ID: {mode_id!r} (可选: {'/'.join(MODE_IDS)}; "
            f"旧名 standard/plan/gantong/lingma/collaboration/boundless 已删除)"
        )
    return resolved


def get_mode_meta(mode_id: str) -> dict[str, Any]:
    """获取模式元数据（含别名解析）。

    参数:
        mode_id: 模式 ID 或别名。

    返回:
        模式元数据字典（包含 id, name, level, risk, description, loop, capabilities）。

    异常:
        ValueError: 未知模式 ID。
    """
    resolved = resolve_mode_id(mode_id)
    return MODE_REGISTRY[resolved]
