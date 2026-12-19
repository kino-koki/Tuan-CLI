"""Todo 状态常量 —— 单一真源 (从 session_tools / todo_tool 去重而来)。

原先 ``_TODO_STATUSES`` / ``TODO_STATUSES`` 与状态→图标表在两处各写一遍,
必须手工保持同步 (改一处忘另一处就会漂移)。这里收敛为唯一来源:
两个工具模块都从这里导入, 状态集合与图标映射只维护一份。
"""

from __future__ import annotations

# 允许的 todo 状态 (三态)。新增状态只改这里。
TODO_STATUSES: tuple[str, str, str] = ("pending", "in_progress", "completed")

# 状态 -> 展示图标 (CLI / 工具输出共用)。与 TODO_STATUSES 同集合。
TODO_STATUS_ICONS: dict[str, str] = {
    "pending": "☐",
    "in_progress": "◔",
    "completed": "☑",
}
