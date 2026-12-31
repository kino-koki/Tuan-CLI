# -*- coding: utf-8 -*-
"""Web 工作台与真实后端冻结面的接入守护。

不同于 mock 驱动的布局验证, 本套件只做静态契约核对: 默认下发页
(frontend.py 注入 CUA 面板后的 FRONTEND_HTML) 消费的 /api/* 端点必须
落在 server.py 冻结面里; 确实未注册的预览扩展面必须走 PREVIEW_EXT 并
如实标注。会话能力、SSE 事件、版本号与真值呈现也一并守住。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tuan_cli.web.frontend import (  # noqa: E402
    DESKTOP_FRONTEND_HTML, FRONTEND_HTML,
)

HTML = DESKTOP_FRONTEND_HTML
SERVER = (ROOT / "tuan_cli" / "web" / "server.py").read_text(encoding="utf-8")
VERSION = (ROOT / "tuan_cli" / "version.py").read_text(encoding="utf-8")


def frozen_endpoints() -> set[str]:
    return set(re.findall(r'path\s*==\s*["\'](/api/[^"\']+)["\']', SERVER))


def frontend_endpoints() -> set[str]:
    found = re.findall(r"(?:api|fetch)\(\s*['\"](`/api/[^`]*|/api/[^'\"?]*)", HTML)
    return {x.split("?")[0].split("'")[0] for x in found}


def preview_extended() -> set[str]:
    return {x for x in frontend_endpoints() - frozen_endpoints()
            if re.match(r"/api/(office|teamsandbox|completion|org|freehand|backends|space|ecs)/", x)}


def sse_events() -> set[str]:
    return set(re.findall(r'q\.put\(\("([a-z_]+)"', SERVER)) | \
           set(re.findall(r'_sse\("([a-z_]+)"', SERVER))


# ---------------------------------------------------------------- 单一真源
class TestRealPage:
    def test_default_page_is_injected_desktop(self):
        """真实下发页 = 桌面前端 + CUA 面板; FRONTEND_HTML 是同一份。"""
        assert FRONTEND_HTML == DESKTOP_FRONTEND_HTML
        assert "tuanCuaFab" in FRONTEND_HTML
        assert "__SESS__" in FRONTEND_HTML
        assert "__PANELS__" in FRONTEND_HTML

    def test_no_mock_or_demo_wiring(self):
        assert "设计稿演示操作" not in HTML
        assert "__DSH_" not in HTML and "@scope(" not in HTML
        assert "vv0.5.6" not in HTML
        assert "replace(/^v+/i,'')" in HTML  # server_version 去重, 不出双 v


# ---------------------------------------------------------------- 端点冻结面
class TestEndpointContract:
    CORE = {
        "/api/meta", "/api/info", "/api/sessions", "/api/history",
        "/api/sessions/fork", "/api/sessions/rename", "/api/sessions/clear",
        "/api/chat", "/api/stop", "/api/approve", "/api/ask", "/api/undo",
        "/api/context", "/api/agent-status", "/api/diff", "/api/git",
        "/api/security", "/api/slash", "/api/mcp", "/api/plugins", "/api/trust",
        "/api/mode", "/api/compact",
    }

    def test_core_endpoints_are_frozen(self):
        frozen = frozen_endpoints()
        assert self.CORE <= frozen, sorted(self.CORE - frozen)

    def test_frontend_only_calls_real_or_declared_preview_endpoints(self):
        extra = frontend_endpoints() - frozen_endpoints() - preview_extended()
        assert not extra, "未注册且未标注的调用: %s" % sorted(extra)
        if preview_extended():
            assert "未注册进" in HTML, "预览扩展面必须如实标注"

    def test_session_powers_use_frozen_endpoints(self):
        assert "/api/sessions/fork" in HTML
        assert "api('/api/sessions?session='" in HTML
        assert "method:'DELETE'" in HTML
        assert "localStorage" in HTML and "data-purge" in HTML

    def test_four_panels_and_live_polling(self):
        assert 'setInterval' in HTML and 'visibilitychange' in HTML
        for panel in ("diff", "tasks", "approve", "safe"):
            assert 'data-panel="%s"' % panel in HTML


# ---------------------------------------------------------------- 流式与真值
class TestLiveContract:
    def test_sse_events_all_consumed(self):
        cases = set(re.findall(r"case '([a-z_]+)':", HTML))
        assert sse_events() <= cases, sorted(sse_events() - cases)

    def test_diff_truth_is_classified(self):
        """非 git 工作区返回 usage 文本时不铺屏, 给明确状态。"""
        assert "工作区不是 git 仓库" in HTML
        assert "git diff 未产出差异" in HTML
        assert "stat:t.slice(0,300)" not in HTML

    def test_benchmark_is_summarized(self):
        assert "function benchLine(" in HTML
        assert "JSON.stringify(v).slice(0,60)" not in HTML
        assert "s.slice(0,10)" in HTML  # generated_at 只取日期, 不撑宽右栏

    def test_version_source_has_no_v_prefix(self):
        """真实 /api/meta 的 server_version 来自 __version__, 不带 v。"""
        m = re.search(r'__version__\s*=\s*["\']([^"\']+)["\']', VERSION)
        assert m and not m.group(1).startswith("v")


# ---------------------------------------------------------------- P0 契约
class TestP0Contracts:
    """Claude Code 桌面端调研落地后的静态契约守护 (不碰后端/令牌/布局)。"""

    def test_aria_and_live_regions(self):
        assert 'id="convo" role="log"' in HTML
        assert 'aria-live="polite"' in HTML
        assert 'class="cfoot" role="status"' in HTML
        assert 'aria-keyshortcuts="Escape"' in HTML
        assert 'aria-current="' in HTML
        assert 'aria-label="会话列表"' in HTML

    def test_global_reduced_motion(self):
        assert '@media (prefers-reduced-motion: reduce)' in HTML
        assert 'animation-iteration-count:1!important' in HTML
        assert 'scroll-behavior:auto!important' in HTML

    def test_transcript_density_is_view_only(self):
        assert "DENSITY=['normal','verbose','summary']" in HTML
        assert "tuan-web.transcript-density" in HTML
        assert 'function applyDensity(' in HTML and 'function setDensity(' in HTML
        assert "dataset.transcript='tool'" in HTML
        assert "dataset.transcript='reason'" in HTML
        # 占位与轨迹分流: delta 不再吞掉思考轨迹
        assert ".thinking:not([data-transcript])" in HTML
        # 不引入官方 Ctrl/Cmd+O, 避免宿主快捷键冲突
        assert 'aria-keyshortcuts="Control+O"' not in HTML

    def test_approval_comment_is_optional(self):
        assert 'data-ap-comment=' in HTML and 'data-live-comment' in HTML
        assert 'if(cm)body.comment=cm' in HTML
        assert '/api/approve' in HTML
