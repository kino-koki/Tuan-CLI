"""Tuan 分模块一级菜单 (TUI 交互层)。

设计约束 (与既有 slash 面板一致, 不破坏旧行为):
  * 状态与 ``_slash_open`` **互斥**: 一级菜单展开时 slash 面板关闭, 反之亦然。
  * 数据源唯一: 复用 :mod:`tuan_cli.tui.main_menu` 的 ``group_commands`` /
    ``list_modules`` / ``module_of``, 不在此处另建一份命令表。
  * 纯增量: ``_mm_open`` 默认 False, 未触发 Ctrl-G 时全部逻辑与原链路逐字等价。
  * 渲染复用 slash 面板的行结构 (mark / cmd / desc 三段), 仅多一行模块分组标题。

触发: Ctrl-G 唤起/关闭; ↑↓ 移动; Enter/Tab 填入所选命令; Esc 关闭; 数字 1-9 直达模块。
"""
from __future__ import annotations

import logging
from typing import Any, List, Optional, Sequence, Tuple

log = logging.getLogger(__name__)

_MAX_VISIBLE = 12  # 一级菜单比 slash 面板多留分组标题, 故可见行略少


class MainMenuMixin:
    """分模块一级菜单状态与渲染。宿主需提供 slash 面板同名字段 (_term_width /
    _clip_dw / _command_meta / _close_slash_menu / app 等), 缺失时安全降级。"""

    # v66: 宿主提供的字段仅做类级**类型声明** (不带值 = 不创建运行期属性),
    # 消除 "MainMenuMixin has no attribute ..." 的 8 项误报; 运行期仍由宿主
    # 注入, _render_main_menu 的 try/except 照旧对缺失字段降级。
    _term_width: Any
    _clip_dw: Any
    _close_slash_menu: Any

    # ------------------------------------------------------------ 状态初始化
    def _init_main_menu(self) -> None:
        self._mm_open: bool = False
        self._mm_items: List[str] = []        # 扁平化后的命令序列 (跨模块)
        self._mm_metas: List[str] = []        # 与 _mm_items 平行的描述
        self._mm_sections: List[Tuple[int, str]] = []  # (起始扁平索引, 模块标题)
        self._mm_index: int = 0
        self._mm_scroll: int = 0
        self._mm_loaded: bool = False          # 模块表是否已构建 (惰性, 首次打开才建)

    # ------------------------------------------------------------ 数据源
    def _load_main_menu(self, commands: Optional[Sequence[str]] = None) -> None:
        """从 main_menu 构建扁平列表 + 分组标题。失败时保持空表, 不抛异常。"""
        try:
            from . import main_menu as _mm
            modules = _mm.list_modules()
            # commands 缺省时用各模块登记全集 (与 main_menu.render 同口径)
            if not commands:
                commands = [c for m in modules for c in (m.get("commands") or [])]
            groups = _mm.group_commands(commands)
            titles = {m.get("id"): (m.get("name") or m.get("id")) for m in modules}
            icons = {m.get("id"): (m.get("icon") or "") for m in modules}
            order = [m.get("id") for m in modules]
            badge_key = getattr(_mm, "TUAN_ONLY_BADGE_KEY", "")
            badges = {m.get("id"): bool(m.get("tuan_only")) for m in modules}
        except Exception as exc:  # noqa: BLE001
            log.warning("MainMenuMixin._load_main_menu(): 模块表构建失败已降级: %s", exc)
            groups, order, titles, badges = {}, [], {}, {}
            badge_key = ""
        items: List[str] = []
        metas: List[str] = []
        sections: List[Tuple[int, str]] = []
        meta_getter = getattr(self, "_command_meta", None) or {}
        for mid in order:
            cmds = groups.get(str(mid or "")) or []
            if not cmds:
                continue
            title = titles.get(str(mid or "")) or str(mid)
            icon = icons.get(str(mid or "")) or ""
            head = f"{icon} {title}" if icon else title
            label = f"{head} 〔{badge_key}〕" if badges.get(mid) and badge_key else head
            sections.append((len(items), str(label)))
            for c in cmds:
                items.append(c)
                try:
                    metas.append(str(meta_getter.get(c) or ""))
                except Exception:  # noqa: BLE001
                    metas.append("")
        # 未归类命令兜底进末尾 (group_commands 已含 FALLBACK, 这里再防一层)
        self._mm_items = items
        self._mm_metas = metas
        self._mm_sections = sections
        self._mm_loaded = True

    # ------------------------------------------------------------ 开合
    def _menu_command_universe(self) -> Optional[List[str]]:
        """取权威 slash 命令全集; 取不到返回 None (交给 main_menu 自身兜底)。"""
        try:
            from ..cli.cmd_slash import SLASH_COMMAND_NAMES
            return list(SLASH_COMMAND_NAMES)
        except Exception as exc:  # noqa: BLE001
            log.debug("MainMenuMixin._menu_command_universe(): 回退模块登记全集: %s", exc)
            return None

    def open_main_menu(self) -> None:
        if not self._mm_loaded:
            self._load_main_menu(self._menu_command_universe())
        if not self._mm_items:
            return
        # 与 slash 面板互斥
        try:
            self._close_slash_menu()
        except Exception as exc:  # noqa: BLE001
            log.debug("open_main_menu: 关闭 slash 面板非致命: %s", exc)
        self._mm_open = True
        self._mm_index = 0
        self._mm_scroll = 0
        self._invalidate_now()

    def close_main_menu(self) -> None:
        if not self._mm_open:
            return
        self._mm_open = False
        self._mm_items = []
        self._mm_metas = []
        self._mm_sections = []
        self._mm_index = 0
        self._mm_scroll = 0
        self._invalidate_now()

    def toggle_main_menu(self) -> None:
        if self._mm_open:
            self.close_main_menu()
        else:
            self.open_main_menu()

    def _invalidate_now(self) -> None:
        app = getattr(self, "_app", None)
        if app is not None and getattr(app, "is_running", False):
            try:
                app.invalidate()
            except Exception as exc:  # noqa: BLE001
                log.debug("MainMenuMixin._invalidate_now(): 非致命: %s", exc)

    # ------------------------------------------------------------ 导航
    def _mm_move(self, delta: int) -> None:
        if not self._mm_open or not self._mm_items:
            return
        n = len(self._mm_items)
        self._mm_index = (self._mm_index + delta) % n
        if self._mm_index < self._mm_scroll:
            self._mm_scroll = self._mm_index
        elif self._mm_index >= self._mm_scroll + _MAX_VISIBLE:
            self._mm_scroll = self._mm_index - _MAX_VISIBLE + 1

    def _mm_jump_section(self, num: int) -> None:
        """数字 1-9 直达第 N 个模块的第一个命令。"""
        if not self._mm_open or not self._mm_sections:
            return
        idx = num - 1
        if 0 <= idx < len(self._mm_sections):
            self._mm_index = self._mm_sections[idx][0]
            self._mm_scroll = self._mm_index

    def _mm_accept(self) -> str:
        """返回要填入输入框的命令 (含前导 /); 空串表示未接受。"""
        if not self._mm_open or not self._mm_items:
            return ""
        cmd = self._mm_items[self._mm_index]
        self.close_main_menu()
        return cmd if cmd.startswith("/") else f"/{cmd}"

    # ------------------------------------------------------------ 渲染
    def _section_at(self, flat_idx: int) -> Optional[str]:
        hit = None
        for start, title in self._mm_sections:
            if start <= flat_idx:
                hit = title
            else:
                break
        return hit

    def _render_main_menu(self) -> Any:
        """与 _render_slash_menu 同构的行结构; 多插入模块分组标题行。"""
        items = self._mm_items
        if not self._mm_open or not items:
            return []
        try:
            width = int(self._term_width())
        except Exception:  # noqa: BLE001
            width = 80
        from .win_compat import menu_glyph
        sel_mark = menu_glyph("select")
        n = len(items)
        # 可见窗口 (预留分组标题行不额外计入 _MAX_VISIBLE 上限, 底部帮助行替代之)
        start = self._mm_scroll
        if self._mm_index >= start + _MAX_VISIBLE:
            start = self._mm_index - _MAX_VISIBLE + 1
        elif self._mm_index < start:
            start = self._mm_index
        end = min(start + _MAX_VISIBLE, n)
        rows: List[List[Tuple[str, str]]] = []
        last_section: Optional[str] = None
        for i in range(start, end):
            sec = self._section_at(i)
            if sec is not None and sec != last_section:
                rows.append([("class:slashhint", self._clip_dw(f"▸ {sec}", width))])
                last_section = sec
            cmd = items[i]
            sel = (i == self._mm_index)
            mark = f"{sel_mark} " if sel else "  "
            desc = ""
            if i < len(self._mm_metas):
                desc = self._mm_metas[i]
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
        hint = "? 帮助 — ↑↓ 选择 · Enter 填入 · 1-9 跳模块 · Esc 关闭"
        rows.append([("class:slashhint", self._clip_dw(hint, width))])
        if n > end:
            rows.append([("class:slashhint",
                          self._clip_dw(f"… 另有 {n - end} 条, / 面板可全量检索", width))])
        return rows


def _disp_width(text: str) -> int:
    try:
        from .render import _disp_width as _dw  # type: ignore
        return _dw(text)
    except Exception:  # noqa: BLE001
        return len(text)


__all__ = ["MainMenuMixin"]
