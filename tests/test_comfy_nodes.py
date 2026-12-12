# -*- coding: utf-8 -*-
"""ComfyUI 式节点测试 (图像 + 视频工作流)。

覆盖:
  * 节点注册: COMFY_NODE_TYPES 完整、suite_exec_fn 能分发到 comfy 节点。
  * 图像节点 (纯 Pillow, 无 ffmpeg): upscale / blend / mask / save 端到端。
  * 视频节点: fail-closed (缺输入/缺 ffmpeg 依赖时明确报错)、路径解析、
    元数据解析 (_ffprobe_meta)、编码器探测 (_vcodec 缓存)。
  * 不依赖完整视频编码即可测的逻辑优先 (CI 友好)。
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
from PIL import Image

from tuan_cli.web.dataflow_graph import DataFlowGraph
from tuan_cli.web.graph_api import suite_exec_fn
from tuan_cli.web.comfy_nodes import (
    COMFY_NODE_TYPES,
    _video_path_from,
    _vcodec,
    exec_comfy_node,
)


def _ctx(tmp_path: Path):
    return {"graph": type("G", (), {"workspace": str(tmp_path)})()}


def _run(ntype, params, inputs, ctx):
    g = DataFlowGraph()
    n = g.add_node("n", ntype, params)
    return suite_exec_fn(n, inputs, ctx)


def _png(path: Path, size=(32, 24), color=(200, 30, 30)) -> str:
    Image.new("RGB", size, color).save(path)
    return str(path)


# ---------------------------------------------------------------------------
# 注册
# ---------------------------------------------------------------------------

class TestRegistration:
    def test_comfy_node_types_complete(self):
        for ntype in ("checkpoint_loader", "clip_text_encode", "latent_empty",
                      "ksampler", "vae_decode", "upscale", "image_blend",
                      "image_mask", "image_save", "video_load", "video_concat",
                      "video_gif"):
            assert ntype in COMFY_NODE_TYPES

    def test_video_node_types_registered(self):
        video_types = {t for t in COMFY_NODE_TYPES if t.startswith("video_")}
        assert {"video_load", "video_frames", "video_concat", "video_trim",
                "video_speed", "video_reverse", "video_pingpong", "video_fps",
                "video_gif"} <= video_types

    def test_dispatch_unknown_type_fail_closed(self):
        with pytest.raises(ValueError, match="未知"):
            exec_comfy_node(DataFlowGraph().add_node("n", "nope"), {}, {})

    def test_ai_video_node_types_registered(self):
        ai_types = {t for t in COMFY_NODE_TYPES if t.startswith("video_")}
        assert {"video_t2v", "video_i2v", "video_interpolate", "video_upscale",
                "video_noise", "video_fade", "video_flow",
                "video_blend"} <= ai_types


# ---------------------------------------------------------------------------
# 图像节点 (纯 Pillow)
# ---------------------------------------------------------------------------

class TestImageNodes:
    def test_upscale_factor(self, tmp_path):
        src = _png(tmp_path / "a.png", (40, 30))
        r = _run("upscale", {"factor": 2}, {"image": src}, _ctx(tmp_path))
        assert (r["width"], r["height"]) == (80, 60)
        assert Path(r["out_path"]).exists()

    def test_blend(self, tmp_path):
        a = _png(tmp_path / "a.png", color=(255, 0, 0))
        b = _png(tmp_path / "b.png", color=(0, 0, 255))
        r = _run("image_blend", {"factor": 0.5}, {"image1": a, "image2": b},
                 _ctx(tmp_path))
        assert Path(r["out_path"]).exists()
        assert r["blend"] == 0.5

    def test_mask(self, tmp_path):
        a = _png(tmp_path / "a.png")
        m = _png(tmp_path / "m.png", color=(128, 128, 128))
        r = _run("image_mask", {}, {"destination": a, "source": a, "mask": m},
                 _ctx(tmp_path))
        assert Path(r["out_path"]).exists()

    def test_image_save_explicit_prefix(self, tmp_path):
        a = _png(tmp_path / "a.png")
        r = _run("image_save", {"filename_prefix": "final"}, {"image": a},
                 _ctx(tmp_path))
        assert r["saved"] and "final" in Path(r["out_path"]).name


# ---------------------------------------------------------------------------
# 视频节点 —— fail-closed / 路径解析
# ---------------------------------------------------------------------------

class TestVideoNodeFailClosed:
    def test_missing_input_fail_closed(self, tmp_path):
        # video_load 无任何输入视频 → 明确报错
        with pytest.raises(ValueError, match="缺有效输入视频"):
            _run("video_load", {}, {}, _ctx(tmp_path))

    def test_nonexistent_video_path_fail_closed(self, tmp_path):
        with pytest.raises(ValueError, match="缺有效输入视频"):
            _run("video_trim", {"start": 0, "end": 1},
                 {"video": str(tmp_path / "nope.mp4")}, _ctx(tmp_path))

    def test_video_concat_needs_two_clips(self, tmp_path):
        only = tmp_path / "x.mp4"
        only.write_bytes(b"fake")  # 伪造存在视频文件 (节点只校验存在性)
        with pytest.raises(ValueError, match="≥2"):
            _run("video_concat", {}, {"clips": [str(only)]}, _ctx(tmp_path))

    def test_video_speed_rejects_nonpositive_factor(self, tmp_path):
        src = tmp_path / "a.mp4"
        src.write_bytes(b"fake")
        with pytest.raises(ValueError, match="factor"):
            _run("video_speed", {"factor": 0}, {"video": str(src)}, _ctx(tmp_path))

    def test_video_fps_rejects_nonpositive(self, tmp_path):
        src = tmp_path / "a.mp4"
        src.write_bytes(b"fake")
        with pytest.raises(ValueError, match="fps"):
            _run("video_fps", {"fps": 0}, {"video": str(src)}, _ctx(tmp_path))


class TestVideoPathResolution:
    def test_video_path_from_dict(self, tmp_path):
        v = tmp_path / "clip.mp4"
        assert _video_path_from({"video": str(v)}, str(tmp_path)) == str(v)

    def test_video_path_from_bare_string(self, tmp_path):
        assert _video_path_from("c.mp4", str(tmp_path)) == str(tmp_path / "c.mp4")

    def test_video_path_from_empty_returns_empty(self):
        assert _video_path_from("", "/ws") == ""
        assert _video_path_from(None, "/ws") == ""


# ---------------------------------------------------------------------------
# 编码器探测
# ---------------------------------------------------------------------------

class TestVCodec:
    def test_vcodec_returns_a_string(self):
        # 不要求 ffmpeg 存在; 若存在返回真实编码器, 否则兜底 mpeg4
        codec = _vcodec()
        assert isinstance(codec, str) and codec
        assert codec in ("libx264", "libopenh264", "mpeg4")

    def test_vcodec_cached(self):
        assert _vcodec() is _vcodec()  # 二次调用走缓存 (同一对象)


# ---------------------------------------------------------------------------
# fail-closed: 需本地 SD 的节点 (无远端等价)
# ---------------------------------------------------------------------------

class TestFailClosedLocalOnly:
    def test_vae_encode_requires_local_sd(self):
        with pytest.raises(ValueError, match="本地"):
            exec_comfy_node(DataFlowGraph().add_node("n", "vae_encode"), {}, {})

    def test_controlnet_requires_local_sd(self):
        with pytest.raises(ValueError, match="ControlNet"):
            exec_comfy_node(DataFlowGraph().add_node("n", "controlnet"), {}, {})


# ---------------------------------------------------------------------------
# AI 视频工作流节点 (Wan2.2 / Sora 生成 + ffmpeg 后处理)
# ---------------------------------------------------------------------------

class TestAIVideoWorkflow:
    """AI 视频生成 + 后处理节点: 参数校验/fail-closed 前置 (CI 友好, 不触网)。"""

    def test_i2v_missing_image_fail_closed(self, tmp_path):
        with pytest.raises(ValueError, match="缺有效输入图片"):
            _run("video_i2v", {}, {}, _ctx(tmp_path))

    def test_i2v_nonexistent_image_fail_closed(self, tmp_path):
        with pytest.raises(ValueError, match="缺有效输入图片"):
            _run("video_i2v", {}, {"image": str(tmp_path / "nope.png")},
                 _ctx(tmp_path))

    def test_t2v_missing_prompt_fail_closed(self, tmp_path, monkeypatch):
        # 有 provider (伪造 key) 但缺 prompt → 请求前拦截
        monkeypatch.setenv("TOGETHER_API_KEY", "fake-key")
        with pytest.raises(ValueError, match="缺 prompt"):
            _run("video_t2v", {}, {}, _ctx(tmp_path))

    def test_t2v_no_provider_fail_closed(self, tmp_path, monkeypatch):
        monkeypatch.delenv("TOGETHER_API_KEY", raising=False)
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)
        with pytest.raises(ValueError, match="未检测到扩散 provider"):
            _run("video_t2v", {"prompt": "x"}, {}, _ctx(tmp_path))

    def test_interpolate_rejects_nonpositive_fps(self, tmp_path):
        src = tmp_path / "a.mp4"
        src.write_bytes(b"fake")
        with pytest.raises(ValueError, match="fps"):
            _run("video_interpolate", {"fps": 0}, {"video": str(src)},
                 _ctx(tmp_path))

    def test_interpolate_rejects_bad_mi_mode(self, tmp_path):
        src = tmp_path / "a.mp4"
        src.write_bytes(b"fake")
        with pytest.raises(ValueError, match="mi_mode"):
            _run("video_interpolate", {"fps": 30, "mi_mode": "bogus"},
                 {"video": str(src)}, _ctx(tmp_path))

    def test_upscale_needs_dimension_or_factor(self, tmp_path):
        src = tmp_path / "a.mp4"
        src.write_bytes(b"fake")
        with pytest.raises(ValueError, match="width/height"):
            _run("video_upscale", {}, {"video": str(src)}, _ctx(tmp_path))

    def test_noise_rejects_negative_amount(self, tmp_path):
        src = tmp_path / "a.mp4"
        src.write_bytes(b"fake")
        with pytest.raises(ValueError, match="amount"):
            _run("video_noise", {"amount": -5}, {"video": str(src)},
                 _ctx(tmp_path))

    def test_fade_needs_positive_fade(self, tmp_path):
        src = tmp_path / "a.mp4"
        src.write_bytes(b"fake")
        with pytest.raises(ValueError, match="fade_in 或 fade_out"):
            _run("video_fade", {}, {"video": str(src)}, _ctx(tmp_path))

    def test_flow_rejects_bad_mode(self, tmp_path):
        src = tmp_path / "a.mp4"
        src.write_bytes(b"fake")
        with pytest.raises(ValueError, match="mode"):
            _run("video_flow", {"mode": "bogus", "fps": 30},
                 {"video": str(src)}, _ctx(tmp_path))

    def test_blend_missing_overlay_fail_closed(self, tmp_path):
        src = tmp_path / "a.mp4"
        src.write_bytes(b"fake")
        with pytest.raises(ValueError, match="缺前景视频"):
            _run("video_blend", {}, {"video": str(src)}, _ctx(tmp_path))

# ---------------------------------------------------------------------------
# img2img (图生图) + video_to_video (视频到视频) —— 本轮新增的 AI 工作流节点
# ---------------------------------------------------------------------------

class TestImg2Img:
    """img2img: 诚实边界 —— 缺源图/缺提示词 fail-closed; 后端无 image-to-image
    端点时明确报错, 绝不把原图改名冒充 AI 生图。"""

    def test_registered(self):
        assert "img2img" in COMFY_NODE_TYPES

    def test_missing_source_fail_closed(self, tmp_path):
        with pytest.raises(ValueError, match="缺源图"):
            _run("img2img", {"prompt": "a cat"}, {}, _ctx(tmp_path))

    def test_missing_prompt_fail_closed(self, tmp_path):
        src = _png(tmp_path / "s.png")
        with pytest.raises(ValueError, match="缺 prompt"):
            _run("img2img", {"image_path": src}, {}, _ctx(tmp_path))

    def test_no_endpoint_fail_closed(self, tmp_path, monkeypatch):
        """远端 DiffusionClient 只有 text_to_image / image_to_video /
        text_to_video, 无 image_to_image —— 必须明确抛错而非假成功。"""
        import tuan_cli.media.diffusion_client as dc
        monkeypatch.setattr(dc, "detect_provider", lambda prefer="auto": "together")
        monkeypatch.setenv("TOGETHER_API_KEY", "test-key")
        src = _png(tmp_path / "s.png")
        with pytest.raises(ValueError, match="image-to-image"):
            _run("img2img", {"prompt": "a cat", "image_path": src, "provider": "auto"},
                 {}, _ctx(tmp_path))


class TestVideoToVideo:
    """video_to_video: 单遍 ffmpeg 像素管线; fail-closed 校验 + 真实渲染。"""

    def test_registered(self):
        assert "video_to_video" in COMFY_NODE_TYPES

    def test_no_op_fail_closed(self, tmp_path):
        src = tmp_path / "a.mp4"
        src.write_bytes(b"fake")
        with pytest.raises(ValueError, match="未指定任何处理"):
            _run("video_to_video", {}, {"video": str(src)}, _ctx(tmp_path))

    def test_bad_speed_fail_closed(self, tmp_path):
        src = tmp_path / "a.mp4"
        src.write_bytes(b"fake")
        with pytest.raises(ValueError, match="speed 必须 > 0"):
            _run("video_to_video", {"speed": 0, "noise": 3},
                 {"video": str(src)}, _ctx(tmp_path))

    def test_real_pipeline_upscale_and_noise(self, tmp_path):
        """真实 ffmpeg: 64x48 源片 → factor=2 + noise → 128x96 产物。"""
        from tuan_cli.web.comfy_nodes import _ff_run, _vcodec
        src = tmp_path / "src.mp4"
        rc, err = _ff_run(
            ["-f", "lavfi", "-i", "testsrc=duration=0.4:size=64x48:rate=10",
             "-c:v", _vcodec(), "-pix_fmt", "yuv420p", str(src)])
        if rc != 0:
            pytest.skip(f"ffmpeg 造源视频失败: {err[:120]}")
        out = _run("video_to_video", {"factor": 2.0, "noise": 4.0},
                   {"video": str(src)}, _ctx(tmp_path))
        assert Path(out["out_path"]).exists()
        assert out["width"] == 128 and out["height"] == 96
        assert out.get("mode") == "v2v"


class TestTeamTaskNodes:
    """团队协作节点: 建任务/改派, 真实落盘共享任务板 + fail-closed。"""

    def test_registered(self):
        assert "team_task_create" in COMFY_NODE_TYPES
        assert "team_task_assign" in COMFY_NODE_TYPES

    def test_create_missing_title_fail_closed(self, tmp_path):
        import pytest
        with pytest.raises(ValueError, match="title"):
            _run("team_task_create", {"title": "  "}, {}, _ctx(tmp_path))

    def test_create_invalid_priority_fail_closed(self, tmp_path):
        import pytest
        with pytest.raises(ValueError, match="优先级"):
            _run("team_task_create", {"title": "x", "priority": "bogus"},
                 {}, _ctx(tmp_path))

    def test_assign_missing_task_id_fail_closed(self, tmp_path):
        import pytest
        with pytest.raises(ValueError, match="task_id"):
            _run("team_task_assign", {"assignee": "alice"}, {}, _ctx(tmp_path))

    def test_create_and_assign_roundtrip(self, tmp_path):
        ctx = _ctx(tmp_path)
        out = _run("team_task_create",
                   {"title": "验收出片", "priority": "high"}, {}, ctx)
        tid = out["task_id"]
        assert tid
        # 改派: 接上游 task 输出 (无需显式 task_id)
        res = _run("team_task_assign", {"assignee": "alice"},
                   {"task": out}, ctx)
        assert res["task"]["assignee"] == "alice"
        # 落盘校验: 共享任务板里确有此任务
        from tuan_cli.core.task_board import load_task_board
        board = load_task_board(str(tmp_path))
        t = board.get_task(tid)
        assert t is not None and t["assignee"] == "alice"
        assert t["priority"] == "high"


# ---------------------------------------------------------------------------
# 视频专业节点 (保存/音频/转场/几何/调色/水印/循环/帧回灌/封面) + 本地 ComfyUI
# ---------------------------------------------------------------------------

class TestVideoProNodes:
    """新增视频节点的注册 / fail-closed / 真实 ffmpeg 落地。"""

    def test_all_registered(self):
        for t in ("comfyui_run", "video_save", "video_preview",
                  "video_extract_audio", "video_add_audio", "video_transition",
                  "video_crop", "video_rotate", "video_color", "video_watermark",
                  "video_loop", "video_from_frames", "video_thumbnail"):
            assert t in COMFY_NODE_TYPES

    # -- fail-closed (不依赖 ffmpeg 真实产物) ----------------------------

    def test_missing_video_fail_closed(self, tmp_path):
        # video_rotate 先校验旋转参数 (fail-fast), 故这里给合法 rotate
        cases = {
            "video_save": {}, "video_extract_audio": {}, "video_add_audio": {},
            "video_rotate": {"rotate": 90}, "video_watermark": {},
            "video_loop": {}, "video_thumbnail": {},
        }
        for t, params in cases.items():
            with pytest.raises(ValueError, match="缺有效输入视频"):
                _run(t, params, {}, _ctx(tmp_path))

    def test_transition_needs_two_clips(self, tmp_path):
        src = tmp_path / "a.mp4"
        src.write_bytes(b"fake")
        with pytest.raises(ValueError, match="缺第二路"):
            _run("video_transition", {}, {"video1": str(src)}, _ctx(tmp_path))

    def test_transition_rejects_bad_type(self, tmp_path):
        src = tmp_path / "a.mp4"
        src.write_bytes(b"fake")
        with pytest.raises(ValueError, match="未知转场"):
            _run("video_transition", {"type": "bogus"},
                 {"video1": str(src), "video2": str(src)}, _ctx(tmp_path))

    def test_crop_needs_size_or_aspect(self, tmp_path):
        src = tmp_path / "a.mp4"
        src.write_bytes(b"fake")
        with pytest.raises(ValueError, match=r"width\+height 或 aspect_ratio"):
            _run("video_crop", {}, {"video": str(src)}, _ctx(tmp_path))

    def test_rotate_rejects_bad_angle(self, tmp_path):
        src = tmp_path / "a.mp4"
        src.write_bytes(b"fake")
        with pytest.raises(ValueError, match="0/90/180/270"):
            _run("video_rotate", {"rotate": 45}, {"video": str(src)}, _ctx(tmp_path))

    def test_rotate_noop_fail_closed(self, tmp_path):
        src = tmp_path / "a.mp4"
        src.write_bytes(b"fake")
        with pytest.raises(ValueError, match="未指定旋转"):
            _run("video_rotate", {"rotate": 0}, {"video": str(src)}, _ctx(tmp_path))

    def test_color_noop_fail_closed(self, tmp_path):
        src = tmp_path / "a.mp4"
        src.write_bytes(b"fake")
        with pytest.raises(ValueError, match="未指定任何调色"):
            _run("video_color", {}, {"video": str(src)}, _ctx(tmp_path))

    def test_color_bad_range(self, tmp_path):
        src = tmp_path / "a.mp4"
        src.write_bytes(b"fake")
        with pytest.raises(ValueError, match="contrast"):
            _run("video_color", {"contrast": 9}, {"video": str(src)}, _ctx(tmp_path))

    def test_watermark_needs_image(self, tmp_path):
        src = tmp_path / "a.mp4"
        src.write_bytes(b"fake")
        with pytest.raises(ValueError, match="缺水印图片"):
            _run("video_watermark", {}, {"video": str(src)}, _ctx(tmp_path))

    def test_loop_needs_count_ge_2(self, tmp_path):
        src = tmp_path / "a.mp4"
        src.write_bytes(b"fake")
        with pytest.raises(ValueError, match="count"):
            _run("video_loop", {"count": 1}, {"video": str(src)}, _ctx(tmp_path))

    def test_from_frames_needs_frames(self, tmp_path):
        with pytest.raises(ValueError, match="无有效帧"):
            _run("video_from_frames", {}, {}, _ctx(tmp_path))

    def test_thumbnail_rejects_negative_t(self, tmp_path):
        src = tmp_path / "a.mp4"
        src.write_bytes(b"fake")
        with pytest.raises(ValueError, match="不能为负"):
            _run("video_thumbnail", {"t": -1}, {"video": str(src)}, _ctx(tmp_path))

    def test_add_audio_needs_audio(self, tmp_path):
        src = tmp_path / "a.mp4"
        src.write_bytes(b"fake")
        with pytest.raises(ValueError, match="缺有效音轨"):
            _run("video_add_audio", {}, {"video": str(src)}, _ctx(tmp_path))

    # -- 真实 ffmpeg 端到端 ------------------------------------------------

    def _make_src(self, tmp_path):
        from tuan_cli.web.comfy_nodes import _ff_run, _vcodec
        src = tmp_path / "src.mp4"
        rc, err = _ff_run(
            ["-f", "lavfi", "-i", "testsrc=duration=0.6:size=64x48:rate=10",
             "-f", "lavfi", "-i", "sine=frequency=440:duration=0.6",
             "-c:v", _vcodec(), "-c:a", "aac", "-shortest",
             "-pix_fmt", "yuv420p", str(src)])
        if rc != 0:
            pytest.skip(f"ffmpeg 造源视频失败: {err[:120]}")
        return str(src)

    def test_real_audio_nodes(self, tmp_path):
        src = self._make_src(tmp_path)
        ctx = _ctx(tmp_path)
        ext = _run("video_extract_audio", {"format": "m4a"}, {"video": src}, ctx)
        assert Path(ext["out_path"]).is_file() and ext["format"] == "m4a"
        mux = _run("video_add_audio", {"mode": "replace", "loop": "true"},
                   {"video": src, "audio": src}, ctx)
        assert Path(mux["out_path"]).is_file() and mux["has_audio"] is True
        mix = _run("video_add_audio", {"mode": "mix", "loop": "false"},
                   {"video": src, "audio": src}, ctx)
        assert Path(mix["out_path"]).is_file() and mix["mode"] == "mix"

    def test_real_transition_and_geometry(self, tmp_path):
        src = self._make_src(tmp_path)
        ctx = _ctx(tmp_path)
        tr = _run("video_transition", {"type": "fade", "duration": 0.2},
                  {"video1": src, "video2": src}, ctx)
        assert Path(tr["out_path"]).is_file()
        assert tr["transition"] == "fade" and tr["has_audio"] is True
        crop = _run("video_crop", {"aspect_ratio": "9:16"}, {"video": src}, ctx)
        assert Path(crop["out_path"]).is_file()
        assert crop["width"] < crop["height"]  # 竖屏
        rot = _run("video_rotate", {"rotate": 90}, {"video": src}, ctx)
        assert (rot["width"], rot["height"]) == (48, 64)
        col = _run("video_color", {"brightness": 0.1}, {"video": src}, ctx)
        assert Path(col["out_path"]).is_file() and col["filter"] in ("eq", "curves")

    def test_real_watermark_loop_thumbnail(self, tmp_path):
        src = self._make_src(tmp_path)
        ctx = _ctx(tmp_path)
        wm = tmp_path / "wm.png"
        Image.new("RGBA", (16, 16), (255, 0, 0, 255)).save(wm)
        out = _run("video_watermark",
                   {"position": "bottomright", "scale": 0.2},
                   {"video": src, "image": str(wm)}, ctx)
        assert Path(out["out_path"]).is_file()
        loop = _run("video_loop", {"count": 2}, {"video": src}, ctx)
        assert Path(loop["out_path"]).is_file() and loop["loops"] == 2
        assert loop["duration"] > 1.0  # 0.6s × 2
        thumb = _run("video_thumbnail", {"t": 0.1}, {"video": src}, ctx)
        assert Path(thumb["out_path"]).is_file()

    def test_real_frames_roundtrip_and_save(self, tmp_path):
        src = self._make_src(tmp_path)
        ctx = _ctx(tmp_path)
        frames = _run("video_frames", {"fps": 4}, {"video": src}, ctx)
        assert frames["count"] >= 1
        back = _run("video_from_frames", {"fps": 4},
                    {"frames": frames, "audio": src}, ctx)
        assert Path(back["out_path"]).is_file() and back["with_audio"] is True
        saved = _run("video_save", {"filename_prefix": "final"}, {"video": src}, ctx)
        assert saved["saved"] is True and "final" in saved["media_rel"]
        prev = _run("video_preview", {}, {"video": src}, ctx)
        assert prev["preview"] is True and Path(prev["out_path"]).is_file()
        # 已在 media/ 下的输入 → preview 原地返回, 不产生副本
        inside = tmp_path / "media" / "inside.mp4"
        inside.write_bytes(Path(src).read_bytes())
        prev2 = _run("video_preview", {}, {"video": str(inside)}, ctx)
        assert prev2["saved"] is False and prev2["out_path"] == str(inside)

    def test_real_concat_normalizes_resolution(self, tmp_path):
        from tuan_cli.web.comfy_nodes import _ff_run, _vcodec
        a = self._make_src(tmp_path)
        b = tmp_path / "b.mp4"
        rc, _ = _ff_run(["-f", "lavfi", "-i",
                         "testsrc2=duration=0.4:size=96x72:rate=12",
                         "-c:v", _vcodec(), "-pix_fmt", "yuv420p", str(b)])
        if rc != 0:
            pytest.skip("ffmpeg 造第二段失败")
        out = _run("video_concat", {}, {"clips": [a, str(b)]}, _ctx(tmp_path))
        assert Path(out["out_path"]).is_file()
        assert out["width"] == 64 and out["height"] == 48  # 归一化到首片


class TestComfyUIRunNode:
    """comfyui_run: workflow 校验 + 委托客户端 (不触网)。"""

    def test_missing_workflow_fail_closed(self, tmp_path):
        with pytest.raises(ValueError, match="缺 workflow"):
            _run("comfyui_run", {}, {}, _ctx(tmp_path))

    def test_ui_workflow_fail_closed(self, tmp_path):
        with pytest.raises(ValueError, match="UI 格式"):
            _run("comfyui_run", {"workflow": {"nodes": [], "links": []}},
                 {}, _ctx(tmp_path))

    def test_offline_server_fail_closed(self, tmp_path):
        wf = {"3": {"class_type": "KSampler", "inputs": {}}}
        with pytest.raises(ValueError, match="无法连接"):
            _run("comfyui_run",
                 {"workflow": wf, "server": "http://127.0.0.1:1",
                  "timeout": 1, "http_timeout": 0.5},
                 {}, _ctx(tmp_path))

    def test_delegates_and_injects_placeholders(self, tmp_path, monkeypatch):
        import tuan_cli.media.comfy_client as cc
        captured = {}

        def fake_run(self, workflow, workspace, **kw):
            captured["workflow"] = workflow
            captured["kw"] = kw
            return {"out_path": str(tmp_path / "o.mp4"), "media_rel": "o.mp4",
                    "kind": "video", "prompt_id": "p", "video": "x"}

        monkeypatch.setattr(cc.ComfyUIClient, "run", fake_run)
        wf = {"6": {"class_type": "CLIPTextEncode",
                    "inputs": {"text": "{{prompt}}"}},
              "7": {"class_type": "LoadImage", "inputs": {"image": "{{image}}"}}}
        img = _png(tmp_path / "in.png")
        out = _run("comfyui_run",
                   {"workflow": wf, "prompt": "a cat", "image_path": img,
                    "output_node": "9"},
                   {}, _ctx(tmp_path))
        assert out["prompt_id"] == "p"
        assert captured["workflow"]["6"]["inputs"]["text"] == "a cat"
        assert captured["workflow"]["7"]["inputs"]["image"] == img
        assert captured["kw"]["only_nodes"] == ["9"]
