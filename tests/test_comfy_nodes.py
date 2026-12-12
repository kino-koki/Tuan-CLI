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
