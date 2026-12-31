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

    def test_smil_animations_indefinite_and_visible(self):
        for kind in BUILDER.FEATHER:
            r = ET.parse(SVG / f"{kind}.svg").getroot()
            anims = [e for e in r.iter()
                     if e.tag.endswith("}animate") or e.tag.endswith("}animateTransform")]
            assert len(anims) == 7, kind        # DSH 圆弧 + CC 呼吸 + 亮度波
            assert all(a.get("repeatCount") == "indefinite" for a in anims)

    def test_svg_has_dsh_arc_not_old_flow(self):
        """可见动效: DSH 旋转圆弧回归; 旧的流动描边/摆动/扫描仍下线。"""
        for kind, (a, b, span) in GIFMAKER.FLOWS.items():
            assert span == a + b, (kind, span, a + b)
            r = ET.parse(SVG / f"{kind}.svg").getroot()
            flows = [e for e in r.iter()
                     if e.get("attributeName") == "stroke-dashoffset"
                     and (e.get("values") or "").startswith("0;-")
                     and e.get("dur") != "1.5s"]  # 1.5s 是 DSH 圆弧, 非旧流动描边
            assert not flows, f"{kind} 仍含已下线的流动描边"
            dash = [e for e in r.iter() if e.get("stroke-dasharray")]
            assert len(dash) == 1 and dash[0].get("stroke-dasharray") == "12 60", kind

    def test_periods_close_at_12s(self):
        # 流动/摆动/扫描 2.4s, DeepSeek 官方点阵环 1s; lcm(2.4, 1) = 12
        periods = (2.4, 1.0)
        assert math.isclose(math.lcm(24, 10) / 10, 12.0)
        assert GIFMAKER.KINDS == ("output", "thinking", "tool", "search")
        assert all(math.isclose(12.0 / p, round(12.0 / p)) for p in periods)
        assert GIFMAKER.ds_dot(0, 12.0) == GIFMAKER.ds_dot(0, 0.0)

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
            assert GIFMAKER.frame_svg(kind, 0.0) == GIFMAKER.frame_svg(kind, 12.0)
            assert GIFMAKER.frame_svg(kind, 0.0) != GIFMAKER.frame_svg(kind, 1.2)

    def test_helpers_are_continuous(self):
        assert GIFMAKER.flow("tool", 0) == 0
        assert math.isclose(GIFMAKER.flow("tool", 2.4), 0)
        assert math.isclose(GIFMAKER.sway(0, 2.4, -7, 7), -7)
        assert math.isclose(GIFMAKER.sway(1.2, 2.4, -7, 7), 7)
        # DeepSeek 官方 8 格点阵: 每 125ms 亮点前进一格, 1s 一圈
        assert math.isclose(GIFMAKER.ds_dot(0, 0.0), 1.0)
        assert math.isclose(GIFMAKER.ds_dot(1, 0.125), 1.0)
        assert math.isclose(GIFMAKER.ds_dot(2, 0.250), 1.0)
        assert all(0.15 <= GIFMAKER.ds_dot(i, j * 0.1) <= 1.0
                   for i in range(8) for j in range(120))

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
        assert L.PALETTE["output"] == (0xAC, 0xC5, 0xE1)

    def test_docs_and_scripts_present(self):
        assert (ROOT / "scripts/icons-animate-svg.py").exists()
        assert (ROOT / "scripts/icons-animated-gif.py").exists()
        for d in ("docs/TUI_ICONS_LINE.md", "docs/TUI_ICONS_LIVE.md",
                  "docs/TUI_ICONS_AND_LAYOUT.md", "docs/CLAUDE_TUI_INTEGRATION.md",
                  "docs/HERMES_MOUSE_MAPPING.md"):
            assert (ROOT / d).exists(), d
