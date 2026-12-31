# -*- coding: utf-8 -*-
"""Web 工作台 · DSH 布局与动画层 v3 守护。

核对真实关键帧常数、布局几何耦合、检视台可播放性、注入链与保留项。
静态契约核对, 不依赖浏览器。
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

from tuan_cli.web._frontend_layout_motion import (  # noqa: E402
    LAYOUT_MOTION_CSS, LAYOUT_MOTION_JS, LAYOUT_MOTION_MARK, apply_layout_motion,
)
from tuan_cli.web._frontend_preview import PREVIEW_FRONTEND_HTML  # noqa: E402
from tuan_cli.web.frontend import (  # noqa: E402
    DESKTOP_FRONTEND_HTML, FRONTEND_HTML, PHONE_FRONTEND_HTML,
)

H = DESKTOP_FRONTEND_HTML


def _bare_scripts(html: str) -> list[str]:
    return re.findall(r"<script>(.*?)</script>", html, re.S)


# ---------------------------------------------------------------- 注入链
class TestV3InjectionChain:
    def test_three_layers_injected_once_and_idempotent(self):
        assert H.count('data-tm="iteration"') == 2
        assert H.count('data-tm2="iteration"') == 2
        assert H.count(LAYOUT_MOTION_MARK) == 2
        assert apply_layout_motion(H) == H
        assert FRONTEND_HTML == DESKTOP_FRONTEND_HTML

    def test_cua_panel_remains_last_bare_script(self):
        assert "tuanCuaFab" in H[H.rfind("<script>"):]
        assert len(_bare_scripts(H)) == len(_bare_scripts(PREVIEW_FRONTEND_HTML)) + 1

    def test_phone_page_untouched(self):
        assert LAYOUT_MOTION_MARK not in PHONE_FRONTEND_HTML

    def test_order_v1_v2_v3_then_cua(self):
        a = H.find('<style data-tm="iteration">')
        b = H.find('<style data-tm2="iteration">')
        c = H.find('<style ' + LAYOUT_MOTION_MARK + '>')
        assert 0 < a < b < c < H.find("</head>") < H.rfind('<script>')


# ---------------------------------------------------------------- 保留项
class TestV3PreservedAssets:
    def test_design_token_blocks_unchanged(self):
        def blocks(html):
            root = re.search(r":root\{(.*?)\n\}", html, re.S)
            dark = re.search(r'html\[data-scheme="dark"\]\{\n(.*?)\n\}', html, re.S)
            return (root.group(0) if root else None, dark.group(0) if dark else None)
        assert blocks(H) == blocks(PREVIEW_FRONTEND_HTML)
        assert H.count(":root{") == 7

    def test_logo_base64_unchanged(self):
        pat = re.compile(r"--tuan-logo(?:-raw)?:url\(data:image/png;base64,[A-Za-z0-9+/=]+\)")
        assert pat.findall(PREVIEW_FRONTEND_HTML) == pat.findall(H)

    def test_capabilities_intact(self):
        for token in ("__SESS__", "__PANELS__", "tuanCuaFab", "linkOpen",
                      "applyDensity", "setWorkMode", "__TUAN_ITERATION__",
                      "__TUAN_ITERATION_V2__"):
            assert token in H, token

    def test_endpoints_unchanged(self):
        pat = r"(?:api|fetch)\(\s*['\"](`/api/[^`]*|/api/[^'\"?]*)"
        assert re.findall(pat, H) == re.findall(pat, PREVIEW_FRONTEND_HTML)


# ---------------------------------------------------------------- 边界
class TestV3Boundary:
    def test_no_api_no_external(self):
        blob = LAYOUT_MOTION_CSS + LAYOUT_MOTION_JS
        assert "/api/" not in blob
        assert "http://" not in blob and "https://" not in blob

    def test_no_upstream_contract_symbols(self):
        for bad in ("__DSH_", "@scope(", "data-chat-motion"):
            assert bad not in LAYOUT_MOTION_CSS and bad not in LAYOUT_MOTION_JS, bad

    def test_no_new_root_definition(self):
        assert ":root{" not in LAYOUT_MOTION_CSS

    def test_css_braces_balanced(self):
        assert LAYOUT_MOTION_CSS.count("{") == LAYOUT_MOTION_CSS.count("}")

    def test_scripts_pass_node_check(self):
        for js in [LAYOUT_MOTION_JS] + _bare_scripts(H):
            with tempfile.NamedTemporaryFile(suffix=".js", mode="w",
                                             encoding="utf-8", delete=False) as f:
                f.write(js)
                path = f.name
            try:
                r = subprocess.run(["node", "--check", path],
                                   capture_output=True, text=True, timeout=60)
                assert r.returncode == 0, r.stderr[:300]
            finally:
                Path(path).unlink(missing_ok=True)


# ---------------------------------------------------------------- 布局几何
class TestV3LayoutGeometry:
    def test_app_frame_and_conversation_root_grids(self):
        """AppFrame: 1fr + auto; ConversationRoot: auto minmax(0,1fr)。"""
        assert "grid-template-rows:auto minmax(0,1fr) auto" in LAYOUT_MOTION_CSS
        assert "grid-template-columns:auto minmax(0,1fr)" in LAYOUT_MOTION_CSS
        assert "html[data-tm3-layout=\"1\"] .app{" in LAYOUT_MOTION_CSS
        assert "html[data-tm3-layout=\"1\"] .center{" in LAYOUT_MOTION_CSS

    def test_slot_gap_pairs_with_entrance_offset(self):
        """ChatView 的 44px 落槽间距与 running-enters-slot 的 -44px 位移同源。"""
        assert "--tm3-slot-gap:calc(44px + var(--tm3-content-font-delta))" in LAYOUT_MOTION_CSS
        assert "translateY(calc(-1 * var(--tm3-slot-gap)))" in LAYOUT_MOTION_CSS
        assert "'-44px'" not in LAYOUT_MOTION_JS  # 位移由计算值驱动
        assert "'--tm3-slot-gap'" in LAYOUT_MOTION_JS
        assert "getPropertyValue" in LAYOUT_MOTION_JS

    def test_chat_view_widths_and_clearance(self):
        for token in ("--tm3-chat-content-width:820px", "--tm3-composer-side-clearance:20px",
                      "--tm3-composer-card-max-width:820px",
                      "padding:16px calc(var(--tm3-composer-side-clearance) + 16px)"):
            assert token in LAYOUT_MOTION_CSS, token

    def test_message_item_grid(self):
        assert "grid-template-columns:10px minmax(0,1fr) auto" in LAYOUT_MOTION_CSS
        assert "padding:2px 0 calc(20px + var(--tm3-slot-gap))" in LAYOUT_MOTION_CSS
        assert "margin:0 8px" in LAYOUT_MOTION_CSS

    def test_hero_and_composer_geometry(self):
        for token in ("--tm3-hero-card-width:min(100%, 360px)", "--tm3-hero-label-width:308px",
                      "--tm3-composer-gap:12px", "gap:7px", "padding:0 var(--tm3-composer-side-clearance) 0 8px"):
            assert token in LAYOUT_MOTION_CSS, token

    def test_turn_rail_width_is_inverse_computed(self):
        assert "--tm3-turn-preview-width:300px" in LAYOUT_MOTION_CSS
        assert "--tm3-rail-computed" in LAYOUT_MOTION_CSS
        assert "syncRailWidth" in LAYOUT_MOTION_JS
        assert "(cw - w) / 2" in LAYOUT_MOTION_JS
        assert "window.addEventListener('resize', syncRailWidth)" in LAYOUT_MOTION_JS

    def test_dockkit_layers_and_strip_fade(self):
        for token in ("--tm3-dock-layer:10", "--tm3-float-layer:60", "--tm3-drag-layer:70",
                      "@property --tm3-strip-fade-start", "@property --tm3-strip-fade-end",
                      "mask-image:linear-gradient(90deg"):
            assert token in LAYOUT_MOTION_CSS, token


# ---------------------------------------------------------------- 关键帧
class TestV3Keyframes:
    def test_all_upstream_keyframes_are_reproduced(self):
        for name in ("tm3RunningEntersSlot", "tm3HeroFishSwim", "tm3InputPending",
                     "tm3InputSending", "tm3TurnPreviewEnter", "tm3TurnMarkBusy",
                     "tm3StripFadeStart", "tm3StripFadeEnd", "tm3DockHintIn",
                     "tm3DockScrimIn", "tm3FadeIn", "tm3ConversationIn"):
            assert "@keyframes " + name in LAYOUT_MOTION_CSS, name

    def test_running_enters_slot_matches_upstream(self):
        """上游: from opacity 0, translate -44px; 40% opacity 1。"""
        m = re.search(r"@keyframes tm3RunningEntersSlot\{(.*?)\n\}", LAYOUT_MOTION_CSS, re.S)
        assert m
        s = m.group(1)
        assert "from{opacity:0;transform:translateY(calc(-1 * var(--tm3-slot-gap)))}" in s
        assert "40%{opacity:1}" in s

    def test_hero_fish_swim_matches_upstream(self):
        for token in ("0%,100%{transform:none}", "35%{transform:rotate(-4deg) translate(-0.4px,-0.9px)}",
                      "70%{transform:rotate(1.6deg) translate(0.3px,0.2px)}"):
            assert token in LAYOUT_MOTION_CSS, token

    def test_input_bar_keyframes_match_upstream(self):
        assert "@keyframes tm3InputPending{from{opacity:.35}to{opacity:1}}" in LAYOUT_MOTION_CSS
        assert "@keyframes tm3InputSending{to{transform:rotate(360deg)}}" in LAYOUT_MOTION_CSS

    def test_turn_navigator_keyframes_match_upstream(self):
        assert "from{opacity:0;transform:translateX(-4px)}to{opacity:1;transform:translateX(0)}" in LAYOUT_MOTION_CSS
        assert "@keyframes tm3TurnMarkBusy{0%,100%{opacity:1}50%{opacity:.35}}" in LAYOUT_MOTION_CSS

    def test_dockkit_keyframes_match_upstream(self):
        for token in ("from{--tm3-strip-fade-start:0px}", "from{opacity:0;transform:scale(.98)}",
                      "@keyframes tm3DockScrimIn{from{opacity:0}to{opacity:1}}",
                      "@keyframes tm3FadeIn{from{opacity:0}to{opacity:1}}"):
            assert token in LAYOUT_MOTION_CSS, token

    def test_easing_and_durations(self):
        for token in ("--tm3-enter-ease:cubic-bezier(0.2,0.8,0.2,1)",
                      "--tm3-fold-ease:cubic-bezier(0.4,0,0.2,1)",
                      "--tm3-seat-ease:cubic-bezier(0.16,1,0.3,1)",
                      "--tm3-rise:160ms", "--tm3-fold:160ms"):
            assert token in LAYOUT_MOTION_CSS, token


# ---------------------------------------------------------------- 检视台与降级
class TestV3LabAndFallback:
    def test_fourteen_playable_motions_with_upstream_names(self):
        ids = re.findall(r"\{id:'([^']+)', name:", LAYOUT_MOTION_JS)
        assert len(ids) == 14, ids
        for k in ("running-enters-slot", "hero-fish-swim", "input-pending", "input-sending",
                  "turn-preview-enter", "turn-mark-busy", "strip-fade", "dock-hint-in",
                  "dock-scrim-in", "drop-fade-in", "conversation-in", "fold-batch",
                  "reveal-glow", "notice-flip"):
            assert k in ids, k
        for up in ("ChatView.running-enters-slot", "HeroShell.hero-fish-swim",
                   "InputBar.input-pending", "TurnNavigator.dsh-turn-preview-enter",
                   "dockkit.dockkitStripFadeStart/End", "DropOverlay.fade-in",
                   "chat/flow-motion.ts", "notice-transition.ts"):
            assert up in LAYOUT_MOTION_JS, up

    def test_lab_geometry_readout(self):
        for token in ("function geometry()", "L.geometry", "落槽间距 ", "反推侧轨",
                      "centerDisplay", "dockLayer", "function refresh()", "L.play = function("):
            assert token in LAYOUT_MOTION_JS, token

    def test_real_event_bindings(self):
        for token in ("auto:slot-in", "auto:conversation-in", "auto:strip-fade",
                      "auto:input-state", "auto:drop", "dragenter", "MutationObserver"):
            assert token in LAYOUT_MOTION_JS, token

    def test_waapi_slot_in_bypasses_host_animation_reset(self):
        """宿主对 .msg 有 animation:none !important, 故落槽用 WAAPI 帧驱动。"""
        assert "function slotIn(" in LAYOUT_MOTION_JS
        assert "el.animate([" in LAYOUT_MOTION_JS
        assert "duration:160" in LAYOUT_MOTION_JS
        assert "animation:none !important" in LAYOUT_MOTION_JS

    def test_reduced_motion_and_toggles(self):
        assert "@media (prefers-reduced-motion: reduce)" in LAYOUT_MOTION_CSS
        assert "html[data-tm3-motion=\"0\"]" in LAYOUT_MOTION_CSS
        assert "L.configure" in LAYOUT_MOTION_JS
        assert "layout:true, motion:true, auto:true" in LAYOUT_MOTION_JS

    def test_diagnostics_opt_in(self):
        assert "L.diagnose" in LAYOUT_MOTION_JS
        assert "L.played" in LAYOUT_MOTION_JS
