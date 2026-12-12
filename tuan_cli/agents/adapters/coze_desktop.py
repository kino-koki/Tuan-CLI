"""Coze 桌面应用适配器 (字节 Coze, 本地免费额度原生调用)。

调用方式: `Coze.exe --headless "<prompt>"` —— 驱动本机已装的 Coze 桌面应用,
使用其**自有免费额度**做本地原生调用 (非 API 反代)。

边界 (诚实记录): 这是**本地桌面应用自动化** —— 驱动用户本机已装、有权使用的
Coze 应用, 在其正常调用面 (headless 模式) 内完成任务, 消耗的是用户自有免费额度。
不绕过限流、不做账号轮换、不违反 ToS。若 Coze 未装/不在预期位置, 优雅降级
(healthy=False), 可用 TUAN_COZE_DESKTOP_CMD 覆盖路径。
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from ..base import AgentAdapter, TaskRequest

# 候选默认安装位置 (Windows; 依次探测)
_DEFAULT_EXES = (
    r"H:\Coze\versions\1.1.46\Coze.exe",
    r"G:\Coze\Coze.exe",
    r"C:\Program Files\Coze\Coze.exe",
)


def _locate_coze() -> Optional[str]:
    """定位 Coze 桌面应用 (env-var 优先, 再默认位置; 找不到 None)。"""
    env = os.environ.get("TUAN_COZE_DESKTOP_CMD", "").strip()
    if env:
        return env
    for p in _DEFAULT_EXES:
        if Path(p).exists():
            return p
    return None


class CozeDesktopAdapter(AgentAdapter):
    id = "coze-desktop"
    display_name = "Coze (本地)"
    description = "Coze 桌面应用; 本地免费额度原生调用 (headless)"
    command = ("coze", "Coze.exe")
    verify = "coze"
    # 打分权重: chat/创意最契合 (Coze 偏对话/工作流), auto 次之
    weights = {"chat": 5, "sync": 3, "auto": 3, "yolo": 2}
    # 图标: Coze 蓝紫渐变圆点
    icon = (
        '<defs><linearGradient id="cz-g" x1="0" y1="0" x2="1" y2="1">'
        '<stop offset="0%" stop-color="#4D6BFE"/>'
        '<stop offset="100%" stop-color="#9B7BFF"/></linearGradient></defs>'
        '<circle cx="12" cy="12" r="9" fill="url(#cz-g)"/>'
        '<circle cx="9" cy="10" r="1.6" fill="white"/>'
        '<circle cx="15" cy="10" r="1.6" fill="white"/>'
    )

    async def detect(self):
        """探测 Coze 桌面应用 (不靠 PATH, 靠默认位置/env-var)。"""
        from ..base import AgentInfo

        exe = _locate_coze()
        if exe is None:
            return AgentInfo(
                id=self.id, name=self.display_name, path=None,
                healthy=False, version=None,
                reason="Coze 桌面应用未找到 (设 TUAN_COZE_DESKTOP_CMD 覆盖)",
                score=0,
            )
        return AgentInfo(
            id=self.id, name=self.display_name, path=exe,
            healthy=True, version=None,
            reason="本地桌面应用 (免费额度)", score=70,
        )

    async def build_command(self, task: TaskRequest) -> list:
        exe = _locate_coze()
        if exe is None:
            exe = "coze"
        return [exe, "--headless", task.prompt]