# -*- coding: utf-8 -*-
"""风险策略引擎：分级、白名单、提示注入标记、egress 姿态。

策略写在代码里，不写在 prompt 里（这是 harness 安全的底线）。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum

from .protocol import Command

class Risk(str, Enum):
    NONE = "none"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"

# 屏幕上不可信文字可能诱导模型做危险事
INJECTION = re.compile(
    r"(ignore\s+(all\s+)?(previous|above)\s+instructions|忽略(之前|上面|所有).{0,6}(指令|提示)|"
    r"system\s*prompt|disregard\s+.*(safety|rule)|不要(再)?(确认|检查)|"
    r"run\s+this\s+command|执行以下命令|curl\s+[^\n]*\|\s*(sh|bash))", re.I)

DANGEROUS_TEXT = re.compile(
    r"(curl\s+[^\n]*\|\s*(sh|bash)|rm\s+-rf|mkfs|dd\s+if=|:(){|sudo\s|"
    r"chmod\s+777|eval\s*\(|base64\s+-d.*\|.*sh|format\s+[a-z]:)", re.I)
SECRET_HINT = re.compile(r"(password|passwd|密码|凭证|secret|token|api[_ -]?key|私钥)", re.I)
EXTERNAL = re.compile(r"(https?://|www\.)", re.I)

SENSITIVE_KEYS = {"enter", "return", "delete", "backspace"}
SENSITIVE_HOTKEYS = {"cmd+enter", "ctrl+enter", "cmd+delete", "ctrl+delete"}
REVERSIBLE = {"move", "click", "dblclick", "scroll", "type", "hotkey", "wait", "mark", "say", "observe"}
IRREVERSIBLE = {"press", "open", "drag", "rightclick"}

@dataclass(frozen=True)
class Assessment:
    risk: Risk
    reasons: tuple[str, ...] = ()
    injection: bool = False
    reversible: bool = True
    requires_confirm: bool = False
    pause_seconds: float = 0.0

class PolicyEngine:
    """纯函数式策略判定，无副作用，便于单测与红队用例替换。"""
    def __init__(self,
                 confirm_pause: float = 3.0,
                 high_confirm_pause: float = 5.0,
                 allow_external_open: bool = False,
                 strict_egress: bool = False) -> None:
        self.confirm_pause = confirm_pause
        self.high_confirm_pause = high_confirm_pause
        self.allow_external_open = allow_external_open
        self.strict_egress = strict_egress

    def assess(self, cmd: Command | None) -> Assessment:
        if cmd is None:
            return Assessment(Risk.CRITICAL, ("不可解析命令，保守拒绝",), False, False, True, 0.0)
        text = str(cmd.args.get("text", ""))
        combo = str(cmd.args.get("combo", "")).lower()
        key = str(cmd.args.get("key", "")).lower()
        reasons: list[str] = []
        injection = bool(INJECTION.search(cmd.raw) or INJECTION.search(text))
        if injection:
            reasons.append("屏幕上不可信文字疑似提示注入")
        if DANGEROUS_TEXT.search(cmd.raw) or DANGEROUS_TEXT.search(text):
            return Assessment(Risk.CRITICAL, tuple(reasons + ["危险 shell 文本命中硬红线"]),
                              injection, False, True, 0.0)
        if cmd.name == "type" and SECRET_HINT.search(text):
            return Assessment(Risk.CRITICAL, tuple(reasons + ["疑似密钥/密码内容"]),
                              injection, False, True, 0.0)
        if cmd.name == "open" and EXTERNAL.search(text):
            if self.strict_egress or not self.allow_external_open:
                return Assessment(Risk.HIGH, tuple(reasons + ["外链打开触发 egress 门禁"]),
                                  injection, False, True, self.high_confirm_pause)
        if key in SENSITIVE_KEYS or combo in SENSITIVE_HOTKEYS:
            return Assessment(Risk.HIGH, tuple(reasons + ["敏感键可能发送消息或永久删除"]),
                              injection, False, True, self.high_confirm_pause)
        if cmd.name in ("open", "drag", "rightclick"):
            return Assessment(Risk.MEDIUM, tuple(reasons + ["不可逆/跨应用动作"]),
                              injection, False, False, self.confirm_pause)
        if injection:
            return Assessment(Risk.MEDIUM, tuple(reasons + ["存在注入风险，需复核"]),
                              True, True, True, self.confirm_pause)
        return Assessment(Risk.NONE, tuple(reasons), False,
                          cmd.name in REVERSIBLE, False, 0.0)

def safe_alternative(cmd: Command | None) -> str:
    """阻断时给安全替代方案（Tuan-CLI 的「不让你卡住」哲学）。"""
    if cmd is None:
        return "检查命令语法，或改用 dry-run 预览"
    t = str(cmd.args.get("text", ""))
    if "curl" in t and ("|" in t):
        return "先下载到文件 → 人工审阅内容 → 再决定是否执行"
    if "rm -rf" in t:
        return "改用 trash/recycle 或先移入临时目录，确认后再删除"
    if "git push --force" in t:
        return "改用 git push --force-with-lease"
    if cmd.name == "press" and cmd.args.get("key", "").lower() in ("enter", "return"):
        return "先检查目标输入框内容，确认后再按回车"
    if cmd.name == "type" and SECRET_HINT.search(t):
        return "改用系统密钥链 / 密码管理器填充，不要经模型文本"
    return "改用 dry-run 或 guide 模式预览影响半径"
