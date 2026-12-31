"""手机实操预览页守护 —— 自包含 / 不绑定底层 Agent / 随最新版前端同步。

用户要的是「能拿去手机上实操」的页面: 视觉与交互必须是最新版工作台本身,
但**不连接 kernel / provider / 会话文件**, 也不发起任何网络请求。本文件把
这件事变成 CI 断言, 防止前端更新后预览页悄悄变旧或漏掉某个网络出口。
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.build_mobile_preview import (  # noqa: E402
    build_preview_html, self_check,
)
from tuan_cli.web.frontend import FRONTEND_HTML  # noqa: E402


@pytest.fixture(scope="module")
def preview() -> str:
    html = build_preview_html()
    self_check(html)
    return html


def test_preview_is_self_contained_and_offline(preview: str):
    assert '<link rel="stylesheet" href="/assets/' not in preview
    assert 'href="/assets/' not in preview
    assert 'src="/api/' not in preview
    assert '<style>' in preview and "--color-accent" in preview   # 令牌表已内联
    head = preview.split("<head>", 1)[1].split("</head>", 1)[0]
    assert "https://" not in head.replace("https://www.w3.org/2000/svg", "")
    assert "http://" not in head.replace("http://www.w3.org/2000/svg", "")


def test_fetch_is_fully_taken_over(preview: str):
    """shim 完全替换 fetch, 不保留任何真实网络回退路径。"""
    assert "window.__TUAN_DEMO__=true" in preview
    assert "window.fetch=function(url,opt)" in preview
    assert "return DATA[path]||{ok:true}" in preview   # 兜底覆盖其余端点
    assert "window.open=function(){return null;}" in preview
    # shim 必须排在第一个业务脚本之前
    i_shim = preview.index("window.__TUAN_DEMO__=true")
    i_theme = preview.index("tuan-web.color-scheme")
    assert i_shim < i_theme
    # 真实 fetch 不应被调用: shim 内没有引用原 fetch
    shim = preview.split("演示模式 shim", 1)[1].split("</script>", 1)[0]
    assert "XMLHttpRequest" not in shim and "new Image" not in shim


def test_chat_stream_matches_sse_contract(preview: str):
    """演示回复的 SSE 形状必须和主 JS 的 handleSSE 对得上。"""
    shim = preview.split("演示模式 shim", 1)[1].split("</script>", 1)[0]
    assert "event: session" in shim and 'data: {"id":"demo"}' in shim
    assert "event: delta" in shim and "event: done" in shim
    assert "data: {}" in shim            # done 必须带 data, 否则 handleSSE 直接 return
    assert "new TextDecoder" not in shim   # 解码由主 JS 负责, shim 只负责分片
    main = preview.split("<script>")[-1]
    assert "resp.body.getReader()" in main
    assert "ev==='delta'" in main and "ev==='done'" in main
    # TextEncoder 不可用时的老 WebView 回退
    assert "unescape(encodeURIComponent(s))" in shim


def test_preview_shows_no_agent_binding(preview: str):
    assert 'class="agent-demo mobile-ready"' in preview
    assert 'id="agent-badge" role="status"' in preview
    assert "演示模式 · 不绑定底层 Agent" in preview
    assert "body.agent-demo #agent-badge" in preview
    assert "手机实操预览" in preview


def test_preview_tracks_latest_frontend(preview: str):
    """预览页逐字来自当前 FRONTEND_HTML, 不是另做的一套 demo。"""
    for token in ('id="tuan-canvas"', 'id="welcome"', 'id="greet"',
                  'id="composer"', 'id="sidebar"', 'id="rpanel"',
                  'id="starter-row"', 'id="menu-toggle"', 'id="side-scrim"',
                  "startParticles", "pickGreet", "updateMention"):
        assert token in preview, f"预览页丢了最新版前端的 {token}"
    assert FRONTEND_HTML.count('class="starter"') == preview.count('class="starter"')
    assert 'id="mode-cycle"' in preview
    assert preview.count('<button class="mode-key') == 4
    assert '.mode-key.active[data-mode="yolo"]' in preview
    # 原设计语言与移动端兼容层都在
    assert "body.hero #greet" in preview
    assert "@media (max-width:640px)" in preview
    assert "pointer:coarse" in preview and "hover:none" in preview
    assert "safe-area-inset-bottom" in preview


def test_all_script_blocks_pass_node_syntax_check(preview: str):
    if not shutil.which("node"):
        pytest.skip("环境无 node, 跳过 JS 语法检查")
    blocks = re.findall(r"<script>(.*?)</script>", preview, re.S)
    assert len(blocks) == 3, f"script 块数异常: {len(blocks)}"
    for i, js in enumerate(blocks):
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False,
                                         encoding="utf-8") as f:
            f.write(js)
            path = f.name
        try:
            r = subprocess.run(["node", "--check", path],
                               capture_output=True, text=True, timeout=120)
            assert r.returncode == 0, f"block {i} 语法错误: {r.stderr}"
        finally:
            Path(path).unlink(missing_ok=True)


def test_cli_writes_a_real_file(tmp_path):
    out = tmp_path / "preview.html"
    r = subprocess.run(
        [sys.executable, "scripts/build_mobile_preview.py", "--output", str(out)],
        cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    assert out.is_file() and out.stat().st_size > 200_000
    self_check(out.read_text(encoding="utf-8"))


def test_cli_check_mode_writes_nothing(tmp_path):
    r = subprocess.run(
        [sys.executable, "scripts/build_mobile_preview.py", "--check"],
        cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    assert "零网络请求" in r.stdout


def test_mode_cycle_really_advances_in_demo(preview: str):
    """演示页点彩色按键要真的切模式, 不能永远停在 chat。"""
    shim = preview.split("演示模式 shim", 1)[1].split("</script>", 1)[0]
    assert "if(path==='/api/mode')" in shim
    assert "JSON.parse((opt&&opt.body)||'{}').mode" in shim
    assert "response({ok:true,mode:m},false)" in shim


def test_preview_shows_short_badge_for_one_line(preview: str):
    assert "演示模式 · 不绑定底层 Agent" in preview
    assert "（页面纯前端, 零网络请求）" not in preview.split("<body", 1)[1][:2000]


def test_preview_survives_denied_storage(preview: str):
    """预览页常在手机 file:// 打开, 存储被拒也必须完整可用。"""
    assert "function storageGet(k)" in preview
    assert "function syncThemeColor()" in preview
    assert 'id="mobile-theme-btn"' in preview


def test_preview_explains_non_chat_views(preview: str):
    assert "demo-view-note" in preview
    assert "此视图不连接底层 Agent" in preview


def test_preview_drawer_nav_in_flow_and_cta_visible(preview: str):
    assert "function parkViewnav(open)" in preview
    assert "position:sticky;bottom:0" in preview
    assert "margin-top:152px" not in preview
    assert "max-height:calc(var(--app-h, 100vh) - 286px)" in preview


def test_api_contract_unchanged():
    from tuan_cli.api_contract import compare_contract, collect_contract, load_baseline
    r = compare_contract(collect_contract(ROOT), load_baseline(ROOT))
    assert r["ok"] is True and r["breaking"] == [] and r["additions"] == []
