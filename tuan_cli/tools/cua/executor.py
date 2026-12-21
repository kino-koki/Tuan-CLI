"""执行与呈现层（第 5 层）：四种模式 + 后台无障碍点击 + 键盘/坐标动作。

Background（默认）：走无障碍树在目标 app 内静默操作，不抢占用户鼠标；
v48 起所有副作用命令(含 scroll/type/hotkey)都走窗口级钩子或 fail-closed 拒绝，
绝不静默落到全局键鼠后端；
Drive：真实鼠标键盘；Guide：只标注不点击；Dry-run：只预览不执行。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Optional

from .protocol import Command, SIDE_EFFECT

MODES = ("dry-run", "background", "drive", "guide")

@dataclass
class ExecResult:
    ok: bool
    detail: str = ""
    skipped: bool = False
    mode: str = ""

class Executor:
    def __init__(self,
                 mode: str = "background",
                 backend: Optional[Callable[[Command], str]] = None,
                 ax_click: Optional[Callable[[str], str]] = None,
                 overlay: Any = None,
                 background_action: Optional[Callable[[Command], str]] = None) -> None:
        if mode not in MODES:
            raise ValueError(f"unknown mode: {mode}")
        self.mode = mode
        self.backend = backend or _noop_backend
        self.ax_click = ax_click
        # v48: background 模式下非点击副作用命令的窗口级动作钩子。
        # 由宿主(如 Web 后台 CUA)注入 xdotool --window / XSendEvent 实现;
        # 没有钩子时一律 fail-closed 拒绝, 绝不静默落到全局键鼠 backend。
        self.background_action = background_action
        self.overlay = overlay
        self.history: list[dict] = []

    def execute(self, cmd: Command, epoch: int = 0,
                controller: Any = None) -> ExecResult:
        # 竞态守卫：人已接管则作废在途动作
        if controller is not None and not controller.is_valid(epoch):
            return ExecResult(False, "动作已作废（用户接管/急停）", True, self.mode)
        if self.mode == "dry-run":
            r = ExecResult(True, f"[dry-run] {cmd.to_line()}", True, self.mode)
        elif self.mode == "guide":
            self._guide(cmd)
            r = ExecResult(True, f"[guide] 标注 {cmd.to_line()}", True, self.mode)
        elif self.mode == "background":
            # v48 真修: background 此前**只**拦截 click 类, scroll/type/press/
            # hotkey/move/drag/open/wait 全部落到 self.backend = 真实全局 XTest
            # 注入, 直接违背「后台不打扰用户」硬约束 (Web 常规任务路径实测)。
            if cmd.name in ("click", "dblclick", "rightclick"):
                r = self._background_click(cmd)
            elif cmd.name in SIDE_EFFECT:
                r = self._background_other(cmd)
            else:
                try:
                    out = self.backend(cmd)
                    r = ExecResult(True, str(out), False, self.mode)
                except Exception as e:
                    r = ExecResult(False, f"执行失败: {e}", False, self.mode)
        else:
            try:
                out = self.backend(cmd)
                r = ExecResult(True, str(out), False, self.mode)
            except Exception as e:
                r = ExecResult(False, f"执行失败: {e}", False, self.mode)
        self.history.append({"epoch": epoch, "cmd": cmd.to_line(),
                             "ok": r.ok, "skipped": r.skipped, "mode": self.mode})
        return r

    def _background_click(self, cmd: Command) -> ExecResult:
        if self.ax_click is None:
            if self.background_action is not None:
                try:
                    out = self.background_action(cmd)
                    return ExecResult(True, f"[后台窗口级] {out}", False, self.mode)
                except Exception as e:
                    return ExecResult(False, f"后台点击失败: {e}", False, self.mode)
            # v48: 不再静默降级为全局坐标点击抢鼠标; fail-closed 并留痕。
            return ExecResult(False,
                "background: 无窗口级动作钩子, 拒绝全局坐标点击 (fail-closed)",
                True, self.mode)
        label = f"({cmd.args.get('x')},{cmd.args.get('y')})"
        try:
            out = self.ax_click(label)
            return ExecResult(True, f"[后台无障碍] {out}", False, self.mode)
        except Exception as e:
            return ExecResult(False, f"后台点击失败: {e}", False, self.mode)

    def _background_other(self, cmd: Command) -> ExecResult:
        """background 下非 click 的副作用命令: 窗口级钩子或拒绝。"""
        if self.background_action is None:
            return ExecResult(False,
                f"background: {cmd.name} 需全局键鼠, 无窗口级钩子已拒绝 "
                "(fail-closed)", True, self.mode)
        try:
            out = self.background_action(cmd)
            return ExecResult(True, f"[后台窗口级] {out}", False, self.mode)
        except Exception as e:
            return ExecResult(False, f"后台动作失败: {e}", False, self.mode)

    def _guide(self, cmd: Command) -> None:
        if self.overlay is None:
            return
        x, y = cmd.args.get("x"), cmd.args.get("y")
        if x is not None and y is not None:
            self.overlay.circle(int(x), int(y), label=cmd.name)
        elif cmd.name == "say":
            self.overlay.text(str(cmd.args.get("text", "")))

def _noop_backend(cmd: Command) -> str:
    return f"executed {cmd.to_line()}"
