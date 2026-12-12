# -*- coding: utf-8 -*-
"""Anime.js 式动画模型测试 (原生重实现)。

覆盖:
  * 缓动家族: linear/quad/back/elastic/bounce/expo, 端点 (0→0, 1→1),
    back/elastic/bounce 的特征曲线 (越过/振荡/反弹), anime.js 惯用写法解析。
  * 关键帧插值: 多段插值、单帧/空安全。
  * stagger: start/center/end 三种分布。
"""

from __future__ import annotations

import pytest

from tuan_cli.web.code_anim_render import (
    _ease_kind,
    _interp_keyframes,
    _stagger_delay,
)

ALL_KINDS = [
    "linear", "easein", "easeout", "easeinout",
    "easeinback", "easeoutback", "easeinoutback",
    "easeoutbounce", "easeoutelastic", "easeinelastic",
    "easeoutexpo", "easeinexpo",
    "out(back)", "inout(elastic)",
]


class TestEasingEndpoints:
    @pytest.mark.parametrize("kind", ALL_KINDS)
    def test_endpoints(self, kind):
        """所有缓动在 t=0→0, t=1→1 (动画起止对齐)。"""
        assert abs(_ease_kind(0.0, kind)) < 1e-6
        assert abs(_ease_kind(1.0, kind) - 1.0) < 1e-6

    def test_unknown_kind_falls_back_linear(self):
        assert _ease_kind(0.5, "no_such_easing") == 0.5

    def test_clamped_input(self):
        # 超出 [0,1] 被夹取
        assert _ease_kind(-1.0, "easeout") == 0.0
        assert _ease_kind(2.0, "easeout") == 1.0


class TestEasingCharacteristics:
    def test_easeoutback_overshoots(self):
        """back 缓动中途越过 1 (回弹特征)。"""
        assert _ease_kind(0.7, "easeoutback") > 1.0

    def test_easeinback_undershoots(self):
        """easeinback 起始下探到负 (回弹特征)。"""
        assert _ease_kind(0.2, "easeinback") < 0.0

    def test_bounce_is_monotone_enough(self):
        """bounce 在 [0,1] 内 (不越界), 且 t=0.9 接近 1。"""
        for t in (0.0, 0.25, 0.5, 0.75, 0.9, 1.0):
            v = _ease_kind(t, "easeoutbounce")
            assert 0.0 <= v <= 1.0 + 1e-9
        assert _ease_kind(0.9, "easeoutbounce") > 0.9

    def test_elastic_oscillates(self):
        """elastic 中途有振荡 (>1 或 <0 越界), 体现弹簧特征。"""
        vals = [_ease_kind(t / 20, "easeoutelastic") for t in range(1, 20)]
        assert any(v > 1.0 or v < 0.0 for v in vals)

    def test_anime_style_notation(self):
        """anime.js 惯用写法 out(back) 等价于 easeoutback。"""
        for t in (0.3, 0.5, 0.8):
            assert abs(_ease_kind(t, "out(back)") - _ease_kind(t, "easeoutback")) < 1e-9


class TestKeyframes:
    def test_multi_segment(self):
        kf = [{"t": 0, "v": 0}, {"t": 0.5, "v": 100}, {"t": 1, "v": 0}]
        assert _interp_keyframes(kf, 0.0) == 0.0
        assert _interp_keyframes(kf, 0.5) == 100.0
        assert _interp_keyframes(kf, 0.25) == pytest.approx(50.0)
        assert _interp_keyframes(kf, 1.0) == 0.0

    def test_single_frame(self):
        assert _interp_keyframes([{"t": 0, "v": 42}], 0.5) == 42.0

    def test_empty_safe(self):
        assert _interp_keyframes([], 0.5) == 0.0

    def test_with_easing(self):
        # 带缓动的插值结果应与线性不同 (easein 在 0.25 处 < 线性 0.25)
        kf = [{"t": 0, "v": 0}, {"t": 1, "v": 100}]
        linear = _interp_keyframes(kf, 0.25, "linear")
        eased = _interp_keyframes(kf, 0.25, "easein")
        assert eased < linear

    def test_unsorted_frames_sorted(self):
        kf = [{"t": 1, "v": 100}, {"t": 0, "v": 0}]  # 乱序
        assert _interp_keyframes(kf, 0.5) == pytest.approx(50.0)


class TestStagger:
    def test_start_wave(self):
        delays = [_stagger_delay(i, 4, each=0.1) for i in range(4)]
        assert delays == pytest.approx([0.0, 0.1, 0.2, 0.3])

    def test_end_wave(self):
        delays = [_stagger_delay(i, 4, from_="end", each=0.1) for i in range(4)]
        assert delays == pytest.approx([0.3, 0.2, 0.1, 0.0])

    def test_center_wave(self):
        delays = [_stagger_delay(i, 5, from_="center", each=0.1) for i in range(5)]
        # 中间最先 (0), 两端最晚
        assert delays[2] == 0.0
        assert delays[0] == delays[4] and delays[1] == delays[3]

    def test_single_element(self):
        assert _stagger_delay(0, 1) == 0.0


class TestRenderWiring:
    """验证 _interp_keyframes / _stagger_delay 真的接入渲染路径 (非死代码)。"""

    def _pixel_diff(self, img_a, img_b) -> int:
        return sum(1 for a, b in zip(img_a.tobytes(), img_b.tobytes()) if a != b)

    def test_title_keyframes_drive_motion(self):
        """title 节点 keyframes 驱动 y 偏移 → 不同时刻画面不同。"""
        from tuan_cli.web.code_anim_render import draw_frame

        pj = {"width": 320, "height": 240, "fps": 10, "duration": 2.0, "nodes": [
            {"type": "title", "start": 0.0, "end": 2.0,
             "props": {"text": "KF", "x": 160, "y": 120, "font_size": 40,
                       "keyframes": [{"t": 0, "v": -100}, {"t": 1, "v": 100}],
                       "keyframe_easing": "linear"}}]}
        diff = self._pixel_diff(draw_frame(pj, 0.0), draw_frame(pj, 1.0))
        assert diff > 0, "keyframes 未驱动 title 渲染 (疑似死代码)"

    def test_particles_stagger_changes_frames(self):
        """particles 节点 stagger 错峰 → 早期帧与中期帧不同。"""
        from tuan_cli.web.code_anim_render import draw_frame

        pj = {"width": 320, "height": 240, "fps": 10, "duration": 2.0, "nodes": [
            {"type": "particles", "start": 0.0, "end": 2.0,
             "props": {"count": 20, "stagger": 0.05, "spread": 80, "life": 1.5}}]}
        diff = self._pixel_diff(draw_frame(pj, 0.01), draw_frame(pj, 0.5))
        assert diff > 0, "stagger 未驱动 particles 渲染 (疑似死代码)"

    def test_title_without_keyframes_unaffected(self):
        """无 keyframes 时 title 渲染行为不变 (向后兼容)。"""
        from tuan_cli.web.code_anim_render import draw_frame

        pj = {"width": 320, "height": 240, "fps": 10, "duration": 2.0, "nodes": [
            {"type": "title", "start": 0.0, "end": 2.0,
             "props": {"text": "Plain", "x": 160, "y": 120, "font_size": 40}}]}
        img = draw_frame(pj, 1.0)
        assert img.size == (320, 240)

class TestGridStagger:
    """二维网格 stagger (对标 anime.js stagger(..., {grid}))。"""

    def test_center_first(self):
        from tuan_cli.web.code_anim_render import _stagger_grid

        # 3x3, center 起点: 中心 (index 4) 延迟最小, 四角最大
        delays = {i: _stagger_grid(i, 3, 3, from_="center", each=0.1)
                  for i in range(9)}
        assert delays[4] == 0.0
        assert delays[0] == delays[8]  # 对角对称
        assert delays[0] > delays[1]

    def test_start_topleft(self):
        from tuan_cli.web.code_anim_render import _stagger_grid

        # start: 左上 (0) 最早, 右下 (8) 最晚
        assert _stagger_grid(0, 3, 3, from_="start", each=0.1) == 0.0
        assert _stagger_grid(8, 3, 3, from_="start", each=0.1) > 0.0

    def test_single_cell(self):
        from tuan_cli.web.code_anim_render import _stagger_grid

        assert _stagger_grid(0, 1, 1) == 0.0


class TestCubicBezier:
    """cubic-bezier 缓动 (对标 anime.js cubicBezier())。"""

    def test_endpoints(self):
        from tuan_cli.web.code_anim_render import _cubic_bezier

        fn = _cubic_bezier(0.25, 0.1, 0.25, 1.0)
        assert abs(fn(0.0)) < 1e-9
        assert abs(fn(1.0) - 1.0) < 1e-9

    def test_linear_identity(self):
        from tuan_cli.web.code_anim_render import _cubic_bezier

        fn = _cubic_bezier(0.0, 0.0, 1.0, 1.0)
        assert abs(fn(0.5) - 0.5) < 0.02

    def test_ease_curve(self):
        from tuan_cli.web.code_anim_render import _cubic_bezier

        # CSS "ease" 曲线: 中点 > 0.5 (先快后慢)
        fn = _cubic_bezier(0.25, 0.1, 0.25, 1.0)
        assert fn(0.5) > 0.5

    def test_ease_apply_str_and_list(self):
        from tuan_cli.web.code_anim_render import _ease_apply

        a = _ease_apply(0.5, "cubicBezier(0.25,0.1,0.25,1.0)")
        b = _ease_apply(0.5, [0.25, 0.1, 0.25, 1.0])
        assert abs(a - b) < 1e-9

    def test_ease_apply_named(self):
        from tuan_cli.web.code_anim_render import _ease_apply

        assert _ease_apply(0.5, "easeout") == pytest.approx(0.75)


class TestGridStaggerRendering:
    def test_particles_grid_stagger_affects_frames(self):
        from tuan_cli.web.code_anim_render import draw_frame

        pj = {"width": 320, "height": 240, "fps": 10, "duration": 2.0, "nodes": [
            {"type": "particles", "start": 0, "end": 2,
             "props": {"count": 16, "stagger": 0.05, "stagger_grid": [4, 4],
                       "spread": 60, "life": 1.5}}]}
        s0 = draw_frame(pj, 0.02)
        s1 = draw_frame(pj, 0.6)
        assert sum(1 for a, b in zip(s0.tobytes(), s1.tobytes()) if a != b) > 0
