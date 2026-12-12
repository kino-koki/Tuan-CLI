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
    BRAND_PRESETS,
    Layer,
    MotionSpec,
    Scene,
    get_brand_preset,
    parse_motion_md,
    spec_to_project_json,
    validate_spec,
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

class TestBrandKit:
    """品牌套件 (对标 OpenMotion brand kit)。"""

    def test_brand_directive_parsed(self):
        md = ("# 成片\n品牌: bg=#101010, fg=#FFFFFF, accent=#FF6600, logo=logo.png\n"
              "## 开场\n欢迎\n时长: 2s\n")
        spec = parse_motion_md(md)
        assert spec.brand["bg"] == "#101010"
        assert spec.brand["fg"] == "#FFFFFF"
        assert spec.brand["accent"] == "#FF6600"
        assert spec.brand["logo"] == "logo.png"

    def test_brand_applied_to_project(self):
        md = ("品牌: bg=#101010, accent=#FF6600\n## 开场\n欢迎\n时长: 2s\n")
        spec = parse_motion_md(md)
        pj = spec_to_project_json(spec)
        assert pj["nodes"][0]["props"]["color"] == "#101010"

    def test_default_brand_when_absent(self):
        spec = parse_motion_md("## 场景\n正文\n")
        assert spec.brand["bg"] == "#F5F1E8"  # 默认暖纸底


class TestValidateSpec:
    """镜头清单校验 (渲染前质检)。"""

    def test_valid_spec_no_issues(self):
        spec = MotionSpec()
        spec.add_scene(Scene(text="A", duration=2.0))
        spec.add_scene(Scene(text="B", duration=3.0))
        assert validate_spec(spec) == []

    def test_empty_spec_flagged(self):
        assert validate_spec(MotionSpec())  # 非空问题列表

    def test_zero_duration_flagged(self):
        spec = MotionSpec()
        spec.add_scene(Scene(text="A", duration=0.0))
        issues = validate_spec(spec)
        assert any("时长" in i for i in issues)

    def test_unknown_transition_flagged(self):
        spec = MotionSpec()
        spec.add_scene(Scene(text="A", duration=2.0, transition="bogus"))
        issues = validate_spec(spec)
        assert any("转场" in i for i in issues)

    def test_empty_scene_flagged(self):
        spec = MotionSpec()
        spec.add_scene(Scene(text="", media="", duration=2.0))
        issues = validate_spec(spec)
        assert any("空帧" in i for i in issues)

    def test_bad_fps_flagged(self):
        spec = MotionSpec(fps=0)
        spec.add_scene(Scene(text="A", duration=2.0))
        issues = validate_spec(spec)
        assert any("帧率" in i for i in issues)


class TestBrandPresets:
    """命名品牌套件 (对标 OpenMotion brand kit 预设)。"""

    def test_preset_directive_applies_whole_kit(self):
        md = "# 成片\n品牌: dark\n## 开场\n欢迎\n时长: 2s\n"
        spec = parse_motion_md(md)
        assert spec.brand["bg"] == BRAND_PRESETS["dark"]["bg"]
        assert spec.brand["fg"] == BRAND_PRESETS["dark"]["fg"]

    def test_preset_directive_case_insensitive(self):
        spec = parse_motion_md("品牌: NEON\n## 场景\n正文\n")
        assert spec.brand["accent"] == BRAND_PRESETS["neon"]["accent"]

    def test_unknown_preset_falls_back_to_default(self):
        # 未知预设名回落默认品牌 (fail-safe), 不抛异常
        spec = parse_motion_md("品牌: bogus\n## 场景\n正文\n")
        assert spec.brand["bg"] == "#F5F1E8"

    def test_get_brand_preset_returns_copy(self):
        kit = get_brand_preset("warm")
        assert kit["bg"] == BRAND_PRESETS["warm"]["bg"]
        kit["bg"] = "MUTATED"  # 副本, 不污染全局预设
        assert get_brand_preset("warm")["bg"] == BRAND_PRESETS["warm"]["bg"]

    def test_partial_override_after_preset(self):
        # 先套预设, 再局部覆盖单项 (常见需求: 换强调色)
        md = "# 成片\n品牌: dark\n品牌: accent=#00FF00\n## 开场\n欢迎\n"
        spec = parse_motion_md(md)
        assert spec.brand["bg"] == BRAND_PRESETS["dark"]["bg"]
        assert spec.brand["accent"] == "#00FF00"


class TestPerSceneBgAndEase:
    """逐镜头背景覆盖 + 文本进场缓动 (交给 anime 引擎)。"""

    def test_scene_bg_emits_windowed_bg_node(self):
        spec = MotionSpec()
        spec.add_scene(Scene(text="A", duration=2.0))
        spec.add_scene(Scene(text="B", duration=2.0, bg="#1A1A2E"))
        pj = spec_to_project_json(spec)
        bgs = [n for n in pj["nodes"] if n["type"] == "bg"]
        assert len(bgs) == 2  # 全局 + 场景级
        scene_bg = [n for n in bgs if n["props"]["color"] == "#1A1A2E"]
        assert len(scene_bg) == 1
        assert scene_bg[0]["start"] == 2.0 and scene_bg[0]["end"] == 4.0

    def test_scene_easing_goes_to_title_and_subtitle(self):
        spec = MotionSpec()
        spec.add_scene(Scene(text="A", subtitle="s", duration=2.0, easing="easeOutBack"))
        pj = spec_to_project_json(spec)
        title = [n for n in pj["nodes"] if n["type"] == "title"][0]
        sub = [n for n in pj["nodes"] if n["type"] == "subtitle"][0]
        assert title["props"]["ease"] == "easeOutBack"
        assert sub["props"]["ease"] == "easeOutBack"

    def test_no_ease_prop_when_unset(self):
        spec = MotionSpec()
        spec.add_scene(Scene(text="A", duration=2.0))
        pj = spec_to_project_json(spec)
        title = [n for n in pj["nodes"] if n["type"] == "title"][0]
        assert "ease" not in title["props"]


class TestMultiTrackLayers:
    """并行叠加图层 (multi-track): 场景序列之上的独立轨道。"""

    def test_layer_directive_parsed(self):
        md = ("# 成片\n图层: type=title, start=1, end=3, text=叠加\n"
              "## 开场\n欢迎\n时长: 4s\n")
        spec = parse_motion_md(md)
        assert len(spec.layers) == 1
        layer = spec.layers[0]
        assert layer.type == "title"
        assert layer.start == 1.0 and layer.end == 3.0
        assert layer.props["text"] == "叠加"

    def test_layer_spans_whole_clip_by_default(self):
        md = "# 成片\n图层: type=caption, text=持续\n## 开场\n欢迎\n时长: 4s\n"
        spec = parse_motion_md(md)
        pj = spec_to_project_json(spec)
        caps = [n for n in pj["nodes"] if n["type"] == "caption"]
        assert len(caps) == 1
        # 缺省 end → 收口到成片总长 (4s), 而非 inf
        assert caps[0]["end"] == 4.0

    def test_layer_end_clamped_to_clip(self):
        spec = MotionSpec()
        spec.add_scene(Scene(text="A", duration=3.0))
        spec.add_layer(Layer(type="title", start=1.0, end=99.0, props={"text": "x"}))
        pj = spec_to_project_json(spec)
        title = [n for n in pj["nodes"] if n["type"] == "title" and n["props"].get("text") == "x"][0]
        assert title["end"] == 3.0

    def test_layer_emitted_after_scenes(self):
        spec = MotionSpec()
        spec.add_scene(Scene(text="A", duration=2.0))
        spec.add_layer(Layer(type="caption", start=0.0, end=2.0, props={"text": "水印"}))
        pj = spec_to_project_json(spec)
        assert pj["nodes"][-1]["type"] == "caption"

    def test_layer_valid_within_clip(self):
        spec = MotionSpec()
        spec.add_scene(Scene(text="A", duration=4.0))
        spec.add_layer(Layer(type="caption", start=0.5, end=3.0, props={}))
        assert validate_spec(spec) == []

    def test_layer_beyond_clip_flagged(self):
        spec = MotionSpec()
        spec.add_scene(Scene(text="A", duration=4.0))
        spec.add_layer(Layer(type="caption", start=0.5, end=6.0, props={}))
        issues = validate_spec(spec)
        assert any("超出成片总长" in i for i in issues)

    def test_layer_reversed_window_flagged(self):
        spec = MotionSpec()
        spec.add_scene(Scene(text="A", duration=4.0))
        spec.add_layer(Layer(type="caption", start=3.0, end=1.0, props={}))
        issues = validate_spec(spec)
        assert any("晚于开始" in i for i in issues)
