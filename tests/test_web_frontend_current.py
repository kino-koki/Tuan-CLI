# -*- coding: utf-8 -*-
"""当前 Web 工作台实现的守护测试 (初版实现及其专属守护已下线)。

初版 `tuan web` 页面由 _frontend_head/_body/_script.py + assets/tuan-web.css
拼装; 现默认前端即最新横屏/桌面设计稿, 竖屏另一份同源页。本套件守护
**当前真实实现**的不变量, 而不是旧实现的字符串片段。
"""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tuan_cli.web.frontend import (  # noqa: E402
    DESKTOP_FRONTEND_HTML, FRONTEND_HTML, PHONE_FRONTEND_HTML,
)

DESKTOP = DESKTOP_FRONTEND_HTML
PHONE = PHONE_FRONTEND_HTML


def _style(html: str) -> str:
    return html.split("<style>", 1)[1].split("</style>", 1)[0]


def _scripts(html: str) -> list[str]:
    return re.findall(r"<script>(.*?)</script>", html, re.S)


# ---------------------------------------------------------------- 单一真源
class TestSingleSource:
    def test_default_is_latest_desktop(self):
        """FRONTEND_HTML 是兼容名, 必须等于最新横屏/桌面页。"""
        assert FRONTEND_HTML == DESKTOP

    def test_two_pages_are_distinct(self):
        assert DESKTOP != PHONE
        assert len(DESKTOP) > 300000 and len(PHONE) > 300000

    def test_no_legacy_assembly_files(self):
        """初版三个拼装模块与外挂 CSS 已彻底移除。"""
        for rel in ("_frontend_head.py", "_frontend_body.py", "_frontend_script.py"):
            assert not (ROOT / "tuan_cli" / "web" / rel).exists(), rel
        assert not (ROOT / "tuan_cli" / "web" / "assets" / "tuan-web.css").exists()
        assert '<link rel="stylesheet" href="/assets/tuan-web.css">' not in DESKTOP
        facade = (ROOT / "tuan_cli" / "web" / "frontend.py").read_text(encoding="utf-8")
        assert "_os.environ" not in facade  # TUAN_WEB_PREVIEW 开关已移除


# ---------------------------------------------------------------- 自包含
class TestSelfContained:
    def test_no_external_urls(self):
        for html in (DESKTOP, PHONE):
            assert not re.findall(r'(?:src|href)="(https?://[^"]+)"', html)

    def test_no_asset_or_api_src_references(self):
        for html in (DESKTOP, PHONE):
            assert 'href="/assets/' not in html
            assert 'src="/api/' not in html

    def test_css_braces_balanced(self):
        for html in (DESKTOP, PHONE):
            css = _style(html)
            assert css.count("{") == css.count("}")

    def test_all_script_blocks_pass_node_syntax_check(self):
        for html in (DESKTOP, PHONE):
            for js in _scripts(html):
                with tempfile.NamedTemporaryFile(
                        suffix=".js", mode="w", encoding="utf-8", delete=False) as f:
                    f.write(js)
                    path = f.name
                try:
                    r = subprocess.run(["node", "--check", path],
                                       capture_output=True, text=True, timeout=60)
                    assert r.returncode == 0, r.stderr[:300]
                finally:
                    Path(path).unlink(missing_ok=True)

    def test_dom_ids_unique(self):
        for html in (DESKTOP, PHONE):
            # 只校验静态 DOM; JS 模板字符串里也会出现 id="..." 字面量
            static = html.split("<body", 1)[1].split("<script>", 1)[0]
            ids = re.findall(r'\bid="([^"]+)"', static)
            assert len(ids) == len(set(ids))


# ---------------------------------------------------------------- 设计语言
class TestDesignLanguage:
    FEATURES = ("--tuan-logo-raw", "--r-brand:3px",
                "--glass-blur", "--neu-up", ">Chat</button>",
                "html[data-scheme=\"dark\"]", "v13 · 桌面端再优化",
                "v14 · 减法", "v18 · 只有粒子")

    def test_desktop_keeps_every_signature_feature(self):
        for token in self.FEATURES:
            assert token in DESKTOP, f"桌面端特色丢失: {token}"

    def test_phone_inherits_design_language(self):
        for token in self.FEATURES[:-1]:
            assert token in PHONE, f"竖屏端特色丢失: {token}"
        assert "PHONE · 竖屏专用层" in PHONE
        assert "@media (max-height:520px) and (orientation:landscape)" not in PHONE

    def test_landscape_rule_only_on_desktop(self):
        assert "@media (max-height:520px) and (orientation:landscape)" in DESKTOP

    def test_v13_bubble_width_fix(self):
        """.msg-user > div 承载宽度约束, 避免短文本气泡被压成两行。"""
        assert ".msg-user > div{max-width:74%}" in DESKTOP
        assert ".msg-user .bubble{max-width:100%;width:auto}" in DESKTOP

    def test_v13_dark_code_block_contrast(self):
        """深色主题代码块不能与背景同色。"""
        assert 'html[data-scheme="dark"] .code-card pre{' in DESKTOP
        assert "#0B0C07" in DESKTOP

    def test_desktop_typography_is_in_fine_pointer_media(self):
        assert "@media (min-width:1025px) and (pointer:fine)" in DESKTOP
        assert "#greet{font:600 24px/1.5" in DESKTOP

    def test_keyboard_and_reduced_motion(self):
        for html in (DESKTOP, PHONE):
            assert ":focus-visible" in html
            assert "prefers-reduced-motion" in html


# ---------------------------------------------------------------- 减法层
class TestSubtraction:
    """v14/v18: 光斑 / 焦散光晕下线; v18 只把粒子点阵请回来。"""
    GONE = ('<div class="ambient"', '<div class="flux"',
            'class="grain"', 'id="fluxGl"', 'id="fluxWarp"',
            'window.__flux', 'var flux=document', 'flux-glass')

    def test_background_effect_dom_and_js_removed(self):
        for html in (DESKTOP, PHONE):
            for token in self.GONE:
                assert token not in html, f"背后光效残留: {token}"

    def test_particle_wordmark_is_only_visual(self):
        """欢迎屏主视觉只有粒子点阵; 无徽章、无水印、无水渍底。"""
        for html in (DESKTOP, PHONE):
            css = _style(html)
            assert '<canvas id="tuan-canvas"></canvas>' in html
            assert 'class="wordmark"' not in html and '.wordmark{' not in css
            assert '#welcome{background:none!important' in css
            assert 'height:268px;min-height:200px;' in css or '#welcome{height:216px}' in css
            assert '#tuan-canvas{' in css and 'pointer-events:none;z-index:1' in css
            assert '.ambient,.flux,.flux-grain,.grain{display:none!important}' in css

    def test_particle_algorithm_is_live_without_glow_loop(self):
        """粒子算法在位且可停止; WebGL 焦散 / 光斑漂移没有回来。"""
        for html in (DESKTOP, PHONE):
            js = _scripts(html)[-1]
            for token in ("buildParticleTargets", "startParticles", "stopParticles",
                          "resizeParticles", "particleTouch", "syncMobileReady()",
                          "syncApprovalUI('auto')"):
                assert token in js, f"粒子算法缺失: {token}"
            for token in ("@keyframes drift", ".orb"):
                assert token not in html, f"背景光斑死代码残留: {token}"

    def test_reduced_motion_falls_back_to_static_wordmark(self):
        """降级路径是无障碍, 不是装饰水印。"""
        for html in (DESKTOP, PHONE):
            assert 'body.no-particles #welcome::before{' in html
            assert "content:\"TUAN\";position:absolute;left:0;right:0;top:42%;" in html

    def test_css_rules_for_removed_dom_are_gone(self):
        """已删光效 DOM 不应再有独立 CSS 规则。"""
        import re as _re
        css = _style(DESKTOP)
        rules = _re.findall(r'(?m)^([^\n{]*)\{', css)
        dead = [r.strip() for r in rules
                if _re.search(r'\.orb\.[abc]|\.ambient \.orb|\.flux-cv|\.flux-gl', r)]
        assert not dead, f"死规则残留: {dead[:5]}"

    def test_vertical_rhythm_current_values(self):
        assert ".hero{padding-top:min(12vh,108px)}" in DESKTOP
        assert ".hero{padding-top:min(25vh,214px)}" in PHONE


# ---------------------------------------------------------------- 窄屏顶栏
class TestPhoneTopbar:
    def test_one_step_theme_button_on_narrow(self):
        """窄屏顶栏主题按钮一步可达 (基础稿会在 <=420px 收进抽屉)。"""
        assert ".tb-icon.theme-btn{display:inline-flex}" in PHONE
        assert ".tb-spacer{flex:0 1 4px;min-width:0}" in PHONE
        assert ".tb-title{min-width:0;flex:0 1 auto;max-width:38vw}" in PHONE
        assert ".tb-icon.theme-btn{display:inline-flex}" not in DESKTOP

    def test_narrow_rules_are_scoped_to_media(self):
        css = _style(PHONE)
        i = css.index("窄屏顶栏: 主题切换回到一步可达")
        assert "@media (max-width:420px){" in css[i:i + 400]


# ---------------------------------------------------------------- v15b
class TestV15Polish:
    def test_command_palette_input_reaches_32px(self):
        assert "#plInput{min-height:32px" in DESKTOP
        assert "v15b · 减法后的两处可用性收口" in DESKTOP

    def test_hairline_and_badge_are_gone(self):
        """发丝线与 3px 方框字标徽章随 v18 粒子回归一并退场。"""
        assert '#welcome::after' not in DESKTOP and 'width:36px;height:1px' not in DESKTOP
        assert 'class="wordmark"' not in DESKTOP

    def test_narrow_topbar_drops_badge(self):
        css = _style(PHONE)
        i = css.index('.tb-icon.theme-btn{display:inline-flex}')
        assert '.badge.olive{display:none}' in css[max(0, i - 160):i]


# ---------------------------------------------------------------- 触摸卫生
class TestTouchHygiene:
    def test_css_touch_hygiene_still_declared(self):
        """v18 粒子触摸监听回来了, CSS 触摸卫生声明仍继续兜住。"""
        # 触摸卫生是 PHONE 专用层的职责; 桌面鼠标环境不需要也不声明
        assert "touch-action:manipulation" in PHONE
        assert "overscroll-behavior:contain" in PHONE
        assert "-webkit-tap-highlight-color:transparent" in PHONE
        assert "touch-action:manipulation" not in DESKTOP


# ---------------------------------------------------------------- v16
class TestV16Readability:
    """三级文字令牌达 WCAG AA, 且层级/高对比档不倒挂。"""
    @staticmethod
    def _lum(h: str) -> float:
        h = h.lstrip("#")
        v = [int(h[i:i+2], 16) / 255 for i in (0, 2, 4)]
        v = [x / 12.92 if x <= .03928 else ((x + .055) / 1.055) ** 2.4 for x in v]
        return .2126 * v[0] + .7152 * v[1] + .0722 * v[2]

    @classmethod
    def _cr(cls, a: str, b: str) -> float:
        x, y = cls._lum(a), cls._lum(b)
        return (max(x, y) + .05) / (min(x, y) + .05)

    def test_token_chain_meets_aa(self):
        for html in (DESKTOP, PHONE):
            assert "--muted:#5E5A48; --faint:#6E6955;" in html
            assert "--muted:#98977E; --faint:#8C8E73;" in html
            assert "--muted:#3F3D30;--faint:#55513F;" in html
        assert self._cr("#6E6955", "#F4F0E4") >= 4.5      # 浅色 faint
        assert self._cr("#5E5A48", "#F4F0E4") >= 4.5      # 浅色 muted
        assert self._cr("#8C8E73", "#212319") >= 4.5      # 深色 faint (最亮底)
        assert self._cr("#98977E", "#212319") >= 4.5

    def test_hierarchy_and_more_contrast_not_inverted(self):
        """ink > ink-2 > muted > faint, 且 more 档比默认更深/更亮。"""
        assert self._cr("#5E5A48", "#F4F0E4") > self._cr("#6E6955", "#F4F0E4")
        assert self._cr("#98977E", "#141610") > self._cr("#8C8E73", "#141610")
        assert self._cr("#55513F", "#F4F0E4") > self._cr("#6E6955", "#F4F0E4")
        assert self._cr("#A8AC92", "#141610") > self._cr("#8C8E73", "#141610")

    def test_v16_tokens_stay_intact(self):
        for html in (DESKTOP, PHONE):
            assert "v16 · 可读性收口" in html
            assert "bottom:52px;width:36px" not in html
            assert "#welcome::after" not in html


# ---------------------------------------------------------------- v18
class TestV18ParticleOnly:
    """只有 TUAN 粒子: 背后光斑 / 焦散光晕 / 水渍底全都不要。"""
    def test_no_backdrop_behind_particles(self):
        for html in (DESKTOP, PHONE):
            assert "v18 · 只有粒子" in html
            assert 'radial-gradient(56% 62%' not in html      # 暖纸水渍底
            assert 'opacity:.26' not in html and "letter-spacing:.18em" not in html
            assert '#welcome::after' not in html and 'width:36px;height:1px' not in html
            assert 'filter:contrast(1.12) saturate(1.06)' in html

    def test_logo_and_chat_still_present(self):
        for html in (DESKTOP, PHONE):
            assert '--tuan-logo-raw' in html and '>Chat</button>' in html
            assert '--r-brand:3px' in html

    def test_phone_starters_are_even_two_by_two(self):
        css = _style(PHONE)
        assert 'grid-template-columns:repeat(2,minmax(0,1fr));' in css
        assert 'width:100%;gap:var(--sp-2);overflow:visible' in css


# ---------------------------------------------------------------- 工具链
class TestPreviewToolchain:
    def test_generator_check_passes_on_current_phone(self):
        r = subprocess.run(
            [sys.executable, "scripts/build_mobile_preview.py", "--check"],
            cwd=ROOT, capture_output=True, text=True, timeout=120)
        assert r.returncode == 0, r.stdout + r.stderr
        assert "零网络请求" in r.stdout

    def test_generator_and_layout_script_dropped_legacy_assets(self):
        gen = (ROOT / "scripts" / "build_mobile_preview.py").read_text(encoding="utf-8")
        chk = (ROOT / "scripts" / "check_mobile_layout.py").read_text(encoding="utf-8")
        assert "TOKENS_CSS" not in gen and "DEMO_SHIM" not in gen
        assert "PHONE_FRONTEND_HTML" in gen
        for legacy in ("#menu-toggle", "#mode-cycle", "#mobile-topbar", "#viewnav"):
            assert legacy not in chk, f"视口回归仍引用初版标记 {legacy}"
        assert "PHONE · 竖屏专用层" in chk


# ---------------------------------------------------------------- 选页
class TestServerVariant:
    def test_server_picks_pages(self):
        from tuan_cli.web.server import WebServer
        d = WebServer(None, str(ROOT), frontend="desktop")
        p = WebServer(None, str(ROOT), frontend="phone")
        x = WebServer(None, str(ROOT), frontend="unknown")
        assert d.frontend_variant == "desktop" and d._page_html == DESKTOP
        assert p.frontend_variant == "phone" and p._page_html == PHONE
        assert x.frontend_variant == "desktop" and x._page_html == DESKTOP

    def test_default_variant_is_desktop(self):
        import inspect
        from tuan_cli.web.server import WebServer
        assert inspect.signature(WebServer.__init__).parameters["frontend"].default == "desktop"


# ---------------------------------------------------------------- 契约
def test_api_contract_unchanged():
    from tuan_cli.api_contract import compare_contract, collect_contract, load_baseline
    r = compare_contract(collect_contract(ROOT), load_baseline(ROOT))
    assert r["ok"] is True and r["breaking"] == [] and r["additions"] == []
