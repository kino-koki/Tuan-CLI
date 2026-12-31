"""线条样式 SVG (Feather/MIT 现成几何 + TUAN 自配 SMIL 动画) + GIF 生成器。

用户要求: 去 MIT 开源仓库下载现成的线条图标换上去, 自己配一套动画, 发 GIF。
"""
from __future__ import annotations

import importlib.util
import math
import subprocess
import sys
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


BUILDER = _load("icons_animate_svg", ROOT / "scripts/icons-animate-svg.py")
GIFMAKER = _load("icons_animated_gif", ROOT / "scripts/icons-animated-gif.py")


class TestMitAttribution:
    def test_license_and_attribution_present(self):
        lic = (SVG / "LICENSE-feather.txt").read_text(encoding="utf-8")
        att = (SVG / "ATTRIBUTION.md").read_text(encoding="utf-8")
        assert "The MIT License" in lic and "Cole Bemis" in lic
        assert "feathericons/feather" in att
        assert all(f"{k}.svg" in att or k in att
                   for k in ("message-square", "cpu", "tool", "globe"))

    def test_selected_feather_geometry_verbatim(self):
        """原始几何逐字保留: 生成器里的 FEATHER 常量 == 实际 SVG 里的元素。"""
        for kind, (fn, _color, _label, geom) in BUILDER.FEATHER.items():
            root = ET.parse(SVG / f"{kind}.svg").getroot()
            # 抽出原始几何的 d / 关键属性, 确认都在成品中
            assert fn in {"message-square", "cpu", "tool", "globe"}
            d_list = [e.get("d") for e in root.iter() if e.get("d")]
            for d in [x.split('d="')[1].split('"')[0]
                      for x in geom.split("<path ") if 'd="' in x]:
                assert d in d_list, f"{kind} 原始 path d 被改动"
            # 圆/线/矩形的坐标保留
            for tag, attr in (("line", "x1"), ("rect", "x"), ("circle", "cx")):
                orig = [e.get(attr) for e in ET.fromstring(
                    '<svg xmlns="http://www.w3.org/2000/svg">' + geom + '</svg>').iter()
                    if e.tag.endswith("}" + tag)]
                now = [e.get(attr) for e in root.iter() if e.tag.endswith("}" + tag)]
                assert all(v in now for v in orig), f"{kind} {tag} 几何被改动"

    def test_builder_output_equals_committed_svg(self):
        for kind in BUILDER.FEATHER:
            assert BUILDER.build(kind) == (SVG / f"{kind}.svg").read_text(encoding="utf-8")


class TestLineStyleSvg:
    def test_single_stroke_fill_none(self):
        for kind in BUILDER.FEATHER:
            r = ET.parse(SVG / f"{kind}.svg").getroot()
            assert r.get("fill") == "none"
            assert r.get("stroke") == GIFMAKER.COLORS[kind]
            strokes = {e.get("stroke") for e in r.iter() if e.get("stroke")}
            assert strokes == {r.get("stroke")}
            assert r.get("stroke-width") == "2"
            assert r.get("stroke-linecap") == "round" and r.get("stroke-linejoin") == "round"

    def test_smil_animations_indefinite_and_plural(self):
        for kind in BUILDER.FEATHER:
            r = ET.parse(SVG / f"{kind}.svg").getroot()
            anims = [e for e in r.iter()
                     if e.tag.endswith("}animate") or e.tag.endswith("}animateTransform")]
            assert len(anims) >= 2, kind
            assert all(a.get("repeatCount") == "indefinite" for a in anims)

    def test_flow_dasharray_span_is_closed_loop(self):
        """dashoffset 0 → -span, span == dasharray 周期 ⇒ 首尾视觉等价不跳帧。"""
        for kind, (a, b, span) in GIFMAKER.FLOWS.items():
            assert span == a + b, (kind, span, a + b)
            assert a >= 4 * b, "缺口不应擦掉大半轮廓"
            r = ET.parse(SVG / f"{kind}.svg").getroot()
            flows = [e for e in r.iter()
                     if e.get("attributeName") == "stroke-dashoffset"
                     and (e.get("values") or "").startswith("0;-")]
            assert flows, f"{kind} 缺少流动描边"
            assert any(e.get("values") == f"0;-{span}" for e in flows), kind
            assert any(e.get("stroke-dasharray") == f"{a} {b}" for e in r.iter()), kind

    def test_periods_close_at_4_8s(self):
        periods = (2.4, 1.6)   # 流动/摆动/扫描 2.4s, 脉冲 1.6s
        assert math.isclose(math.lcm(24, 16) / 10, 4.8)
        assert GIFMAKER.KINDS == ("output", "thinking", "tool", "search")
        assert all(math.isclose(4.8 / p, round(4.8 / p)) for p in periods)

    def test_aria_and_source_declared(self):
        for kind in BUILDER.FEATHER:
            r = ET.parse(SVG / f"{kind}.svg").getroot()
            assert kind in (r.get("aria-label") or "")
            assert "feathericons/feather" in (
                r.find("{http://www.w3.org/2000/svg}desc").text or "")


class TestGifGenerator:
    def test_frame_svg_is_static_equivalent(self):
        for kind in GIFMAKER.KINDS:
            s = GIFMAKER.frame_svg(kind, 0.6)
            r = ET.fromstring(s)
            assert not [e for e in r.iter() if e.tag.endswith("}animate")]
            assert r.get("stroke") == GIFMAKER.COLORS[kind]
            assert r.get("fill") == "none"

    def test_phase_closes_and_actually_moves(self):
        for kind in GIFMAKER.KINDS:
            assert GIFMAKER.frame_svg(kind, 0.0) == GIFMAKER.frame_svg(kind, 4.8)
            assert GIFMAKER.frame_svg(kind, 0.0) != GIFMAKER.frame_svg(kind, 1.2)

    def test_helpers_are_continuous(self):
        assert GIFMAKER.flow("tool", 0) == 0
        assert math.isclose(GIFMAKER.flow("tool", 2.4), 0)
        assert math.isclose(GIFMAKER.sway(0, 2.4, -7, 7), -7)
        assert math.isclose(GIFMAKER.sway(1.2, 2.4, -7, 7), 7)
        assert math.isclose(GIFMAKER.pulse(0.8, 0.0), 1.0)
        assert all(0.35 <= GIFMAKER.pulse(i * 0.1, 0.4) <= 1.0 for i in range(50))

    def test_generator_runs(self, tmp_path):
        out = tmp_path / "x.gif"
        p = subprocess.run(
            [sys.executable, str(ROOT / "scripts/icons-animated-gif.py"),
             "--out", str(out), "--frames", "6"],
            cwd=str(ROOT), capture_output=True, text=True, timeout=120)
        assert p.returncode == 0, p.stderr
        assert out.exists() and out.stat().st_size > 1000
        from PIL import Image
        im = Image.open(out)
        assert im.format == "GIF" and im.n_frames == 6
        assert im.info.get("loop") == 0 and im.info.get("duration") == 100


class TestAssets:
    def test_terminal_frames_and_palette_untouched(self):
        from tuan_cli.tui.icons import terminal as T
        from tuan_cli.tui.icons import live as L
        assert T.ICON_KINDS == GIFMAKER.KINDS
        assert len({T.ICON_SPECS[k].frames for k in T.ICON_KINDS}) == 4
        assert len(set(L.PALETTE.values())) == 4
        assert L.PALETTE["output"] == (0x5F, 0x6B, 0x43)

    def test_docs_and_scripts_present(self):
        assert (ROOT / "scripts/icons-animate-svg.py").exists()
        assert (ROOT / "scripts/icons-animated-gif.py").exists()
        for d in ("docs/TUI_ICONS_LINE.md", "docs/TUI_ICONS_LIVE.md",
                  "docs/TUI_ICONS_AND_LAYOUT.md", "docs/CLAUDE_TUI_INTEGRATION.md",
                  "docs/HERMES_MOUSE_MAPPING.md"):
            assert (ROOT / d).exists(), d
