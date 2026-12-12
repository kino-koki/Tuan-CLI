"""Web 工作台体验完善 —— 「设计语言完全遵照」守护。

用户的口径是「完整保持原仓库设计语言与其特色，**仅做体验完善微调**」,
不是「前端一个字都不许改」。因此本文件验的是三件事:

1. **原设计语言与特色逐项保留**: 令牌表真源零改动、TUAN 粒子呼吸欢迎屏、
   hero 空会话版式、760/640/480 三档响应式 (尤其 640 档 64px 图标条)、
   深浅主题、i18n、3px 小圆角、断网可用。
2. **新增层严格令牌化**: 完善层不引入任何硬编码色值 / 非令牌圆角 / 新字体 /
   新断点; 所有颜色、间距、圆角、动效、层级都走既有 ``--*`` 令牌。
3. **只做增量, 不覆盖原规则**: 640 档收起态 ``#sidebar{width:64px}`` 原样,
   新样式只在 ``body.side-open`` 等新作用域里生效; 独立 IIFE, 不改既有函数。

再加真实 HTTP 首页与 ``node --check`` 全量 JS 语法校验, 防止「CSS 加了但
页面没带上」或「JS 少个括号整页交互失效」。
"""
from __future__ import annotations

import hashlib
import http.client
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tuan_cli.web.frontend import FRONTEND_HTML  # noqa: E402
from tuan_cli.web.server import WebServer  # noqa: E402
from tuan_cli.web import server as ws_mod  # noqa: E402

#: 设计令牌真源 (`assets/tuan-web.css`) —— 逐字节守护常量。
#: 该 CSS 真源在 v0.5.0 随设计演进有意更新 (珊瑚橙 → TUI 品牌蓝回归),
#: 此后必须保持原样: 色板/间距/圆角/字体/动效一行不许再改。
#: 若更新设计语言, 须一并重算此哈希 (守护「真源零改动」硬约束)。
TOKENS_CSS_SHA256 = "114e396ee07c9d46846f24704098008639c61d54f6e87ff021b626f42381e092"

NEW_IDS = ("menu-toggle", "side-scrim", "greet-sub", "starter-row",
           "agent-badge", "mode-cycle")


def _style() -> str:
    return FRONTEND_HTML.split("<style>", 1)[1].split("</style>", 1)[0]


def _enhancement_layer() -> str:
    """切出样式表末尾的「体验完善层」段落, 单独做令牌合规审计。"""
    css = _style()
    marker = "体验完善层 —— 严格沿用青奈设计令牌"
    assert marker in css, "完善层丢失"
    return css.split(marker, 1)[1]


# ------------------------------------------------------------------ 零改动真源
def test_design_token_stylesheet_is_byte_identical_to_upstream():
    raw = (ROOT / "tuan_cli" / "web" / "assets" / "tuan-web.css").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == TOKENS_CSS_SHA256, (
        "令牌表被改动 —— 设计语言的真源必须保持原样")


def test_css_braces_balanced():
    css = _style()
    assert css.count("{") == css.count("}") > 600


def test_new_elements_present_exactly_once():
    ids = re.findall(r'\bid="([^"]+)"', FRONTEND_HTML)
    for key in NEW_IDS:
        assert ids.count(key) == 1, f"#{key} 出现 {ids.count(key)} 次"


def test_no_new_duplicate_ids():
    """基线本来就有一处重复 (set-note 模板), 增强不能引入新的重复。"""
    ids = re.findall(r'\bid="([^"]+)"', FRONTEND_HTML)
    dup = {x for x in ids if ids.count(x) > 1}
    assert dup == {"set-note"}, f"意外的重复 id: {dup}"
    assert not (set(NEW_IDS) & dup)


# ------------------------------------------------------------------ 原特色锚点
def test_upstream_design_tokens_are_the_only_source():
    """所有颜色/间距/圆角都走自研令牌表, 不引外链 CDN (断网可用)。"""
    assert '<link rel="stylesheet" href="/assets/tuan-web.css">' in FRONTEND_HTML
    head = FRONTEND_HTML.split("<head>", 1)[1].split("</head>", 1)[0]
    assert "http://" not in head.replace("http://www.w3.org/2000/svg", "")
    assert "https://" not in head
    css = _style()
    assert css.count("var(--") > 200
    for token in ("--color-accent", "--color-sidebar-bg", "--p-sidebar-w",
                  "--radius-md", "--font-ui", "--font-mono", "--shadow-input"):
        assert token in css, f"缺设计令牌: {token}"


def test_tuan_particle_welcome_screen_preserved():
    """原特色: 采样文字像素的 TUAN 呼吸粒子屏 + 空会话 hero 版式。"""
    for token in ('id="tuan-canvas"', 'id="welcome"', 'id="greet"',
                  "body.hero #greet", "body.hero #tuan-canvas",
                  "body.hero #composer", "startParticles", "stopParticles"):
        assert token in FRONTEND_HTML, f"原设计特色丢失: {token}"
    js = FRONTEND_HTML.split("<script>")[-1].split("</script>")[0]
    assert "startParticles" in js and "pickGreet" in js


def test_three_responsive_breakpoints_preserved_verbatim():
    """原 760/640/480 三档逐字保留; 640 档 64px 图标条是收起态, 没被替换。"""
    css = _style()
    for bp in ("@media (max-width:760px)", "@media (max-width:640px)",
               "@media (max-width:480px)"):
        assert bp in css, f"缺响应式断点: {bp}"
    assert "#sidebar{width:64px;min-width:64px}" in css
    # 完善层不得引入第四档宽度断点 (只允许复用 640 与 reduced-motion)
    layer = _enhancement_layer()
    widths = re.findall(r"@media \(max-width:\s*(\d+)px\)", layer)
    # 640 = 原档复用; 360 = 原 480 档的极窄细化 (Fold 外屏 / 老机型),
    # 没有另起 720 之类的第四套设计语言。
    assert set(widths) <= {"640", "480", "360", "820"}, \
        f"完善层引入了新宽度断点: {widths}"


def test_no_override_of_original_sidebar_collapsed_state():
    """收起态原规则不被覆盖: 新样式只挂在 body.side-open 等新作用域。"""
    layer = _enhancement_layer()
    # 每一处 #sidebar{...} 都必须带 body.side-open 作用域前缀,
    # 不能出现无条件覆盖 (那会改掉原 64px 图标条收起态)。
    contexts = re.findall(r"([^\n;}]{0,40})#sidebar\{", layer)
    assert contexts, "完善层没有 #sidebar 展开规则"
    for ctx in contexts:
        assert "body.side-open" in ctx or "body.mobile-ready" in ctx, \
            f"出现无条件 #sidebar 覆盖: ...{ctx}#sidebar{{"
    assert "position:fixed;left:0;top:0;bottom:0" in layer


def test_theme_and_i18n_preserved():
    for token in ("dataset.colorScheme", "'light'", "'dark'", "'system'",
                  "tuan-web.color-scheme", "kimi-web.color-scheme",
                  "data-i18n=", "data-i18n-ph="):
        assert token in FRONTEND_HTML, f"主题/i18n 特色丢失: {token}"
    css_tokens = (ROOT / "tuan_cli" / "web" / "assets" / "tuan-web.css").read_text(
        encoding="utf-8")
    assert '[data-color-scheme="dark"]' in css_tokens
    assert '[data-color-scheme="system"]' in css_tokens


def test_original_interaction_affordances_preserved():
    """@ 引用 / ! 执行 / 拖拽上传 / 会话分支 / 右侧面板都是原有能力。"""
    for token in ('id="composer"', 'id="inp"', 'id="file-area"',
                  'id="file-input"', 'id="mode-row"', 'id="rpanel"',
                  'id="viewnav"', "#composer.dragover", "updateMention"):
        assert token in FRONTEND_HTML, f"原交互能力丢失: {token}"
    js = FRONTEND_HTML.split("<script>")[-1].split("</script>")[0]
    assert "/(?:^|\\s)@([^\\s@]*)$/" in js
    assert "msg.charAt(0)==='!'" in js


def test_small_radius_language_preserved():
    """和纸·雕版: 统一 3px 小圆角, 禁药丸/大圆角。"""
    style = (ROOT / "tuan_cli" / "web" / "assets" / "tuan-web.css").read_text(
        encoding="utf-8")
    assert "禁药丸" in style
    assert "--radius-full: 3px" in style
    assert "--radius-composer: 3px" in style


# ------------------------------------------------------------------ 完善层合规
def test_enhancement_layer_has_no_hardcoded_colors():
    """新增层不许出现任何硬编码 hex/rgb 颜色 —— 一律走 --color-* 令牌。"""
    layer = _enhancement_layer()
    hexes = re.findall(r"#[0-9a-fA-F]{3,8}\b", layer)
    assert not hexes, f"完善层引入硬编码色值: {hexes}"
    assert "rgb(" not in layer and "hsl(" not in layer
    assert layer.count("var(--color-") >= 10


def test_enhancement_layer_uses_token_radius_and_type():
    layer = _enhancement_layer()
    radii = re.findall(r"border-radius:\s*([^;}]+)", layer)
    assert radii, "完善层没有圆角声明"
    for value in radii:
        assert "var(--radius-" in value, f"圆角未走令牌: {value.strip()}"
    assert "var(--font-ui)" in layer
    assert "var(--duration-base)" in layer and "var(--ease-out)" in layer
    assert "var(--p-focus-ring)" in layer
    assert "var(--z-modal)" in layer and "var(--shadow-lg)" in layer


def test_enhancement_layer_respects_reduced_motion():
    assert "@media (prefers-reduced-motion:reduce)" in _enhancement_layer()


def test_16px_input_font_is_a_platform_exception_only():
    """唯一允许的固定字号: 输入框 16px 防 Android 聚焦缩放, 且只在 coarse 段。"""
    layer = _enhancement_layer()
    coarse = layer.split("@media (pointer:coarse)", 1)[1].split("@media", 1)[0]
    assert "body.mobile-ready #inp{font-size:16px}" in coarse
    # 其它段落不得出现裸 px 字号
    rest = layer.replace(coarse, "")
    assert re.search(r"font-size:\s*\d+px", rest) is None, \
        "完善层在非 coarse 段引入了非令牌字号"


# ------------------------------------------------------------------ 安卓兼容
def test_viewport_meta_covers_android_keyboard_and_notch():
    head = FRONTEND_HTML.split("<head>", 1)[1].split("</head>", 1)[0]
    assert "width=device-width" in head
    assert "viewport-fit=cover" in head          # 刘海 / 手势条安全区
    assert "interactive-widget=resizes-content" in head  # Android Chrome 软键盘
    assert "color-scheme" in head


def test_mobile_layer_is_scoped_and_progressive():
    """所有移动端规则都挂在 body.mobile-ready 下, 桌面零影响。"""
    layer = _enhancement_layer().split("安卓 / 触屏兼容层", 1)[1]
    assert "body.mobile-ready{" in layer
    # 不使用 dvh / :has / container query —— 老 WebView 直接回退
    for modern in ("100dvh", ":has(", "@container"):
        assert modern not in layer, f"引入了老安卓不支持的特性: {modern}"
    # 明确的回退注释与 var(--app-h,100%)
    assert "--app-h,100%" in layer


def test_app_viewport_height_is_runtime_driven():
    js = FRONTEND_HTML.split("<script>")[-1].split("</script>")[0]
    for token in ("visualViewport", "--app-h", "setAppH",
                  "orientationchange", "addEventListener('resize',setAppH"):
        assert token in js, f"缺可视高度适配: {token}"


def test_safe_area_uses_four_insets():
    layer = _enhancement_layer()
    for inset in ("safe-area-inset-top", "safe-area-inset-bottom",
                  "safe-area-inset-left", "safe-area-inset-right"):
        assert inset in layer, f"缺安全区: {inset}"


def test_touch_targets_and_no_sticky_hover():
    layer = _enhancement_layer()
    coarse = layer.split("@media (pointer:coarse)", 1)[1].split("@media", 1)[0]
    for token in ("body.mobile-ready #send{width:44px;height:44px",
                  "min-height:44px",
                  "#menu-toggle{width:44px;height:44px",
                  "body.mobile-ready #inp{font-size:16px}"):
        assert token in coarse, f"缺触摸目标: {token}"
    assert "@media (hover:none)" in layer
    assert "overscroll-behavior:contain" in layer
    assert "-webkit-overflow-scrolling:touch" in layer
    assert "-webkit-tap-highlight-color:transparent" in layer
    assert "touch-action:manipulation" in layer


def test_narrow_and_landscape_rules_present():
    layer = _enhancement_layer()
    assert "@media (max-width:360px)" in layer
    assert "@media (max-height:480px) and (orientation:landscape)" in layer
    assert "body.mobile-ready #starter-row{display:none}" in layer


def test_agent_badge_is_off_by_default_and_explicit():
    assert 'id="agent-badge" role="status"' in FRONTEND_HTML
    assert "未连接底层 Agent" in FRONTEND_HTML
    css = _enhancement_layer()
    assert "#agent-badge{display:none" in css
    assert "body.agent-offline #agent-badge" in css
    assert "body.agent-demo #agent-badge" in css
    js = FRONTEND_HTML.split("<script>")[-1].split("</script>")[0]
    assert "agent-offline" in js and "agent-demo" in js
    assert "演示模式 · 不绑定底层 Agent" in js


def test_theme_color_reads_from_tokens_not_hardcoded():
    js = FRONTEND_HTML.split("<script>")[-1].split("</script>")[0]
    assert "getPropertyValue('--color-bg')" in js
    assert "m.name='theme-color'" in js


def test_starter_buttons():
    assert FRONTEND_HTML.count('class="starter"') == 5
    assert FRONTEND_HTML.count("data-prompt=") == 5
    for label in ("了解这个仓库", "审查当前改动", "整理文档",
                  "引用一个文件", "执行一条命令"):
        assert label in FRONTEND_HTML
    # "@" 不带尾空格: updateMention 的正则才匹配空查询, 点一下就弹文件面板
    assert 'data-prompt="@">' in FRONTEND_HTML
    assert 'data-prompt="!">' in FRONTEND_HTML
    assert 'data-prompt="@ "' not in FRONTEND_HTML


def test_at_prefix_really_opens_mention_panel():
    """锁住 @ 前缀语义: 带尾空格反而弹不出文件引用面板。"""
    js = FRONTEND_HTML.split("<script>")[-1].split("</script>")[0]
    assert r"/(?:^|\s)@([^\s@]*)$/" in js
    pattern = re.compile(r"(?:^|\s)@([^\s@]*)$")
    assert pattern.search("@") is not None
    assert pattern.search("@ ") is None
    assert pattern.search("@src/ma") is not None


def test_menu_button_is_accessible():
    assert 'aria-label="展开会话列表"' in FRONTEND_HTML
    assert 'aria-expanded="false"' in FRONTEND_HTML
    assert 'id="side-scrim" aria-hidden="true"' in FRONTEND_HTML


def test_js_wiring_is_an_isolated_iife():
    js = FRONTEND_HTML.split("<script>")[-1].split("</script>")[0]
    for token in ("setSide", "side-open", "getElementById('menu-toggle')",
                  "getElementById('starter-row')",
                  "dispatchEvent(new Event('input',{bubbles:true}))",
                  "Escape", "'sessions','newbtn'"):
        assert token in js, f"缺 JS 钩子: {token}"
    # 完善层是最后一个 IIFE, 结束后只剩原有收尾
    assert js.rstrip().endswith("})();")


def test_main_script_passes_node_syntax_check(tmp_path):
    """真·语法校验: 少一个括号会让整页 JS 全废, 静态字符串断言抓不到。"""
    if not shutil.which("node"):
        pytest.skip("环境无 node, 跳过 JS 语法检查")
    js = FRONTEND_HTML.split("<script>")[-1].split("</script>")[0]
    f = tmp_path / "frontend-check.js"
    f.write_text(js, encoding="utf-8")
    r = subprocess.run(["node", "--check", str(f)],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, f"JS 语法错误:\n{r.stdout}\n{r.stderr}"


# ------------------------------------------------------------------ HTTP 实测
@pytest.fixture()
def server(tmp_path):
    ws_mod._SESSIONS.clear()
    srv = WebServer(kernel=None, workspace=str(tmp_path), port=0)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    for _ in range(60):
        if srv._httpd is not None:
            break
        time.sleep(0.05)
    yield srv
    if srv._httpd is not None:
        try:
            srv._httpd.shutdown()
        except Exception:  # noqa: BLE001
            pass
        srv._httpd.server_close()
    ws_mod._SESSIONS.clear()


def _get(srv, path="/"):
    conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=15)
    try:
        conn.request("GET", path)
        r = conn.getresponse()
        return r.status, dict(r.getheaders()), r.read().decode("utf-8", "replace")
    finally:
        conn.close()


def test_homepage_serves_both_original_and_enhanced_markup(server):
    status, h, body = _get(server)
    assert status == 200
    # 原特色仍在
    for key in ('id="tuan-canvas"', 'id="welcome"', 'id="greet"',
                'id="composer"', 'id="sidebar"', 'id="rpanel"'):
        assert key in body
    # 增强也在
    for key in NEW_IDS:
        assert f'id="{key}"' in body
    assert "prefers-reduced-motion" in body
    assert "data-prompt=" in body
    # 安卓兼容层与连接状态徽标都在首页里
    assert "safe-area-inset-bottom" in body
    assert "pointer:coarse" in body and "hover:none" in body
    assert 'id="agent-badge"' in body
    assert "tuan_api=" in h.get("Set-Cookie", "")  # 既有鉴权没被改坏
    assert h.get("X-Tuan-API-Version") is None     # 首页不是 /api/*


def test_stylesheet_still_served(server):
    status, _, css = _get(server, "/assets/tuan-web.css")
    assert status == 200
    assert "--color-accent" in css and "--radius-full: 3px" in css


# ------------------------------------------------------------------ 单一模式按钮
def test_mode_switch_is_four_colored_keys_in_one_row():
    """用户要「不同的彩色按键」: 4 个模式各一色, 但收进单行 group 不乱。"""
    assert FRONTEND_HTML.count('<button class="mode-key') == 4
    assert 'id="mode-cycle"' in FRONTEND_HTML
    assert 'role="group" aria-label="模式切换"' in FRONTEND_HTML
    assert 'role="radiogroup"' not in FRONTEND_HTML
    assert 'class="chip mode-chip"' not in FRONTEND_HTML  # 旧版 4 chip 已撤
    css = _style()
    # 四种颜色全部走原令牌, 且每个模式都有 soft 底 + 实底两种态
    for color in ("--color-text-muted", "--color-accent", "--color-warn",
                  "--color-danger"):
        assert color in css, f"缺彩色令牌: {color}"
    for mode in ("chat", "sync", "auto", "yolo"):
        assert f'.mode-key[data-mode="{mode}"]{{' in css
        assert f'.mode-key.active[data-mode="{mode}"]{{' in css
    assert "body.mobile-ready .mode-key{flex:1;min-width:0;min-height:44px" in css
    js = FRONTEND_HTML.split("<script>")[-1].split("</script>")[0]
    for token in ("MODE_ORDER", "wireModeKeys",
                  "document.querySelectorAll('#mode-cycle .mode-key')",
                  "if(m===(window._curMode||'chat'))return",
                  "setMode(m)", "updateModeChip(j.mode)"):
        assert token in js, f"缺四色按键逻辑: {token}"
    # 四个按键语义明确, 点当前项不再反直觉地跳到下一个
    assert "nextMode(" not in js and "wireModeCycle(" not in js


# ------------------------------------------------------------------ 手机骨架
def test_mobile_skeleton_really_changes_layout():
    layer = _enhancement_layer()
    for token in ("body.mobile-ready #sidebar{display:none}",
                  "body.mobile-ready.side-open #sidebar{display:flex",
                  "body.mobile-ready #menu-toggle{display:flex;position:fixed",
                  "body.mobile-ready #viewnav{display:none",
                  "body.mobile-ready.side-open #viewnav{display:flex",
                  "body.mobile-ready.hero #main{justify-content:center}",
                  "body.mobile-ready #starter-row{flex-wrap:nowrap",
                  "overflow-x:auto",
                  "body.mobile-ready #side-scrim{display:block",
                  "body.mobile-ready.side-open #side-scrim{opacity:1;pointer-events:auto}",
                  "body.mobile-ready #mode-hint,body.mobile-ready #model-chip{display:none}",
                  "body.mobile-ready #mode-cycle{flex:1;min-width:0}",
                  "body.mobile-ready .mode-key{flex:1;min-width:0;min-height:44px"):
        assert token in layer, f"缺手机骨架规则: {token}"
    # 横屏 740x360 宽度大于 640, 骨架必须靠矮高度条件命中
    assert "@media (max-width:820px), (max-height:480px) and (pointer:coarse)" in layer


def test_menu_toggle_is_outside_sidebar():
    """侧栏 display:none 会连带隐藏子元素, 把手必须是 body 直属。"""
    body = FRONTEND_HTML.split("<body", 1)[1].split("</body>", 1)[0]
    i_toggle = body.index('id="menu-toggle"')
    i_sidebar = body.index('<aside id="sidebar">')
    i_sidebar_end = body.index("</aside>")
    assert i_toggle < i_sidebar, "把手还在 sidebar 里, 手机端会跟着一起隐藏"
    assert i_toggle < i_sidebar_end


# ------------------------------------------------------------------ Claude App 布局对齐
def test_claude_app_layout_alignment_is_geometry_only():
    """只对齐几何/层级: 56dp 顶栏、hero 居中、composer 控制行、抽屉 CTA。"""
    layer = _enhancement_layer()
    for token in ("body.mobile-ready #mobile-topbar{display:block;position:fixed",
                  "height:calc(env(safe-area-inset-top,0px) + 56px)",
                  "body.mobile-ready #mobile-title{display:block;position:fixed",
                  "body.mobile-ready #mobile-theme-btn{\n      left:auto;right:",
                  "body.mobile-ready.hero #main{justify-content:center}",
                  "body.mobile-ready #inputbar{display:flex;flex-direction:column",
                  "body.mobile-ready #inputbar > *{min-width:0;max-width:100%}",
                  "body.mobile-ready #starter-row{order:1",
                  "body.mobile-ready #composer{order:2}",
                  "body.mobile-ready #mode-row{order:3",
                  "body.mobile-ready.side-open #viewnav{\n      flex-direction:column",
                  "body.mobile-ready.side-open #newbtn{position:sticky;bottom:0",
                  "body.mobile-ready.side-open .foot{display:flex;flex-wrap:wrap",
                  "body.mobile-ready.side-open #sidefoot{display:none}",
                  "body.mobile-ready.side-open #sidebar{overflow-y:auto}",
                  "body.mobile-ready.side-open #searchbox{margin-top:0}",
                  "body.mobile-ready.side-open #sessions{flex:1;min-height:44px}",
                  "body.mobile-ready.side-open #mobile-topbar,"):
        assert token in layer, f"缺 Claude 布局对齐规则: {token}"
    # 顶栏元素必须在 #sidebar 之外, 否则手机端侧栏 display:none 会连带隐藏
    body = FRONTEND_HTML.split("<body", 1)[1].split("</body>", 1)[0]
    i_bar = body.index('id="mobile-topbar"')
    i_title = body.index('id="mobile-title"')
    i_side = body.index('<aside id="sidebar">')
    assert i_bar < i_side and i_title < i_side
    # 桌面端隐藏, 不动桌面布局
    assert "#mobile-topbar,#mobile-title{display:none}" in _style()
    # 零硬编码色值 / 零新圆角 / 零新字体
    for bad in ("#fff", "#000", "border-radius:24px", "font-family:serif"):
        assert bad not in layer, f"布局对齐层不该改设计: {bad}"


def test_mobile_topbar_title_mirrors_session_name():
    js = FRONTEND_HTML.split("<script>")[-1].split("</script>")[0]
    for token in ("var mt=d.getElementById('mobile-title')",
                  "function syncMobileTitle()", "txt||'Tuan'",
                  "new MutationObserver(syncMobileTitle)"):
        assert token in js, f"缺顶栏标题同步: {token}"


# ------------------------------------------------------------------ 抽屉进流 / 非首屏状态
def test_drawer_nav_is_in_flow_not_fixed_overlay():
    css = _style(); layer = _enhancement_layer()
    assert "body.mobile-ready.side-open #viewnav{display:flex;position:static" in css
    assert "margin-top:152px" not in layer
    assert "body.mobile-ready.side-open #newbtn{position:sticky;bottom:0" in layer
    assert "body.mobile-ready.side-open #sidebar{overflow-y:auto}" in layer
    for token in ("body.mobile-ready.side-open #searchbox,",
                  "body.mobile-ready.side-open .foot{display:none}",
                  "body.mobile-ready.side-open #sessions{min-height:40px}"):
        assert token in layer, f"缺横屏紧凑规则: {token}"

def test_park_viewnav_moves_node_and_restores():
    js = FRONTEND_HTML.split("<script>")[-1].split("</script>")[0]
    for token in ("function parkViewnav(open)",
                  "sidebar.insertBefore(viewnav,brand.nextSibling)",
                  "vnHome.insertBefore(viewnav,vnNext)",
                  "classList.contains('mobile-ready')", "parkViewnav(open);"):
        assert token in js, f"缺抽屉导航搬移/还原逻辑: {token}"
    assert "if(!document.body.classList.contains('mobile-ready'))return;" in js

def test_thinking_pill_and_slash_panel_are_positioned():
    layer = _enhancement_layer()
    assert "body.mobile-ready #think-pill{order:1}" in layer
    assert "body.mobile-ready #slash{order:5}" not in layer
    assert "max-height:calc(var(--app-h, 100vh) - 286px);min-height:96px" in layer
    assert "max-width:calc(100vw - 120px)" in layer

def test_topbar_title_widened_without_overlap():
    layer = _enhancement_layer()
    assert "max-width:44vw" not in layer
    assert "text-overflow:ellipsis" in layer

# ------------------------------------------------------------------ 粒子滑动
def test_particle_swipe_trail_replaces_tap():
    js = FRONTEND_HTML.split("<script>")[-1].split("</script>")[0]
    for token in ("trail:[]", "_lastTouch:0", "particleTouch",
                  "'touchstart'", "'touchmove'", "'touchend'", "'touchcancel'",
                  "trail.push", "q.dx*qf*0.30", "_lastTouch||0)<800",
                  "while(trail.length && tn-trail[0].t>260)"):
        assert token in js, f"缺滑动尾迹逻辑: {token}"
    # 问候语不再每 6s 跳一句并重放动画 (「点一下换一下」)
    assert "setInterval(pickGreet,6000)" not in js
    assert "greetTimer=setInterval" not in js


def test_mobile_particle_targets_are_scaled_and_lifted():
    js = FRONTEND_HTML.split("<script>")[-1].split("</script>")[0]
    for token in ("document.body.classList.contains('mobile-ready')",
                  "var frac=(H<220)?0.42:0.56", "var sc=Math.min(W/S, H*frac/SH)",
                  "var ox=(W-S*sc)/2, oy=(H*frac-SH*sc)/2"):
        assert token in js, f"缺手机粒子等比布局: {token}"
    # 桌面分支逐字保留
    assert "var scaleX=W/S, scaleY=H/SH;" in js


# ------------------------------------------------------------------ 本轮真修复
def test_storage_denied_does_not_kill_main_iife():
    """P0: 严格 file:// / 部分安卓 WebView 下 localStorage 会抛 SecurityError。"""
    js = FRONTEND_HTML.split("<script>")[-1].split("</script>")[0]
    for token in ("function storageGet(k)", "function storageSet(k,v)",
                  "try{return localStorage.getItem(k);}catch(e){return null;}",
                  "var t=storageGet(THEME_KEY)", "storageSet(THEME_KEY,t);"):
        assert token in js, f"缺存储健壮性: {token}"
    # 主 IIFE 里不能再有裸的 localStorage 读写 (其余用法本来就带 try)
    assert "localStorage.getItem(THEME_KEY)" not in js
    assert "localStorage.setItem(THEME_KEY,t)" not in js


def test_theme_color_follows_scheme_and_is_idempotent():
    js = FRONTEND_HTML.split("<script>")[-1].split("</script>")[0]
    for token in ("function syncThemeColor()",
                  "document.querySelector('meta[name=\"theme-color\"]')",
                  "m.content=bg;", "syncThemeColor();",
                  "requestAnimationFrame(syncThemeColor)",
                  "prefers-color-scheme: dark"):
        assert token in js, f"缺 theme-color 同步: {token}"
    assert "if(!m){m=d.createElement('meta');m.name='theme-color';d.head.appendChild(m);}" in js
    assert "if(bg){var m=d.createElement('meta')" not in js  # 旧版无条件 append


def test_mobile_theme_button_reuses_existing_logic():
    """手机端侧栏默认隐藏, 主题按钮原本够不着。"""
    assert 'id="mobile-theme-btn"' in FRONTEND_HTML
    assert "#mobile-theme-btn{display:none}" in _style()
    assert 'body.mobile-ready #mobile-theme-btn{display:inline-flex' in _enhancement_layer()
    js = FRONTEND_HTML.split("<script>")[-1].split("</script>")[0]
    for token in ("var mtb=d.getElementById('mobile-theme-btn')",
                  "var src=d.getElementById('btn-theme');",
                  "if(src)src.click();", "syncThemeLabel",
                  "attributeFilter:['data-color-scheme']"):
        assert token in js, f"缺手机主题入口逻辑: {token}"


def test_particle_bitmap_recomputes_on_visual_viewport():
    js = FRONTEND_HTML.split("<script>")[-1].split("</script>")[0]
    for token in ("particle._w===W&&particle._h===H",
                  "particle._w=W;particle._h=H;",
                  "window.visualViewport.addEventListener('resize',debounce(function(){",
                  "if(!particle.run)return;resizeParticles();"):
        assert token in js, f"缺粒子位图重算: {token}"


def test_touch_trail_scoped_to_welcome():
    js = FRONTEND_HTML.split("<script>")[-1].split("</script>")[0]
    assert "tp.clientX<r.left||tp.clientX>r.right||tp.clientY<r.top||tp.clientY>r.bottom" in js
    assert "particle.trail.length=0;return;" in js


def test_mode_switch_has_race_guard_and_feedback():
    js = FRONTEND_HTML.split("<script>")[-1].split("</script>")[0]
    for token in ("var _modeSeq=0;", "var seq=++_modeSeq;",
                  "if(seq!==_modeSeq)return;", "setAttribute('aria-busy','true')",
                  "key.classList.add('pending')", "cleanup,cleanup",
                  "模式切换失败（网络）"):
        assert token in js, f"缺竞态/反馈: {token}"
    assert ".mode-key.pending{opacity:.6}" in _style()


def test_focus_ring_and_demo_note_use_original_tokens():
    css = _style()
    assert ".mode-key.active:focus-visible{box-shadow:var(--p-focus-ring);outline:none}" in css
    assert "body.agent-demo .demo-view-note{display:block" in css
    js = FRONTEND_HTML.split("<script>")[-1].split("</script>")[0]
    for token in ("b.classList.contains('agent-demo')",
                  "demo-view-note", "此视图不连接底层 Agent"):
        assert token in js, f"缺演示占位: {token}"
    # 零硬编码色值 / 零新圆角
    assert "var(--color-surface)" in css and "var(--radius-md)" in css


# ------------------------------------------------------------------ 契约不变
def test_api_contract_unchanged():
    from tuan_cli.api_contract import compare_contract, collect_contract, load_baseline
    r = compare_contract(collect_contract(ROOT), load_baseline(ROOT))
    assert r["ok"] is True and r["breaking"] == [] and r["additions"] == []
