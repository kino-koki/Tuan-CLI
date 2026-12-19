"""统一主题 —— 忠实采用 Kimi Code CLI 的原版设计令牌 (无改动)。

本模块的色彩 / 符号 / spinner / diff 颜色对齐开源 Codex CLI 深色视觉语言
(chatgpt-blue 200 主强调), 供 REPL (Rich) 与 TUI 共用:
  * 主强调 UI_ACCENT = CHATGPT_BLUE_200 = #63A8F8 (选中/强调/标题/提示符)
  * 语义色 status_style: success=green / failure=red / attention=yellow
  * 用户消息前缀 › + 深底; 粒子风格 TUAN 徽记 (◆▢◆▢◆▢◆)

设计原则:
  * 唯一品牌色 primary=#63A8F8 用于标题/徽章/提示符;
  * 其余按角色取色 (text/roleUser/success/warning/error/shellMode …);
  * C         -> Rich 颜色名 (repl.py 用)
  * PT_STYLE  -> prompt_toolkit 样式表 (repl.py 用)
  * BRAND     -> 品牌元信息 (名称/标语/版本色), GUI/TUI 共用

注意: 产品名仍为「青小团」, TUI 视觉令牌 (颜色/符号/布局) 对齐 Codex CLI
设计语言, 已在 NOTICE 中完整署名。所有功能逻辑为独立自研实现。
"""

from __future__ import annotations

import os

import logging
log = logging.getLogger(__name__)

# ================================================================ 品牌元信息
# 产品身份保留青小团, TUI 视觉令牌采用官网「暖纸底·极细线·olive-ink」设计语言。
# 官网权威令牌来源: E:\官网\css\qingnai.css (:root)
#
# ─── 阶段 D (UX 双栈收敛): 主题 token 单一来源 ──────────────────────────────
# 品牌色在此**唯一**定义, 其余模块 (splash/mascot/kimi_modules/配色方案)
# 一律 import 这些 token, 不再各自硬编码 —— 将来主色变更只需改这一处。
BRAND_PRIMARY = "#5F6B43"   # olive-ink 主强调 (官网 :root --olive-ink) —— 唯一品牌色
BRAND_ACCENT = "#7A8F5C"    # moss 辅助强调 (官网 :root --moss)
BRAND_SECONDARY = "#B5C979" # lime 第三色(官网 :root --lime, 用于 plan/hunk 高亮)
BRAND_TEXT = "#2B2824"      # 暖墨正文 (官网 :root --ink)
BRAND_DIM = "#8A8478"       # 弱化文本 (官网 :root --faint)

# Codex CLI 深色视觉语言 (TUI 迁移目标): 主强调不再是 olive-ink, 而是 Codex 蓝。
# 单独定义 token, 供 tui/common.py import —— 维持「颜色只在一处定义」的单一来源,
# 官网 olive-ink 品牌色与 Codex TUI 色并存 (前者供 splash/mascot/repl, 后者供 TUI)。
BRAND_CODEX_BLUE = "#63A8F8"      # Codex CLI chatgpt-blue 200 (UI_ACCENT) 主强调
BRAND_CODEX_BLUE_DIM = "#7FB4F0"  # 次级强调: 亮蓝 (弱化/次级蓝, Codex accent 不加粗时)

BRAND = {
    "name": "青小团",
    "name_en": "Tuan-CLI",
    "tagline": "终端智能体 · 自主借鉴 · 安全可控",
    "primary": BRAND_PRIMARY,
    "accent": BRAND_ACCENT,
}

# Codex 主强调蓝 (唯一品牌色)
ACCENT_COLOR = BRAND_PRIMARY

# ---------------------------------------------------------------- Rich 颜色名 (官网「暖纸底·olive-ink」)
# 保留 repl.py 已用的键名 (accent/dim/box/primary/text/muted/err/ok/warn),
# 并对齐官网色系统(:root 变量)。
C = {
    "primary": BRAND_PRIMARY,       # olive-ink #5F6B43
    "accent": BRAND_ACCENT,          # moss #7A8F5C
    "text": BRAND_TEXT,              # 暖墨 #2B2824
    "textstrong": "#1A1815",         # 深墨 (官网 --ink-strong)
    "textdim": BRAND_DIM,            # faint #8A8478
    "textmuted": "#8A8478",          # faint
    "dim": BRAND_DIM,           # = textDim (repl.py 兼容别名)
    "muted": "#8A8478",         # = textMuted (repl.py 兼容别名)
    "border": "#ECE8E0",            # 官网 --line 极细线
    "borderfocus": "#C4914E",       # 官网 --warning
    "box": "#ECE8E0",           # 外框 (repl.py 用, = border)
    "ok": "#6C9B6C",               # 官网 --success
    "warn": "#C4914E",             # 官网 --warning
    "err": "#A84C4C",              # 官网 --error
    "roleuser": BRAND_PRIMARY,  # 用户消息前缀强调 = olive-ink
    "shellmode": BRAND_SECONDARY,  # lime #B5C979 (shell 高亮)
}

# ---------------------------------------------------------------- prompt_toolkit 样式 (官网 olive-ink)
# 仅标题/徽章/提示符用 primary olive, 其余无样式 (继承终端默认)。
PT_STYLE = {
    "status": "",
    "title": BRAND_PRIMARY,
    "panel": "",
    "log": "",
    "input": "",
    "bottom-toolbar": "",
    "badge": BRAND_PRIMARY,
    "badge-plan": BRAND_SECONDARY,
    "badge-yolo": "#C4914E",    # warn amber (官网 --warning)
    "prompt": BRAND_PRIMARY,
    "text-area.prompt": BRAND_PRIMARY,
    "context-ok": "",
    "context-warn": "",
    "context-err": "",
}


# prompt_toolkit 样式解析有继承机制 (completion-menu.completion 会回退到父类
# completion-menu), 空字符串 "" 不会重置属性, 必须显式重置全部属性。
_PT_RESET = "fg:default bg:default nobold noitalic nounderline noreverse noblink nohidden"


def blank_pt_style() -> dict:
    """生成覆盖 prompt_toolkit 全部默认样式的样式表。

    标题/徽章/提示符保留 Kimi 原版 primary 蓝, 其余全部显式重置为无样式
    (彻底无高亮)。prompt_toolkit 会合并自带默认样式 (补全菜单/滚动条/光标列等
    带颜色), 仅置空自定义键不够, 需把默认样式表的所有规则键也显式重置。
    """
    base = {k: _PT_RESET for k in PT_STYLE}
    for k in ("title", "badge", "badge-plan", "badge-yolo", "prompt", "text-area.prompt"):
        base[k] = BRAND_PRIMARY
    try:
        from prompt_toolkit.styles.defaults import default_ui_style
        for cls, _ in default_ui_style().style_rules:
            base.setdefault(cls, _PT_RESET)
    except Exception as exc:  # prompt_toolkit 不可用时退化为自定义键
        log.warning("blank_pt_style(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
    return base


# ---------------------------------------------------------------- 背景检测 (暗/亮)
def detect_background() -> str:
    """探测终端背景明暗, 返回 'dark' 或 'light'。

    优先读 COLORFGBG (形如 "15;0" 末位为默认背景色号, 0/1 黑=暗, 其余=亮),
    其次 WT_SESSION / VSCODE / 256color 等环境暗示, 默认 'dark'。
    """
    fg_bg = os.environ.get("COLORFGBG", "")
    if fg_bg:
        parts = fg_bg.split(";")
        if parts:
            last = parts[-1].strip()
            if last.isdigit():
                # 0=black, 1=red(暗), 15=white(亮); 末位 >=8 多为亮背景
                return "light" if int(last) >= 8 else "dark"
    for key in ("WT_SESSION", "VSCODE_PID", "TERM_PROGRAM"):
        if os.environ.get(key):
            return "dark"
    term = os.environ.get("TERM", "")
    if "256color" in term or "truecolor" in term or "xterm" in term:
        return "dark"
    return "dark"


# ---------------------------------------------------------------- Kimi 原版符号 (src/tui/constant/symbols.ts)
STATUS_BULLET = "● "          # 助手/状态消息前缀 (U+25CF, 避免 emoji 回退)
USER_MESSAGE_BULLET = "✨ "   # 用户消息前缀
SUCCESS_MARK = "✓ "           # 成功
FAILURE_MARK = "✗ "           # 失败
ABORTED_MARK = "⊘"            # 中止
SELECT_POINTER = "❯"          # 列表当前行指针
CURRENT_MARK = "← current"    # 当前列表值后缀

# Kimi 输入提示符 (normal '>' / bash '!')
PROMPT_AGENT = "> "
PROMPT_PLAN = "📋 > "
PROMPT_SHELL = "! "

# ---------------------------------------------------------------- Spinner (src/tui/constant/rendering.ts)
MOON_SPINNER_FRAMES = ["🌑", "🌒", "🌓", "🌔", "🌕", "🌖", "🌗", "🌘"]
MOON_SPINNER_INTERVAL_MS = 120
BRAILLE_SPINNER_FRAMES = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]
BRAILLE_SPINNER_INTERVAL_MS = 80

# ---------------------------------------------------------------- 吉祥物状态图标 (与 Kimi 状态语义对齐)
MASCOT_ICONS = {
    "idle": "◦",
    "thinking": "◍",
    "working": "●",
    "alert": "⚠",
    "done": "✓",
}


def context_bar(pct: float, bar_len: int = 20) -> str:
    """按百分比生成 █░ 占用条 (0-100 钳制)。"""
    pct = max(0.0, min(100.0, float(pct)))
    filled = int(round(pct / 100.0 * bar_len))
    return "█" * filled + "░" * (bar_len - filled)


def context_style(pct: float) -> str:
    """占用百分比对应的语义级: 高占用变红。返回 ok/warn/err。

    repl 直接用 C[level]; fullscreen 拼成 "context-{level}" 对应 PT_STYLE 类。
    """
    if pct >= 80:
        return "err"
    if pct >= 50:
        return "warn"
    return "ok"


# ---------------------------------------------------------------- Diff 颜色 (官网 olive-ink 语言)
# diff 用全球共识: 新增=绿, 删除=红。取官网 success/error 色系。
DIFF_ADDED = "#6C9B6C"          # + 新增行 (官网 --success)
DIFF_REMOVED = "#A84C4C"        # - 删除行 (官网 --error)
DIFF_ADDED_STRONG = "#7FAE7F"   # 新增行 (高亮/选中) (success lighten)
DIFF_REMOVED_STRONG = "#BD6262" # 删除行 (高亮/选中) (error lighten)
DIFF_GUTTER = "#8A8478"         # 行号槽 (官网 --faint)
DIFF_META = "#8A8478"           # @@ hunk 元信息 (faint)
DIFF_CONTEXT = "#8A8478"        # 上下文行 (textDim)
DIFF_HEADER = BRAND_PRIMARY    # diff 头 (olive-ink primary)
DIFF_HUNK = BRAND_SECONDARY     # @@ hunk 标记 (lime #B5C979)


# ================================================================ 主题 / 配色切换 (Claude Code 对齐)
# Tuan-CLI 提供 dark / light 主题与 brand / blue / green 配色方案，供 /theme、/color 切换。
# 默认与 Kimi Code 原版 dark + brand 一致，保持零回归。

CURRENT_THEME = "dark"
CURRENT_COLOR = "brand"

# 主题变体：官网色本身为浅纸底，"dark" 映射 C(olive-ink 深色)，
# "light" 映射官网浅色变量 (:root --paper / --ink / --line)。
_THEMES = {
    "dark": {},
    "light": {
        "primary": "#5F6B43",       # olive-ink
        "accent": "#7A8F5C",        # moss
        "text": "#2B2824",           # ink
        "textstrong": "#1A1815",     # ink-strong
        "textdim": "#8A8478",        # faint
        "textmuted": "#8A8478",      # faint
        "dim": "#8A8478",
        "muted": "#8A8478",
        "border": "#ECE8E0",         # line
        "borderfocus": "#C4914E",    # warning
        "box": "#ECE8E0",
        "ok": "#6C9B6C",             # success
        "warn": "#C4914E",           # warning
        "err": "#A84C4C",            # error
        "roleuser": "#5F6B43",
        "shellmode": "#B5C979",      # lime
    },
}

# 配色方案：覆盖 primary/accent 主色 (官网 olive-ink 系)
_COLORS = {
    "brand": {},
    "blue": {"primary": BRAND_PRIMARY, "accent": BRAND_SECONDARY},
    "green": {"primary": "#6C9B6C", "accent": BRAND_SECONDARY},   # success green
}


def _current_c() -> dict:
    """合成当前生效的颜色表（主题叠加配色）。"""
    merged = dict(C)
    merged.update(_THEMES.get(CURRENT_THEME, {}))
    merged.update(_COLORS.get(CURRENT_COLOR, {}))
    return merged


def set_theme(name: str) -> None:
    """切换主题，就地更新模块级 C 颜色表（repl/fullscreen 下次渲染生效）。"""
    global CURRENT_THEME
    if name not in _THEMES:
        raise ValueError(f"未知主题: {name}")
    CURRENT_THEME = name
    merged = _current_c()
    C.clear()
    C.update(merged)


def set_color(name: str) -> None:
    """切换配色方案，就地更新模块级 C 颜色表。"""
    global CURRENT_COLOR
    if name not in _COLORS:
        raise ValueError(f"未知配色: {name}")
    CURRENT_COLOR = name
    merged = _current_c()
    C.clear()
    C.update(merged)
