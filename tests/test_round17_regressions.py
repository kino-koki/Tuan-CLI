"""TUI 专属线稿: 语义纯色单一来源 + Web UI 不展现。

用户要求: 线稿采用 TUI 自己的纯色, 且这套设计只给 TUI, 不在 Web UI 展现。
"""
from __future__ import annotations

import glob
import http.client
import importlib.util
import sys
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
SVG = ROOT / "tuan_cli/tui/icons/svg"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BUILDER = _load("icons_animate_svg_r17", ROOT / "scripts/icons-animate-svg.py")
GIFMAKER = _load("icons_animated_gif_r17", ROOT / "scripts/icons-animated-gif.py")


class TestTuiSingleColorSource:
    def test_palette_derives_from_tui_style_dict(self):
        from tuan_cli.tui.common import _STYLE_DICT
        from tuan_cli.tui.icons import terminal as T
        from tuan_cli.tui.icons.palette import TUI_HEX, hex_for_style
        for kind in T.ICON_KINDS:
            cls = T.ICON_SPECS[kind].style.split(":", 1)[1]
            assert TUI_HEX[kind] == _STYLE_DICT[cls]
            assert hex_for_style(T.ICON_SPECS[kind].style) == _STYLE_DICT[cls]

    def test_all_consumers_use_tui_palette(self):
        from tuan_cli.tui.icons import live as L
        from tuan_cli.tui.icons.palette import (
            TUI_BG, TUI_BORDER, TUI_CARD, TUI_HEX, TUI_RGB, TUI_TEXT)
        assert dict(L.PALETTE) == TUI_RGB
        assert dict(GIFMAKER.COLORS) == TUI_HEX
        assert GIFMAKER.BG == TUI_BG == "#1E1E1E"
        assert GIFMAKER.CARD == TUI_CARD
        assert GIFMAKER.LINE == TUI_BORDER
        assert GIFMAKER.INK == TUI_TEXT

    def test_svg_strokes_are_tui_semantic_colors(self):
        from tuan_cli.tui.icons.palette import TUI_HEX
        for kind in TUI_HEX:
            r = ET.parse(SVG / f"{kind}.svg").getroot()
            assert r.get("stroke") == TUI_HEX[kind]
            assert r.get("fill") == "none"      # 仍是线稿, 不是实心图标
            strokes = {e.get("stroke") for e in r.iter() if e.get("stroke")}
            assert strokes == {TUI_HEX[kind]}

    def test_no_web_workbench_palette_anywhere_in_icons(self):
        web_hexes = ("#5F6B43", "#5A7A8C", "#A87A2C", "#7E8C56")
        for p in list(SVG.iterdir()) + [ROOT / "tuan_cli/tui/icons/live.py",
                                        ROOT / "scripts/icons-animated-gif.py",
                                        ROOT / "scripts/icons-animate-svg.py"]:
            if not p.is_file():
                continue
            text = p.read_text(encoding="utf-8")
            assert not any(h in text for h in web_hexes), p

    def test_builder_colors_come_from_palette(self):
        assert BUILDER.TUI_HEX == GIFMAKER.COLORS
        for kind, (_fn, color, _label, _geom) in BUILDER.FEATHER.items():
            assert color == GIFMAKER.COLORS[kind]


class TestWebUiIsolation:
    WEB_MODULES = sorted((ROOT / "tuan_cli/web").glob("*.py"))

    def test_no_frontend_references_tui_line_art(self):
        needles = ("tui/icons/svg", "icons-animated-gif", "ATTRIBUTION.md",
                   "feathericons", "LICENSE-feather")
        # server.py 的 /assets/ 护栏注释里会提到该路径作为"禁止"声明, 不算引用;
        # 前端页面模块与路由代码必须一个字都不沾。
        for p in self.WEB_MODULES:
            text = p.read_text(encoding="utf-8")
            if p.name == "server.py":
                # 除护栏注释外不得出现 (注释里恰好 1 次)
                assert text.count("tui/icons/svg") == 1
                assert "/assets/output.svg" not in text
                continue
            for n in needles:
                assert n not in text, f"{p.name} 引用了 {n}"
            # 前端不应出现四类线稿的文件名 (SVG 资源名)
            assert not any(f"{k}.svg" in text
                           for k in ("output", "thinking", "tool", "search"))

    def test_web_asset_dir_has_no_svg(self):
        from tuan_cli.web.server import _ASSET_DIR
        assert _ASSET_DIR.is_dir()
        assert not list(_ASSET_DIR.glob("*.svg"))
        assert [p.name for p in _ASSET_DIR.iterdir() if p.is_file()] == [
            "tuan-logo-mask.png"]

    def test_asset_route_has_explicit_svg_deny(self):
        src = (ROOT / "tuan_cli/web/server.py").read_text(encoding="utf-8")
        assert 'name.lower().endswith(".svg")' in src
        assert "TUI 专属边界" in src

    @pytest.fixture()
    def server(self, tmp_path):
        from tuan_cli.web import server as ws_mod
        ws_mod._SESSIONS.clear()
        srv = ws_mod.WebServer(kernel=None, workspace=str(tmp_path), port=0)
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

    def _get(self, srv, path):
        conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=15)
        try:
            conn.request("GET", path)
            r = conn.getresponse()
            return r.status, r.read()
        finally:
            conn.close()

    def test_real_http_rejects_tui_svgs(self, server):
        for name in ("output.svg", "thinking.svg", "tool.svg", "search.svg"):
            status, _body = self._get(server, "/assets/" + name)
            assert status == 404, name
        status, _body = self._get(server, "/assets/../tui/icons/svg/output.svg")
        assert status == 404

    def test_real_http_still_serves_logo(self, server):
        status, body = self._get(server, "/assets/tuan-logo-mask.png")
        assert status == 200 and len(body) > 100


class TestScopeDocumentation:
    def test_attribution_declares_tui_only(self):
        t = (SVG / "ATTRIBUTION.md").read_text(encoding="utf-8")
        assert "适用范围：仅 TUI，Web UI 不展现" in t
        assert "/assets/" in t and "iconoutput/iconthinking/icontool/iconsearch" in t

    def test_docs_declare_tui_only(self):
        for rel in ("docs/TUI_ICONS_LINE.md", "docs/TUI_ICONS_LIVE.md",
                    "docs/TUI_ICONS_AND_LAYOUT.md"):
            t = (ROOT / rel).read_text(encoding="utf-8")
            assert "TUI" in t and ("Web UI 不展现" in t or "不进 Web UI" in t), rel

    def test_readme_declares_tui_only(self):
        t = (ROOT / "README.md").read_text(encoding="utf-8")
        assert "**TUI**" in t or "**TUI-only**" in t
        assert "`/assets/` rejects `.svg`" in t


class TestNoRegressions:
    def test_smil_and_phase_contract_unchanged(self):
        for kind in GIFMAKER.KINDS:
            assert GIFMAKER.frame_svg(kind, 0.0) == GIFMAKER.frame_svg(kind, 12.0)
            assert BUILDER.build(kind) == (SVG / f"{kind}.svg").read_text(encoding="utf-8")

    def test_terminal_frames_and_hermes_assets_untouched(self):
        from tuan_cli.tui.icons import terminal as T
        assert len({T.ICON_SPECS[k].frames for k in T.ICON_KINDS}) == 4
        assert (ROOT / "tuan_cli/tui/inputkit/hermes_mouse.py").exists()
