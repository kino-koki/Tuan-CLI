"""路由分流层：能不走模型就不走模型。

固定意图（滚动、打开应用、复制粘贴、切换窗口等）在语音转文字后
直接映射为内置命令，既不截屏也不调用 VLM；只有需要空间理解
（「指一下静音按钮」）才交给视觉层。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Iterable

from .protocol import Command

@dataclass(frozen=True)
class Route:
    commands: tuple[Command, ...]
    reason: str
    needs_vision: bool = False

# (正则, 命令构造器, 说明)。顺序即优先级：越具体越靠前。
_RULES: list[tuple[re.Pattern, Callable[[re.Match], list[Command]], str]] = [
    (re.compile(r"(向下|往下|下滚|scroll\s*down)", re.I),
     lambda m: [Command("scroll", {"delta": -3})], "固定动作：向下滚动"),
    (re.compile(r"(向上|往上|上滚|scroll\s*up)", re.I),
     lambda m: [Command("scroll", {"delta": 3})], "固定动作：向上滚动"),
    (re.compile(r"(下一页|page\s*down)", re.I),
     lambda m: [Command("press", {"key": "pagedown"})], "固定动作：翻下一页"),
    (re.compile(r"(上一页|page\s*up)", re.I),
     lambda m: [Command("press", {"key": "pageup"})], "固定动作：翻上一页"),
    (re.compile(r"(复制|copy)(?![a-z])", re.I),
     lambda m: [Command("hotkey", {"combo": "cmd+c" if _is_mac() else "ctrl+c"})],
     "固定动作：复制"),
    (re.compile(r"(粘贴|paste)(?![a-z])", re.I),
     lambda m: [Command("hotkey", {"combo": "cmd+v" if _is_mac() else "ctrl+v"})],
     "固定动作：粘贴"),
    (re.compile(r"(全选|select\s*all)", re.I),
     lambda m: [Command("hotkey", {"combo": "cmd+a" if _is_mac() else "ctrl+a"})],
     "固定动作：全选"),
    (re.compile(r"(撤销|undo)(?![a-z])", re.I),
     lambda m: [Command("hotkey", {"combo": "cmd+z" if _is_mac() else "ctrl+z"})],
     "固定动作：撤销"),
    (re.compile(r"(保存|save)(?![a-z])", re.I),
     lambda m: [Command("hotkey", {"combo": "cmd+s" if _is_mac() else "ctrl+s"})],
     "固定动作：保存"),
    (re.compile(r"(回车|确认|按下?\s*enter)", re.I),
     lambda m: [Command("press", {"key": "enter"})], "固定动作：回车"),
    (re.compile(r"(退出全屏|esc|取消)", re.I),
     lambda m: [Command("press", {"key": "esc"})], "固定动作：Esc"),
    (re.compile(r"(打开|启动|open|launch)\s*([^\s，。,.]+)", re.I),
     lambda m: [Command("open", {"text": m.group(2)}), Command("done", {})],
     "固定动作：打开指定应用（本地短路，不截屏）"),
    (re.compile(r"(切到|切换到|switch\s*to)\s*([^\s，。,.]+)", re.I),
     lambda m: [Command("open", {"text": m.group(2)}), Command("done", {})],
     "固定动作：切换应用"),
    (re.compile(r"(关掉|关闭窗口|close\s*window)", re.I),
     lambda m: [Command("hotkey", {"combo": "cmd+w" if _is_mac() else "ctrl+w"})],
     "固定动作：关闭窗口"),
]

# 出现这些词说明必须「看屏定位」，短路不适用
_VISION_HINTS = re.compile(
    r"(按钮|图标|在哪里|指一下|标注|圈出|点.*上面|那个|这个|坐标|位置|"
    r"button|icon|where|click on|highlight|point at)", re.I)

# 明确的任务宾语：出现这些词且不是以固定动作动词开头时，说明是自然语言
# 任务句而非语音短路指令，不能因为含「保存/复制」等关键词就误短路。
_TASK_NOUN = re.compile(
    r"(项|按钮|窗口|文档|文件|菜单|图标|对话框|标签页|"
    r"button|window|document|file|menu|dialog)", re.I)
_FIXED_LEAD = re.compile(
    r"^\s*(向下|往上|向上|往下|下滚|上滚|scroll|下一页|上一页|page|"
    r"复制|copy|粘贴|paste|全选|select|撤销|undo|保存|save|回车|确认|"
    r"按下?\s*enter|退出全屏|esc|取消|打开|启动|open|launch|切到|"
    r"切换到|switch|关掉|关闭窗口|close\s*window)", re.I)

def _is_mac() -> bool:
    import platform
    return platform.system() == "Darwin"

def route(text: str) -> Route | None:
    """返回短路路由；None 表示应交给规划模型 / 视觉层。"""
    t = (text or "").strip()
    if not t:
        return None
    if _VISION_HINTS.search(t):
        return None
    if _TASK_NOUN.search(t) and not _FIXED_LEAD.match(t):
        return None
    for pat, build, reason in _RULES:
        m = pat.search(t)
        if m:
            cmds = build(m)
            if not cmds or cmds[-1].name != "done":
                cmds = [*cmds, Command("done", {})]
            return Route(tuple(cmds), reason)
    return None

def is_fixed_intent(text: str) -> bool:
    return route(text) is not None

def builtin_commands() -> Iterable[str]:
    """供 /impact 与帮助系统列出的可短路命令清单。"""
    return ["scroll down/up", "page up/down", "copy/paste/select all/undo/save",
            "enter/esc", "open <app>", "switch to <app>", "close window"]
