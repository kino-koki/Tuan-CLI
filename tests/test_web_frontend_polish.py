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

#: 设计令牌真源 (`assets/tuan-web.css`) 与云端 9ac20ac 逐字节一致 ——
#: 这是「设计语言完全遵照」最硬的一条: 色板/间距/圆角/字体/动效一行没改。
TOKENS_CSS_SHA256 = "f6d4963dcc05433f1a48eaa8d6adf01f7890a901b62626fd861a1369faeaa0c3"

NEW_IDS = ("menu-toggle", "side-scrim", "greet-sub", "starter-row")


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
    assert set(widths) <= {"640"}, f"完善层引入了新宽度断点: {widths}"


def test_no_override_of_original_sidebar_collapsed_state():
    """收起态原规则不被覆盖: 新样式只挂在 body.side-open 等新作用域。"""
    layer = _enhancement_layer()
    # 每一处 #sidebar{...} 都必须带 body.side-open 作用域前缀,
    # 不能出现无条件覆盖 (那会改掉原 64px 图标条收起态)。
    contexts = re.findall(r"([^\n;}]{0,40})#sidebar\{", layer)
    assert contexts, "完善层没有 #sidebar 展开规则"
    for ctx in contexts:
        assert "body.side-open" in ctx, \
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
    assert "tuan_api=" in h.get("Set-Cookie", "")  # 既有鉴权没被改坏
    assert h.get("X-Tuan-API-Version") is None     # 首页不是 /api/*


def test_stylesheet_still_served(server):
    status, _, css = _get(server, "/assets/tuan-web.css")
    assert status == 200
    assert "--color-accent" in css and "--radius-full: 3px" in css


# ------------------------------------------------------------------ 契约不变
def test_api_contract_unchanged():
    from tuan_cli.api_contract import compare_contract, collect_contract, load_baseline
    r = compare_contract(collect_contract(ROOT), load_baseline(ROOT))
    assert r["ok"] is True and r["breaking"] == [] and r["additions"] == []
