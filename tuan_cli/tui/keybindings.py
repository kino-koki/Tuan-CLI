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
"""
from __future__ import annotations

import json
import logging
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
    out: List[str] = []
    for action in sorted(ACTION_SPECS):
        default, desc = ACTION_SPECS[action]
        keys = user_keys(action, user, default)
        tag = " (user)" if action in user else ""
        out.append(f"{action:24s} {keys:24s} {desc}{tag}")
    return out
