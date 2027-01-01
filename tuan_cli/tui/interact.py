"""交互域: 键位绑定、剪贴板、Enter 提交、鼠标滚轮、确认/询问按键侧。

本模块由 tui.py 的 QxtTUI 拆分而来, 方法体逐行原样迁移 (无逻辑改动)。
模块级常量/工具/小类集中在 `tuan_cli.tui.common`, 由 `from .common import *`
注入到本模块命名空间, 因此方法体内对模块级名字的引用保持不变。
"""

from __future__ import annotations

from .common import *  # noqa: F401,F403
from .keybindings import (bindings_mtime, load_user_bindings, load_user_contexts,
                          parse_chord, user_keys)
from .inputkit.hermes_mouse import (
    PrecisionWheel, compute_wheel_step, has_precision_modifier,
    init_wheel_accel_for_host, normalize_mouse_tracking, page_step,
    tracking_allows_buttons,
)

import logging
log = logging.getLogger(__name__)



class InteractMixin:
    """交互域: 键位绑定、剪贴板、Enter 提交、鼠标滚轮、确认/询问按键侧。"""

    # ---- 跨 mixin 共享实例属性/方法 (纯声明, 运行期不赋值) ----
    _MOUSE_WHEEL_LINES: Any
    _wheel_accel: Any
    _precision_wheel: Any
    _mouse_tracking: Any
    _mouse_press_pos: Any
    _submit_guard: Any
    _accept_slash: Callable[..., Any]
    _ask_free: bool
    _ask_index: Any
    _ask_pending: Any
    _boot_error: Any
    _booting: Any
    _busy: Any
    _click_map: Dict[int, str]
    _cancel_requested: Any
    _close_session_picker: Callable[..., Any]
    _close_slash_menu: Callable[..., Any]
    _close_task_browser: Callable[..., Any]
    _commands: Any
    _confirm_pending: Any
    _follow: Any
    _help_open: Any
    _input: Any
    _last_assistant_text: Any
    _last_user_text: Any
    _mcp_visible: Any
    _moon_suppressed: Any
    _on_input_changed: Callable[..., Any]
    _open_session_picker: Callable[..., Any]
    _open_task_browser: Callable[..., Any]
    _push_history: Callable[..., Any]
    _record_slash_usage: Callable[..., Any]
    _request_exit: Callable[..., Any]
    _resolve_ask: Callable[..., Any]
    _resolve_confirm: Callable[..., Any]
    _resolve_trust: Callable[..., Any]
    _run_submit: Any
    _scroll_log: Callable[..., Any]
    _scroll_to_bottom: Callable[..., Any]
    _scroll_to_top: Callable[..., Any]
    _draft: Any
    _events: Any  # 跨 mixin 共享事件日志 (纯声明, 运行期不赋值)
    _bindings_mtime: Any
    _cycle_permission_mode: Callable[..., Any]
    _session_picker_open: Callable[..., Any]
    _slash_index: int
    _slash_items: Any
    _slash_metas: List[str]
    _slash_move: Callable[..., Any]
    _slash_open: Any
    _sp_accept: Callable[..., Any]
    _sp_move: Callable[..., Any]
    _sp_panel: Any
    _sp_toggle_scope: Callable[..., Any]
    _streaming: Any
    _task_browser_open: Callable[..., Any]
    _tb_accept: Callable[..., Any]
    _tb_move: Callable[..., Any]
    _tb_panel: Any
    _tb_stop: Callable[..., Any]
    _tb_toggle_filter: Callable[..., Any]
    _toast: Any
    _toast_until: Any
    _toggle_help: Callable[..., Any]
    _tool_detail: Any
    _trust_index: Any
    _trust_pending: Any
    _turn_started: Any
    _turn_tool_lines: List[str]
    _view_top: Any
    _viewport_rows: Callable[..., Any]
    append_log: Callable[..., Any]
    on_command: Optional[Callable[[str], Optional[str]]]
    toggle_audit: Callable[..., Any]
    toggle_diff: Callable[..., Any]
    toggle_mcp_status: Callable[..., Any]
    toggle_todo: Callable[..., Any]

    def _set_clipboard(self, event: Any, text: str, label: str) -> None:
            """写系统剪贴板并给用户一条可感知的状态提示。

            prompt_toolkit 的 ``app.clipboard.set_text`` 在 Windows 上经
            ``WindowsClipboard`` 走 win32 剪贴板; 在无剪贴板的伪终端/测试环境,
            ``InMemoryClipboard`` 兜底, 状态提示会标注已复制而非报错。
            """
            text = text.rstrip("\n")
            if not text:
                return
            try:
                event.app.clipboard.set_text(text)
                # 状态行提示: 临时写入 _status_toast, 由 _status_hud 优先展示
                self._toast = f"已复制{label} ({len(text)} 字符)"
                self._toast_until = time.monotonic() + 2.0
            except Exception as exc:  # noqa: BLE001
                self._toast = f"复制失败: {exc}"
                self._toast_until = time.monotonic() + 2.0
            event.app.invalidate()

    def _copy_last_answer(self, event: Any) -> None:
            self._set_clipboard(event, self._last_assistant_text, "助手回复")

    def _copy_last_user(self, event: Any) -> None:
            self._set_clipboard(event, self._last_user_text, "输入")

    def _build_keys(self) -> KeyBindings:
            from prompt_toolkit.filters import Condition as _Cond
            kb = KeyBindings()

            # ---- 用户可编辑键位 (Claude Code 同款 keybindings_chords) ----
            # 从 ~/.tuan/keybindings.json 读取覆盖, _bind 把动作的默认键序列替换
            # 为用户指定键序列 (含和弦)。覆盖只改键序列, handler 不变。
            user_bindings = load_user_bindings()

            user_contexts = load_user_contexts()

            def _bind(action: str, default: str, **kw: Any) -> Any:
                keys = user_keys(action, user_bindings, default)
                seq = parse_chord(keys)
                # Claude Code 同款上下文分组: context= 的绑定带 Condition,
                # 只在当前 UI 上下文匹配时生效; 同键时后注册者胜出
                # (prompt_toolkit matches[-1]), 不匹配则落回全局/默认绑定。
                ctx = kw.pop("context", None)
                if ctx:
                    cond = _Cond(lambda c=ctx: (  # type: ignore[misc]
                        c == "Global" or self._current_key_context() == c))
                    # Filter.__bool__ 会主动抛 ValueError (真值有歧义), 必须
                    # 用 is not None 判存在, 不能 if kw.get("filter")。
                    kw["filter"] = (kw["filter"] & cond) if kw.get("filter") is not None else cond
                return kb.add(*seq, **kw)

            @_bind("exit", "c-c")
            def _(event: Any) -> None:
                self._request_exit(event)

            @_bind("exit", "c-q")
            def _(event: Any) -> None:
                self._request_exit(event)

            @_bind("submit", "enter")
            def _(event: Any) -> None:
                self._handle_enter(event)

            # ---- 多行输入 (Claude Code / Codex 同款) ----
            # Alt+Enter 与 Ctrl+J 插入换行, Enter 提交。多数终端把 Shift+Enter
            # 也报成 ControlM (和 Enter 不可区分), 因此以 Alt+Enter 为主要换行键
            # (与 Claude Code 官方一致); Ctrl+J (\n) 作为兜底, 在所有终端都可达。
            # prompt_toolkit 的 TextArea(multiline=True) 默认把 Enter 也当换行,
            # 上面显式绑定 "enter" 已优先覆盖; 这里补齐两个换行键。
            @_bind("insert_newline", "escape enter", eager=True)
            def _(event: Any) -> None:
                event.current_buffer.newline()

            @_bind("insert_newline", "c-j")
            def _(event: Any) -> None:
                event.current_buffer.newline()

            @_bind("toggle_audit", "c-o")
            def _(event: Any) -> None:
                self.toggle_audit()

            # ---- 命令面板 (OpenCode ctrl+p): 打开 "/" 命令面板 ----
            # OpenCode 用 ctrl+p 唤起命令面板; 我们复用 Claude Code 同款 "/" 面板,
            # ctrl+p 等价于在输入框预填 "/" 并弹出面板 (空前缀列出全部命令)。
            @_bind("open_command_panel", "c-p")
            def _(event: Any) -> None:
                if self._booting or self._boot_error or self._trust_pending:
                    return
                # 打开 "/" 面板: 若输入框为空则预填 "/", 否则保持原文本触发过滤
                try:
                    if not self._input.text:
                        self._input.text = "/"
                    self._slash_open = True
                    self._on_input_changed()
                    event.app.invalidate()
                except Exception as exc:  # noqa: BLE001 - 输入框未就绪 (极早期启动)
                    log.warning("InteractMixin._(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)

            # ---- 复制文本 (不能复制很难受) ----
            # F6: 复制最后一条助手回复到系统剪贴板; F7: 复制最后一条用户输入。
            # prompt_toolkit 的剪贴板是 Application 级, 用 app.clipboard.set_text
            # 写系统剪贴板 (Windows 下自动走 win32/msvcrt)。
            @_bind("copy_last_answer", "f6")
            def _(event: Any) -> None:
                self._copy_last_answer(event)

            @_bind("copy_last_input", "f7")
            def _(event: Any) -> None:
                self._copy_last_user(event)

            # ---- 对话区回卷 (Claude Code 同款): 整屏翻页 / 逐行 / 到顶到底 ----
            # (不用 Ctrl+U/Ctrl+D: 会被输入框的编辑键抢占, 见 TextArea buffer 绑定)
            @_bind("scroll_up_page", "pageup")
            def _(event: Any) -> None:
                self._scroll_log(-page_step(self._viewport_rows()))
                event.app.invalidate()

            @_bind("scroll_down_page", "pagedown")
            def _(event: Any) -> None:
                self._scroll_log(page_step(self._viewport_rows()))
                event.app.invalidate()

            # Shift+PgUp/PgDn: 逐行微调 (整屏翻页有时太粗, 尤其快到顶/底时)
            @_bind("scroll_up_line", "s-pageup")
            def _(event: Any) -> None:
                self._scroll_log(-1)
                event.app.invalidate()

            @_bind("scroll_down_line", "s-pagedown")
            def _(event: Any) -> None:
                self._scroll_log(1)
                event.app.invalidate()

            # Ctrl+↑/↓: 等价降级键 (不再是主路径)。主路径为鼠标滚轮 /
            # PageUp/PageDown 半屏 / Shift+方向键逐行 —— 对齐 Hermes TUI 映射。
            @_bind("scroll_up_line", "c-up")
            def _(event: Any) -> None:
                self._scroll_log(-1)
                event.app.invalidate()

            @_bind("scroll_down_line", "c-down")
            def _(event: Any) -> None:
                self._scroll_log(1)
                event.app.invalidate()

            @_bind("scroll_to_top", "home")
            def _(event: Any) -> None:
                self._scroll_to_top()
                event.app.invalidate()

            @_bind("scroll_to_bottom", "end")
            def _(event: Any) -> None:
                self._scroll_to_bottom()
                event.app.invalidate()

            # ---- 鼠标滚轮: 回看对话历史 (Claude Code 同款) ----
            # prompt_toolkit 把鼠标事件送进按键系统, 分两条通道 (见
            # prompt_toolkit/key_binding/bindings/mouse.py):
            #   - `Keys.Vt100MouseEvent`: VT100/xterm/SGR 序列 (终端上报
            #     `ESC [ < 64 ; col ; row M` 等), conpty 走这条;
            #   - `Keys.WindowsMouseEvent`: Windows 原生控制台鼠标事件。
            # 两条都要接, 且**只能靠 event.data 的 event_type 区分滚轮与点击** ——
            # 滚轮不是独立键名 (`<scroll-up>` 在本版本 pt 里解析不出来)。
            # Shift+方向键也一并接: 部分终端把滚轮降级报成它。
            @kb.add(Keys.Vt100MouseEvent)
            @kb.add(Keys.WindowsMouseEvent)
            def _(event: Any) -> Any:
                mode = normalize_mouse_tracking(getattr(self, "_mouse_tracking", "all"))
                if mode == "off":
                    return NotImplemented
                # 关键: 这里的 event.data 是**原始转义串** ("\x1b[<64;40;10M"),
                # 不是 MouseEvent。旧代码直接读 data.event_type 恒为空 →
                # 滚轮永远匹配不上, 用户实测"滚轮没反应"的根因。
                data = self._decode_mouse_data(getattr(event, "data", None))
                if data is None:
                    return NotImplemented
                etype = getattr(data, "event_type", None)
                name = getattr(etype, "name", "") or str(etype)
                # Shift 修饰: 交回终端/默认绑定 —— 让 Shift+拖选走**终端原生复制**,
                # Shift+滚轮走终端原生滚动。
                modifiers: frozenset = getattr(data, "modifiers", frozenset()) or frozenset()
                if any(getattr(m, "name", "") == "SHIFT" for m in modifiers):
                    return NotImplemented
                if name == "SCROLL_UP":
                    self._mouse_wheel(event, up=True, modifiers=modifiers)
                    return None
                if name == "SCROLL_DOWN":
                    self._mouse_wheel(event, up=False, modifiers=modifiers)
                    return None
                if tracking_allows_buttons(mode) and name in (
                        "MOUSE_DOWN", "MOUSE_MOVE", "MOUSE_UP"):
                    pos = getattr(data, "position", None)
                    cur = (pos.x, pos.y) if pos is not None else None
                    if name == "MOUSE_DOWN":
                        # 记下按下坐标: 只有"按下与释放同点"才算点击。
                        # buttons/all 档开了 1002/1003 后拖拽选择会在松手时
                        # 上报 MOUSE_UP; 不做判定, 拖选终点若落在卡片/菜单行上
                        # 就会**误触选项** (确认/执行命令), 与"保留拖选复制"
                        # 的初衷正好相反。
                        self._mouse_press_pos = cur
                        return NotImplemented
                    if name == "MOUSE_MOVE":
                        # button-motion (拖拽中): 作废按下点, 阻止松手误触。
                        self._mouse_press_pos = "drag"
                        return NotImplemented
                    # MOUSE_UP
                    press = getattr(self, "_mouse_press_pos", None)
                    self._mouse_press_pos = None
                    if press == "drag":
                        return NotImplemented
                    # press is None: 终端只发 UP / 测试注入, 保持旧行为允许点击;
                    # press 是坐标: 必须与释放点一致才算点击。
                    if press is not None and cur is not None and press != cur:
                        return NotImplemented
                    if self._on_click(event, pos=pos):
                        return None
                    return NotImplemented
                # 其余 (含 wheel 档的点击/移动): 不消费, 交回终端原生拖选复制
                return NotImplemented

            @kb.add("s-up")
            def _(event: Any) -> None:
                self._scroll_log(-1)
                event.app.invalidate()

            @kb.add("s-down")
            def _(event: Any) -> None:
                self._scroll_log(1)
                event.app.invalidate()

            # ---- "/" 命令面板: Tab 确认填入, ↑↓ 游走菜单 (关闭时回退默认行为), Esc 关闭 ----
            @_bind("panel_accept", "c-i")  # Tab
            def _(event: Any) -> None:
                if self._mention_open and self._mention_items:  # type: ignore[attr-defined]
                    self._accept_mention(event)  # type: ignore[attr-defined]
                    return
                if self._mm_open and self._mm_items:  # type: ignore[attr-defined]
                    _cmd = self._mm_accept()  # type: ignore[attr-defined]
                    if _cmd:
                        event.current_buffer.insert_text(_cmd)
                    return
                if self._slash_open and self._slash_items:
                    self._accept_slash(event)
                    return
                b = event.current_buffer
                if b.complete_state:  # 兼容旧补全路径 (外部直接驱动 buffer 的场景)
                    b.complete_next()
                else:
                    b.start_completion(select_first=True)

            @_bind("panel_down", "down")
            def _(event: Any) -> None:
                if self._sp_panel:
                    self._sp_move(1)
                    return
                if self._tb_panel:
                    self._tb_move(1)
                    return
                if self._ask_pending:
                    self._ask_move(1)
                    event.app.invalidate()
                    return
                if self._trust_pending:
                    self._trust_index = 1
                    event.app.invalidate()
                    return
                if self._mm_open and self._mm_items:  # type: ignore[attr-defined]
                    self._mm_move(1)  # type: ignore[attr-defined]
                    event.app.invalidate()
                    return
                if self._mention_open and self._mention_items:  # type: ignore[attr-defined]
                    self._mention_move(1)  # type: ignore[attr-defined]
                    event.app.invalidate()
                    return
                if self._slash_open and self._slash_items:
                    self._slash_move(1)
                    event.app.invalidate()
                    return
                b = event.current_buffer
                if b.complete_state:
                    b.complete_next()
                else:
                    # 面板关闭: 交还默认行为 (↑↓ 历史导航 / 光标移动)。
                    # 早先这里"匹配却不代理"吞掉了按键, 导致历史导航失效。
                    b.auto_down(count=event.arg or 1)

            @_bind("panel_up", "up")
            def _(event: Any) -> None:
                if self._sp_panel:
                    self._sp_move(-1)
                    return
                if self._tb_panel:
                    self._tb_move(-1)
                    return
                if self._ask_pending:
                    self._ask_move(-1)
                    event.app.invalidate()
                    return
                if self._trust_pending:
                    self._trust_index = 0
                    event.app.invalidate()
                    return
                if self._mm_open and self._mm_items:  # type: ignore[attr-defined]
                    self._mm_move(-1)  # type: ignore[attr-defined]
                    event.app.invalidate()
                    return
                if self._mention_open and self._mention_items:  # type: ignore[attr-defined]
                    self._mention_move(-1)  # type: ignore[attr-defined]
                    event.app.invalidate()
                    return
                if self._slash_open and self._slash_items:
                    self._slash_move(-1)
                    event.app.invalidate()
                    return
                b = event.current_buffer
                if b.complete_state:
                    b.complete_previous()
                else:
                    # 同 down: 面板关闭时交还默认行为, 修复 ↑ 历史导航被吞。
                    b.auto_up(count=event.arg or 1)

            @_bind("toggle_diff", "c-d")
            def _(event: Any) -> None:
                """Ctrl+D 开合右侧 diff 实时面板 (Claude Code 同款)。"""
                self.toggle_diff()
                event.app.invalidate()

            # ---- Kimi 移植: Ctrl+R 会话选择器 / Ctrl+T 后台任务浏览器 / F2 MCP 状态 ----
            @_bind("open_session_picker", "c-r")
            def _(event: Any) -> None:
                """Ctrl+R: 打开会话选择器 (Kimi Code 同款, 浏览/恢复会话)。"""
                if not self._session_picker_open():
                    self._open_session_picker()
                event.app.invalidate()

            @_bind("open_task_browser", "c-t")
            def _(event: Any) -> None:
                """Ctrl+T: 打开后台任务浏览器 (Kimi Code 同款, 查看/停止任务)。"""
                if not self._task_browser_open():
                    self._open_task_browser()
                event.app.invalidate()

            @_bind("toggle_mcp_status", "f2")
            def _(event: Any) -> None:
                """F2: 开合 MCP 服务器状态面板。

                注意: prompt_toolkit 中 ``Keys.Enter == Keys.ControlM`` (都是 ``c-m``),
                而 codex (crossterm) 里 Enter 与 Ctrl+M 是不同键。若绑定 ``c-m``,
                合并注册表 ``matches[-1]`` 会选中最后注册的 ``c-m``, 导致回车被
                MCP 面板开关劫持、提交/信任确认卡死。因此改用 F2 (codex 无该键位,
                且与现有绑定无冲突)。
                """
                self.toggle_mcp_status()
                event.app.invalidate()

            @_bind("toggle_todo", "f3")
            def _(event: Any) -> None:
                """F3: 开合右侧任务清单执行面板 (Agent todo 进度只读展示)。"""
                self.toggle_todo()
                event.app.invalidate()

            # ---- 面板内单键: 会话选择器 Ctrl+A 切范围 / 任务浏览器 A 切过滤、X 停止 ----
            @_bind("mm_section_1", "1")
            @_bind("mm_section_2", "2")
            @_bind("mm_section_3", "3")
            def _(event: Any) -> None:
                # 一级菜单展开时, 数字 1-9 直达对应模块首条命令
                if not getattr(self, "_mm_open", False):
                    event.current_buffer.insert_text(event.key_sequence[0].key)
                    return
                self._mm_jump_section(int(event.key_sequence[0].key))  # type: ignore[attr-defined]
                event.app.invalidate()

            @kb.add("c-g")
            def _(event: Any) -> None:
                # Tuan 分模块一级菜单 (Ctrl-G 开合; 与 slash 面板互斥)
                self.toggle_main_menu()  # type: ignore[attr-defined]
                event.app.invalidate()

            @kb.add("c-a")
            def _(event: Any) -> None:
                if self._sp_panel:
                    self._sp_toggle_scope()
                    return
                # 面板关闭: 交还默认 (Ctrl+A = 光标到行首), 避免输入框编辑行为被吞
                b = event.current_buffer
                b.beginning_of_line()

            @kb.add("a")
            def _(event: Any) -> None:
                if self._tb_panel:
                    self._tb_toggle_filter()
                    return

            @kb.add("x")
            def _(event: Any) -> None:
                if self._tb_panel:
                    self._tb_stop()
                    return

            # Esc 只在「有面板/菜单打开」时才由我们接管 (filter 为假时不匹配)。
            # prompt_toolkit 的键位处理只调用 matches[-1] (后注册者胜出), 我们的
            # 绑定若无条件接管 Esc, 会吞掉 vi 模式默认绑定 _back_to_navigation
            # (INSERT -> NORMAL), 导致 /vim on 后 Esc 无法回 NORMAL。
            from prompt_toolkit.filters import Condition as _Cond

            def _panel_open_filter() -> _Cond:
                """Esc 绑定的 filter: 仅当有面板/菜单打开时为真。"""
                return _Cond(lambda: bool(
                    self._sp_panel or self._tb_panel
                    or getattr(self, "_mcp_visible", False)
                    or self._mention_open or self._slash_open  # type: ignore[attr-defined]
                    or self._help_open))

            @_bind("panel_close", "escape", filter=_panel_open_filter())
            def _(event: Any) -> None:
                # Esc 逐层关闭: 面板 > 审计 > diff > "@" 面板 > "/" 命令面板
                if self._sp_panel:
                    self._close_session_picker()
                    event.app.invalidate()
                    return
                if self._tb_panel:
                    self._close_task_browser()
                    event.app.invalidate()
                    return
                if getattr(self, "_mcp_visible", False):
                    self.toggle_mcp_status()
                    event.app.invalidate()
                    return
                if self._mention_open:  # type: ignore[attr-defined]
                    self._close_mention_menu()  # type: ignore[attr-defined]
                    event.app.invalidate()
                    return
                if self._mm_open:  # type: ignore[attr-defined]
                    self.close_main_menu()  # type: ignore[attr-defined]
                    return
                if self._slash_open:
                    self._close_slash_menu()
                    event.app.invalidate()
                    return
                if self._help_open:
                    self._toggle_help()
                    event.app.invalidate()
                    return

            # Codex 同款 "?": 空输入时开合快捷键帮助浮层 (shortcut_overlay.rs)。
            # 只在输入框为空且非 busy/streaming/面板态时响应 —— "?" 本身仍是可输入字符,
            # 不能劫持用户正想打问号的消息。
            @_bind("toggle_help", "?")
            def _(event: Any) -> None:
                if (self._help_open
                        or (not self._busy and not self._streaming
                            and not self._slash_open and not self._commands
                            and not self._sp_panel and not self._tb_panel
                            and not self._mcp_visible
                            and not self._input.text.strip())):
                    self._toggle_help()
                    event.app.invalidate()

            # ================= Claude Code TUI 融入: 输入层语义 =============
            # 全部为新增动作/绑定, 不改动上方任何既有键位与 handler。
            # 注册在末尾: 同键时上下文绑定优先, 不匹配时 filter 为假自动落回。

            @_bind("cycle_icons", "c-y", context="Global")
            def _(event: Any) -> None:
                """c-y: 循环活动图标档位 (dynamic → static → off)。"""
                try:
                    from ..ui import prefs as _p
                    mode = _p.cycle_activity_icons()
                    self._toast = f"活动图标: {mode} (c-y 循环)"
                    self._toast_until = time.monotonic() + 2.0
                except Exception as exc:  # noqa: BLE001
                    log.warning("InteractMixin.cycle_icons(): 非致命异常已忽略: %s", exc)
                event.app.invalidate()

            @_bind("cycle_mode", "s-tab", context="Global")
            def _(event: Any) -> None:
                """Shift+Tab 循环 Tuan 自有审批档位 (CC 模式循环的可见性语义)。

                循环限定 chat/sync/auto/plan 四档, **不含 yolo** —— 避免一个
                误触把会话切进最高权限档; 裁决逻辑与红线完全不动。
                """
                self._cycle_permission_mode()
                event.app.invalidate()

            def _transcript_ctx() -> Any:
                """Transcript 上下文且输入框为空: 让 c / > 成为面板单键。

                输入框有内容时不劫持可打印字符 (CC 的 context 栈语义: 有焦点
                的输入字段优先接收字符), 避免审计面板开着就打不出 c 开头的消息。
                """
                return _Cond(lambda: self._current_key_context() == "Transcript"
                             and not self._input.text.strip())

            @_bind("draft_stash", "c-s", context="Chat")
            def _(event: Any) -> None:
                """Ctrl+S 暂存/恢复草稿 (CC 同键双义: 有内容暂存, 空输入恢复)。"""
                buf = self._input.buffer
                if buf.text:
                    self._draft = (buf.text, buf.cursor_position)
                    buf.reset()
                    self._toast = "草稿已暂存 (Ctrl+S 恢复)"
                    self._toast_until = time.monotonic() + 2.0
                elif getattr(self, "_draft", None):
                    text, pos = self._draft
                    buf.text = text
                    buf.cursor_position = min(pos, len(text))
                    self._draft = None
                    self._toast = "草稿已恢复"
                    self._toast_until = time.monotonic() + 2.0
                event.app.invalidate()

            @_bind("copy_raw_markdown", "c", context="Transcript",
                   filter=_transcript_ctx())
            def _(event: Any) -> None:
                """c: 复制上一条回复的**原始 Markdown** (避开渲染硬换行)。"""
                self._copy_last_answer(event)

            @_bind("export_transcript", ">", context="Transcript",
                   filter=_transcript_ctx())
            def _(event: Any) -> None:
                """>: 把当前转写刷进终端原生 scrollback (CC 同款导出通道)。"""
                self._export_transcript(event)

            # 供动画心跳轮询: 首帧记录基线 mtime, 之后文件变更才触发重建。
            self._bindings_mtime = bindings_mtime()
            return kb

    def _current_key_context(self) -> str:
        """当前 UI 所处的键位上下文 (Claude Code context 栈语义的 Tuan 映射)。

        判定顺序与 Esc 逐层关闭一致: 确认态 > 帮助 > 任务/会话面板 >
        转写/审计面板 > 补全面板 > 普通聊天输入。任何异常一律回 Global
        (fail-safe, 不让上下文判定把整个键位系统卡死)。
        """
        try:
            # 覆盖层优先: 帮助浮层在最上, 其后才是确认态 (与 Esc 逐层关闭
            # 的层次一致; CC 的 context 栈同样由最上层覆盖层决定匹配)。
            if self._help_open:
                return "Help"
            if self._trust_pending or self._confirm_pending or self._ask_pending:
                return "Confirmation"
            if self._sp_panel or self._tb_panel:
                return "Task"
            if (self._mcp_visible or getattr(self, "_tool_detail", False)
                    or getattr(self, "_diff_visible", False)):
                return "Transcript"
            if self._slash_open or getattr(self, "_mention_open", False)                     or getattr(self, "_mm_open", False):
                return "Autocomplete"
            return "Chat"
        except Exception as exc:  # noqa: BLE001
            log.debug("InteractMixin._current_key_context(): 非致命异常已忽略: %s", exc)
            return "Global"

    def _transcript_lines(self) -> List[str]:
        """从事件日志提取可导出的纯文本行 (rich/list 事件不参与)。"""
        out: List[str] = []
        try:
            events = list(self._events)[-5000:]
        except Exception as exc:  # noqa: BLE001
            log.debug("InteractMixin._transcript_lines(): 非致命异常已忽略: %s", exc)
            return out
        for ev in events:
            if isinstance(ev, str):
                text = ev
            elif isinstance(ev, tuple) and len(ev) == 2:
                text = str(ev[1])
            else:
                continue
            # 每条事件压成一行, 避免终端 scrollback 里出现硬换行污染搜索。
            text = text.replace("\r", " ").replace("\n", " ")
            if text.strip():
                out.append(text.rstrip())
        return out

    def _export_transcript(self, event: Any) -> None:
        """转写导出: 落临时文件 + 同步剪贴板 (CC ``>`` 的可搜索语义)。

        不临时退出备用屏 —— pt 的 ``Renderer.reset()`` 会连带禁用 bracketed
        paste, 且与自管 DECSET/DECRST 的 Hermes 鼠标契约冲突。副作用集中在
        ``transcript_export.export_transcript``, 失败只给 toast。
        """
        from .transcript_export import export_transcript
        try:
            result = export_transcript(self._transcript_lines(),
                                       clipboard=getattr(event.app, "clipboard", None))
            if result.get("ok"):
                extra = " · 已复制到剪贴板" if result.get("copied") else ""
                self._toast = f"已导出 {result['lines']} 行 → {result['path']}{extra}"
            else:
                self._toast = f"转写导出失败: {result.get('reason', '未知')}"
            self._toast_until = time.monotonic() + 2.0
        except Exception as exc:  # noqa: BLE001
            log.warning("InteractMixin._export_transcript(): 非致命异常已忽略: %s", exc)
            self._toast = "转写导出失败"
            self._toast_until = time.monotonic() + 2.0
        event.app.invalidate()

    def _apply_vim_mode(self) -> None:
        """按偏好设置输入框编辑模式 (vim NORMAL/INSERT 状态机由 prompt_toolkit 驱动)。

        prompt_toolkit 的默认绑定里已含完整 vi 键位 (i/a/o 进 INSERT, Esc 回 NORMAL,
        hjkl/w/b/0/$/^ 移动, % 括号配对, 复制粘贴等), 且每个绑定都按 ``vi_mode()`` /
        ``insert_mode()`` 过滤。这些 filter 每次按键时读 ``app.editing_mode`` 的**当前值**,
        因此只要切换 ``app.editing_mode`` 即可, 不需要重建 KeyBindings。
        """
        enabled = False
        try:
            from ..ui import prefs as _prefs
            enabled = bool(_prefs.vim_mode())
        except Exception as exc:  # noqa: BLE001 - 偏好不可用时保持 emacs
            log.debug("InteractMixin._apply_vim_mode(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
        self._vim_mode_enabled = enabled
        if self._app is None:  # type: ignore[attr-defined]
            return
        self._set_editing_mode(enabled)

    def _set_editing_mode(self, enabled: bool) -> None:
        """把 app.editing_mode 切到 VI / EMACS (filter 读当前值, 切换即时生效)。"""
        if self._app is None:  # type: ignore[attr-defined]
            return
        try:
            from prompt_toolkit.application.application import EditingMode
            self._app.editing_mode = EditingMode.VI if enabled else EditingMode.EMACS  # type: ignore[attr-defined]
        except Exception as exc:  # noqa: BLE001 - 模式切换失败不影响输入
            log.warning("InteractMixin._set_editing_mode(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)

    def _on_vim_mode_changed(self, enabled: bool) -> None:
        """prefs.set_vim_mode 的回调: 会话内热切换 (/vim on|off) 即时改编辑模式。

        以弱引用注册 (见 prefs.add_listener), TUI 实例被回收后自动注销。
        """
        self._vim_mode_enabled = bool(enabled)
        self._set_editing_mode(bool(enabled))

    def _handle_enter(self, event: Any) -> None:
            # Claude Code 同款 ``\``+Enter 换行: 行尾反斜杠 (奇数个) 表示续行,
            # 去掉该反斜杠并插入换行, 不提交。仅限无面板/确认态的纯输入场景,
            # 与 Alt+Enter / Ctrl+J 并列, 是跨平台最可达的多行入口。
            if (not self._ask_pending and not self._trust_pending
                    and not self._confirm_pending and not self._sp_panel
                    and not self._tb_panel and not self._slash_open
                    and not getattr(self, "_mention_open", False)):
                try:
                    raw = self._input.text
                    trailing = len(raw) - len(raw.rstrip("\\"))
                    if trailing and trailing % 2 == 1 and self._input.buffer.cursor_position == len(raw):
                        self._input.buffer.delete_before_cursor(1)
                        # 不用 Buffer.newline(): pt 3.0.53 的 insert_text 默认
                        # fire_event=True 会触发异步 auto-suggest, headless /
                        # 启动早期 (无运行中事件循环) 会抛 RuntimeError。
                        # 纯聊天输入态无补全面板, fire_event=False 语义等价。
                        self._input.buffer.insert_text("\n", fire_event=False)
                        event.app.invalidate()
                        return
                except Exception as exc:  # noqa: BLE001 - 输入框未就绪不阻断提交
                    log.debug("InteractMixin._handle_enter(): 反斜杠续行降级: %s", exc)
            # 模型提问态优先级最高: 模型在等用户拍板, 输入框此刻就是选项答复通道
            # (↑↓ 已由键位路由到 _ask_move; Enter 取高亮项 / 编号 / 自由文本)。
            # 必须排在 slash 面板与 trust 之前, 否则提问会被当成普通输入吞掉。
            if self._ask_pending:
                self._resolve_ask(self._input.text)
                self._input.buffer.reset()
                event.app.invalidate()
                return
            # "@" 文件内联建议展开: Enter 确认高亮文件 (替换 token, 不直接执行)
            if self._mention_open and self._mention_items:  # type: ignore[attr-defined]
                self._accept_mention(event)  # type: ignore[attr-defined]
                return
            # Kimi 面板确认: 会话选择器 Enter=恢复, 任务浏览器 Enter=看输出
            if self._sp_panel:
                self._sp_accept()
                event.app.invalidate()
                return
            if self._tb_panel:
                self._tb_accept()
                event.app.invalidate()
                return
            # "/" 命令面板展开: Enter 确认高亮项 (填入输入框, 不直接执行 —— 与
            # Claude Code 一致, 填好后可继续输参数或再按回车执行)
            # 修复: 当用户已完整输入命令(如 /web)时, 输入框文本已与高亮项精确
            # 匹配, 此时第一次 Enter 应直接执行命令, 而非仅回填导致需要二次 Enter。
            if self._slash_open and self._slash_items:
                text = self._input.text.strip()
                idx = max(0, min(self._slash_index, len(self._slash_items) - 1))
                if text and text == self._slash_items[idx]:
                    # 已完整输入命令 → 关闭面板, 落入下方执行逻辑
                    self._slash_open = False
                    self._slash_items = []
                    self._slash_metas = []
                else:
                    self._accept_slash(event)
                    return
            text = self._input.text.strip()
            # 信任确认态: 优先按 y/n 解析; 若用户直接输入了别的内容, 说明他就是要用这个
            # 工作区 —— 自动记为信任, 并把这句当作正常消息继续往下走。
            # (此前非 y/n 输入只提示"无效"并停在确认态: 用户不按 y/n 就永远进不了对话,
            #  表现即"TUI 没有输入框 / 输入没反应"。
            #  **必须排在空输入 guard 之前**: 否则空输入按 Enter 会在 `if not text: return`
            #   处提前退出, 永远到不了这里 —— 默认高亮项 (信任) 无法用回车确认, 信任卡
            #   就此卡死 (用户"完全进不去")。空回车 = 按当前 ↑↓ 高亮项确认。)
            if self._trust_pending:
                # ① 用户直接输入了明确的 y/n/1/2/是/否/信任/只读 → 按文本解析
                if text and self._resolve_trust(text):
                    self._input.buffer.reset()
                    event.app.invalidate()
                    return
                # ② 否则按当前 ↑↓ 高亮项确认 (默认高亮=信任, 空回车也能进工作区);
                #    既修复"对话框没有选项"的渲染缺失, 也修复"不按 y/n 就永远卡在确认态"。
                self._resolve_trust("y" if self._trust_index == 0 else "n")
                self._input.buffer.reset()
                event.app.invalidate()
                return
            # 命令确认态: 同样只接受 y/n (或确认码)。必须排在 _busy 判断之前 ——
            # 确认期间 _busy=True (防止用户又提交一轮对话), 但输入框此刻正是答复通道。
            # 空回车按"未答复"处理 (不误放行), 不提前 return —— 交给 _resolve_confirm 判无效。
            if self._confirm_pending:
                self._resolve_confirm(text)
                self._input.buffer.reset()
                event.app.invalidate()
                return
            if not text:
                return
            if self._booting or self._boot_error:
                self.append_log(t("tui.booting_wait"))
                return
            if self._busy:
                self.append_log(t("tui.busy_wait"))
                return

            self._push_history(text)
            self._input.buffer.reset()
            self._busy = True
            self._turn_started = time.monotonic()
            self._cancel_requested.clear()
            self._moon_suppressed = False  # 新一轮回合, 思考月亮恢复可用
            # 新一轮: 重置工具折叠缓冲, 并回到自动跟随底部 (让最新回复可见)
            self._turn_tool_lines = []
            self._tool_detail = False
            self._follow = True
            self._view_top = 0

            # 命令: 支持 `/cmd` 与 Kimi 同款 `+/cmd` (归一化后统一走 on_command)
            cmd = None
            if text.startswith("/"):
                cmd = text
            elif text.startswith("+/"):
                cmd = "/" + text[2:]
            if cmd and self.on_command:
                # 提交幂等键: 同一命令在 350ms 内的重复 Enter 直接忽略。
                # 防止键位重复注册 / 双分派面导致 "/" 命令被执行 2 次甚至多次。
                _now = time.monotonic()
                guard = getattr(self, "_submit_guard", None)
                if guard is not None and guard[0] == cmd and _now - guard[1] < 0.35:
                    self._busy = False
                    event.app.invalidate()
                    return
                self._submit_guard = (cmd, _now)
                self._record_slash_usage(cmd)  # C-3.5: 记录最近使用, 下次 "/" 优先
                result = self.on_command(cmd)
                if result:
                    self.append_log(result)
                self._busy = False
                event.app.invalidate()
                return

            self.append_log(f"{USER_MESSAGE_BULLET}{text}")
            self._last_user_text = text  # 供复制
            threading.Thread(
                target=self._run_submit, args=(text,),
                name="tuan-submit", daemon=True,
            ).start()

    def _ask_move(self, delta: int) -> None:
            """↑↓ 移动选项高亮 (无选项时忽略)。"""
            pending = self._ask_pending
            if not pending:
                return
            opts = pending.get("options") or []
            if not opts:
                return
            n = len(opts)
            self._ask_free = False
            self._ask_index = max(0, min(n - 1, self._ask_index + delta))

    def _wheel_owner(self) -> bool:
            """当前是否有交互卡片占用"上下"语义 —— 有则滚轮让位给卡片。

            模型提问 (ask_user)、首次信任确认、"/" 命令面板这三种状态下,
            ↑↓ 是"在选项之间移动", 不是"翻历史"。若滚轮此时也拿去翻页,
            用户会看到选项列表却在滚动一个静止的画面 —— 表现为"能看不能选"。
            """
            return bool(self._ask_pending or self._trust_pending
                        or self._confirm_pending
                        or (self._slash_open and self._slash_items))

    def _decode_mouse_data(self, raw: Any) -> Any:
        """把 prompt_toolkit 的鼠标原始串解析成 ``MouseEvent``。

        ``Keys.Vt100MouseEvent`` / ``Keys.WindowsMouseEvent`` 的 ``event.data``
        是终端上报的原始转义串或 ``"button;type;x;y"``, **不是** MouseEvent。
        不解析就读 ``data.event_type`` 永远拿到 None —— 滚轮因此完全失效。
        支持三种编码: X10 经典 (``ESC [ M`` + 3 字节)、SGR (``ESC [ < n;x;y M/m``,
        xterm 默认)、Windows 控制台 (``button;type;x;y``)。
        """
        if raw is None:
            return None
        if getattr(raw, "event_type", None) is not None:
            return raw  # 已是 MouseEvent (部分终端/测试注入)
        if not isinstance(raw, str):
            return None
        try:
            from prompt_toolkit.mouse_events import (MouseButton, MouseEvent,
                                                     MouseEventType,
                                                     MouseModifier)
            from prompt_toolkit.data_structures import Point

            text = raw
            # Windows 原生控制台: "LEFT;SCROLL_UP;12;5" (坐标为 1 基)
            if not text.startswith("\x1b["):
                parts = text.split(";")
                if len(parts) < 4:
                    return None
                # Windows 控制台上报的已经是 0 基屏幕坐标, 不能再减 1
                return MouseEvent(
                    position=Point(x=max(0, int(parts[2])),
                                   y=max(0, int(parts[3]))),
                    event_type=MouseEventType(parts[1]),
                    button=MouseButton(parts[0]),
                    modifiers=frozenset(),
                )
            if text.startswith("\x1b[M") and len(text) >= 6:
                code = ord(text[3]) - 32  # 经典编码: byte = 32 + button
                x = ord(text[4]) - 32
                y = ord(text[5]) - 32
                final = "M"
            elif text.startswith("\x1b[") and text[-1] in "mM":
                body = text[2:-1]
                sgr = body.startswith("<")
                if sgr:
                    body = body[1:]
                parts = body.split(";")
                if len(parts) != 3:
                    return None
                code, x, y = (int(parts[0]), int(parts[1]), int(parts[2]))
                if not sgr:
                    # urxvt 编码在按钮码上统一加 32: 96/97 = 滚轮上/下
                    code -= 32
                final = text[-1]
            else:
                return None
            x -= 1
            y -= 1
            mods = set()
            if code & 4:
                mods.add(MouseModifier.SHIFT)
            if code & 8:
                mods.add(MouseModifier.ALT)
            if code & 16:
                mods.add(MouseModifier.CONTROL)
            base = code & ~(4 | 8 | 16)
            if base == 64:
                etype, button = MouseEventType.SCROLL_UP, MouseButton.UNKNOWN
            elif base == 65:
                etype, button = MouseEventType.SCROLL_DOWN, MouseButton.UNKNOWN
            elif base == 32:
                etype, button = MouseEventType.MOUSE_MOVE, MouseButton.LEFT
            elif base == 33:
                etype, button = MouseEventType.MOUSE_MOVE, MouseButton.MIDDLE
            elif base == 34:
                etype, button = MouseEventType.MOUSE_MOVE, MouseButton.RIGHT
            elif base == 35:
                etype, button = MouseEventType.MOUSE_MOVE, MouseButton.NONE
            else:
                etype = (MouseEventType.MOUSE_UP if final == "m"
                         else MouseEventType.MOUSE_DOWN)
                button = {0: MouseButton.LEFT, 1: MouseButton.MIDDLE,
                          2: MouseButton.RIGHT}.get(base & 3, MouseButton.UNKNOWN)
            return MouseEvent(
                position=Point(x=max(0, x), y=max(0, y)),
                event_type=etype,
                button=button,
                modifiers=frozenset(mods),
            )
        except Exception as exc:  # noqa: BLE001 - 解析失败绝不拖垮界面
            log.debug("InteractMixin._decode_mouse_data(): 忽略无法解析的鼠标事件: %s", exc)
            return None

    def _mouse_wheel(self, event: Any, up: bool, modifiers: Any = None) -> None:
        """滚轮事件入口 —— Hermes Agent TUI 映射 (wheelAccel.ts + useInputHandlers.ts)。

        一格滚轮不再是固定的 3 行: 由事件间隔驱动加速状态机决定行数,
        修饰键进入 precision mode, 速度旋钮 TUAN_TUI_SCROLL_SPEED 可调。
        `up=True` 向历史方向 (内容下移), `up=False` 回到最新。
        """
        if self._wheel_owner():
            # 卡片态: 滚轮与 ↑↓ 键同义 —— 在选项之间移动高亮 (Hermes overlay 优先)。
            delta = -1 if up else 1
            if self._ask_pending:
                self._ask_move(delta)
            elif self._trust_pending:
                self._trust_index = 0 if up else 1
            elif self._confirm_pending:
                pass
            elif self._slash_open and self._slash_items:
                self._slash_move(delta)
            try:
                event.app.invalidate()
            except Exception as exc:  # noqa: BLE001 - 无 app 时忽略
                log.warning("InteractMixin._mouse_wheel(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            return

        if not hasattr(self, "_wheel_accel") or self._wheel_accel is None:
            # 让 init_wheel_accel_for_host 内部统一读旋钮 (TUAN_TUI_SCROLL_SPEED
            # 等三个别名), 不再在外面读一次又把结果当 base 传进去 —— 那种写法
            # 让内部 read_scroll_speed_base() 被短路, 旋钮口径分散在两处。
            self._wheel_accel = init_wheel_accel_for_host()
        if not hasattr(self, "_precision_wheel") or self._precision_wheel is None:
            self._precision_wheel = PrecisionWheel()

        direction = -1 if up else 1
        now_ms = time.monotonic() * 1000.0
        base = self._wheel_accel.base
        rows: Optional[int] = self._precision_wheel.step(
            direction, now_ms, has_modifier=has_precision_modifier(modifiers)
        )
        if rows is None:
            # 加速状态机返回的已是最终行数 (已含 base)。旧实现在这里又
            # 乘了一次 base: 旋钮=3 实际滚 9 行、xterm.js 路径滚 54 行,
            # 旋钮=20 更会到 400/2400 行 —— 一格直接翻出整个对话历史。
            rows = compute_wheel_step(self._wheel_accel, direction, now_ms)
        else:
            # precision: 至多一个 wheelStep, 不参与加速, 但仍受旋钮影响。
            rows = max(1, int(round(rows * base)))
        if rows:
            self._scroll_log(direction * rows)
        # rows == 0: 方向翻转待判 (bounce detection), 调用方 no-op
        try:
            event.app.invalidate()
        except Exception as exc:  # noqa: BLE001 - 无 app 时忽略
            log.warning("InteractMixin._mouse_wheel(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)

    def _on_click(self, event: Any, pos: Any = None) -> bool:
            """左键 MOUSE_UP 点击: 命中卡片/菜单可见选项时触发对应动作。

            坐标来源: render 阶段把各选项的屏幕绝对行号写入 ``_click_map``
            (key=屏幕行 0 起, value="target:idx")。点击时按 y 反查并分发:
            trust/ask/slash。仅 MOUSE_UP 触发动作 —— 与终端原生复制可共存。
            返回 True 表示已消费 (命中), False 交给 prompt_toolkit 默认处理。
            """
            try:
                if pos is None:
                    pos = getattr(getattr(event, "data", None), "position", None)
                if not pos or len(pos) < 2:
                    return False
                y = int(pos[1])
                # 点击后清空映射: 下帧渲染时会重新填充, 避免滞留旧坐标误触。
                target = self._click_map.pop(y, None)
                self._click_map.clear()
                if not target:
                    return False
                if target.startswith("trust:"):
                    idx = int(target.split(":", 1)[1])
                    self._trust_index = 0 if idx == 0 else 1
                    self._resolve_trust("y" if idx == 0 else "n")
                elif target.startswith("ask:"):
                    idx = int(target.split(":", 1)[1])
                    pending = self._ask_pending or {}
                    opts = pending.get("options") or []
                    if 0 <= idx < len(opts):
                        self._ask_index = idx
                        self._resolve_ask("")
                elif target.startswith("slash:"):
                    idx = int(target.split(":", 1)[1])
                    # 守卫: 仅当菜单当前展开才响应, 防止关闭后残留坐标误触。
                    if self._slash_open and 0 <= idx < len(self._slash_items):
                        self._slash_index = idx
                        self._accept_slash(event)
                try:
                    event.app.invalidate()
                except Exception as exc:  # noqa: BLE001 - 无 app 时忽略
                    log.warning("InteractMixin._on_click(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
                return True
            except Exception as exc:  # noqa: BLE001
                log.warning("InteractMixin._on_click(): 鼠标点击处理异常已忽略(设计内降级, 不改控制流): %s", exc)
                return False
