# -*- coding: utf-8 -*-
"""Web 工作台 v2 转写层守护: DSH 0.4 常数、注入链、边界与保留项。

静态契约核对, 不依赖浏览器。与 test_web_workbench_iteration.py 同一风格。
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

from tuan_cli.web._frontend_iteration_v2 import (  # noqa: E402
    ITERATION_V2_CSS, ITERATION_V2_JS, ITERATION_V2_MARK, apply_iteration_v2,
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
class TestV2InjectionChain:
    def test_both_layers_injected_once_and_idempotent(self):
        assert H.count('data-tm="iteration"') == 2
        assert H.count(ITERATION_V2_MARK) == 2
        assert apply_iteration_v2(H) == H
        assert FRONTEND_HTML == DESKTOP_FRONTEND_HTML

    def test_cua_panel_remains_last_bare_script(self):
        assert "tuanCuaFab" in H[H.rfind("<script>"):]
        assert len(_bare_scripts(H)) == len(_bare_scripts(PREVIEW_FRONTEND_HTML)) + 1

    def test_phone_page_untouched(self):
        assert ITERATION_V2_MARK not in PHONE_FRONTEND_HTML

    def test_order_v1_then_v2_then_cua(self):
        a = H.find('<style data-tm="iteration">')
        b = H.find('<style ' + ITERATION_V2_MARK + '>')
        c = H.rfind('<script>')
        assert 0 < a < b < H.find("</head>") < c


# ---------------------------------------------------------------- 保留项
class TestV2PreservedAssets:
    def test_design_token_blocks_byte_identical_to_preview(self):
        def blocks(html):
            root = re.search(r":root\{(.*?)\n\}", html, re.S)
            dark = re.search(r'html\[data-scheme="dark"\]\{\n(.*?)\n\}', html, re.S)
            return (root.group(0) if root else None, dark.group(0) if dark else None)
        assert blocks(H) == blocks(PREVIEW_FRONTEND_HTML)
        assert H.count(":root{") == 7

    def test_logo_base64_unchanged(self):
        pat = re.compile(r"--tuan-logo(?:-raw)?:url\(data:image/png;base64,[A-Za-z0-9+/=]+\)")
        assert pat.findall(PREVIEW_FRONTEND_HTML) == pat.findall(H)

    def test_capabilities_and_live_wiring_intact(self):
        for token in ("__SESS__", "__PANELS__", "tuanCuaFab", "linkOpen",
                      "applyDensity", "setWorkMode", "__TUAN_ITERATION__"):
            assert token in H, token

    def test_frontend_endpoints_unchanged(self):
        pat = r"(?:api|fetch)\(\s*['\"](`/api/[^`]*|/api/[^'\"?]*)"
        assert re.findall(pat, H) == re.findall(pat, PREVIEW_FRONTEND_HTML)


# ---------------------------------------------------------------- 边界
class TestV2Boundary:
    def test_no_api_calls_and_no_external_links(self):
        blob = ITERATION_V2_CSS + ITERATION_V2_JS
        assert "/api/" not in blob
        assert "http://" not in blob and "https://" not in blob
        assert not re.findall(r'(?:src|href)="(https?://[^"]+)"', blob)

    def test_no_upstream_contract_symbols(self):
        for bad in ("__DSH_", "@scope(", "data-chat-motion", "__DSH_REAL__"):
            assert bad not in ITERATION_V2_CSS and bad not in ITERATION_V2_JS, bad

    def test_no_new_root_definition(self):
        assert ":root{" not in ITERATION_V2_CSS
        assert H.count(":root{") == 7

    def test_css_braces_balanced(self):
        assert ITERATION_V2_CSS.count("{") == ITERATION_V2_CSS.count("}")

    def test_script_passes_node_syntax_check(self):
        with tempfile.NamedTemporaryFile(suffix=".js", mode="w",
                                         encoding="utf-8", delete=False) as f:
            f.write(ITERATION_V2_JS)
            path = f.name
        try:
            r = subprocess.run(["node", "--check", path],
                               capture_output=True, text=True, timeout=60)
            assert r.returncode == 0, r.stderr[:300]
        finally:
            Path(path).unlink(missing_ok=True)

    def test_injected_bare_scripts_still_valid(self):
        for js in _bare_scripts(H):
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


# ---------------------------------------------------------------- 转写常数
class TestV2MotionConstants:
    def test_flow_motion_timing_tokens(self):
        """上游 flow-motion.ts: 70 / 50 / 110 / 80ms + cubic-bezier(0.4,0,0.2,1)。"""
        for token in ("--tm2-fade:70ms", "--tm2-close-delay:50ms",
                      "--tm2-close:110ms", "--tm2-settle:80ms",
                      "--tm2-fold-ease:cubic-bezier(0.4,0,0.2,1)"):
            assert token in ITERATION_V2_CSS, token
        assert "tm2FadeOut" in ITERATION_V2_CSS and "tm2Close" in ITERATION_V2_CSS
        assert "读相" in ITERATION_V2_JS and "写相" in ITERATION_V2_JS

    def test_chat_view_and_turn_navigator_tokens(self):
        for token in ("--tm2-140:calc(140ms", "--tm2-160:calc(160ms",
                      "--tm2-120:calc(120ms", "--tm2-enter:cubic-bezier(0.2,0.8,0.2,1)",
                      "tm2RunningEntersSlot", "tm2TurnPreviewEnter", "tm2TurnMarkBusy"):
            assert token in ITERATION_V2_CSS, token

    def test_input_bar_and_seat_tokens(self):
        for token in ("--tm2-800:calc(800ms", "--tm2-2400:calc(2400ms",
                      "--tm2-150:calc(0.15s", "--tm2-400:calc(0.4s",
                      "tm2InputPending", "tm2InputSending",
                      "tm2SeatIconIn", "tm2SeatCharIn"):
            assert token in ITERATION_V2_CSS, token

    def test_constants_object_is_queryable(self):
        for token in ("fadeOutMs:70", "closeDelayMs:50", "closeMs:110", "settleSlackMs:80",
                      "enterMs:140", "pendingMs:800", "sendingMs:2400",
                      "iconMs:150", "charMs:400", "durationMs:250",
                      "stopSequenceMs:STOP_SEQUENCE_MS", "threshold:48"):
            assert token in ITERATION_V2_JS, token
        assert "M2.constants" in ITERATION_V2_JS


# ---------------------------------------------------------------- 逻辑转写
class TestV2InteractionTranscription:
    def test_shortcut_registry_and_stop_sequence(self):
        for token in ("var CMDS =", "var FIXED =", "function conflicts()", "tuan.keybindings.v1",
                      "STOP_SEQUENCE_MS = 500", "function stopSequence()",
                      "buildShortcutCard", "e.defaultPrevented"):
            assert token in ITERATION_V2_JS, token
        assert "mod+n" in ITERATION_V2_JS and "mod+k" in ITERATION_V2_JS
        assert "480px" in ITERATION_V2_CSS and "600px" in ITERATION_V2_CSS
        assert "height:42px" in ITERATION_V2_CSS

    def test_session_search_fields_and_excerpt(self):
        for token in ("var FIELDS", "'title'", "'prompt'", "'response'", "'thinking'",
                      "'tool'", "'result'", "function excerpt(", "tm2-hit", "localCorpus"):
            assert token in ITERATION_V2_JS, token
        assert "toLowerCase" in ITERATION_V2_JS   # 大小写折叠子串匹配

    def test_scroll_follow_state_machine(self):
        for token in ("function ScrollFollow(", "nearBottom", "sample =", "settle =",
                      "jump =", "toBottom =", "scrollend", "reduce.matches"):
            assert token in ITERATION_V2_JS, token

    def test_right_dock_four_steps_and_single_glow(self):
        for token in ("dockHistory = []", "function dockIdentity", "function dockOpen",
                      "'claim'", "'focus'", "'seat'", "'expand'", "tm2-reveal-glow",
                      "500", "dockHistory.length > 50"):
            assert token in ITERATION_V2_JS, token
        assert "@keyframes tm2RevealGlow" in ITERATION_V2_CSS

    def test_notice_flip_and_publication_modes(self):
        assert "function flipDismiss(" in ITERATION_V2_JS
        assert "duration:250" in ITERATION_V2_JS and "easing:'ease-out'" in ITERATION_V2_JS
        for token in ("function publish(", "kind === 'immediate'", "kind === 'none'",
                      "pendingFrames", "requestAnimationFrame"):
            assert token in ITERATION_V2_JS, token

    def test_scroll_marks_on_scrollport_only(self):
        for token in ("data-tm2-overscroll", "data-tm2-scroll-anchor",
                      "--tm2-composer-height", "ResizeObserver"):
            assert token in ITERATION_V2_CSS + ITERATION_V2_JS, token

    def test_reduced_motion_and_opt_in_diagnostics(self):
        assert "@media (prefers-reduced-motion: reduce)" in ITERATION_V2_CSS
        assert 'data-tm2-off' in ITERATION_V2_JS
        assert "M2.diagnose" in ITERATION_V2_JS
        assert "默认零成本" in ITERATION_V2_JS


# ---------------------------------------------------------------- 来源与许可
class TestV2Provenance:
    def test_upstream_license_text_is_shipped(self):
        p = ROOT / "THIRD_PARTY_LICENSES" / "DeepSeek-Harness-LICENSE.txt"
        assert p.exists()
        s = p.read_text(encoding="utf-8")
        assert "MIT License" in s and "Copyright (c) 2026 DeepSeek" in s
        assert "THE SOFTWARE IS PROVIDED" in s

    def test_transcription_doc_has_mapping(self):
        p = ROOT / "docs" / "preview" / "DSH_TRANSCRIPTION.md"
        assert p.exists()
        s = p.read_text(encoding="utf-8")
        for token in ("dsh-v0.4.0-rc.2", "0.4.1-alpha.1", "flow-motion.ts",
                      "use-scroll-follow.ts", "sidebar-right", "notice-transition.ts",
                      "session-search", "MIT"):
            assert token in s, token

    def test_v2_module_documents_source_and_boundary(self):
        p = ROOT / "tuan_cli" / "web" / "_frontend_iteration_v2.py"
        s = p.read_text(encoding="utf-8")
        assert "deepseek-ai/deepseek-harness" in s
        assert "dsh-v0.4.0-rc.2" in s and "MIT" in s
        assert "不复制任何上游代码" in s
