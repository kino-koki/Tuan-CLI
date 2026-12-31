# -*- coding: utf-8 -*-
"""Web 工作台迭代轮守护: 保留项、注入链、动效标定与降级。

只做静态契约核对, 不依赖浏览器; 与 test_web_workbench_real_integration.py
同一风格。重点是「迭代层只做表现层」这件事本身可被复核。
"""
from __future__ import annotations

import hashlib
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tuan_cli.web._frontend_iteration import (  # noqa: E402
    ITERATION_CSS, ITERATION_JS, ITERATION_MARK, apply_iteration,
)
from tuan_cli.web._frontend_preview import PREVIEW_FRONTEND_HTML  # noqa: E402
from tuan_cli.web.frontend import (  # noqa: E402
    DESKTOP_FRONTEND_HTML, FRONTEND_HTML, PHONE_FRONTEND_HTML,
)

H = DESKTOP_FRONTEND_HTML


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:16]


def _bare_scripts(html: str) -> list[str]:
    return re.findall(r"<script>(.*?)</script>", html, re.S)


# ---------------------------------------------------------------- 注入链
class TestInjectionChain:
    def test_iteration_is_injected_once_and_idempotent(self):
        assert H.count(ITERATION_MARK) == 2
        assert apply_iteration(H) == H
        assert FRONTEND_HTML == DESKTOP_FRONTEND_HTML

    def test_cua_panel_remains_last_bare_script(self):
        """注入顺序不能破坏既有 rfind('<script>') 约定。"""
        assert "tuanCuaFab" in H[H.rfind("<script>"):]
        assert len(_bare_scripts(H)) == len(_bare_scripts(PREVIEW_FRONTEND_HTML)) + 1

    def test_phone_page_untouched(self):
        assert ITERATION_MARK not in PHONE_FRONTEND_HTML

    def test_style_before_head_end_script_before_body_end(self):
        style = H.find('<style data-tm="iteration">')
        script = H.find('<script data-tm="iteration">')
        assert 0 < style < H.find("</head>")
        assert script > style and script < H.find("</body>")


# ---------------------------------------------------------------- 保留项
class TestPreservedAssets:
    def test_design_token_blocks_byte_identical(self):
        """迭代层不改写两块冻结令牌: 注入前后逐字节一致, 而非比对历史哈希。"""
        def blocks(html):
            root = re.search(r":root\{(.*?)\n\}", html, re.S)
            dark = re.search(r'html\[data-scheme="dark"\]\{\n(.*?)\n\}', html, re.S)
            return (root.group(0) if root else None, dark.group(0) if dark else None)
        assert blocks(H) == blocks(PREVIEW_FRONTEND_HTML)
        assert all(x is not None for x in blocks(H))
        assert _sha(blocks(H)[0]) == _sha(blocks(PREVIEW_FRONTEND_HTML)[0])

    def test_no_new_root_definition(self):
        assert H.count(":root{") == 7
        assert ":root{" not in ITERATION_CSS

    def test_tuan_language_tokens_referenced(self):
        for token in ("--r-brand", "--danger", "--danger-soft", "--glass-line",
                      "--olive", "--moss", "--ease", "--ink"):
            assert token in ITERATION_CSS, token
        assert "--font-ui" in ITERATION_CSS + ITERATION_JS

    def test_logo_base64_unchanged(self):
        """迭代层不改写 --tuan-logo / --tuan-logo-raw 任何一个字节。"""
        pat = re.compile(r"--tuan-logo(?:-raw)?:url\(data:image/png;base64,[A-Za-z0-9+/=]+\)")
        assert pat.findall(PREVIEW_FRONTEND_HTML) == pat.findall(H)

    def test_capabilities_and_live_wiring_intact(self):
        for token in ("__SESS__", "__PANELS__", "tuanCuaFab", "linkOpen",
                      "renderSessions", "applyDensity", "setWorkMode"):
            assert token in H, token


# ---------------------------------------------------------------- 边界
class TestIterationBoundary:
    def test_no_api_calls_and_no_external_links(self):
        assert "/api/" not in ITERATION_JS
        assert "http://" not in ITERATION_JS and "https://" not in ITERATION_JS
        assert not re.findall(r'(?:src|href)="(https?://[^"]+)"', ITERATION_CSS)

    def test_no_dsh_alignment_symbols(self):
        for bad in ("__DSH_", "@scope(", "data-chat-motion", "__DSH_REAL__"):
            assert bad not in ITERATION_CSS and bad not in ITERATION_JS, bad

    def test_css_braces_balanced(self):
        assert ITERATION_CSS.count("{") == ITERATION_CSS.count("}")

    def test_frontend_endpoints_unchanged(self):
        pat = r"(?:api|fetch)\(\s*['\"](`/api/[^`]*|/api/[^'\"?]*)"
        assert re.findall(pat, H) == re.findall(pat, PREVIEW_FRONTEND_HTML)

    def test_script_passes_node_syntax_check(self):
        with tempfile.NamedTemporaryFile(suffix=".js", mode="w",
                                         encoding="utf-8", delete=False) as f:
            f.write(ITERATION_JS)
            path = f.name
        try:
            r = subprocess.run(["node", "--check", path],
                               capture_output=True, text=True, timeout=60)
            assert r.returncode == 0, r.stderr[:300]
        finally:
            Path(path).unlink(missing_ok=True)


# ---------------------------------------------------------------- 手感与动画
class TestMotionCalibration:
    def test_shared_control_curve(self):
        """130 颜色位移 / 230 阴影缩放 / .985 按下回弹 / 零特异性。"""
        assert "--tm-130:calc(130ms" in ITERATION_CSS
        assert "--tm-230:calc(230ms" in ITERATION_CSS
        assert ":where(button,.pill" in ITERATION_CSS
        assert "scale(.985)" in ITERATION_CSS

    def test_grow_collapse_overlay_timings(self):
        """0 高度生长 340 / 折叠 340-260 / 浮层 200-150 / 会话 240。"""
        for token in ("--tm-340:calc(340ms", "--tm-260:calc(260ms",
                      "--tm-200:calc(200ms", "--tm-150:calc(150ms",
                      "--tm-240:calc(240ms", "--tm-220:calc(220ms",
                      "--tm-380:calc(380ms"):
            assert token in ITERATION_CSS, token
        assert "@keyframes tmGrow" in ITERATION_CSS
        assert "from{height:0" in ITERATION_CSS
        assert "tm-shift-user" in ITERATION_JS and "tm-shift-agent" in ITERATION_JS

    def test_no_fade_in_on_glass_ancestors(self):
        """行入场不淡入: 祖先 opacity<1 会让 backdrop-filter 失效。"""
        assert "玻璃祖先不做 opacity 动画" in ITERATION_CSS
        assert "@keyframes tmGrow" in ITERATION_CSS

    def test_follow_is_visual_only(self):
        """跟随只读 scrollTop 判断贴底, 绝不写它; 用户上滚立即中止。"""
        assert "不改真实 scrollTop" in ITERATION_JS
        assert not re.search(r"scrollTop\s*=(?!=)", ITERATION_JS)
        assert "abortFollow" in ITERATION_JS
        assert "Math.min(flowT, 360)" in ITERATION_JS

    def test_active_window_only(self):
        assert "isActive" in ITERATION_JS and "markActive" in ITERATION_JS
        assert "lastRowCount" in ITERATION_JS
        assert "fresh.slice(0,15)" in ITERATION_JS

    def test_reduce_motion_and_capability_fallback(self):
        assert "@media (prefers-reduced-motion: reduce)" in ITERATION_CSS
        assert "data-tm-off" in ITERATION_JS
        assert "M.disabled='capability'" in ITERATION_JS
        assert "M.diagnose" in ITERATION_JS   # 诊断默认零成本, opt-in


# ---------------------------------------------------------------- 逻辑交互
class TestDesktopStyleOperations:
    def test_shortcuts_fill_gaps_without_duplicating_host(self):
        for token in ("e.key === 'Tab'", "k === ';'", "k === 'e'",
                      "k === 'd' && e.shiftKey", "/^[1-4]$/"):
            assert token in ITERATION_JS, token
        # 宿主已占用的 mod+N/B/I/K 不重复注册
        assert "k==='n'" not in ITERATION_JS and "k==='b'" not in ITERATION_JS

    def test_operations_reuse_host_controls(self):
        for token in ("#densityPill", ".mode-key[data-wm]", ".sess-more",
                      ".sess-wrap:not([data-stashed]) .sess", "e.defaultPrevented"):
            assert token in ITERATION_JS, token

    def test_spatial_redesign_and_dock_grip(self):
        assert "--tm-rail" in ITERATION_CSS
        assert ".tm-stage .convo-inner" in ITERATION_CSS
        assert "role','separator'" in ITERATION_JS
        assert "tuan-workbench.dock-width.v1" in ITERATION_JS
