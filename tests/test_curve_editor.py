# -*- coding: utf-8 -*-
"""动画曲线编辑器: 缓动选择器 + cubic-bezier 曲线可视编辑 (前后端契约)。

覆盖:
  * 渲染层 ``_fade_eased``: 命名缓动 / cubic-bezier / 非法回落线性 / 四点优先;
  * 缓动接入 title/camera **之外** 的节点 (subtitle / chart / logo 帧差异);
  * 前端: 所有可视节点类型带 ``ease`` 字段; 曲线编辑器控件与 JS;
  * ``mhCompileProject`` 透传 ``ease`` / ``ease_cubic``;
  * 主脚本 JS 语法有效。
"""

from __future__ import annotations

import shutil
import subprocess

from tuan_cli.web import code_anim_render as cr


def _frame(project: dict, t: float):
    return cr.draw_frame(project, t)


def _max_channel(project: dict, t: float) -> int:
    img = _frame(project, t)
    px = img.load()
    return max(max(px[x, y]) for y in range(img.height) for x in range(img.width))


def _bright_pixels(project: dict, t: float, thr: int = 60) -> int:
    img = _frame(project, t)
    px = img.load()
    return sum(1 for y in range(img.height) for x in range(img.width)
               if max(px[x, y]) > thr)


def _subtitle(**props) -> dict:
    base = {"text": "HI", "y": 40, "font_size": 24, "bg": "#000000"}
    base.update(props)
    return {"width": 200, "height": 120, "fps": 10, "duration": 1.0,
            "nodes": [{"type": "subtitle", "start": 0, "end": 1.0,
                       "props": base}]}


class TestFadeEased:
    """_fade_eased: 把缓动推广到所有可见节点 (此前仅 title/camera)。"""

    def test_named_order(self):
        linear = cr._fade_eased(0.1, 0.0, 1.0, 0.3, {"props": {}})
        out = cr._fade_eased(0.1, 0.0, 1.0, 0.3, {"props": {"ease": "easeout"}})
        inn = cr._fade_eased(0.1, 0.0, 1.0, 0.3, {"props": {"ease": "easein"}})
        assert out > linear > inn

    def test_cubic_identity_equals_linear(self):
        linear = cr._fade_eased(0.1, 0.0, 1.0, 0.3, {"props": {}})
        ident = cr._fade_eased(
            0.1, 0.0, 1.0, 0.3, {"props": {"ease_cubic": [0, 0, 1, 1]}})
        assert abs(ident - linear) < 1e-6

    def test_cubic_custom_slow_start(self):
        linear = cr._fade_eased(0.1, 0.0, 1.0, 0.3, {"props": {}})
        slow = cr._fade_eased(
            0.1, 0.0, 1.0, 0.3, {"props": {"ease_cubic": [0.9, 0, 1, 0.1]}})
        assert slow < linear

    def test_cubic_takes_priority_over_named(self):
        a = cr._fade_eased(
            0.1, 0.0, 1.0, 0.3,
            {"props": {"ease": "easeout", "ease_cubic": [0.9, 0, 1, 0.1]}})
        b = cr._fade_eased(
            0.1, 0.0, 1.0, 0.3, {"props": {"ease_cubic": [0.9, 0, 1, 0.1]}})
        assert abs(a - b) < 1e-9

    def test_invalid_specs_fall_back_linear(self):
        linear = cr._fade_eased(0.1, 0.0, 1.0, 0.3, {"props": {}})
        for spec in ({"ease": "linear"}, {"ease": ""}, {"ease": 123},
                     {"ease_cubic": ["x", 1, 2, 3]}, {"ease_cubic": [1, 2]}):
            got = cr._fade_eased(0.1, 0.0, 1.0, 0.3, {"props": spec})
            assert abs(got - linear) < 1e-6, spec

    def test_ease_spec_parsing(self):
        assert cr._ease_spec({"ease": "linear"}) is None
        assert cr._ease_spec({"ease": "easeout"}) == "easeout"
        assert cr._ease_spec({"ease_cubic": ["0.1", "0.2", "0.3", "0.4"]}) == \
            [0.1, 0.2, 0.3, 0.4]
        assert cr._ease_spec({"ease_cubic": [1, 2]}) is None
        assert cr._ease_spec(None) is None


class TestRenderHonorsEase:
    """缓动接入 subtitle / chart / logo (不止 title / camera)。"""

    def test_subtitle(self):
        lin = _max_channel(_subtitle(), 0.1)
        out = _max_channel(_subtitle(ease="easeout"), 0.1)
        inn = _max_channel(_subtitle(ease="easein"), 0.1)
        assert out > lin > inn

    def test_chart(self):
        def chart(**props):
            base = {"chart_type": "bar",
                    "data": [{"label": "a", "value": 10},
                             {"label": "b", "value": 6}],
                    "x": 20, "y": 20, "w": 160, "h": 80, "accent": "#ff0000"}
            base.update(props)
            return {"width": 200, "height": 120, "fps": 10, "duration": 1.0,
                    "nodes": [{"type": "chart", "start": 0, "end": 1.0,
                               "props": base}]}
        lin = _bright_pixels(chart(), 0.1)
        out = _bright_pixels(chart(ease="easeout"), 0.1)
        inn = _bright_pixels(chart(ease="easein"), 0.1)
        assert out > lin > inn

    def test_logo(self):
        def logo(**props):
            base = {"text": "TUAN", "position": "center",
                    "font_size": 20, "opacity": 1}
            base.update(props)
            return {"width": 200, "height": 120, "fps": 10, "duration": 1.0,
                    "nodes": [{"type": "logo", "start": 0, "end": 1.0,
                               "props": base}]}
        assert _bright_pixels(logo(ease="easeout"), 0.1) > \
            _bright_pixels(logo(), 0.1) > _bright_pixels(logo(ease="easein"), 0.1)

    def test_cubic_bezier_in_render(self):
        slow = _max_channel(
            _subtitle(ease_cubic=[0.9, 0, 1, 0.1]), 0.1)
        assert slow < _max_channel(_subtitle(), 0.1)


class TestCurveEditorFrontend:
    """前端: 缓动选择器 + cubic-bezier 曲线编辑器 + 编译透传。"""

    def _html(self):
        from tuan_cli.web.frontend import FRONTEND_HTML
        return FRONTEND_HTML

    def test_ease_field_on_all_visual_types(self):
        html = self._html()
        assert "var MH_EASE = ['ease','select:linear,easeout" in html
        assert "cubic-bezier" in html
        # 每个可视节点类型都带 MH_EASE.slice() (Background/Export 除外)
        for t in ("Code", "Highlight", "Typewriter", "DataFlow", "Caption",
                  "Transition", "Image", "Chart", "Caption2", "Logo"):
            marker = t + ":"
            idx = html.index(marker)
            seg = html[idx:idx + 400]
            assert "MH_EASE.slice()" in seg, f"{t} 缺缓动字段"

    def test_curve_editor_controls_and_js(self):
        html = self._html()
        for m in ("mh-curve", "mh-ease-select"):
            assert m in html, f"缺曲线编辑器标记: {m}"
        for fn in ("mhDrawCurve", "mhBindCurve", "mhCurvePoints",
                   "mhCurveXY", "mhEaseProps"):
            assert fn in html, f"缺曲线编辑器 JS: {fn}"
        # 拖动控制点 → 写 ease_cubic; 命名缓动 → 清 ease_cubic
        assert "n.params.ease_cubic=" in html
        assert "delete n.params.ease_cubic" in html
        assert "pointerdown" in html and "pointermove" in html

    def test_compile_passes_ease(self):
        html = self._html()
        assert "function withEase(" in html
        assert "Object.assign({}, base, mhEaseProps(p))" in html
        assert "out.ease_cubic" in html and "out.ease" in html

    def test_js_syntax_ok(self):
        if not shutil.which("node"):
            return
        html = self._html()
        start = html.rindex("<script>")
        end = html.index("</script>", start)
        js = html[start + 8:end]
        p = subprocess.run(["node", "--check", "-"],
                           input=js, capture_output=True, text=True)
        assert p.returncode == 0, f"JS 语法错误: {p.stderr[:500]}"


class TestStaggerParameterized:
    """stagger / stagger_from / stagger_each 参数化 (particles / kinetic)。"""

    @staticmethod
    def _node(kind, props):
        return {"width": 200, "height": 120, "fps": 10, "duration": 1.0,
                "nodes": [{"type": kind, "start": 0, "end": 1.0, "props": props}]}

    def test_particles_stagger_each_alias(self):
        base = {"count": 40, "spread": 100, "life": 1.0, "origin": "center"}
        a = _bright_pixels(self._node("particles", dict(base, stagger=0.02)), 0.25)
        b = _bright_pixels(self._node("particles", dict(base, stagger_each=0.02)), 0.25)
        assert a == b

    def test_particles_stagger_from_changes_order(self):
        base = {"count": 40, "spread": 100, "life": 1.0, "stagger_each": 0.02}
        start = _bright_pixels(
            self._node("particles", dict(base, stagger_from="start")), 0.25)
        center = _bright_pixels(
            self._node("particles", dict(base, stagger_from="center")), 0.25)
        assert start != center

    def test_kinetic_stagger_each_alias(self):
        base = {"text": "TUAN", "font_size": 30}
        a = _bright_pixels(self._node("kinetic", dict(base, stagger=0.1)), 0.15)
        b = _bright_pixels(self._node("kinetic", dict(base, stagger_each=0.1)), 0.15)
        assert a == b

    def test_kinetic_stagger_from_changes_order(self):
        base = {"text": "TUAN", "font_size": 30, "stagger_each": 0.1}
        start = _bright_pixels(
            self._node("kinetic", dict(base, stagger_from="start")), 0.15)
        center = _bright_pixels(
            self._node("kinetic", dict(base, stagger_from="center")), 0.15)
        assert start != center

    def test_kinetic_honors_ease(self):
        base = {"text": "TUAN", "font_size": 30, "stagger": 0.0}
        lin = _max_channel(self._node("kinetic", base), 0.05)
        out = _max_channel(
            self._node("kinetic", dict(base, ease="easeout")), 0.05)
        assert out > lin


class TestStaggerFrontend:
    """前端: MH_TYPES stagger 字段 + 编译透传 + 调色板入口。"""

    def _html(self):
        from tuan_cli.web.frontend import FRONTEND_HTML
        return FRONTEND_HTML

    def test_mh_types_have_stagger_fields(self):
        html = self._html()
        for t in ("Particles:", "Kinetic:"):
            idx = html.index(t)
            seg = html[idx:idx + 1200]
            for f in ("['stagger'", "['stagger_from'", "['stagger_each'"):
                assert f in seg, f"{t} 缺字段 {f}"

    def test_compile_passes_stagger(self):
        html = self._html()
        assert "n.type==='Particles'" in html and "n.type==='Kinetic'" in html
        assert "stagger_from:String(p.stagger_from||'start')" in html
        assert "pprops.stagger=peff" in html and "kprops.stagger=keff" in html

    def test_palette_has_effect_nodes(self):
        html = self._html()
        assert 'data-type="Particles"' in html
        assert 'data-type="Kinetic"' in html
