# -*- coding: utf-8 -*-
"""Web 工作台 · DSH 动效深度层 v4 守护。

核对新增关键帧常数、滚动联动 / 拖拽 / 时间轴、注入链与保留项。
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

from tuan_cli.web._frontend_motion_depth import (  # noqa: E402
    MOTION_DEPTH_CSS, MOTION_DEPTH_JS, MOTION_DEPTH_MARK, apply_motion_depth,
)
from tuan_cli.web._frontend_layout_motion import LAYOUT_MOTION_CSS  # noqa: E402
from tuan_cli.web._frontend_preview import PREVIEW_FRONTEND_HTML  # noqa: E402
from tuan_cli.web.frontend import (  # noqa: E402
    DESKTOP_FRONTEND_HTML, FRONTEND_HTML, PHONE_FRONTEND_HTML,
)

H = DESKTOP_FRONTEND_HTML
C, J = MOTION_DEPTH_CSS, MOTION_DEPTH_JS


def _bare_scripts(html: str) -> list[str]:
    return re.findall(r"<script>(.*?)</script>", html, re.S)


# ---------------------------------------------------------------- 注入链
class TestV4InjectionChain:
    def test_four_layers_injected_once_and_idempotent(self):
        for mark in ('data-tm="iteration"', 'data-tm2="iteration"',
                     'data-tm3="layout-motion"', MOTION_DEPTH_MARK):
            assert H.count(mark) == 2, mark
        assert apply_motion_depth(H) == H
        assert FRONTEND_HTML == DESKTOP_FRONTEND_HTML

    def test_cua_panel_remains_last_bare_script(self):
        assert "tuanCuaFab" in H[H.rfind("<script>"):]
        assert len(_bare_scripts(H)) == len(_bare_scripts(PREVIEW_FRONTEND_HTML)) + 1

    def test_phone_page_untouched(self):
        assert MOTION_DEPTH_MARK not in PHONE_FRONTEND_HTML

    def test_order_v1_v2_v3_v4_then_cua(self):
        a = H.find('<style data-tm="iteration">')
        b = H.find('<style data-tm2="iteration">')
        c = H.find('<style data-tm3="layout-motion">')
        d = H.find('<style ' + MOTION_DEPTH_MARK + '>')
        assert 0 < a < b < c < d < H.find("</head>") < H.rfind('<script>')


# ---------------------------------------------------------------- 保留项
class TestV4PreservedAssets:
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
                      "__SESS__", "__PANELS__", "tuanCuaFab", "linkOpen"):
            assert token in H, token

    def test_endpoints_unchanged(self):
        pat = r"(?:api|fetch)\(\s*['\"](`/api/[^`]*|/api/[^'\"?]*)"
        assert re.findall(pat, H) == re.findall(pat, PREVIEW_FRONTEND_HTML)


# ---------------------------------------------------------------- 边界
class TestV4Boundary:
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


# ---------------------------------------------------------------- 关键帧常数
class TestV4KeyframeConstants:
    def test_all_new_keyframes_reproduced(self):
        for name in ("tm4FileCardSpin", "tm4FileCardProgress", "tm4SpinnerRotate",
                     "tm4ImageUploadProgress", "tm4MenuSkeleton", "tm4NoticeIn",
                     "tm4PluginHighlight", "tm4FinFlutter", "tm4DockHintIn",
                     "tm4DragLand"):
            assert "@keyframes " + name in C, name

    def test_file_card_and_attachment_timings(self):
        for token in ("--tm4-spin:0.8s", "--tm4-progress:1.2s", "--tm4-spinner:0.9s",
                      "--tm4-rail-opacity:0.2s"):
            assert token in C, token
        assert "@keyframes tm4FileCardSpin{to{transform:rotate(360deg)}}" in C
        assert "from{transform:translateX(-70%)}to{transform:translateX(220%)}" in C

    def test_menu_skeleton_matches_upstream(self):
        assert "--tm4-menu-skeleton:2s" in C
        assert "--tm4-menu-ease:cubic-bezier(0.36,0,0.64,1)" in C
        assert "@keyframes tm4MenuSkeleton{0%{opacity:1}40%{opacity:.6}80%,100%{opacity:1}}" in C

    def test_notice_highlight_fin_timings(self):
        for token in ("--tm4-notice:200ms", "--tm4-highlight:2400ms", "--tm4-fin:1.6s",
                      "@keyframes tm4NoticeIn{from{opacity:0;transform:translateY(4px)}}",
                      "0%,55%{box-shadow:inset 0 0 0 2px color-mix"):
            assert token in C, token

    def test_constants_object_queryable(self):
        for token in ("spin:'0.8s'", "progress:'1.2s'", "spinner:'0.9s'",
                      "skeleton:'2s'", "easing:'cubic-bezier(0.36, 0, 0.64, 1)'",
                      "noticeIn:'200ms ease-out'", "highlight:'2400ms'",
                      "period:'1.6s'", "transform:'250ms ease-out'",
                      "transition:'120ms'", "minSize:'170px'"):
            assert token in J, token


# ---------------------------------------------------------------- 滚动联动
class TestV4TurnRail:
    def test_fixed_pitch_and_fade_band(self):
        assert "--tm4-turn-pitch:24px" in C
        assert "--tm4-turn-fade-band:32px" in C
        assert "var PITCH=24, FADE=32" in J
        assert "margin-bottom:calc(var(--tm4-turn-pitch) - 2px)" in C

    def test_fade_band_mask_and_scrolling_state(self):
        assert "mask-image:linear-gradient(180deg" in C
        assert ".tm4-turn-frame.tm4-scrolling{--tm4-turn-fade-band:44px}" in C
        assert "frame.classList.toggle('tm4-scrolling'" in J

    def test_publish_offset_and_scroll_to_turn(self):
        for token in ("function buildRail()", "function publishOffset(", "D.publishOffset",
                      "D.scrollToTurn", "scrollHeight", "convo.scrollTop",
                      "translateY(calc(-50% + ", "marks.length-1"):
            assert token in J, token

    def test_marks_follow_message_count(self):
        assert "$$('.msg').length" in J
        assert "marks.pop().remove()" in J
        assert "MutationObserver" in J
        assert "auto:turn-rail-scroll" in J

    def test_activation_states(self):
        for cls in (".tm4-mark.on{", ".tm4-mark.near{", ".tm4-mark{"):
            assert cls in C, cls


# ---------------------------------------------------------------- 拖拽与时间轴
class TestV4DragAndTimeline:
    def test_float_layer_drag_semantics(self):
        for token in ("function draggedRect(", "function initDrag(", "pointerdown",
                      "pointermove", "pointerup", "requestAnimationFrame",
                      "cancelAnimationFrame", "tm4-dragging", "tm4-drop-hint",
                      "--tm4-drag-from", "float-drag"):
            assert token in J, token
        assert "--tm4-drag-min:170px" in C

    def test_drag_lands_with_upstream_transform_timing(self):
        assert "@keyframes tm4DragLand" in C
        assert "var(--tm4-transform)" in C
        assert "--tm4-transform:250ms" in C

    def test_timeline_slow_motion_and_snapshot(self):
        for token in ("D.setSpeed", "D.snapshot", "document.getAnimations",
                      "a.playbackRate", "speedRaf", "D.speed = speed",
                      "lab:timeline"):
            assert token in J, token

    def test_lab_gains_eight_rows_and_speed_controls(self):
        assert "tm4-depth-group" in J and "tm4-speed" in J
        assert "0.25×" in J and "0.5×" in J
        assert "lab:8-motions" in J
        assert ".tm3-lab-body" in J   # 追加进 v3 检视台, 不新建浮层

    def test_eight_playable_motions(self):
        ids = re.findall(r"\{id:'([^']+)',name:", J)
        assert len(ids) == 8, ids
        for k in ("file-card-spin", "file-card-progress", "spinner-rotate",
                  "image-upload-progress", "menu-skeleton", "plugin-highlight",
                  "fin-flutter", "notice-in"):
            assert k in ids, k

    def test_reduced_motion_and_diagnostics(self):
        assert "@media (prefers-reduced-motion: reduce)" in C
        assert 'html[data-tm4-motion="0"]' in C
        assert "D.diagnose" in J
        assert "D.configure" in J


# ---------------------------------------------------------------- v3 栅格修复
class TestV3GridFix:
    def test_app_grid_row_is_bounded(self):
        """v3 早期只给 .app 列定义, 行高 auto 让长会话撑破视口、滚动失效。"""
        assert "grid-template-rows:minmax(0,1fr);" in LAYOUT_MOTION_CSS
        assert "overflow:hidden;" in LAYOUT_MOTION_CSS
        assert "html[data-tm3-layout=\"1\"] .main{min-width:0;min-height:0}" in LAYOUT_MOTION_CSS
