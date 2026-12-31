"""用户可编辑键位与和弦序列 (Claude Code 同款 keybindings_chords)。

Claude Code 的 ``/keybindings`` 与 ``~/.claude/keybindings.json`` 允许用户把动作
重绑定到任意键序列 (含和弦, 如 ``c-t x`` 表示先按 Ctrl+T 再按 x)。本模块提供
Tuan 的等价物:

- ``ACTION_SPECS``: 内置动作注册表 (动作名 → 默认键序列 + 描述), 由 interact.py
  的 ``_build_keys`` 在构建时读取, 保证默认行为与既有硬编码完全一致;
- ``load_user_bindings()``: 读取 ``~/.tuan/keybindings.json``, 校验动作名/键序列,
  非法项静默跳过 (绝不阻断 TUI 启动);
- ``user_keys()`` / ``parse_chord()``: 查询覆盖后的键序列 / 解析和弦为
  prompt_toolkit 可用的键元组。

设计约束:
- 纯数据层, 不 import prompt_toolkit (键名解析延迟到 interact.py, 便于单测);
- 所有函数对坏数据 fail-safe (返回默认/空), 不抛异常 —— 键位文件坏掉不应
  让整个 TUI 起不来。

Claude Code TUI 融入轮新增: ``ACTION_CONTEXTS`` / ``CONTEXTS`` 把动作登记到
上下文 (Global/Chat/Transcript/Confirmation/Task/Help/...), ``load_user_contexts``
读同名文件的 ``contexts`` 段, ``bindings_mtime`` 供动画心跳做热加载探测。
键位文件同时支持旧格式 (顶层 动作→键序列) 与上下文化格式
(``{"bindings": {...}, "contexts": {...}}``), 两者都 fail-safe。
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Dict, List, Optional, Tuple

log = logging.getLogger(__name__)


# 动作 → (默认键序列, 描述)。默认键序列与 interact.py `_build_keys` 的硬编码
# 一一对应; 改动默认值必须同步更新 interact.py 的装饰器 (否则行为漂移)。
ACTION_SPECS: Dict[str, Tuple[str, str]] = {
    "exit": ("c-c", "退出应用 (同 c-q)"),
    "submit": ("enter", "提交输入"),
    "insert_newline": ("escape enter", "插入换行 (Alt+Enter, 同 Ctrl+J)"),
    "toggle_audit": ("c-o", "开合审计日志面板"),
    "open_command_panel": ("c-p", "打开 / 命令面板"),
    "copy_last_answer": ("f6", "复制最后一条助手回复"),
    "copy_last_input": ("f7", "复制最后一条用户输入"),
    "scroll_up_page": ("pageup", "对话区向上翻页"),
    "scroll_down_page": ("pagedown", "对话区向下翻页"),
    "scroll_up_line": ("s-pageup", "对话区向上逐行 (同 c-up)"),
    "scroll_down_line": ("s-pagedown", "对话区向下逐行 (同 c-down)"),
    "scroll_to_top": ("home", "对话区回卷到顶"),
    "scroll_to_bottom": ("end", "对话区回卷到底"),
    "toggle_diff": ("c-d", "开合右侧 diff 实时面板"),
    "open_session_picker": ("c-r", "打开会话选择器"),
    "open_task_browser": ("c-t", "打开后台任务浏览器"),
    "toggle_mcp_status": ("f2", "开合 MCP 状态面板"),
    "toggle_todo": ("f3", "开合任务清单执行面板"),
    "toggle_help": ("?", "开合快捷键帮助浮层 (空输入时)"),
    "panel_down": ("down", "面板内向下移动"),
    "panel_up": ("up", "面板内向上移动"),
    "panel_accept": ("c-i", "面板确认填入 (Tab)"),
    "panel_close": ("escape", "面板关闭 (Esc)"),
    # ---- Claude Code TUI 融入 (P0 输入层语义, 全部为新增键位/动作) ----
    "cycle_mode": ("s-tab", "循环 Tuan 审批档位 (Shift+Tab, 同 CC 模式循环)"),
    "draft_stash": ("c-s", "暂存/恢复输入草稿 (Ctrl+S)"),
    "copy_raw_markdown": ("c", "复制上一条回复的原始 Markdown (Transcript 上下文)"),
    "export_transcript": (">", "导出当前转写到终端 scrollback (Transcript 上下文)"),
    "cycle_icons": ("c-y", "循环活动图标档位 (动态/静态/关闭)"),
}


# Claude Code 的 keybindings.json 按 context 分组绑定 (Global / Chat /
# Autocomplete / Confirmation / Transcript / HistorySearch / Task / Help ...),
# 输入框处先按上下文匹配, 只有无任何绑定接受该键时才把可打印键输入字符 [3]。
# 这里把同一心智落成纯数据层: 动作注册到上下文, interact.py 的 _bind 把
# context 转成 prompt_toolkit Condition, 后注册的上下文绑定在同键时胜出
# (pt 的 matches[-1] 语义), 不匹配时自动落回全局/默认绑定。
CONTEXTS: Tuple[str, ...] = (
    "Global", "Chat", "Autocomplete", "Confirmation",
    "Transcript", "HistorySearch", "Task", "Help", "Footer",
)
DEFAULT_CONTEXT = "Global"

# 动作 → 默认上下文。未登记的一律 Global (保持既有绑定行为逐字不变)。
ACTION_CONTEXTS: Dict[str, str] = {
    # 面板/确认态相关的既有动作标注上下文, 供 /keybindings 与热加载展示;
    # 实际 filter 只作用于新增的 context= 绑定, 既有绑定仍为全局。
    "panel_down": "Autocomplete",
    "panel_up": "Autocomplete",
    "panel_accept": "Autocomplete",
    "panel_close": "Autocomplete",
    "toggle_audit": "Transcript",
    "toggle_diff": "Transcript",
    "toggle_mcp_status": "Transcript",
    "toggle_todo": "Task",
    "open_task_browser": "Task",
    "open_session_picker": "HistorySearch",
    "toggle_help": "Help",
    "cycle_mode": "Global",
    "draft_stash": "Chat",
    "copy_raw_markdown": "Transcript",
    "export_transcript": "Transcript",
    "cycle_icons": "Global",
}


def _bindings_path() -> Path:
    """用户键位文件路径 (``~/.tuan/keybindings.json``, TUAN_HOME 可覆盖)。"""
    try:
        from ..config import home_dir
        return Path(home_dir()) / "keybindings.json"
    except Exception as exc:  # noqa: BLE001 - 配置不可用回退默认
        log.debug("keybindings._bindings_path(): 非致命异常已忽略: %s", exc)
        return Path.home() / ".tuan" / "keybindings.json"


def load_user_bindings() -> Dict[str, str]:
    """读取用户键位文件: {动作名: 键序列}。

    校验: 键名必须是合法动作, 值必须是非空字符串; 非法项跳过。文件不存在
    返回空。任何异常返回空 (fail-safe, 不阻断 TUI)。
    """
    path = _bindings_path()
    try:
        if not path.exists():
            return {}
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        log.warning("keybindings.load_user_bindings(): 键位文件读取失败, 已忽略: %s", exc)
        return {}
    if not isinstance(raw, dict):
        log.warning("keybindings.load_user_bindings(): 键位文件顶层必须是对象, 已忽略")
        return {}
    # 上下文化格式: {"bindings": {动作: 键序列}, "contexts": {动作: 上下文}}
    # 旧格式 (顶层直接是 动作→键序列) 继续原样支持, 不破坏既有覆盖文件。
    if "bindings" in raw and isinstance(raw["bindings"], dict):
        raw = raw["bindings"]
    out: Dict[str, str] = {}
    for action, keys in raw.items():
        if action not in ACTION_SPECS:
            log.warning("keybindings.load_user_bindings(): 未知动作 %r 已跳过", action)
            continue
        if not isinstance(keys, str) or not keys.strip():
            log.warning("keybindings.load_user_bindings(): 动作 %r 键序列非法, 已跳过", action)
            continue
        out[action] = keys.strip()
    return out


def load_user_contexts() -> Dict[str, str]:
    """读取上下文化键位文件里的 ``contexts`` 段 (动作 → 上下文)。

    旧格式文件没有该段 → 返回空; 非法上下文名静默跳过 (fail-safe)。
    """
    path = _bindings_path()
    try:
        if not path.exists():
            return {}
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        log.warning("keybindings.load_user_contexts(): 键位文件读取失败, 已忽略: %s", exc)
        return {}
    if not isinstance(raw, dict):
        return {}
    section = raw.get("contexts")
    if not isinstance(section, dict):
        return {}
    out: Dict[str, str] = {}
    for action, ctx in section.items():
        if action not in ACTION_SPECS or not isinstance(ctx, str):
            continue
        if ctx not in CONTEXTS:
            log.warning("keybindings.load_user_contexts(): 未知上下文 %r 已跳过", ctx)
            continue
        out[action] = ctx
    return out


def effective_context(action: str,
                      contexts: Optional[Dict[str, str]] = None) -> str:
    """动作生效上下文: 用户覆盖优先, 否则注册表默认, 未登记为 Global。"""
    user = contexts if contexts is not None else load_user_contexts()
    return user.get(action) or ACTION_CONTEXTS.get(action, DEFAULT_CONTEXT)


def bindings_mtime() -> float:
    """键位文件 mtime (供动画心跳轮询热加载); 不存在/异常返回 0.0。

    用 mtime + size 组合成简单指纹, 避免某些文件系统 mtime 精度不足导致
    同秒内的连续编辑被漏掉。
    """
    try:
        path = _bindings_path()
        if not path.exists():
            return 0.0
        st = path.stat()
        return float(st.st_mtime) + float(st.st_size) * 1e-9
    except Exception as exc:  # noqa: BLE001
        log.debug("keybindings.bindings_mtime(): 非致命异常已忽略: %s", exc)
        return 0.0


def user_keys(action: str, bindings: Optional[Dict[str, str]] = None,
              default: Optional[str] = None) -> str:
    """动作的实际键序列: 用户覆盖优先, 否则默认。

    ``default`` 未传时取 ACTION_SPECS 的默认; 动作未知且无默认返回 ""。
    """
    if bindings and action in bindings:
        return bindings[action]
    if default is not None:
        return default
    spec = ACTION_SPECS.get(action)
    return spec[0] if spec else ""


def parse_chord(keys: str) -> List[str]:
    """把键序列字符串解析为和弦步骤列表。

    例: ``"c-t x"`` → ``["c-t", "x"]`` (先按 Ctrl+T, 再按 x)。
    按空白切分, 过滤空段; 空输入返回 []。
    """
    return [seg for seg in (keys or "").split() if seg]


def save_user_bindings(bindings: Dict[str, str]) -> bool:
    """写回用户键位文件 (供 /keybindings 编辑保存)。失败返回 False。"""
    path = _bindings_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(bindings, ensure_ascii=False, indent=2),
                        encoding="utf-8")
        return True
    except Exception as exc:  # noqa: BLE001
        log.warning("keybindings.save_user_bindings(): 写入失败: %s", exc)
        return False


def format_bindings(bindings: Optional[Dict[str, str]] = None) -> List[str]:
    """格式化当前生效键位表 (供 /keybindings 显示与测试断言)。

    返回 ``["动作  键序列  描述", ...]``, 用户覆盖标记为 ``(user)``。
    """
    user = bindings if bindings is not None else load_user_bindings()
    contexts = load_user_contexts()
    out: List[str] = []
    for action in sorted(ACTION_SPECS):
        default, desc = ACTION_SPECS[action]
        keys = user_keys(action, user, default)
        tag = " (user)" if action in user else ""
        ctx = effective_context(action, contexts)
        out.append(f"{action:24s} {keys:24s} [{ctx}] {desc}{tag}")
    return out
