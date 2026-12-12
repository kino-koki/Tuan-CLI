# -*- coding: utf-8 -*-
"""OpenMotion 式声明动态合成层测试 (原生重实现)。

覆盖:
  * MotionSpec / Scene 模型: duration 聚合、add_scene 链式。
  * parse_motion_md: 场景/时长/转场/媒体/副标题解析, 正文替换标题, 容错。
  * spec_to_project_json: 合法 project_json (bg/transition/title/subtitle/image),
    通过 validate_project, 可被 draw_frame 渲染。
"""

from __future__ import annotations

from tuan_cli.web.motion_compose import (
    MotionSpec,
    Scene,
    parse_motion_md,
    spec_to_project_json,
)


class TestModel:
    def test_duration_sums_scenes(self):
        spec = MotionSpec()
        spec.add_scene(Scene(text="a", duration=2.0))
        spec.add_scene(Scene(text="b", duration=3.0))
        assert spec.duration == 5.0

    def test_empty_spec_zero_duration(self):
        assert MotionSpec().duration == 0.0

    def test_add_scene_chaining(self):
        spec = MotionSpec().add_scene(Scene(text="a")).add_scene(Scene(text="b"))
        assert len(spec.scenes) == 2


class TestParseMotionMd:
    def test_basic_scenes(self):
        md = "# 成片\n## 开场\n欢迎\n时长: 2.5s\n## 主体\n核心\n时长: 4s\n"
        spec = parse_motion_md(md)
        assert len(spec.scenes) == 2
        assert spec.scenes[0].text == "欢迎"
        assert spec.scenes[0].duration == 2.5
        assert spec.scenes[1].text == "核心"
        assert spec.scenes[1].duration == 4.0

    def test_subtitle_parsed(self):
        md = "## 场景\n正文\n副标题: 第二行\n"
        spec = parse_motion_md(md)
        assert spec.scenes[0].subtitle == "第二行"

    def test_transition_parsed(self):
        md = "## 场景\n正文\n转场: zoom\n"
        spec = parse_motion_md(md)
        assert spec.scenes[0].transition == "zoom"

    def test_media_parsed(self):
        md = "## 场景\n正文\n媒体: media/hero.png\n"
        spec = parse_motion_md(md)
        assert spec.scenes[0].media == "media/hero.png"

    def test_default_duration(self):
        md = "## 场景\n正文\n"
        spec = parse_motion_md(md)
        assert spec.scenes[0].duration == 3.0

    def test_empty_input(self):
        assert parse_motion_md("").scenes == []

    def test_heading_only_fallback(self):
        # 只有标题无正文 → 标题作为正文
        md = "## 开场\n"
        spec = parse_motion_md(md)
        assert spec.scenes[0].text == "开场"


class TestSpecToProjectJson:
    def test_valid_project(self):
        from tuan_cli.web.code_anim_render import validate_project

        spec = MotionSpec(width=1280, height=720, fps=24)
        spec.add_scene(Scene(text="A", duration=2.0))
        spec.add_scene(Scene(text="B", subtitle="sub", duration=2.0, transition="zoom"))
        pj = spec_to_project_json(spec)
        assert validate_project(pj) is None
        assert pj["width"] == 1280 and pj["fps"] == 24
        assert pj["duration"] == 4.0

    def test_node_types(self):
        spec = MotionSpec()
        spec.add_scene(Scene(text="A", duration=1.0))
        spec.add_scene(Scene(text="B", duration=1.0, media="x.png"))
        pj = spec_to_project_json(spec)
        types = [n["type"] for n in pj["nodes"]]
        assert "bg" in types
        assert "title" in types
        assert "transition" in types  # 第二场景有进场转场
        assert "image" in types       # 第二场景有媒体

    def test_renderable(self):
        # project_json 可被渲染引擎真正消费 (draw_frame)
        from tuan_cli.web.code_anim_render import draw_frame

        spec = MotionSpec(width=320, height=240, fps=10)
        spec.add_scene(Scene(text="Hello", duration=2.0))
        pj = spec_to_project_json(spec)
        frame = draw_frame(pj, 1.0)
        assert frame.size == (320, 240)

    def test_empty_spec_still_valid(self):
        # 无场景 → 仍产出最小合法 project_json (duration 兜底)
        pj = spec_to_project_json(MotionSpec())
        assert pj["duration"] > 0
        assert pj["nodes"]


class TestRenderMotionMd:
    def test_render_to_mp4(self, tmp_path):
        """Motion.md → 成片 MP4 端到端 (ffmpeg 缺失则 skip)。"""
        import pytest
        from tuan_cli.web.comfy_nodes import _require_ffmpeg
        from tuan_cli.web.motion_compose import render_motion_md

        try:
            _require_ffmpeg()
        except ValueError:
            pytest.skip("ffmpeg 不可用, 跳过端到端渲染")
        md = ("# 成片\n## 开场\n欢迎\n时长: 0.5s\n"
              "## 主体\n内容\n时长: 0.5s\n转场: zoom\n")
        out = str(tmp_path / "motion.mp4")
        r = render_motion_md(md, out, width=160, height=120, fps=8,
                             workspace=str(tmp_path))
        assert (tmp_path / "motion.mp4").exists()
        assert r["frames"] > 0