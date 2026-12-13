# -*- coding: utf-8 -*-
"""人用的一侧不减 (FreeHand 的关键区分)。

「精简模型接口」和「减少用户功能」是两个不同的设计选择: FreeHand 模型侧
只有一个 bash 工具, 但给人用的是桌面(beta)/浏览器/终端、流式 Markdown、
中断、会话恢复、按轮撤销、模型切换、成本与上下文显示、HTML 导出、ACP v1。

本模块**由代码生成**对照清单: 从仓库真实文件与工作台端点核对 Tuan 已有能力,
不手写「已支持」数字, 缺口如实标注。
"""
from __future__ import annotations

import os
from typing import Any

try:
    from tuan_cli import __file__ as _pkg_file  # type: ignore
    _ROOT = os.path.dirname(os.path.dirname(os.path.abspath(_pkg_file)))
except Exception:
    _ROOT = ""

# (能力, FreeHand 有, Tuan 的真实证据路径/端点)
CHECKS = (
    ("终端 / 流式 Markdown", "tuan_cli/tui"),
    ("浏览器工作台", "tuan_cli/web"),
    ("中断 / 停止", "api:/api/stop"),
    ("会话恢复", "tuan_cli/session"),
    ("按轮撤销 / 账本", "tuan_cli/core/ledger.py"),
    ("模型热切换", "tuan_cli/models"),
    ("成本显示", "tuan_cli/cli/cmd_cost.py"),
    ("上下文显示", "api:/api/context"),
    ("ACP v1", "tuan_cli/acp"),
    ("HTML 导出 / 手机预览", "scripts/build_mobile_preview.py"),
    ("文件树 / Git diff", "api:/api/files"),
    ("审批门禁", "tuan_cli/ui/approval_overlay.py"),
)


class HumanSide:
    """root 是本地(可能稀疏)工作树; file_set 是仓库完整文件树(如 git ls-tree)。

    稀疏 checkout 会让「文件存在」误判成能力缺失, 所以有 file_set 时以它为准。
    """

    def __init__(self, root: str | None = None, api_routes: list[str] | None = None,
                 file_set: set[str] | None = None) -> None:
        self.root = root or _ROOT
        self.api_routes = set(api_routes or [])
        self.file_set = file_set

    def _exists(self, ev: str) -> bool:
        if ev.startswith("api:"):
            return ev[4:] in self.api_routes
        if self.file_set is not None:
            return ev in self.file_set or any(x.startswith(ev.rstrip("/") + "/")
                                             for x in self.file_set)
        return os.path.exists(os.path.join(self.root, ev))

    def matrix(self) -> list[dict[str, Any]]:
        return [{"capability": cap, "freehand": True,
                 "tuan": "present" if self._exists(ev) else "gap",
                 "evidence": ev} for cap, ev in CHECKS]

    def doctor(self) -> dict[str, Any]:
        m = self.matrix()
        gaps = [x["capability"] for x in m if x["tuan"] == "gap"]
        return {"principle": "模型可见面做减法, 人用的一面不减",
                "present": len(m) - len(gaps), "gaps": gaps, "matrix": m,
                "note": "由仓库文件与端点代码生成; gap 只是本包未核到证据, 不代表产品缺失"}
