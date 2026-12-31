# -*- coding: utf-8 -*-
"""Web 工作台 · DSH 布局编排与视图切换层 v5 守护。

核对三态编排真源、上游关键帧与排版常数、交替闪烁语义、轨迹栅格、
注入链与保留项。静态契约核对, 不依赖浏览器。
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

from tuan_cli.web._frontend_choreography import (  # noqa: E402
    CHOREOGRAPHY_CSS, CHOREOGRAPHY_JS, CHOREOGRAPHY_MARK, apply_choreography,
)
from tuan_cli.web._frontend_preview import PREVIEW_FRONTEND_HTML  # noqa: E402
from tuan_cli.web.frontend import (  # noqa: E402
    DESKTOP_FRONTEND_HTML, FRONTEND_HTML, PHONE_FRONTEND_HTML,
)

H = DESKTOP_FRONTEND_HTML
C, J = CHOREOGRAPHY_CSS, CHOREOGRAPHY_JS


def _bare_scripts(html: str) -> list[str]:
    return re.findall(r"<script>(.*?)</script>", html, re.S)


# ---------------------------------------------------------------- 注入链
class TestV5InjectionChain:
    def test_five_layers_injected_once_and_idempotent(self):
        for mark in ('data-tm="iteration"', 'data-tm2="iteration"',
                     'data-tm3="layout-motion"', 'data-tm4="motion-depth"',
                     CHOREOGRAPHY_MARK):
            assert H.count(mark) == 2, mark
        assert apply_choreography(H) == H
        assert FRONTEND_HTML == DESKTOP_FRONTEND_HTML

    def test_cua_panel_remains_last_bare_script(self):
        assert "tuanCuaFab" in H[H.rfind("<script>"):]
        assert len(_bare_scripts(H)) == len(_bare_scripts(PREVIEW_FRONTEND_HTML)) + 1

    def test_phone_page_untouched(self):
        assert CHOREOGRAPHY_MARK not in PHONE_FRONTEND_HTML

    def test_order_v1_to_v5_then_cua(self):
        marks = [H.find('<style ' + m + '>') for m in (
            'data-tm="iteration"', 'data-tm2="iteration"',
            'data-tm3="layout-motion"', 'data-tm4="motion-depth"',
            CHOREOGRAPHY_MARK)]
        assert all(x > 0 for x in marks)
        assert marks == sorted(marks)
        assert marks[-1] < H.find("</head>") < H.rfind('<script>')


# ---------------------------------------------------------------- 保留项
class TestV5PreservedAssets:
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

    def test_all_previous_layers_intact(self):
        for token in ("__TUAN_ITERATION__", "__TUAN_ITERATION_V2__",
                      "__TUAN_LAYOUT_MOTION__", "__TUAN_MOTION_DEPTH__",
                      "__TUAN_CHOREOGRAPHY__", "__SESS__", "__PANELS__",
                      "tuanCuaFab", "linkOpen"):
            assert token in H, token

    def test_endpoints_unchanged(self):
        pat = r"(?:api|fetch)\(\s*['\"](`/api/[^`]*|/api/[^'\"?]*)"
        assert re.findall(pat, H) == re.findall(pat, PREVIEW_FRONTEND_HTML)


# ---------------------------------------------------------------- 边界
class TestV5Boundary:
    def test_no_api_no_external(self):
        blob = C + J
        assert "/api/" not in blob
        assert "http://" not in blob and "https://" not in blob

    def test_no_upstream_contract_symbols(self):
        for bad in ("__DSH_", "@scope(", "data-chat-motion"):
            assert bad not in C and bad not in J, bad

    def test_no_new_root_definition(self):
        assert ":root{" not in C

    def test_css_braces_balanced(self):
        assert C.count("{") == C.count("}")

    def test_scripts_pass_node_check(self):
        for js in [J] + _bare_scripts(H):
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


# ---------------------------------------------------------------- 三态编排
class TestV5SidebarStates:
    def test_three_states_and_width_transition(self):
        for state in ('wide', 'rail', 'hidden'):
            assert 'html[data-tm5-layout="1"][data-tm5-sidebar="' + state + '"] .sidebar{' in C
        assert "--tm5-sidebar-rail:56px" in C
        assert "--tm5-sidebar-dur-slow:260ms" in C
        assert "transition:width var(--tm5-sidebar-dur-slow)" in C

    def test_sidebar_root_padding_constants(self):
        for token in ("--tm5-sidebar-inline-padding:8px", "--tm5-sidebar-label-gap:6px",
                      "--tm5-sidebar-paint-inset:3px", "--tm5-sidebar-row-padding:12px",
                      "padding-left:4px", "calc(var(--tm5-sidebar-inline-padding) - 2px)"):
            assert token in C, token

    def test_three_entrance_keyframes(self):
        for token in ("@keyframes tm5WideIn{from{opacity:0}}",
                      "@keyframes tm5RailIn{from{opacity:0;transform:translateX(49px)}}",
                      "@keyframes tm5RailFadeIn{from{opacity:0}}"):
            assert token in C, token
        assert "tm5-wide-in" in J and "tm5-rail-in" in J and "tm5-rail-fade" in J

    def test_single_source_of_truth_for_body_class(self):
        """编排态单向同步宿主折叠 class, 不设反向观察器造成循环。"""
        assert "body.classList.toggle('nav-collapsed', state==='hidden')" in J
        assert "bodyObs" not in J
        assert "唯一真源" in J

    def test_state_validation_and_persistence(self):
        assert "['wide','rail','hidden'].indexOf(CFG.sidebar)" in J
        assert "['docked','wide','float'].indexOf(CFG.dock)" in J
        assert "tuan-workbench.choreography.v5" in J
        assert "function persist()" in J


# ---------------------------------------------------------------- 面板/闪烁
class TestV5PanelAndFlash:
    def test_session_panel_constants_and_keyframes(self):
        for token in ("--tm5-panel-edge:8px", "--tm5-panel-clear:40px",
                      "--tm5-panel-min-width:300px",
                      "@keyframes tm5SessionPanelEnter",
                      "@keyframes tm5SessionPanelExit",
                      "translateX(var(--tm5-panel-edge))"):
            assert token in C, token

    def test_alternating_flash_frames(self):
        """上游 flashOdd/flashEven 保证连续触发时动画会重启而非被合并。"""
        assert "@keyframes tm5FlashOdd{" in C and "@keyframes tm5FlashEven{" in C
        assert "--tm5-highlight:2400ms" in C
        assert "var flashParity=0" in J
        assert "flashParity%2===0" in J
        assert "flashParity++" in J
        assert "el.classList.remove('tm5-flash-odd','tm5-flash-even')" in J

    def test_dock_three_gears(self):
        for state in ('docked', 'wide', 'float'):
            assert 'html[data-tm5-layout="1"][data-tm5-dock="' + state + '"] .dock{' in C
        assert "width:420px" in C
        assert "--tm5-sidebar-dur-slow" in C


# ---------------------------------------------------------------- 轨迹栅格
class TestV5TrajectoryGrids:
    def test_three_upstream_grids(self):
        for token in ("grid-template-columns:var(--tm5-trajectory-request) minmax(0,1fr)",
                      "grid-template-columns:94px minmax(0,1fr)",
                      "grid-template-columns:12px 12px max-content minmax(0,1fr)",
                      "grid-template-columns:var(--tm5-trajectory-timeline) minmax(0,1fr)"):
            assert token in C, token
        assert "--tm5-trajectory-request:clamp(180px, calc(36cqw - 56px), 480px)" in C
        assert "--tm5-trajectory-timeline:44px" in C
        assert "container-type:inline-size" in C

    def test_cursor_180ms_ease_out(self):
        assert "--tm5-trajectory-cursor:180ms" in C
        assert "transition:left var(--tm5-trajectory-cursor) ease-out" in C
        assert "function moveCursor(" in J and "K.moveCursor" in J


# ---------------------------------------------------------------- 微交互与编排器
class TestV5MicroAndChoreographer:
    def test_node_and_dockkit_timings(self):
        for token in ("--tm5-node:100ms", "--tm5-dockkit:120ms",
                      "transition:transform var(--tm5-node) ease,color var(--tm5-node) ease",
                      "background-color var(--tm5-dockkit) ease-out",
                      "@media (hover: hover)"):
            assert token in C, token

    def test_choreographer_appends_to_v3_lab(self):
        for token in ("var lab=$('.tm3-lab-body')", "tm5-choreo-group",
                      "tm5-seg", "tm5-readout", "lab:choreographer"):
            assert token in J, token

    def test_geometry_readout_and_actions(self):
        for token in ("function geometry()", "K.geometry", "function refresh()",
                      "sidebarWidth", "dockWidth", "centerWidth",
                      "K.panelTransition", "K.setSidebar", "K.setDock",
                      "K.flash", "K.moveCursor"):
            assert token in J, token

    def test_auto_bindings(self):
        for token in ("auto:sidebar", "auto:panel", "auto:flash", "auto:cursor",
                      "#navToggle", "#dockTabs", "#convo"):
            assert token in J, token

    def test_constants_object_and_diagnostics(self):
        for token in ("K.constants", "railInTranslate:'49px'",
                      "columns:'4px minmax(0,1fr) calc(8px - 2px)'",
                      "rows:'8px max-content 2px max-content'",
                      "request:'clamp(180px, calc(36cqw - 56px), 480px)'",
                      "cursor:'180ms ease-out'", "K.diagnose"):
            assert token in J, token

    def test_reduced_motion_fallback(self):
        assert "@media (prefers-reduced-motion: reduce)" in C
        assert 'html[data-tm5-motion="0"]' in C
