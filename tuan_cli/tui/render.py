"""青小团 TUI —— 渲染域: 对话/头部/底栏/面板/斜杠菜单/确认卡/markdown。

本模块由原 4812 行单文件 tui.py 拆分而来, 方法体逐行原样迁移 (无逻辑改动)。
模块级常量/工具/小类集中在 `tuan_cli.tui.common`, 由 `from .common import *`
注入到本模块命名空间, 因此方法体内对模块级名字的引用保持不变。
"""

from __future__ import annotations

from typing import cast

from .common import *  # noqa: F401,F403
from .footer_zones import describe_zones, extension_prefix, safety_badge
from .icons import detect_activity, icon_fragment

import logging
log = logging.getLogger(__name__)

# statusline 自定义命令输出的显示宽度上限 (对齐 CC statusLine 的截断语义)。
_SL_MAX_WIDTH = 120

# ANSI 转义序列: CSI (颜色/SGR) + OSC (超链接/标题, 以 BEL 或 ST 结尾)。
# 覆盖 CC statusLine 的 ANSI 颜色 (\\033[32m) 与 OSC 8 超链接
# (\\033]8;;url\\033\\, 可能以 \\a 或 ESC\\ 结尾)。序列整体不计宽度。
_SL_ESC_RE = re.compile(
    r"\x1b\[[0-9;?]*[a-zA-Z]"     # CSI (SGR/光标)
    r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"  # OSC (超链接/标题), BEL 或 ST 结尾
)


def _sl_ansi_aware_clip(text: str, max_width: int) -> str:
    """按**显示宽度**裁剪 statusline 输出, 保留 ANSI 转义序列完整。

    CC statusLine 的自定义命令可用 ANSI 颜色 / OSC 8 超链接 (见 CC 文档
    "What your script can output"); 若按**字符**截断会切断转义序列
    (如 ``\\x1b[32`` 只剩一半) → 底栏出现乱码并破坏颜色。这里逐个扫描:
    CSI/OSC 序列整体保留、不计宽度; 可见字符按显示宽度 (CJK/全角记 2 列)
    累计, 超过预算即停, 绝不落在转义序列中间。
    """
    out: list[str] = []
    w = 0
    i = 0
    n = len(text)
    while i < n:
        m = _SL_ESC_RE.match(text, i)
        if m:
            out.append(m.group(0))
            i = m.end()
            continue
        ch = text[i]
        cw = _sl_char_width(ch)
        if w + cw > max_width:
            break
        out.append(ch)
        w += cw
        i += 1
    return "".join(out)


def _sl_char_width(ch: str) -> int:
    """单字符显示宽度: 组合字符 0, CJK/全角 2, 其余 1 (与 AnsiEngine 一致)。"""
    import unicodedata
    if unicodedata.combining(ch):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def _sl_pick_line(text: str) -> str:
    """从 statusline 命令输出中取**最后一行** (CC 契约: 每个 echo 显示一行)。

    tuan 底栏是单行布局, 无法逐行堆叠 CC 的多行输出; 命令通常把最终状态
    放在最后一行 (如进度条/汇总), 故取最后一行避免多行被压平丢信息。
    """
    return text.strip().splitlines()[-1] if text.strip() else ""


def _sl_pad_segment(segment: str, padding: int) -> str:
    """按 CC statusLine.padding 给状态行文字左右各留 N 列空白。

    CC 语义: ``padding`` 是状态行文字与屏幕边缘之间的空白列数, 左右对称。
    返回可直接显示的单行文本 (含空白, 不含 ANSI 转义由调用方保证)。
    """
    n = max(0, int(padding or 0))
    pad = " " * n
    return f"{pad}{segment}{pad}"


class RenderMixin:
    """渲染域: 对话/头部/底栏/面板/斜杠菜单/确认卡/markdown。"""

    # ---- 跨 mixin 共享实例属性 (纯声明, 运行期不赋值) ----
    # 这些属性由 StateMixin.__init__ / QxtTUI 在运行时初始化; 同一实例的状态被
    # 拆到多个 mixin 后, 类型检查器无法看到兄弟类的赋值, 故在此显式声明。
    workspace: str
    _agent: Any
    _app: Optional[Any]
    _ask_index: int
    _ask_pending: Optional[Dict[str, Any]]
    _audit_log: List[Tuple[str, str]]
    _audit_visible: bool
    _boot_error: Optional[str]
    _booting: bool
    _busy: bool
    _command_meta: Dict[str, str]
    _commands: List[str]
    _confirm_pending: Optional[Dict[str, Any]]
    _ctx_budget: Optional[int]
    _ctx_tokens: Optional[int]
    _diff_cache: List[Tuple[str, str]]
    _diff_error: str
    _diff_fetched_at: float
    _diff_summary: str
    _diff_visible: bool
    _todo_cache: List[Dict[str, Any]]
    _todo_error: str
    _todo_fetched_at: float
    _todo_visible: bool
    _events: List[Any]
    _history_dirty: bool
    _history_screen: Optional[List[List[Tuple[str, str]]]]
    _history_width: int
    _log_window: Any
    _mode: str
    _model_label: str
    _moon_suppressed: bool
    _no_key: bool
    _no_key_env: str
    _offline_cache: Optional[bool]
    _offline_ts: float
    _plan_mode: bool
    _reason_full: str
    _running: List[str]
    _sl_next: float
    _sl_text: str
    _sl_thread: Optional[Any]
    _slash_index: int
    _slash_items: List[str]
    _slash_metas: List[str]
    _slash_open: bool
    _slash_scroll: int
    _mention_index: int
    _mention_items: List[str]
    _mention_open: bool
    _mention_scroll: int
    _sp_panel: Optional[Dict[str, Any]]
    _stream_buf: str
    _streaming: bool
    _tb_panel: Optional[Dict[str, Any]]
    _toast: str
    _toast_until: float
    _tool_detail: bool
    _tool_start_times: dict
    _trust_index: int
    _trust_pending: Optional[Dict[str, Any]]
    _turn_started: float
    _turn_tool_lines: List[str]

    # ---- 由布局/状态 mixin 与主类提供的方法 (本 mixin 只调用) ----
    _box_width: Callable[[], int]
    _clip_dw: Callable[[str, int], str]
    _clip_parts: Callable[[List[Tuple[str, str]]], List[Tuple[str, str]]]
    _clip_parts_upto: Callable[..., List[Tuple[str, str]]]
    _diff_panel_width: Callable[[], int]
    _elapsed_since_turn: Callable[[], str]
    _fetch_diff: Callable[[], None]
    _fit: Callable[[str], str]
    _format_home_dir: Callable[[str], str]
    _git_branch: Callable[[], str]
    _log_width: Callable[[], int]
    _scroll_state: Callable[[], Tuple[bool, int, int, int]]
    _term_width: Callable[[], int]
    _viewport_slice: Callable[
        [List[List[Tuple[str, str]]]], List[List[Tuple[str, str]]]]
    _wrap_dw: Callable[[str, int], List[str]]

    def _statusline_context(self) -> dict:
        """构造 Claude Code statusline 的会话上下文 (供经 stdin 传给自定义命令)。

        对齐 CC statusline 的**嵌套** JSON 契约 (命令经 ``input=$(cat)`` /
        ``jq`` 从 stdin 读): ``model.id`` / ``model.display_name`` /
        ``cwd`` / ``workspace.current_dir`` / ``workspace.project_dir`` /
        ``cost.total_cost_usd`` / ``context_window.used_percentage`` 等。
        CC 的 ``cwd`` 与 ``workspace.current_dir`` 同值, 命令按字段名解析即可。
        任何字段取不到时安全降级 (不写该键), 绝不因上下文构建失败而影响渲染。
        """
        ctx: dict = {"hook_event_name": "Status"}
        agent = getattr(self, "_agent", None)
        # model (CC: model.id / model.display_name)
        model = None
        try:
            if agent is not None:
                model = getattr(agent, "model", None) or getattr(
                    agent, "model_name", None)
        except Exception:  # noqa: BLE001
            model = None
        if model:
            ctx["model"] = {"id": str(model), "display_name": str(model)}
        # cwd / workspace (CC: cwd 与 workspace.current_dir 同值)
        try:
            import os as _os
            ctx["cwd"] = _os.getcwd()
        except Exception as exc:  # noqa: BLE001 - cwd 缺失不阻断渲染, 但要留痕
            log.debug("渲染上下文取 cwd 失败 (cwd 字段留空): %s", exc)
        ws = None
        try:
            if agent is not None:
                ws = getattr(agent, "workspace", None)
        except Exception:  # noqa: BLE001
            ws = None
        ws_obj: dict = {}
        if ws:
            ws_obj["current_dir"] = str(ws)
            ws_obj["project_dir"] = str(ws)
        elif ctx.get("cwd"):
            ws_obj["current_dir"] = ctx["cwd"]
        if ws_obj:
            ctx["workspace"] = ws_obj
        # cost (同源: _cost_right_hint 依赖的 _estimate_total_cost)
        cost_obj: dict = {}
        try:
            est = getattr(agent, "_estimate_total_cost", None)
            if callable(est):
                cost = float(est() or 0.0)
                if cost > 0.0:
                    cost_obj["total_cost_usd"] = cost
        except Exception as exc:  # noqa: BLE001
            # 成本估算失败不影响渲染; 留日志便于排查 (审计链禁止静默吞异常)。
            log.debug("render: 成本估算失败 (非致命, 已忽略): %s", exc)
        if cost_obj:
            ctx["cost"] = cost_obj
        # turns (tuan 扩展字段; CC 无此键, 命令可忽略未知字段)
        try:
            tc = int(getattr(agent, "turn_count", 0) or 0)
            if tc > 0:
                ctx["turns"] = tc
        except Exception as exc:  # noqa: BLE001
            log.debug("render: 读取 turn_count 失败 (非致命, 已忽略): %s", exc)
        # context_window (与 _context_left_hint 同源: _ctx_tokens/_ctx_budget)
        cw: dict = {}
        try:
            est_tk = int(getattr(self, "_ctx_tokens", 0) or 0)
            bud_tk = int(getattr(self, "_ctx_budget", 0) or 0)
            if est_tk > 0 and bud_tk > 0:
                cw["total_input_tokens"] = est_tk
                cw["context_window_size"] = bud_tk
                pct = est_tk / bud_tk * 100.0
                cw["used_percentage"] = round(pct, 1)
                cw["remaining_percentage"] = round(max(0.0, 100.0 - pct), 1)
        except Exception as exc:  # noqa: BLE001
            log.debug("render: 计算上下文占比失败 (非致命, 已忽略): %s", exc)
        if cw:
            ctx["context_window"] = cw
        return ctx

    def _statusline_segment(self) -> str:
        """自定义底栏片段 (/statusline <命令>): 后台执行 + 可配置刷新间隔。

        渲染线程只读取缓存字符串; 到点后在守护线程里跑命令 (3s 超时),
        因此慢命令/坏命令都不会卡住界面 (管道清理问题也隔离在该线程内)。
        刷新间隔对齐 CC statusLine.refreshInterval (prefs.statusline_refresh,
        默认 15s, 最小 1s)。
        """
        try:
            from ..ui import prefs as _prefs
            cmd = _prefs.statusline_command()
            pad = _prefs.statusline_padding()
            # CC statusLine.refreshInterval: 每 N 秒重跑命令 (最小 1s)。
            # tuan 无 CC 的事件通道, 用可配置轮询近似 event-driven + timer。
            _refresh = _prefs.statusline_refresh()
        except Exception as exc:  # noqa: BLE001 - 偏好不可用时不显示自定义段
            log.debug("RenderMixin._statusline_segment(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            return ""
        if not cmd:
            self._sl_text = ""
            return ""
        now = time.monotonic()
        # getattr 兜底: 测试/未完整初始化实例可能缺这些属性, 首次访问惰性补默认。
        if not hasattr(self, "_sl_thread"):
            self._sl_thread = None
            self._sl_next = 0.0
            self._sl_text = ""
        th = self._sl_thread
        if th is not None and th.is_alive():
            return self._sl_text
        if now >= self._sl_next:
            self._sl_next = now + max(1.0, float(_refresh))

            def _run() -> None:
                try:
                    import json as _json
                    import os as _os
                    import subprocess
                    env = dict(_os.environ)
                    # Claude Code statusline 契约: 会话上下文以 JSON 经 **stdin**
                    # 传给自定义命令 (命令用 `input=$(cat)` / `jq` 解析),
                    # 而非环境变量 —— CC 迁移命令按 stdin 读取。
                    _sl_ctx = self._statusline_context()
                    _sl_payload = _json.dumps(
                        _sl_ctx, ensure_ascii=False, separators=(",", ":"))
                    # CC 以 COLUMNS/LINES 注入终端尺寸, 命令据此裁剪输出
                    # (max_width = COLUMNS - 4)。取不到时降级到 shutil 尺寸。
                    try:
                        _w, _h = (self._app.output.get_size() if self._app is not None else (0, 0))
                    except Exception:  # noqa: BLE001 - 应用已退出/无输出
                        _w = _h = 0
                    if _w <= 0:
                        try:
                            import shutil as _sh
                            _sz = _sh.get_terminal_size()
                            _w, _h = _sz.columns, _sz.lines
                        except Exception:  # noqa: BLE001 - 无终端尺寸
                            _w = _h = 0
                    if _w > 0:
                        env["COLUMNS"] = str(_w)
                        env["LINES"] = str(_h)
                    proc = subprocess.run(
                        cmd, shell=True,
                        input=_sl_payload, text=True,
                        encoding="utf-8", errors="replace",
                        stdin=subprocess.PIPE,
                        capture_output=True, timeout=3, env=env,
                    )
                    text = (proc.stdout or "").strip()
                    # CC statusLine 契约: 输出可为多行 + ANSI 颜色 + OSC 8 链接。
                    # tuan 底栏单行布局 → 取最后一行 (命令最终状态通常在其上),
                    # 并按**显示宽度**裁剪 (ANSI 感知: 转义序列整体保留不计宽,
                    # 绝不切断转义导致颜色/链接损坏)。CC 的 statusLine.padding
                    # 让文字左右各留 N 空格, 故可用宽度 = COLUMNS-4-2*N。
                    _pad = max(0, int(pad or 0))
                    _budget = max(1, _SL_MAX_WIDTH - 2 * _pad)
                    self._sl_text = _sl_ansi_aware_clip(
                        _sl_pick_line(text), _budget)
                except Exception:  # noqa: BLE001 - 命令失败/超时 → 不显示
                    self._sl_text = ""
                if self._app is not None:
                    try:
                        self._app.invalidate()
                    except Exception as exc:  # noqa: BLE001 - 应用已退出
                        log.warning("RenderMixin._statusline_segment(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)

            self._sl_thread = threading.Thread(
                target=_run, name="tuan-statusline", daemon=True)
            self._sl_thread.start()
        return self._sl_text

    def _render_diff_panel(self) -> Any:
        """右侧 diff 面板内容 (对标 Claude Code /diff 的并排实时面板)。

        该面板的 Window 是 `wrap_lines=False` (diff 需要保持原始行、不折行),
        因此**每一行都必须在渲染出口按显示宽度硬裁** —— 与对话区不同, 这里
        一旦超宽就是真的顶破布局 (面板溢出终端右边界 / 把整屏挤错位)。
        """
        if not self._diff_visible:
            return []
        # 节流刷新: 面板开着时模型连续改文件, 每个重绘帧都 fork git 会拖慢 TUI。
        if time.monotonic() - self._diff_fetched_at > 1.5:
            self._fetch_diff()

        width = max(1, self._diff_panel_width())

        def row(cls: str, text: str) -> Tuple[str, str]:
            return (cls, self._clip_dw(text, width))

        out: List[Tuple[str, str]] = []
        out.append(row("class:primary", t("tui.diff_title")))
        if self._diff_error:
            out.append(("", "\n"))
            out.append(row("class:textdim", self._diff_error))
            return out

        out.append(row("class:textdim", f" {self._diff_summary}"))
        out.append(("", "\n"))
        out.append(row("class:textdim", "  " + t("tui.diff_hint")))
        out.append(("", "\n"))
        if not self._diff_cache:
            out.append(row("class:textdim", "  " + t("tui.diff_clean")))
            return out

        for i, (cls, seg) in enumerate(self._diff_cache):
            if i:
                out.append(("", "\n"))
            # 双重保险: _fetch_diff 已按显示宽度裁过, 这里再裁一次以覆盖
            # 外部直接写入 _diff_cache 的路径 (测试/未来功能)。
            out.append(row(cls, seg))
        return out

    # ============================================================ 任务清单执行面板
    def _fetch_todos(self) -> None:
        """同步读一次工作区任务清单 (<workspace>/.tuan/todo.json)。

        与 todo_write/todo_list 工具共享同一份持久化数据: Agent 每次更新
        清单都会落盘, 面板按 1s 节流轮询即可与执行进度保持同步。
        读取失败只降级显示错误行, 绝不影响主界面。
        """
        self._todo_fetched_at = time.monotonic()
        try:
            from pathlib import Path
            from ..tools.todo_tool import load_disk_todos
            self._todo_cache = load_disk_todos(
                Path(getattr(self, "workspace", ".") or "."))
            self._todo_error = ""
        except Exception as exc:  # noqa: BLE001 - 面板失败不能影响主界面
            self._todo_cache = []
            self._todo_error = f"任务清单读取失败: {exc}"

    def _render_todo_panel(self) -> Any:
        """右侧任务清单执行面板内容 (Codex/Claude Code 式 todo 进度只读展示)。

        该面板与 diff 面板共用右侧栏位 (互斥展开, 见 toggle_todo/toggle_diff),
        Window 是 `wrap_lines=False`, 每行按显示宽度硬裁防溢出。
        """
        if not getattr(self, "_todo_visible", False):
            return []
        if time.monotonic() - getattr(self, "_todo_fetched_at", 0.0) > 1.0:
            self._fetch_todos()
        width = max(1, self._diff_panel_width())

        def row(cls: str, text: str) -> Tuple[str, str]:
            return (cls, self._clip_dw(text, width))

        out: List[Tuple[str, str]] = [row("class:primary", " 执行清单")]
        err = getattr(self, "_todo_error", "")
        if err:
            out.append(("", "\n"))
            out.append(row("class:textdim", err))
            return out
        todos = list(getattr(self, "_todo_cache", None) or [])
        done = sum(1 for x in todos if x.get("status") == "completed")
        total = len(todos)
        out.append(row("class:textdim", f" {done}/{total} 已完成"))
        out.append(("", "\n"))
        out.append(row("class:textdim", "  F3 开关 · Agent 经 todo_write 更新"))
        out.append(("", "\n"))
        if not todos:
            out.append(row("class:textdim", "  (暂无任务; 多步骤任务会自动列出)"))
            return out
        icons = {"pending": "☐", "in_progress": "◔", "completed": "☑"}
        # 展示顺序: 进行中 > 待办 > 已完成 (执行面板聚焦"正在做什么")
        order = {"in_progress": 0, "pending": 1, "completed": 2}
        for item in sorted(todos, key=lambda x: order.get(str(x.get("status")), 1)):
            status = str(item.get("status", "pending"))
            cls = ("class:accent" if status == "in_progress"
                   else "class:textdim" if status == "completed"
                   else "class:text")
            out.append(("", "\n"))
            out.append(row(cls, f" {icons.get(status, '☐')} {item.get('content', '')}"))
        return out

    def _render_sp_rows(self) -> None:
        """构建会话选择器面板的富文本行 (style, text)。"""
        from .kimi_modules import format_session_choice, _EMPTY_SESSION_ID
        assert self._sp_panel is not None
        model = self._sp_panel["model"]
        rows: List[Tuple[str, str]] = []
        rows.append(("class:primary", " 会话选择器"))
        rows.append(("class:textdim",
                     f"  范围: {'全部目录' if model.scope == 'all' else '当前目录'} · "
                     f"↑↓选择 · Enter恢复 · Ctrl+A切范围 · Esc关闭"))
        if not model.filtered:
            rows.append(("class:textdim", "  (无会话; Ctrl+A 切换范围查看全部)"))
        for i, s in enumerate(model.filtered):
            mark = "▶" if i == model.selected_index else " "
            cls = "class:primary" if i == model.selected_index else "class:text"
            rows.append((cls, f" {mark} {format_session_choice(s)}"))
        self._sp_panel["rows"] = rows

    def _render_tb_rows(self) -> None:
        assert self._tb_panel is not None
        from .kimi_modules import format_task_choice
        model = self._tb_panel["model"]
        rows: List[Tuple[str, str]] = []
        rows.append(("class:primary", " 后台任务"))
        rows.append(("class:textdim",
                     f"  过滤: {'进行中' if model.filter_mode == 'active' else '全部'} · "
                     f"↑↓选择 · A切过滤 · X停止 · Esc关闭"))
        msg = model.message_live()
        if msg:
            rows.append(("class:warning", f"  {msg}"))
        if not model.filtered:
            rows.append(("class:textdim", "  (无后台任务)"))
        for i, v in enumerate(model.filtered):
            mark = "▶" if i == model.selected_index else " "
            cls = "class:primary" if i == model.selected_index else "class:text"
            rows.append((cls, f" {mark} {format_task_choice(v)}"))
        self._tb_panel["rows"] = rows

    def _render_mcp_panel(self) -> Any:
        """MCP 状态面板渲染 (对话区上方 / 复用 audit 面板区域)。"""
        if not getattr(self, "_mcp_visible", False):
            return []
        try:
            from .kimi_modules import render_mcp_panel
            servers = getattr(self, "_mcp_servers", [])
            rows = render_mcp_panel(servers)
        except Exception:  # noqa: BLE001
            rows = [("class:textdim", "  MCP 状态不可用")]
        out: List[Tuple[str, str]] = [("class:primary", " MCP 服务器状态")]
        for cls, seg in rows:
            out.append(("", "\n"))
            out.append((cls, seg))
        out.append(("", "\n"))
        out.append(("class:textdim", "  Esc 关闭"))
        return out

    def _render_audit(self) -> Any:
        """审计面板内容: 顶部标题 + 思考全文 + 审计日志 (kimi 折叠思考)。

        面板是 `wrap_lines=True`, 正文长文本会软换行 (正常)。但标题与
        "Ctrl+O 收起" 提示拼在同一行, i18n 变长 (德/俄语) 或窄终端下会超宽,
        这里按显示宽度裁剪以免首行被折成两行、标题与正文错位。

        复用同一区域承载 Kimi 移植面板 (Ctrl+R 会话 / Ctrl+T 任务 / F2 MCP):
        它们打开时优先渲染, 否则回落审计内容。
        """
        # ---- Kimi 面板优先级最高 (会话选择器 > 任务浏览器 > MCP) ----
        sp = getattr(self, "_sp_panel", None)
        if sp:
            return sp.get("rows", [])
        tb = getattr(self, "_tb_panel", None)
        if tb:
            return tb.get("rows", [])
        if getattr(self, "_mcp_visible", False):
            return self._render_mcp_panel()
        width = max(8, self._log_width())
        head = self._clip_dw(t("tui.audit_title"), width)
        if not self._audit_visible:
            return [("class:primary", head)]
        hint = self._clip_dw("Ctrl+O", width - _disp_width(head) - 2)
        line: List[Tuple[str, str]] = [("class:primary", head)]
        if hint:
            line.append(("class:textdim", "  " + hint))
        out: List[List[Tuple[str, str]]] = [line]
        # 进行中的思考 (实时)
        if self._reason_full:
            out.append([("class:textdim", self._reason_full)])
        for cls, text in self._audit_log[-40:]:
            out.append([(cls, text)])
        if len(out) == 1:
            out.append([("class:textdim", t("tui.audit_empty"))])
        flat: List[Tuple[str, str]] = []
        for i, r in enumerate(out):
            for cls, seg in r:
                flat.append((cls, seg))
            if i < len(out) - 1:
                flat.append(("", "\n"))
        return flat

    def _render_slash_menu(self) -> Any:
        """"/" 命令面板: 高亮行 + 命令名 + 描述 (+ 溢出时滚动提示行)。

        每行按终端显示宽度裁剪 (CJK 宽字符感知), 防止超宽描述顶破布局。
        """
        items = self._slash_items
        # 每帧重建点击命中表: 仅 slash 菜单 (独立 Window, 屏幕行稳定) 在此估算。
        # trust/ask 卡渲染在虚拟视口底部、选项行不软换行 → 由 _render_conversation
        # (对话区控件自身渲染回调, 始终运行) 填充, 见各 _fill_click_map_* 文档。
        self._click_map: dict[Any, Any] = {}
        if not items:
            return []
        try:
            self._fill_click_map_slash(items)
        except Exception as exc:  # noqa: BLE001
            log.warning("RenderMixin._render_slash_menu(): 填充点击表异常已忽略: %s", exc)
        width = self._term_width()
        visible = min(len(items), _SLASH_MAX_VISIBLE)
        start = self._slash_scroll
        if self._slash_index >= start + visible:
            start = self._slash_index - visible + 1
        elif self._slash_index < start:
            start = self._slash_index
        window = range(start, min(start + visible, len(items)))
        rows: List[List[Tuple[str, str]]] = []
        # C-3.6: 高亮标记按 Windows 终端能力降级 (legacy ConHost 退回 ASCII),
        # 非 Windows / VT 已开 / 测试环境保持 ▶ (既有观感与回归断言不变)。
        from .win_compat import menu_glyph
        sel_mark = menu_glyph("select")
        for i in window:
            cmd = items[i]
            sel = (i == self._slash_index)
            mark = f"{sel_mark} " if sel else "  "
            # C-3.3: 描述优先取平行参数帮助表 (子命令/标志/模型候选的预览文本),
            # 缺省回退命令元数据 (既有行为)。
            desc = ""
            if i < len(self._slash_metas):
                desc = self._slash_metas[i]
            if not desc:
                desc = self._command_meta.get(cmd) or t("tui.cmd_meta")
            # 该面板 wrap_lines=False, 故**整行**必须 ≤ width: 命令名、分隔空格、
            # 描述三者按顺序瓜分预算。旧实现只裁描述、且分隔符恒为2 列,
            # 在12~16 列的极窄终端下 "  /provider  " 这类行仍会算出 13 列。
            head = self._clip_dw(f"{mark}{cmd}", width)
            gap_room = max(0, width - _disp_width(head))
            gap = " " * min(2, gap_room)
            rest = gap_room - _disp_width(gap)
            desc = self._clip_dw(desc, rest) if rest > 0 else ""
            sel_cls = "class:slashsel" if sel else ""
            rows.append([
                (sel_cls or "class:slashcmd", head),
                (sel_cls, gap),
                (sel_cls or "class:slashdesc", desc),
            ])
        if len(items) > _SLASH_MAX_VISIBLE:
            hidden = len(items) - visible
            hint = t("tui.slash_more", n=hidden, pos=f"{self._slash_index + 1}/{len(items)}")
            # C-3.4: 溢出时帮助并入滚动提示行 (不加高面板, 保持 9 行封顶契约)
            rows.append([("class:slashhint", self._clip_dw(f"{hint}  · ? 帮助", width))])
        else:
            # C-3.4: 无溢出时面板底部固定帮助行 (_slash_menu_rows 已多留 1 行)
            rows.append([("class:slashhint",
                          self._clip_dw("? 帮助 — ↑↓ 选择 · Enter 填入 · Esc 关闭", width))])
        out: List[Tuple[str, str]] = []
        for r_i, row in enumerate(rows):
            for cls, seg in row:
                out.append((cls, seg))
            if r_i < len(rows) - 1:
                out.append(("", "\n"))
        return out

    def _fill_click_map_slash(self, items: List[str]) -> None:
        """把 slash 菜单可见项的屏幕绝对行号写入 _click_map。

        slash 菜单渲染在底部 HSplit (help_overlay → slash_menu → 输入框 → footer),
        位于屏幕右下方。反推菜单顶部行 y0:

            y0 = term_rows - footer(1) - input_h - slash_rows

        若 help 浮层同时展开 (渲染在 slash 上方), 还要再减 help_rows。每个可见
        菜单项 (range(start, start+visible)) 占 1 行 (wrap_lines=False), 第 i 项
        屏幕行 = y0 + (i - start), 映射为 f"slash:{i}"。

        仅在菜单展开时调用; 不展开时 _click_map 已清空 → 点击不误触。
        """
        try:
            term_rows = int(self._app.output.get_size().rows) if self._app else 0
        except Exception:
            term_rows = 0
        if term_rows <= 0:
            try:
                term_rows = shutil.get_terminal_size((80, 24)).lines
            except Exception:
                term_rows = 24
        input_h = 1
        try:
            input_h = int(self._input_preferred_height())  # type: ignore[attr-defined]
        except Exception:
            input_h = 1
        try:
            slash_rows = int(self._slash_menu_rows())  # type: ignore[attr-defined]
        except Exception:
            slash_rows = _SLASH_MAX_VISIBLE
        y0 = term_rows - 1 - input_h - slash_rows
        if getattr(self, "_help_open", False):
            try:
                y0 -= int(self._help_overlay_rows())  # type: ignore[attr-defined]
            except Exception as exc:
                log.debug("帮助浮层行高计算失败, 按 0 处理: %s", exc)
        visible = min(len(items), _SLASH_MAX_VISIBLE)
        start = self._slash_scroll
        for k, i in enumerate(range(start, min(start + visible, len(items)))):
            row_y = y0 + k
            if 0 <= row_y < term_rows:
                self._click_map[int(row_y)] = f"slash:{i}"

    # ---- trust/ask 卡点击命中 (路径 A: _click_map 估算, 不依赖 write_to_screen) ----
    # 卡片渲染在虚拟视口底部 (`_scrolled_lines` 末尾 append → `_viewport_slice` 切片
    # 后位于可见末尾), 内容按 `_box_width()` 裁剪, **远窄于** `_log_width()` 对话区宽,
    # 选项行 (如 `› 1. 信任此文件夹（完整权限）`) 永不触发 wrap_lines 软换行 → 行高恒
    # 为 1。因此选项的逻辑行索引 == 屏幕绝对行号, 直接用视口总行数反推即可命中。
    # (问题正文/命令正文用 _wrap_dw 折行, 但都在选项行**之前**, 不影响选项行偏移。)

    def _view_rows_for_click(self) -> int:
        """返回当前视口的可见行数 (供 trust/ask 点击命中反推绝对行号)。

        优先取 `_MeasuredWindow.measured_height` (prompt_toolkit 上一帧 write_to_screen
        写入的真实高度); 首帧未记录时退化为 `_viewport_rows()` 估算, 与切片逻辑同源,
        两帧后收敛为精确值。
        """
        try:
            h = int(getattr(self._log_window, "measured_height", 0) or 0)
            if h > 0:
                return h
        except Exception as exc:
            log.debug("视口实测高度不可用, 回落估算: %s", exc)
        try:
            return int(self._viewport_rows())  # type: ignore[attr-defined]
        except Exception as exc:
            log.debug("视口行数估算失败, 返回 0: %s", exc)
            return 0

    def _fill_click_map_trust(self) -> None:
        """把信任确认卡两个选项的屏幕绝对行号写入 _click_map (value="trust:0"/"trust:1")。

        卡片在虚拟视口内的布局 (见 _render_trust_confirm):
            行 0          顶部 inset 留白 (_menu_blank)
            行 1          标题 "信任此文件夹？"
            行 2          文件夹路径
            行 3..3+D-1   描述 (每行 1 行, D = 行数)
            行 3+D        "选项:" 标头
            行 4+D        选项 0 ("› 1. 信任…")
            行 5+D        选项 0 描述
            行 6+D        选项 1 ("  2. 不信任")
            行 7+D        选项 1 描述
            行 8+D        底部 inset 留白
            行 9+D        footer 提示

        视口可见行数 = vp; 卡片是 `_scrolled_lines` 末尾 append 的内容, 首行 = vp - 卡片
        总行数 (10+D)。选项 0 绝对行 = vp - (10+D) + (4+D) = vp - 6; 选项 1 = vp - 4。
        """
        try:
            desc_lines = len(t("tui.trust_desc").split("\n"))
            vp = self._view_rows_for_click()
            if vp <= 0:
                return
            card_total = 10 + desc_lines
            base = vp - card_total
            for k, offset in ((0, 4 + desc_lines), (1, 6 + desc_lines)):
                row_y = base + offset
                if 0 <= row_y < vp:
                    self._click_map[int(row_y)] = f"trust:{k}"
        except Exception as exc:  # noqa: BLE001
            log.warning("RenderMixin._fill_click_map_trust(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)

    def _fill_click_map_ask(self) -> None:
        """把提问卡每个选项的屏幕绝对行号写入 _click_map (value="ask:i")。

        卡片在虚拟视口内的布局 (见 _render_ask_card, 有选项时):
            行 0                    顶部 inset 留白
            行 1                    标题 "? 模型需要你拍板"
            行 2..1+Q               问题正文折行 (Q 行, 可能 > 原始行数)
            行 2+Q                  空行 (opts 非空时的前置空行)
            行 3+Q .. 2+Q+N         选项 i (每选项 1 行, 行内 clip_dw 不折行)
            行 3+Q+N                选项提示 (↑↓ 选择…)
            行 4+Q+N                底部 inset 留白
                                卡片总行数 = 5+Q+N

        选项 i 绝对行 = vp - (5+Q+N) + (3+Q+i) = vp - 2 - N + i。
        Q 在运算中抵消 —— 选项紧贴视口底部向上反推, 与问题折行高度无关。
        """
        try:
            pending = self._ask_pending or {}
            opts: List[str] = list(pending.get("options") or [])
            if not opts:
                return  # 无预设选项 (自由输入) 无可点目标
            n = len(opts)
            vp = self._view_rows_for_click()
            if vp <= 0:
                return
            base = vp - (2 + n)
            for i in range(n):
                row_y = base + i
                if 0 <= row_y < vp:
                    self._click_map[int(row_y)] = f"ask:{i}"
        except Exception as exc:  # noqa: BLE001
            log.warning("RenderMixin._fill_click_map_ask(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)

    def _render_mention_menu(self) -> Any:
        """"@" 文件内联建议面板: 高亮行 + 文件路径 + 提示 (Claude Code 同款)。

        每行按终端显示宽度裁剪 (CJK 宽字符感知), 防止超宽路径顶破布局。
        与 slash 菜单共用同一样式类, 位置同样在输入框上方。
        """
        items = self._mention_items
        if not items:
            return []
        width = self._term_width()
        visible = min(len(items), _SLASH_MAX_VISIBLE)
        start = self._mention_scroll
        if self._mention_index >= start + visible:
            start = self._mention_index - visible + 1
        elif self._mention_index < start:
            start = self._mention_index
        window = range(start, min(start + visible, len(items)))
        rows: List[List[Tuple[str, str]]] = []
        from .win_compat import menu_glyph
        sel_mark = menu_glyph("select")
        for i in window:
            rel = items[i]
            sel = (i == self._mention_index)
            mark = f"{sel_mark} " if sel else "  "
            # 行 = 高亮标记 + "@" + 路径 (路径前加 @ 与 Claude Code 观感一致)
            head = self._clip_dw(f"{mark}@{rel}", width)
            sel_cls = "class:slashsel" if sel else ""
            rows.append([
                (sel_cls or "class:slashcmd", head),
                (sel_cls, ""),
            ])
        if len(items) > _SLASH_MAX_VISIBLE:
            hidden = len(items) - visible
            hint = t("tui.slash_more", n=hidden, pos=f"{self._mention_index + 1}/{len(items)}")
            rows.append([("class:slashhint", self._clip_dw(f"{hint}  · ? 帮助", width))])
        else:
            rows.append([("class:slashhint",
                          self._clip_dw("↑↓ 选择 · Enter/Tab 填入 · Esc 关闭", width))])
        out: List[Tuple[str, str]] = []
        for r_i, row in enumerate(rows):
            for cls, seg in row:
                out.append((cls, seg))
            if r_i < len(rows) - 1:
                out.append(("", "\n"))
        return out


    # ============================================================ "?" 快捷键帮助浮层
    # 移植自 codex-rs/tui/src/bottom_pane/shortcut_overlay.rs: 标题 "Keyboard shortcuts",
    # 三栏 Compose / Session / Transcript (open first), 底部 "/keymap customize" 提示,
    # 关闭提示 "? / esc close"。快捷键标签按 Windows 平台规范 (ctrl+t / pgup / pgdn / enter)。
    _HELP_GROUPS: List[Tuple[str, List[Tuple[str, str]]]] = [
        ("Compose", [
            ("/", "Commands"),
            ("@", "Mention files"),
            ("!", "Shell command"),
            ("shift+enter", "New line"),
            ("\\+enter", "New line (CC style)"),
            ("ctrl+s", "Stash / restore draft"),
            ("c-y", "Cycle activity icons"),
            ("ctrl+v", "Paste image"),
            ("ctrl+g", "External editor"),
            ("ctrl+r", "Session picker"),
            ("esc", "Edit last message"),
        ]),
        ("Session", [
            ("tab", "Send message"),
            ("shift+tab", "Cycle approval mode"),
            ("alt+,", "Less reasoning"),
            ("alt+.", "More reasoning"),
            ("alt+left / alt+right", "Subagents (empty prompt)"),
            ("f4", "Inspect activity"),
            ("ctrl+c", "Quit"),
        ]),
        ("Transcript (open first)", [
            ("ctrl+t", "Open task browser"),
            ("c", "Copy raw Markdown"),
            (">", "Export transcript"),
            ("f3", "Todo board"),
            ("pgup / pgdn", "Scroll"),
            ("ctrl+space", "Start selection"),
            ("ctrl+home / ctrl+end", "Top / latest"),
            ("alt+shift+, / alt+shift+.", "Top / latest"),
        ]),
    ]

    def _render_help_overlay(self) -> Any:
        """Codex 同款 "Keyboard shortcuts" 三栏帮助浮层。

        复刻 shortcut_help.rs 的 group_lines 布局: 宽度够就三栏并排, 不够
        两栏 (Session+Transcript 同栏), 再不够单栏堆叠。键名 accent 蓝加粗,
        动作普通文字; key 列左对齐, 动作缩进 key_width + 2 列; 栏间 4 列 gap。
        整行按累积显示宽度裁剪, 防止窄屏下溢出。
        """
        width = self._term_width()

        # 每个 group 先转成 ["标题行", (key, action)...] 的 (style, text) 列表。
        # 保留原始 key/action (无 "  " 前缀), 前缀在渲染时按栏宽精确补齐。
        group_cols: List[List[List[Tuple[str, str]]]] = []
        for gtitle, entries in self._HELP_GROUPS:
            col: List[List[Tuple[str, str]]] = [
                [("class:panelstrong", gtitle)]
            ]
            for key, action in entries:
                col.append([
                    ("class:panelaccent", key),
                    ("class:paneldim", action),
                ])
            group_cols.append(col)

        def _col_width(col: List[List[Tuple[str, str]]]) -> int:
            """一栏的渲染宽度 = max(标题宽, max(key_w + 2 + action_w))。"""
            title_w = _disp_width(col[0][0][1])
            body = max(
                (_disp_width(r[0][1]) + 2 + _disp_width(r[1][1]) for r in col[1:]),
                default=0,
            )
            return max(title_w, body)

        def _render_col(
            col: List[List[Tuple[str, str]]], col_w: int,
        ) -> List[List[Tuple[str, str]]]:
            """把一栏渲染成 (style, text) 行; key 列左对齐, 标题不缩进。"""
            key_w = max(
                (_disp_width(r[0][1]) for r in col[1:]), default=0,
            )
            out: List[List[Tuple[str, str]]] = []
            for r_i, row in enumerate(col):
                if len(row) == 1:  # 标题行
                    out.append([(row[0][0], row[0][1])])
                else:
                    pad = " " * (key_w - _disp_width(row[0][1]) + 2)
                    out.append([
                        (row[0][0], row[0][1]),
                        (row[1][0], pad + row[1][1]),
                    ])
            return out

        gap = 4
        widths = [_col_width(c) for c in group_cols]

        # 选择布局: 三栏 / 两栏 (Session+Transcript 同栏) / 单栏堆叠。
        if sum(widths) + gap * 2 <= width:
            layout_cols = group_cols
            layout_widths = widths
            # 每栏渲染后按本栏宽补齐 (栏间加 gap)。
            max_rows = max(len(c) for c in layout_cols)
            rows: List[List[Tuple[str, str]]] = []
            for r_i in range(max_rows):
                row: List[Tuple[str, str]] = []
                for ci, col in enumerate(layout_cols):
                    rendered = _render_col(col, layout_widths[ci])
                    if r_i < len(rendered):
                        row.extend(rendered[r_i])
                    if ci < len(layout_cols) - 1:
                        row.append(("", " " * gap))
                rows.append(row)
        else:
            # 两栏: 左 Compose, 右 Session + 空行 + Transcript。
            right: List[List[Tuple[str, str]]] = (
                list(group_cols[1]) + [[("", "")]] + list(group_cols[2])
            )
            two = [group_cols[0], right]
            two_w = [
                max(widths[0], 0),
                max(widths[1], widths[2]),
            ]
            max_rows = max(len(two[0]), len(two[1]))
            rows = []
            for r_i in range(max_rows):
                row = []
                for ci, col in enumerate(two):
                    rendered = _render_col(col, two_w[ci])
                    if r_i < len(rendered):
                        row.extend(rendered[r_i])
                    if ci < len(two) - 1:
                        row.append(("", " " * gap))
                rows.append(row)

        # 组装最终输出: 标题 + 空行 + 栏行 + 尾部空行 + "/keymap customize" + 空行 + close。
        out_lines: List[List[Tuple[str, str]]] = [
            [("class:panelstrong", "  Keyboard shortcuts")],
            [("", "")],
        ]
        out_lines.extend(rows)
        out_lines.append([("", "")])
        out_lines.append([
            ("class:panelaccent", "  /keymap"),
            ("class:paneldim", " customize"),
        ])
        out_lines.append([("", "")])
        out_lines.append([("class:paneldim", "  ? / esc close")])

        # 扁平化为 FormattedTextControl 的 fragments, 每行按宽度裁剪。
        out: List[Tuple[str, str]] = []
        for r_i, row in enumerate(out_lines):
            # 整行累积宽度裁剪, 防止某栏超宽撑破全屏。
            used = 0
            for cls, seg in row:
                if not seg:
                    continue
                w = _disp_width(seg)
                if used + w > width:
                    seg = self._clip_dw(seg, max(0, width - used))
                out.append((cls, seg))
                used += _disp_width(seg)
            if r_i < len(out_lines) - 1:
                out.append(("", "\n"))
        return out

    def _render_boot_error(self) -> List[Tuple[str, str]]:
        """启动失败态: 简短错误行 (对齐 codex startup_error, 无粒子盒子/进度条)。

        旧实现 `_render_boot` 把粒子徽记盒 + 进度条画在错误信息上面, 与 Codex
        启动观感脱节; 现在启动即渲染对话界面, 只在**构建内核失败**时展示这一屏。
        """
        out: List[Tuple[str, str]] = []
        budget = max(4, self._box_width() - 2)

        def emit(cls: str, text: str) -> None:
            out.append((cls, self._clip_dw(text, budget) + "\n"))

        emit("class:error", f"  ✗ {self._boot_error}")
        emit("class:textdim", f"  {t('tui.exit_ctrl_c')}")
        return out

    def _mode_badge(self) -> Tuple[str, str]:
        """底部状态栏模式徽标 (fragment 对)。

        展示名: 四模式用英文 ID (auto/chat/sync/yolo), plan 只读态用 "plan"。
        颜色按等级映射: chat→dim, sync→warning, auto→primary,
        yolo→error (原 yolo 的红), plan→magenta (codex footer.rs:164)。
        """
        mode = self._mode or "sync"
        # plan 是只读规划态, 独立于四模式, 用 codex 的 magenta。
        if mode == "plan":
            return ("class:plan", "plan")
        # 徽标文本: 优先 MODE_NAMES, 未知 ID 回退原文 (绝不让渲染帧抛错)。
        try:
            from ..modes.registry import MODE_NAMES
            label = MODE_NAMES.get(mode, mode)
        except Exception:
            label = mode
        # 颜色按等级 (含历史别名回退): 未知一律 warning, 保守不炸。
        try:
            from ..modes.registry import MODE_LEVELS
            level = MODE_LEVELS.get(mode, "")
        except Exception:
            level = ""
        if level == "L4":          # yolo: 原 yolo 红
            cls = "class:error"
        elif level in ("L3", "L2"):  # auto/sync: 蓝
            cls = "class:primary"
        elif level == "L0":        # chat: dim
            cls = "class:textdim"
        else:
            cls = "class:warning"
        return (cls, label)

    def _context_string(self) -> str:
        """底部上下文占用: context: X% (est/budget)。"""
        est = self._ctx_tokens or 0
        bud = self._ctx_budget or 0
        pct = min(100.0, est / bud * 100.0) if bud > 0 else 0.0
        self._context_pct = pct

        def _fmt(n: int) -> str:
            if n >= 1_000_000:
                return f"{n / 1_000_000:.0f}M"
            if n >= 1_000:
                return f"{n / 1_000:.1f}k"
            return str(n)

        return f"context: {pct:.0f}% ({_fmt(est)}/{_fmt(bud)})"

    def _completion_footer_text(self) -> str:
        """codex `FinalMessageSeparator` 同款完成分隔线文案。

        对齐 separators.rs::label(): 回合结束时显示 ``Worked for {elapsed}``,
        其中 elapsed 按 codex 规则格式化 —— <1s→"<1s", <60s→"{s}s",
        <3600→"{m}m {s}s", 否则 "{h}h {m}m {s}s" (仅保留非零单位)。
        末尾附完成时刻 HH:MM (24h), 与 " • " 连接。
        """
        if not self._turn_started:
            return ""
        s = max(0, int(time.monotonic() - self._turn_started))
        if s <= 0:
            elapsed = "<1s"
        elif s < 60:
            elapsed = f"{s}s"
        else:
            h, rem = divmod(s, 3600)
            m, sec = divmod(rem, 60)
            parts = []
            if h:
                parts.append(f"{h}h")
            if m or h:
                parts.append(f"{m}m")
            parts.append(f"{sec}s")
            elapsed = " ".join(parts)
        label = f"Worked for {elapsed}"
        try:
            label += f" · {time.strftime('%H:%M', time.localtime())}"
        except Exception as exc:  # noqa: BLE001 - 时钟失败绝不影响完成分隔线
            log.warning("RenderMixin._completion_footer_text(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
        return label

    def _working_status_line(self) -> List[Tuple[str, str]]:
        """codex 忙碌状态行: `Working (Ns · esc to interrupt)` (无 hint 时 `Working (Ns)`)。

        对齐 status_indicator_widget.rs: activity_indicator + summary_shimmer("Working")
        + " " + "({pretty_elapsed} • {interrupt} to interrupt)".dim()。
        前缀改为**旋转 moon 动画帧** (由心跳线程每 90ms 推进 _moon_frame),
        模拟 Codex CLI 的思考指示器 (生成中/工具运行时转动, 不再静态 "•")。
        """
        # 布局迭代: 固定 moon 帧换成当前活动类别的独立动态图标 (output /
        # thinking / tool / search 各自图案与语义色); 图标档 off 时回退 moon,
        # 保证 Working 行永远有一个不会错宽的前缀。
        frag = self._icon_frag(self._activity_kind() or "thinking", with_label=False)
        if frag:
            parts: List[Tuple[str, str]] = frag
        else:
            frame = _MOON_FRAMES[self._moon_frame % len(_MOON_FRAMES)]  # type: ignore[attr-defined]
            parts = [("class:textdim", frame + " ")]
        parts.append(("class:textstrong", "Working"))
        elapsed = self._elapsed_since_turn()
        parts.append(("class:textdim", f" ({elapsed} • esc to interrupt)"))
        return parts

    def _working_status_text(self) -> str:
        """footer 用纯文本忙碌状态 (与 _working_status_line 同文案, 无样式)。"""
        return f"Working ({self._elapsed_since_turn()} • esc to interrupt)"

    def _context_left_hint(self) -> str:
        """Codex 同款 "X% context left" (底栏右端 context 提示)。

        对齐 codex-rs/tui/src/bottom_pane/footer.rs 的 ``context_window_line()``:
        有预算时显示**剩余**百分比 (``100 - 已用%``, clamp 到 0..100);
        无预算 (模型窗口未知) 回落 ``100% context left`` —— 即 Codex 空态快照
        ``empty.snap`` 的初始渲染。
        """
        est = self._ctx_tokens or 0
        bud = self._ctx_budget or 0
        if bud > 0:
            used_pct = min(100.0, est / bud * 100.0)
            remaining = max(0.0, 100.0 - used_pct)
            return f"{int(round(remaining))}% context left"
        return "100% context left"

    def _cost_right_hint(self) -> str:
        """Claude Code status line 同款「本会话累计花费」右端段。

        复用 Agent 的 ``_estimate_total_cost()`` (与 ReAct 内联预算 / loop_driver
        费用安全网同一来源), 确保底栏显示值与 `/cost`、硬上限判断完全一致。
        无 usage 数据或估算失败时返回空串 (不显示该段, 底栏保持克制)。
        """
        agent = getattr(self, "_agent", None)
        if agent is None:
            return ""
        est = getattr(agent, "_estimate_total_cost", None)
        if not callable(est):
            return ""
        try:
            cost = float(est() or 0.0)
        except Exception as exc:  # noqa: BLE001 - 估算失败绝不影响底栏渲染
            log.warning("RenderMixin._cost_right_hint(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            return ""
        if cost <= 0.0:
            return ""
        # CC 口径: "$1.23" 保留 2 位; 小额时补到 4 位避免显示 "$0.00" 误导。
        if cost >= 0.01:
            return f"${cost:.2f}"
        return f"${cost:.4f}"


    # ============================================================ 渲染: 对话区

    # ============================================================ Markdown 渲染 (代码语法高亮)
    # pygments token 类别 -> 暗色主题十六进制前景 (GitHub Dark 风, 与品牌蓝协调)
    _CODE_TOKEN_COLORS: Dict[str, str] = {
        "Keyword": "#FF7B72",
        "Keyword.Constant": "#79C0FF",
        "Name.Function": "#D2A8FF",
        "Name.Class": "#FFA657",
        "Name.Builtin": "#79C0FF",
        "Name.Decorator": "#D2A8FF",
        "Name.Namespace": "#C9D1D9",
        "String": "#A5D6FF",
        "String.Doc": "#A5D6FF",
        "String.Escape": "#FFA657",
        "Number": "#79C0FF",
        "Comment": "#7D8590",
        "Operator": "#FF7B72",
        "Punctuation": "#C9D1D9",
        "Literal": "#A5D6FF",
        "Generic.Deleted": "#FFA198",
        "Generic.Inserted": "#7EE787",
        "Generic.Strong": "#C9D1D9 bold",
        "Generic.Emph": "#C9D1D9 italic",
        "Text": "#C9D1D9",
    }

    _CODE_DEFAULT = "#C9D1D9"

    def _color_for_token(self, ttype: Any) -> str:
        """pygments token 类型 -> 十六进制前景色 (从具体到通用逐级回退)。"""
        for t in ttype.split():
            parts = str(t).split(".")
            key = ".".join(parts[1:]) if len(parts) > 1 else parts[0]
            if key in self._CODE_TOKEN_COLORS:
                return self._CODE_TOKEN_COLORS[key]
        return self._CODE_DEFAULT

    def _highlight_code(self, code: str, lang: str) -> List[List[Tuple[str, str]]]:
        """按语言做 pygments 语法着色, 返回逐逻辑行的 (颜色, 文本) 段列表。

        每段仅前景着色 (不铺背景), 以区别于正文; 每行即一个逻辑行, 供对话区
        软换行高度估算; 无法识别的语言回落纯文本。
        """
        from pygments.lexers import get_lexer_by_name
        from pygments.token import Token as _PToken
        code = code.rstrip("\n")
        try:
            lexer = get_lexer_by_name((lang or "text").lower(), stripnl=False)
            tokens = list(lexer.get_tokens(code))
        except Exception:
            tokens = [(_PToken.Text, code)]
        lines: List[List[Tuple[str, str]]] = []
        cur: List[Tuple[str, str]] = []
        for ttype, value in tokens:
            color = self._color_for_token(ttype)
            for idx, piece in enumerate(value.split("\n")):
                if idx > 0:
                    lines.append(cur)
                    cur = []
                if piece:
                    cur.append((color, piece))
        if cur:
            lines.append(cur)
        if not lines:
            lines.append([("", "")])
        return [ln if ln else [("", "")] for ln in lines]

    def _render_markdown_message(self, text: str) -> List[List[Tuple[str, str]]]:
        """把助手消息按 Markdown 渲染: 代码块语法高亮 + 语言标签, 其余纯文本。

        首行带 ● 状态符 (若事件已带则复用, 避免双 bullet); 正文延续行缩进 2 格;
        代码块以 `› lang` 标签引导、块内不缩进、结束补空行分隔。返回逻辑行列表。
        """
        import re
        fence_re = re.compile(r"^\s*```(\w*)\s*$")
        text = str(text)
        if text.startswith(STATUS_BULLET):
            text = text[len(STATUS_BULLET):]
        lines = text.lstrip("\n").split("\n")
        out: List[List[Tuple[str, str]]] = []
        first = True

        def push(segs: List[Tuple[str, str]], indent: bool = False) -> None:
            nonlocal first
            if first:
                if not (segs and segs[0][1].startswith(STATUS_BULLET)):
                    segs = [("class:textdim", STATUS_BULLET)] + segs
                first = False
            elif indent and segs[0][1]:
                # 空行不加缩进: 否则每行空行都带两个尾随空格, 既在终端里看不见,
                # 又会被选中复制出去, 还让 diff 里凭空多出空白字符。
                segs = [("class:text", "  ")] + segs
            out.append(segs)

        i, n = 0, len(lines)
        while i < n:
            raw = lines[i]
            m = fence_re.match(raw)
            if m:
                lang = m.group(1) or ""
                code: List[str] = []
                i += 1
                while i < n and not lines[i].strip().startswith("```"):
                    code.append(lines[i])
                    i += 1
                i += 1  # 跳过结束围栏 (若存在)
                push([("class:textdim", f"› {lang}" if lang else "› code")])
                for cl in self._highlight_code("\n".join(code), lang):
                    out.append(cl)
                # 代码块后补一行空行做视觉分隔; 但若后面没有内容 (收尾的代码块),
                # 或已经是空行, 就别再补 —— 否则空行会与块分隔叠加成两行。
                if i < n and not (i < n and not lines[i].strip()):
                    push([("", "")])
            else:
                push([("class:text", raw)], indent=True)
                i += 1
        return out

    def _msg_to_lines(self, role: str, text: str,
                      width: Optional[int] = None) -> List[List[Tuple[str, str]]]:
        # 用户消息: Codex CLI 风格 —— 左对齐浅灰半透明底 (history_prompt_style 近似),
        # "›" 前缀 **dim** (codex messages.rs:266 `"› ".bold().dim()`), 正文 **accent**
        # (user_message_element_style 把 fg 设成 accent)。快照佐证: user_prompt_has_a_
        # background...snap 中 x=0 `›` 是 BOLD|DIM、x=2 正文是 NONE(accent)。无 emoji;
        # 助手消息走 Markdown 渲染。
        if role == "user":
            bullet = USER_MESSAGE_BULLET
            # 用户消息卡是**浅灰面板** (bg:{USER_MESSAGE_BG}), 必须用深字面板类
            # (class:panel*), 不能沿用深底的浅字 `class:text/primary` —— 浅字压
            # 浅底, 对比崩坏。面板类见 common._STYLE_DICT (深色主题迁移的补齐)。
            bcls = f"class:paneldim bg:{USER_MESSAGE_BG}"     # 前缀 › : 面板深灰
            ccls = f"class:panelaccent bg:{USER_MESSAGE_BG}"  # 正文: 面板深蓝强调
            cont = f"class:paneltext bg:{USER_MESSAGE_BG}"    # 续行: 面板深墨
        else:
            # log/助手: 直接走 Markdown (代码块语法高亮), 不再逐行纯文本。
            # 深色主题: 助手消息保持**深底浅字** (透明背景), 由根样式 `""` 兜底深灰;
            # 不再叠加浅灰面板底色, 与用户消息的浅灰卡片形成明暗层次。
            return self._render_markdown_message(text)
        # 事件可能已带 bullet 前缀 (写入时角色标记), 渲染时防重复叠加 (修复双 ✨)。
        raw = str(text).lstrip("\n")
        if raw.startswith(bullet):
            raw = raw[len(bullet):]
        # codex wrap_width = width - (LIVE_PREFIX_COLS + 1) = width - 3:
        # 左侧 2 列留给 "› " 前缀, 右侧再留 1 列 margin, 用户消息不贴右缘。
        wrap_w = max(1, (width or self._log_width()) - 3)
        lines: List[str] = []
        for ln in raw.split("\n"):
            lines.extend(self._wrap_dw(ln, wrap_w) or [""])
        out: List[List[Tuple[str, str]]] = []
        for i, ln in enumerate(lines):
            if i == 0:
                seg: List[Tuple[str, str]] = []
                if bullet:
                    seg.append((bcls, bullet))
                if ln:
                    seg.append((ccls, ln))
                out.append(seg)
            else:
                out.append([(cont, "  " + ln)])
        return out

    def _colored_lines(self, cls: str, text: str) -> List[List[Tuple[str, str]]]:
        out: List[List[Tuple[str, str]]] = []
        for ln in str(text).split("\n"):
            out.append([(cls, ln)] if ln else [("", ln)])
        return out

    def _scrolled_lines(self, logic_only: bool = False) -> List[List[Tuple[str, str]]]:
        """构建对话区**完整**内容 (段落行列表) —— 不做视口裁剪。

        裁剪由 `_viewport_slice` 负责 (本方法始终返回全量历史, 滚动位置
        `_view_top` 单独记录)。`logic_only` 参数为兼容旧调用保留, 已无差别。

        - 工具完成记录默认折叠为一行 "see N tool calls", Ctrl+O 展开逐条;
        - 返回的 list 每项是一行 (list[ (cls,text) ])。
        """
        # 信任确认态优先: 未知目录首次访问时整屏显示确认卡片 (不显示对话区)
        if self._trust_pending:
            return _split_flat_lines(self._render_trust_confirm())

        # 启动失败态: 整屏只显示简短错误行 (不再有粒子加载屏盒子)。
        if self._boot_error:
            return _split_flat_lines(self._render_boot_error())

        # 历史部分走缓存: 只有 `_events` 真的变化 (append/trim) 或对话区宽度变化
        # 时才全量重建, 否则复用。流式期间 `_events` 不变, 这一大段 O(n) 渲染
        # (含逐行 `_display_width`) 不再每帧重跑 —— 这是卡顿的主因。
        #
        # 重要: `_build_history_screen` 返回的是**缓存 list 对象**, 绝不能直接
        # extend 动态卡片 (工具行/流式/确认卡/提问卡)。否则每调用一次就把这些
        # 动态卡片追加进缓存, 行数逐帧累积 (116→126→136...), 虚拟视口总高不断
        # 膨胀, 表现为"提问卡片态滚轮翻历史"(top 随每次重渲染漂移) 与内存泄漏。
        # 这里浅拷贝缓存后再追加动态内容, 缓存本身保持只含 `_events` 的纯历史。
        screen = list(self._build_history_screen())

        # 本轮工具调用: 折叠成一行摘要 (see N), 展开时逐条; 始终镜像进审计面板
        if self._turn_tool_lines:
            if self._tool_detail:
                # codex exec_cell/render.rs: 工具详情首行前缀 "  └ ", 续行 "    " (dim)。
                # 前缀占 4 显示列, 内容须截到 log_width-4, 保证整行不超一屏宽。
                detail_w = max(4, self._log_width() - 4)
                for ln in self._turn_tool_lines:
                    detail_lines = self._clip_dw(ln, detail_w).split("\n")
                    for i, dl in enumerate(detail_lines):
                        prefix = "  └ " if i == 0 else "    "
                        screen.append([("class:textdim", prefix + dl)])
            else:
                n = len(self._turn_tool_lines)
                screen.append([("class:primary", self._fit(
                    f"▸ see {n} tool calls (Ctrl+O)"))])

        # 流式 —— 渐进式 markdown 渲染 (Claude Code 同款)
        # 旧实现: screen.append([("class:text", self._fit(STATUS_BULLET + buf))])
        #   问题: _fit 只裁到单行, 超过终端宽度的流式内容被**截断丢弃**, 且换行/
        #   代码块/加粗等 markdown 结构在流式期间完全不可见 —— 必须等 end_stream
        #   才看到正文结构。Claude Code 在流式期间就**逐行渐进渲染 markdown**。
        # 现在: 复用 _render_markdown_message 的多行换行逻辑 (围栏、bullet), 再
        #   对每行调 _fit 确保宽度不溢出。markdown 结构在流式期间可见, 但样式
        #   简化为 class:text (与旧实现一致); end_stream 时 append_log 会用完整
        #   _render_markdown_message 重绘 —— 样式此时才上色, 与历史消息一致。
        # 性能: _render_markdown_message 每帧重跑, 但节流器 (_throttled_invalidate)
        #   已限刷新至 ~20fps, 60 行 markdown 的解析成本 ~1ms, 在预算内。
        if self._streaming and self._stream_buf:
            # 独立活动指示行: 输出/思考期间类别图标先于正文出现, 与下方
            # markdown 正文分行, 不干扰 _render_markdown_message 的行结构。
            _act = self._activity_line()
            if _act:
                screen.append(_act)
            buf = STATUS_BULLET + self._stream_buf.lstrip("\n")
            md_lines = self._render_markdown_message(buf)
            log_w = self._log_width()
            for line in md_lines:
                combined = "".join(seg for _, seg in line)
                # markdown 逻辑行可能是一段长段落: 按显示宽度折行铺满对话区,
                # 而不是 `_fit` 单行裁剪 (会把超长段落截断成残片丢弃)。
                for seg_line in self._wrap_dw(combined, max(1, log_w)):
                    screen.append([("class:text", seg_line)])
        elif self._busy and not self._running and not self._streaming and not self._moon_suppressed:
            # codex 忙碌状态行 "Working (Ns · esc to interrupt)" (替代旧月亮行)
            screen.append(self._working_status_line())
        # 在途工具
        for name in self._running:
            elapsed = self._tool_start_times.get(name)
            elapsed_str = f" ({time.monotonic() - elapsed:.1f}s)" if elapsed else ""
            line: List[Tuple[str, str]] = []
            # 按工具名区分"调用工具"与"联网搜索" —— 两类独立图标/语义色。
            try:
                line.extend(self._icon_frag(detect_activity(running=[name])))
            except Exception as exc:  # noqa: BLE001
                log.debug("RenderMixin._render_screen(): 工具图标降级: %s", exc)
            line.append(("class:textdim", self._fit(
                t("tui.tool_run", name=name, time=elapsed_str))))
            screen.append(line)

        if not screen:
            screen.append([("class:textdim", t("tui.ready_empty"))])

        # 命令确认卡片: 追加在对话区底部 (输入框上方)。放在这里而不是输入框里,
        # 是修复"确认框撑破输入框边框"的关键 —— 它现在是内容, 不是输入提示。
        if self._confirm_pending:
            screen.extend(_split_flat_lines(self._render_confirm_card()))
        # 模型提问卡片: 同样追加在对话区底部 (输入框上方), 跟随虚拟视口切片。
        # 优先级高于确认卡 —— 提问是模型在等用户拍板, 必须先于一切被看见。
        if self._ask_pending:
            screen.extend(_split_flat_lines(self._render_ask_card()))

        return screen

    def _build_history_screen(self) -> List[List[Tuple[str, str]]]:
        """把 `_events` 渲染成历史逻辑行, 结果缓存供 `_scrolled_lines` 复用。

        性能关键: 流式输出时每帧都会调用 `_scrolled_lines`, 而 `_events` 里的
        历史 (含每条用户/助手消息) 在流式期间**不变**。旧实现对全部历史逐帧
        重新 `_msg_to_lines` + 逐行 `_display_width`, 2000+ 行时每帧多花数十毫秒,
        直接表现为卡顿。这里仅在 dirty 或宽度变化时重建。
        """
        log_w = self._log_width()
        if (not self._history_dirty
                and self._history_screen is not None
                and self._history_width == log_w):
            return self._history_screen

        screen: List[List[Tuple[str, str]]] = []
        prev_role = ""
        for ev in self._events:
            if isinstance(ev, tuple):
                screen.extend(self._colored_lines(ev[0], ev[1]))
            elif isinstance(ev, list):
                screen.append(ev)
            else:
                role = "user" if ev.startswith(USER_MESSAGE_BULLET) else "log"
                # 块间空行分隔, 但**对标 Claude Code 的紧凑排版**做两处收敛:
                # 1. 提问与其回答之间不空行 —— 一次问答是一个整体, 空行会把它拆成
                #    两个视觉区块, 是"行距偏松"的最大来源;
                # 2. 连续空行去重 —— 代码块尾部已补过空行, 块分隔再补一次就变成
                #    两行空白, 累积起来把对话撑得又长又散。
                if screen and screen[-1] and not (prev_role == "user" and role == "log"):
                    screen.append([])
                screen.extend(self._msg_to_lines(role, ev, width=log_w))
                prev_role = role

        self._history_screen = screen
        self._history_width = log_w
        self._history_dirty = False
        return screen

    def _render_conversation(self) -> Any:
        """扁平化**当前视口**的对话内容供 FormattedTextControl 渲染 (行间加 \\n)。

        这里返回的不是整段历史, 而是按 `_view_top` 切好的一屏 —— 这正是"能真正
        回看上面记录"的关键: 内容再长也只渲染可见的那几行, 翻页即改切片起点。
        """
        screen = self._viewport_slice(self._scrolled_lines())
        # trust/ask 卡渲染在虚拟视口底部、选项行按 box 宽度裁剪不软换行 → 选项的
        # 逻辑行索引 == 屏幕绝对行号, 切片完成后按视口可见行数反推绝对行填进
        # _click_map (slash 菜单由 _render_slash_menu 独立填; 二者不同屏, 不冲突)。
        # 仅在卡片可见时写入, 防止关闭后残留坐标被点击误触。
        if self._trust_pending:
            self._fill_click_map_trust()
        if self._ask_pending:
            self._fill_click_map_ask()
        if not screen:
            return [("class:textdim", t("tui.ready_empty"))]
        flat: List[Tuple[str, str]] = []
        for i, line in enumerate(screen):
            for cls, seg in line:
                flat.append((cls, seg))
            if i < len(screen) - 1:
                flat.append(("", "\n"))
        return flat

    def _render_header(self) -> Any:
        """顶部状态 HUD: 实时状态(启动转圈/思考月亮/就绪勾) + 运行时标语 + 模式。

        B3 XVI: 工作状态行 ("• Working (Ns • esc to interrupt)") 与运行时标语
        只在顶栏显示; 底栏不再重复 (底栏负责 模式/模型/工具名/目录/分支/上下文)。
        """
        parts: List[Tuple[str, str]] = []
        # 复制/操作反馈 toast: 优先于常规状态展示 (2 秒后自动消失)
        if self._toast and time.monotonic() < self._toast_until:
            return self._clip_parts([("class:text", " " + self._toast)])
        if self._trust_pending:
            parts.append(("class:warning", f"? {t('tui.trust_title')}"))
            return self._clip_parts(parts)
        if self._ask_pending:
            parts.append(("class:warning", f"? {t('tui.ask_title')}"))
            return self._clip_parts(parts)
        if self._confirm_pending:
            parts.append(("class:warning", f"? {t('tui.confirm_title')}"))
            return self._clip_parts(parts)
        if self._busy or self._running or self._streaming:
            # 运行时标语: 文案由真实事件驱动, 忙碌但长时间无进展时改成
            # 「疑似摸鱼」诊断并标 warning。
            engine = getattr(self, "_slogans", None)
            view = engine.render(busy=True) if engine is not None else None
            diagnosing = (view is not None and view.mode != "off"
                          and view.stalled and bool(view.headline))
            if diagnosing:
                # 诊断态不挂 "Working (Ns...)" —— 那条「还在工作」的字样
                # 正是本诊断要戳破的假象, 且约 35 列, 窄终端会挤掉关键秒数。
                parts.append(("class:warning", STATUS_BULLET))
            else:
                # codex 状态行: "• Working (Ns • esc to interrupt)"
                parts.extend(self._working_status_line())
            if view is not None and view.mode != "off" and (view.headline or view.text):
                # 三态视觉分级: stalled -> warning, slow -> textdim, healthy -> primary
                if view.stalled:
                    cls = "class:warning"
                elif view.state == "slow":
                    cls = "class:textdim"
                else:
                    cls = "class:primary"
                label = view.headline or view.text
                # STATUS_BULLET 自带尾空格; 普通态在状态行后补一个空格。
                parts.append((cls, label if diagnosing else " " + label))
        else:
            parts.append(("class:success", f"{SUCCESS_MARK} {t('fs.ready')}"))
        if self._plan_mode:
            parts.append(("class:plan", f"  [{t('tui.plan_badge')}]"))
        # 模型名只在底栏显示 (顶栏不再重复, 修复状态/模型在顶栏+底栏出现两次)。
        # header 也是 height=1 的单行控件: 内容过长会顶破顶部一行, 按显示宽度硬裁。
        return self._clip_parts(parts)

    def _activity_kind(self) -> Optional[str]:
        """当前活动类别 (output/thinking/tool/search), 无活动返回 None。

        纯状态推断, 不触发渲染; 交给 ``icons.detect_activity`` 的纯函数判定,
        便于单测直接构造状态而不依赖 TUI 实例。
        """
        try:
            return detect_activity(
                streaming=bool(getattr(self, "_streaming", False)),
                thinking=bool(getattr(self, "_reason_full", "")
                              or getattr(self, "_reason_buf", [])),
                running=list(getattr(self, "_running", []) or []),
            )
        except Exception as exc:  # noqa: BLE001 - 状态判定失败不阻断渲染
            log.debug("RenderMixin._activity_kind(): 非致命异常已忽略: %s", exc)
            return None

    def _icon_frag(self, kind: Optional[str] = None,
                   with_label: bool = False) -> List[Tuple[str, str]]:
        """按动画档位 + 图标档位取当前帧的 fragment 对 (可空)。"""
        try:
            from ..ui import prefs as _p
            return icon_fragment(
                kind or self._activity_kind() or "output",
                int(getattr(self, "_moon_frame", 0)),
                with_label=with_label,
                profile=_p.animation_profile(), mode=_p.activity_icons(),
                preset=_p.motion_preset(),
            )
        except Exception as exc:  # noqa: BLE001 - 偏好不可用时按默认档
            log.debug("RenderMixin._icon_frag(): 非致命异常已忽略: %s", exc)
            return icon_fragment(kind or "output", 0, with_label=with_label)

    def _activity_line(self, trailing: Optional[str] = None) -> Optional[List[Tuple[str, str]]]:
        """独立活动指示行 (图标 + 类别标签 + 可选尾注); 隐藏档返回 None。"""
        kind = self._activity_kind()
        frag = self._icon_frag(kind, with_label=True)
        if not frag:
            return None
        parts = list(frag)
        if trailing:
            parts.append(("class:textdim", trailing))
        return parts

    def _footer_zones(self) -> List[str]:
        """底栏分区清单 (模块化分区的可查询面, 供 /status 与诊断)。"""
        return describe_zones()

    def _render_footer(self) -> Any:
        """单行底部状态栏 (Codex CLI 两端布局)。

        左端: `? for shortcuts` (空闲) 或 `mode · model · status · dir · branch`;
        右端: `X% context left` (secondary dim)。中间以空格隔开。
        语义色对齐 Codex status_line_style: model→cyan/primary、dir→green、
        branch→magenta、separator 用 " · "。
        """
        # 信任确认期: 底栏只显示确认提示 (不展示模型/状态/目录; 超宽裁剪防溢出)
        if self._trust_pending:
            return self._clip_parts([("class:warning", " " + t("tui.trust_footer"))])
        # 模型提问期: 底栏让位给选项提示 (↑↓ 选择 · Enter 确认)
        if self._ask_pending:
            opts = (self._ask_pending or {}).get("options") or []
            hint = t("tui.ask_opt_hint") if opts else t("tui.ask_free_hint")
            return self._clip_parts([("class:warning", " " + hint)])
        # 命令确认期: 同上, 底栏让位给确认提示
        if self._confirm_pending:
            return self._clip_parts([("class:warning", " " + t("tui.confirm_footer"))])

        left: List[Tuple[str, str]] = []

        # Codex footer 整行从第 2 列开始 (FOOTER_INDENT_COLS=2, footer.rs:255)。
        left.append(("", "  "))

        # Codex 同款 "? for shortcuts": 空闲且无命令面板时, 左端显示快捷键提示。
        # codex key_hint_style() 对键标签用 加粗前景 (深底 Reset+bold, key_hint.rs:284),
        # 非 dim; " for shortcuts" 用 secondary。因此 `?` 用 textstrong (加粗亮白)。
        if (not self._busy and not self._streaming and not self._slash_open
                and not self._commands):
            left.append(("class:textstrong", "?"))
            left.append(("class:textdim", " for shortcuts"))
            # Claude Code TUI 融入: 模式不再只在忙碌态出现 —— 空闲态以 muted
            # 常驻显示当前审批档位, 配合 Shift+Tab 循环的可见性语义。
            left.append(("class:textmuted", f" [{self._mode or 'sync'}]"))
            # 简洁但信息: 空闲时底栏不再大片空白 —— 以次要色常驻「会话定位」
            # (模型 · 目录 · 分支)。忙碌态会以语义色显示同一组信息, 空闲态用
            # 低视觉权重的 muted 灰, 既保持克制又让用户随时知道自己在哪个上下文。
            _idle_model = self._model_label or "default"
            if "/" in _idle_model:
                _idle_model = _idle_model.rsplit("/", 1)[-1]
            left.append(("class:textmuted", f"  · {_idle_model}"))
            _idle_cwd = os.path.basename(os.path.normpath(self.workspace)) or self.workspace
            if _idle_cwd and _idle_cwd != ".":
                left.append(("class:textmuted", f" · {_idle_cwd}"))
            _idle_br = self._git_branch()
            if _idle_br:
                left.append(("class:textmuted", f" · {_idle_br}"))
        else:
            # 模式徽标 (五模式 ID + plan 只读态) —— codex 对 Plan mode 用 magenta。
            left.append(self._mode_badge())
            # 分区 builtin: 活动类别图标 (与对话区同源同帧), 底栏也能一眼
            # 看出当前是输出/思考/工具/联网, 不新增分区、不侵占扩展槽。
            try:
                _af = self._icon_frag(with_label=False)
                if _af:
                    left.append(("", " "))   # 与模式徽标分开, 图标自身带尾空格
                    left.extend(_af)
            except Exception as exc:  # noqa: BLE001
                log.debug("RenderMixin._render_footer(): 活动图标降级: %s", exc)
            # 分区: Tuan 自有常驻徽章 (沙箱滤网 + 账本影响半径)。用户
            # /statusline 脚本只能在独立 extension 槽追加, 不能取代这一区。
            left.append(("class:textdim", f" {safety_badge()}"))

            # C-5.2 离线横幅: 消费 CLI 核心分片新建的 core/network_check.is_offline()。
            # 该模块由并行分片提供; 未落地时 try/import 静默降级, 横幅不激活也不报错,
            # 待联调。探测结果缓存 30s (footer 随动画高频重绘, 不能每帧探网络)。
            _is_offline: Optional[Callable[..., bool]] = None
            try:
                from ..core.network_check import is_offline as _is_offline_impl
                _is_offline = _is_offline_impl
            except Exception as exc:  # noqa: BLE001 - network_check 尚未就绪: 横幅暂不激活
                log.warning("RenderMixin._render_footer(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            if _is_offline is not None:
                try:
                    now = time.monotonic()
                    if now - self._offline_ts > 30.0:
                        self._offline_cache = bool(_is_offline())
                        self._offline_ts = now
                    if self._offline_cache:
                        offline_label = self._model_label or "ollama/qwen2.5:7b"
                        left.append(("class:warning",
                                     f"  ⚠ 离线模式 — 已切换至本地模型 {offline_label}"))
                except Exception as exc:  # noqa: BLE001 - 探测异常不阻断底栏渲染
                    log.warning("RenderMixin._render_footer(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)

            # Kimi 同款命令行提示: 仅当启用了命令补全且空闲时展示, 保持简短
            if self._commands and not self._busy and not self._streaming:
                left.append(("class:textdim", f"  {t('tui.cmd_hint')}"))

            # 模型名 (去 provider 前缀, 语义色 cyan) + 状态
            model = self._model_label or "default"
            if "/" in model:
                model = model.rsplit("/", 1)[-1]
            if self._no_key and not self._booting:
                status = t("tui.no_key_hint", env=self._no_key_env or "API Key")
                status_cls = "class:warning"
            elif self._booting:
                status = t("tui.boot_starting")
                status_cls = "class:textdim"
            elif self._running:
                # 真实工具名优先于忙碌判定: begin_tool() 同时置 _busy=True,
                # 旧顺序让本分支永远不可达 —— 明明在跑命令, 底栏却说 Working。
                tool = self._running[-1] if self._running else ""
                status = tool if tool else t("fs.ready")
                status_cls = "class:accent"
            elif self._busy or self._streaming:
                # 状态行已在顶栏 (Working + 运行时标语), 底栏不重复显示。
                status = None
                status_cls = None
            else:
                status = t("fs.ready")
                status_cls = "class:success"
            left.append(("class:primary", f" {model}"))
            if status is not None:
                # status 与 status_cls 同步赋值；mypy 无法跨变量收窄，cast 标注
                left.append((cast(str, status_cls), f" {status}"))

            # 工作目录 (语义色 green)
            cwd = os.path.basename(os.path.normpath(self.workspace)) or self.workspace
            left.append(("class:success", f" · {cwd}"))

            # git 分支 (语义色 magenta / shell)
            git_branch = self._git_branch()
            if git_branch:
                left.append(("class:shellmode", f" · {git_branch.replace(' ', '')}"))

            # 自定义状态行片段 (/statusline <命令>, Claude Code statusline 同款):
            # 后台执行 + 15s 缓存, 输出按显示宽度裁剪 (ANSI 感知), 显示为次要色。
            # CC statusLine.padding: 状态行文字左右各留 N 列空白。
            _sl_seg = self._statusline_segment()
            if _sl_seg:
                try:
                    from ..ui import prefs as _sl_prefs
                    _sl_pad_n = int(_sl_prefs.statusline_padding() or 0)
                except Exception:  # noqa: BLE001 - 偏好不可用时按无 padding
                    _sl_pad_n = 0
                left.append(("class:textdim",
                             f" | {extension_prefix()} {_sl_pad_segment(_sl_seg, _sl_pad_n)}"))

            # Super-Agent 活动提示: 绑定引擎有存活 Worker 或待人工处理项时,
            # 在底栏左端追加轻量徽标 (让"后台自主任务"对用户可见, 而非隐藏)。
            try:
                sa = getattr(self._agent, "_superagent", None)
                if sa is not None and sa.is_running():
                    seg = self._superagent_footer_seg(sa)
                    if seg:
                        left.extend(seg)
            except Exception as exc:  # noqa: BLE001 - Super-Agent 提示绝不阻断底栏渲染
                log.warning("RenderMixin._render_footer(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)

        # 回卷位置指示: 一旦用户上翻离开底部就高亮提示 (Claude Code 同款),
        left.extend(self._scroll_indicator())

        # 右端: Codex 同款 "X% context left" (secondary dim)。
        # 预算靠模型名猜不可靠, 用 token 计数估算百分比 (无真实预算则显示 100%)。
        # 前置 cost 段 (Claude Code status line 同款): 本会话累计花费, 与 context
        # 提示共用右缘布局, 窄屏放不下时整体丢弃。
        right_segs: List[Tuple[str, str]] = []
        _cost_seg = self._cost_right_hint()
        if _cost_seg:
            right_segs.append(("class:textmuted", _cost_seg))
            right_segs.append(("class:textdim", " · "))
        right_segs.append(("class:textdim", self._context_left_hint()))
        right_w = sum(_disp_width(seg) for _c, seg in right_segs)
        width = self._term_width()
        # 两端布局: 右端 context 提示固定贴右缘, 左端裁剪到剩余宽度。
        # 窄屏下若连左端 + 右端都放不下, 丢弃右端 (保留左端更有信息量)。
        if right_w + 2 > width:  # 右端都超宽: 只显示左端
            return self._clip_parts(left)
        # 左端裁剪预算 = 宽度 - 右端 - 最小 1 列间隙。
        left_budget = max(0, width - right_w - 1)
        parts = self._clip_parts_upto(left, left_budget)
        used = sum(_disp_width(seg) for _c, seg in parts)
        gap = max(1, width - used - right_w - 1)
        parts.append(("", " " * gap))
        parts.extend(right_segs)
        return parts

    def _learner_footer_seg(self) -> str:
        """安全学习器校准徽标 (仅当在线更新 > 0 时显示)。

        只读一次磁盘 (结果缓存在实例上), 不随动画帧反复访问 home 目录;
        任何异常都静默降级为空串 —— 底栏渲染不能被安全层 I/O 拖垮。
        """
        if not hasattr(self, "_lr_updates"):
            n = 0
            try:
                from pathlib import Path

                from ..config.loader import home_dir
                from ..core.security_learner import SecurityLearner
                n = int(SecurityLearner(home=Path(home_dir())).state.updates)
            except Exception:  # noqa: BLE001 - 学习器不可用则不显示
                n = 0
            self._lr_updates = n
        return f" · 学习校准 {self._lr_updates}" if self._lr_updates > 0 else ""

    def _scroll_indicator(self) -> List[Tuple[str, str]]:
        """底栏回卷指示片段 (未上翻时返回空)。

        上翻后显示 `↑ 已上翻 42/411 行 · End 回底` —— 让用户明确知道自己不在
        底部, 以及怎么回去 (否则"看不到最新回复"很像界面卡死)。
        """
        try:
            scrolled, top, total, vp = self._scroll_state()
        except Exception as exc:  # noqa: BLE001 - 指示器绝不阻断底栏渲染
            log.debug("RenderMixin._scroll_indicator(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            return []
        if not scrolled or total <= vp:
            return []
        # OpenCode 克制配色: 位置用 accent 蓝 (非警示黄), 回底提示用更弱灰。
        return [("class:accent", f"  ↑ {top + 1}/{total}"),
                ("class:textmuted", f" {t('tui.scroll_back_hint')}")]

    def _superagent_footer_seg(self, sa: Any) -> List[Tuple[str, str]]:
        """Super-Agent 底栏徽标片段 (有存活 Worker 或待人工处理时显示)。

        轻量单次查询 (避免每帧重算): 返回空列表表示无活动, 底栏保持纯净。
        """
        try:
            active = sa.workers.active_count() if sa.workers else 0
            needs = len(sa.panel.needs_human()) if sa.panel else 0
        except Exception as exc:  # noqa: BLE001
            log.debug("RenderMixin._superagent_footer_seg(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            return []
        seg: List[Tuple[str, str]] = []
        # OpenCode 风格: 后台自主任务徽标用独立青绿 (roleagent), 与用户蓝/助手灰区分。
        # 活跃 Worker 用青绿, 待人工处理用 warning (需动作) —— 颜色即优先级提示。
        if active:
            seg.append(("class:roleagent", f" · SA:{active}"))
        if needs:
            seg.append(("class:warning", f" · SA!{needs}"))
        return seg

    def _box_row(self, segs: List[Tuple[str, str]], inner: int,
                 pad: str = "  ") -> List[Tuple[str, str]]:
        """把一段 (cls, text) 拼成带左右边框的一行, 右侧对齐竖线。

        内容总宽超过可用宽度时从第一段起按显示宽度截断 (补省略号),
        防止窄屏下长标题/说明/选项行撑破右边框。供信任确认卡片、命令
        确认卡片与模型提问卡片共用, 保证几类卡片排版完全一致。

        可用宽度按 `pad` 的**实际**显示宽度推导 (旧实现硬编码 `-2`, 一旦
        调用方传不同 pad 就会算错; 且 `inner` 很小时结果为负, 补空格数
        变正数后整行仍超宽)。
        """
        pad_w = _disp_width(pad)
        avail = max(0, inner - pad_w)      # 左右边框各占 1 列, 已由 inner 排除
        body_w = sum(_disp_width(s) for _, s in segs)
        if body_w > avail:
            clipped: List[Tuple[str, str]] = []
            rest = avail
            for cls, s in segs:
                w = _disp_width(s)
                if w <= rest:
                    clipped.append((cls, s))
                    rest -= w
                    continue
                if rest > 0:
                    clipped.append((cls, self._clip_dw(s, rest)))
                rest = 0
                break
            segs = clipped
            body_w = sum(_disp_width(s) for _, s in segs)
        line: List[Tuple[str, str]] = [("class:primary", "│")]
        line.append(("", pad))
        line.extend(segs)
        line.append(("", " " * max(0, avail - body_w)))
        line.append(("class:primary", "│"))
        return line

    def _menu_blank(self, width: int) -> List[Tuple[str, str]]:
        """codex `render_menu_surface` 同款整行背景填充 (上下 inset V=1 的留白行)。"""
        bg = f"bg:{USER_MESSAGE_BG}"
        return [(bg, " " * max(0, width))]

    def _menu_row(self, segs: List[Tuple[str, str]], width: int,
                  inset_h: int = 2) -> List[Tuple[str, str]]:
        """codex `render_menu_surface` 同款**无边框背景块**内容行。

        对齐 selection_popup_common.rs: 整块只刷 ``user_message_style`` 背景
        (``Block::default().style(...)``, 无 border), 内容区 inset H=2 (左右各
        2 格), 因此没有 ``│``/``╭`` 边框字符 —— 选项弹窗是悬浮背景块而非盒子。

        内容总宽超过 ``width - inset_h*2`` 时逐段累计裁剪 (与 ``_box_row`` 同规则)。
        """
        bg = f"bg:{USER_MESSAGE_BG}"
        pad = " " * inset_h
        avail = max(1, width - inset_h * 2)
        body_w = sum(_disp_width(s) for _, s in segs)
        if body_w > avail:
            clipped: List[Tuple[str, str]] = []
            rest = avail
            for cls, s in segs:
                w = _disp_width(s)
                if w <= rest:
                    clipped.append((cls, s))
                    rest -= w
                    continue
                if rest > 0:
                    clipped.append((cls, self._clip_dw(s, rest)))
                break
            segs = clipped
            body_w = sum(_disp_width(s) for _, s in segs)
        line: List[Tuple[str, str]] = [(bg, pad)]
        for cls, s in segs:
            # 内容片段统一继承背景色, 否则中间露出对话区底色, 背景块不连续。
            if bg not in (cls or ""):
                cls = f"{cls} {bg}" if cls else f"class:text {bg}"
            line.append((cls, s))
        line.append((bg, " " * max(0, avail - body_w)))
        return line

    def _render_trust_confirm(self) -> List[Tuple[str, str]]:
        """codex 无边框背景块风格信任确认卡 (对齐 render_menu_surface)。

        codex approval/elicitation 弹窗是整块 ``user_message_style`` 背景 (无
        ``╭─╮`` 边框), 内容 inset V=1 / H=2, 选项前缀 ``› N. ``。这里改为同款
        悬浮背景块, 不再画圆角边框。
        """
        pending = self._trust_pending or {}
        ws = str(pending.get("workspace", ""))
        width = max(8, self._box_width())
        clip_dw = self._clip_dw

        def row(segs: List[Tuple[str, str]]) -> List[Tuple[str, str]]:
            return self._menu_row(segs, width)

        out: List[Tuple[str, str]] = []
        out += self._menu_blank(width)                      # 顶部 inset V=1
        out.append(("", "\n"))
        out += row([("class:panelwarning", t("tui.trust_title"))])
        out.append(("", "\n"))
        out += row([("class:paneltitle", t("tui.trust_folder") + ": "),
                    ("class:paneltext", clip_dw(ws, max(1, width - 4 - _disp_width(t("tui.trust_folder") + ": "))))])
        out.append(("", "\n"))
        for ln in t("tui.trust_desc").split("\n"):
            out += row([("class:paneldim", ln)])
            out.append(("", "\n"))
        out += row([("class:panelsuccess", t("tui.trust_opt"))])
        out.append(("", "\n"))
        # 选项列表 (↑↓ 选择 · Enter 确认; 也可直接输入 1/2 或 y/n):
        # 此前这两行选项被遗漏渲染, 导致对话框"有标题没选项、完全无法进入工作区"。
        # 选项前缀对齐 codex list_selection_view: 选中 "› N. ", 未选中 "  N. " (编号加 ".")。
        for _i, (_label, _desc) in enumerate((
            (t("tui.trust_opt_trust"), t("tui.trust_opt_trust_desc")),
            (t("tui.trust_opt_distrust"), t("tui.trust_opt_distrust_desc")),
        )):
            _sel = self._trust_index == _i
            _mark = "› " if _sel else "  "
            out += row([("class:panelaccent" if _sel else "class:paneldim",
                         f"{_mark}{_i + 1}. {_label}")])
            out.append(("", "\n"))
            out += row([("class:paneldim", "   " + clip_dw(_desc, max(1, width - 4)))])
            out.append(("", "\n"))
        out += self._menu_blank(width)                      # 底部 inset V=1
        out.append(("", "\n"))
        # footer 提示: codex 弹窗 footer 缩进 2 格、弱化色 (accept_cancel_hint_line)。
        out.append(("class:textdim", "  " + clip_dw(t("tui.trust_prompt"), max(1, width - 4)) + "\n"))
        return out

    def _render_confirm_card(self) -> List[Tuple[str, str]]:
        """codex 无边框背景块风格命令确认卡 (对齐 render_menu_surface)。

        取代旧的 run_in_terminal 方案: 旧方案把提示 print 到输入框所在光标位置,
        长命令直接撑破输入框边框, 且"确认"在语义上变成了输入框内容 —— 既不美观
        也不该出现在那儿。现在卡片渲染在对话区底部, 输入框只负责收 y/n。
        """
        pending = self._confirm_pending or {}
        width = max(8, self._box_width())
        clip_dw = self._clip_dw

        def row(segs: List[Tuple[str, str]]) -> List[Tuple[str, str]]:
            return self._menu_row(segs, width)

        out: List[Tuple[str, str]] = []
        out += self._menu_blank(width)                      # 顶部 inset V=1
        out.append(("", "\n"))
        out += row([("class:panelwarning", t("tui.confirm_title"))])
        out.append(("", "\n"))
        # 命令正文逐行铺开; 超宽行折行而非截断, 保证命令尾部可见
        for ln in str(pending.get("prompt", "")).split("\n"):
            for seg in self._wrap_dw(ln, max(1, width - 4)):
                out += row([("class:paneltext", seg)])
                out.append(("", "\n"))
        expected = pending.get("expected")
        if expected is not None:
            out += row([("class:paneltitle", t("tui.confirm_code_hint", code=expected))])
            out.append(("", "\n"))
        out += row([("class:panelsuccess", t("tui.confirm_opt"))])
        out.append(("", "\n"))
        out += self._menu_blank(width)                      # 底部 inset V=1
        out.append(("", "\n"))
        out.append(("class:textdim", "  " + clip_dw(t("tui.confirm_prompt"), max(1, width - 4)) + "\n"))
        return out

    def _render_ask_card(self) -> List[Tuple[str, str]]:
        """codex 无边框背景块风格模型提问卡 (对齐 render_menu_surface)。

        渲染在对话区底部 (与确认卡片同位), 因此天然进入虚拟视口切片 —— 长问题
        自动折行、超长选项按显示宽度裁剪, 不会再把输入框/边框顶破。
        """
        pending = self._ask_pending or {}
        width = max(8, self._box_width())
        clip_dw = self._clip_dw
        opts: List[str] = list(pending.get("options") or [])
        sel = max(0, min(len(opts) - 1, self._ask_index)) if opts else -1

        def row(segs: List[Tuple[str, str]]) -> List[Tuple[str, str]]:
            return self._menu_row(segs, width)

        out: List[Tuple[str, str]] = []
        out += self._menu_blank(width)                      # 顶部 inset V=1
        out.append(("", "\n"))
        out += row([("class:panelwarning", "? " + clip_dw(t("tui.ask_title"), max(1, width - 4)))])
        out.append(("", "\n"))
        # 问题正文: 逐行折行铺开, 保证长问题不溢出卡片
        for ln in str(pending.get("question", "")).split("\n"):
            for seg in self._wrap_dw(ln, max(1, width - 4)):
                out += row([("class:paneltext", seg)])
                out.append(("", "\n"))
        # 选项: 高亮项加 › 前缀 + 反显, 未选项缩进对齐 (对齐 codex list_selection_view)
        if opts:
            out.append(("", "\n"))
            for i, o in enumerate(opts):
                marker = "› " if i == sel else "  "
                cls = "class:panelsuccess" if i == sel else "class:paneltext"
                out += row([(cls, marker + clip_dw(f"{i + 1}. {o}", max(1, width - 4)))])
                out.append(("", "\n"))
            out += row([("class:paneldim",
                         clip_dw(t("tui.ask_opt_hint"), max(1, width - 4)))])
            out.append(("", "\n"))
        else:
            out += row([("class:paneldim",
                         clip_dw(t("tui.ask_free_hint"), max(1, width - 4)))])
            out.append(("", "\n"))
        out += self._menu_blank(width)                      # 底部 inset V=1
        return out

    def _show_welcome(self) -> None:
        """就绪后展示 codex 同款会话头 (SessionHeaderHistoryCell::display_lines)。

        精确对齐 codex-rs/tui/src/history_cell/session.rs 的 display_lines:
            空行
              >_ Tuan-CLI (vX)   ← accent ">_ " 前缀 + bold 标题 + dim (vX)
                 ~/path/to/dir   ← 5 空格缩进 + dim 目录 (relativize_to_home)
        无任何 ╭─╮ 欢迎盒 (codex 就绪态顶部只有会话头, 那是用户看到的"残留"
        来源 —— 旧实现把品牌盒画在会话头之前, 观感与 codex 不一致)。

        这两行是固定文本, 不经过 _scrolled_lines 的 _fit, 必须按对话区宽裁剪,
        否则窄屏 (≤44 列) 下 `  >_ Tuan-CLI (v0.3.3)` / 长目录行会超宽溢出。
        注意用 _box_width() (真实 App 列宽) 而非 _log_width() (有 max(20,..) 下限),
        否则 16/12 列终端仍会按 20 列预算裁, 结果还是超宽。
        """
        cwd = os.path.abspath(self.workspace)
        log_w = max(8, self._box_width())
        cwd_disp = self._format_home_dir(cwd)
        self._events.append([("", " ")])  # 顶部空行 (2 空格视觉留白)
        title_segs = [
            ("class:primary", "  >_ "),   # accent >_ 前缀 (2 空格缩进)
            ("class:textstrong", "Tuan-CLI"),
            ("class:textdim", f" ({VERSION})"),
        ]
        # 逐段累计裁剪 (与 _box_row 同规则): 段累计超预算即裁当前段并丢弃后续段。
        clip_title: List[Tuple[str, str]] = []
        rest = log_w
        for cls, s in title_segs:
            w = _disp_width(s)
            if w <= rest:
                clip_title.append((cls, s))
                rest -= w
                continue
            if rest > 0:
                clip_title.append((cls, self._clip_dw(s, rest)))
            break
        self._events.append(clip_title)
        self._events.append([
            ("class:textdim", self._clip_dw("     " + cwd_disp, log_w)),
        ])
        # 会话头后留一个空行, 与 codex 首轮消息间距一致 (对话区不再被盒子压顶)。
        self._events.append([])

