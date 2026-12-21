# -*- coding: utf-8 -*-
"""自研本地推理节点在数据流图中的端到端测试 (tiny ONNX, 真实 ORT)。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tuan_cli.web.graph_api import run_graph

pytest.importorskip("torch", reason="tiny ONNX 模型辅助需要 torch 导出")

from _tiny_onnx import build_tiny_model


@pytest.fixture(scope="module")
def tiny_root(tmp_path_factory):
    return build_tiny_model(tmp_path_factory.mktemp("tiny_nodes"))


def _port(name: str) -> dict:
    return {"name": name, "ptype": "any"}


def _graph(model_path: str) -> dict:
    """loader → clip/latent → ksampler → vae_decode。"""
    return {
        "nodes": [
            {"node_id": "loader", "ntype": "local_checkpoint_loader",
             "params": {"model_path": model_path}, "inputs": [],
             "outputs": [_port("model")]},
            {"node_id": "clip", "ntype": "local_clip_encode",
             "params": {"text": "a cat", "negative": "blurry"},
             "inputs": [_port("model")], "outputs": [_port("conditioning")]},
            {"node_id": "latent", "ntype": "local_empty_latent",
             "params": {"width": 64, "height": 64, "batch_size": 1},
             "inputs": [], "outputs": [_port("latent")]},
            {"node_id": "sample", "ntype": "local_ksampler",
             "params": {"steps": 4, "cfg": 1.0, "seed": 42, "sampler": "euler"},
             "inputs": [_port("model"), _port("positive"), _port("latent")],
             "outputs": [_port("latent")]},
            {"node_id": "decode", "ntype": "local_vae_decode", "params": {},
             "inputs": [_port("model"), _port("latent")],
             "outputs": [_port("image")]},
        ],
        "edges": [
            {"src_node": "loader", "src_port": "model",
             "dst_node": "clip", "dst_port": "model"},
            {"src_node": "loader", "src_port": "model",
             "dst_node": "sample", "dst_port": "model"},
            {"src_node": "clip", "src_port": "conditioning",
             "dst_node": "sample", "dst_port": "positive"},
            {"src_node": "latent", "src_port": "latent",
             "dst_node": "sample", "dst_port": "latent"},
            {"src_node": "loader", "src_port": "model",
             "dst_node": "decode", "dst_port": "model"},
            {"src_node": "sample", "src_port": "latent",
             "dst_node": "decode", "dst_port": "latent"},
        ],
    }


def test_graph_t2i_chain(tiny_root, tmp_path):
    out = run_graph(_graph(str(tiny_root)), workspace=str(tmp_path))
    results = out["results"]
    # 所有节点结果必须 JSON 安全 (前端/运行历史依赖)
    json.dumps(results, ensure_ascii=False)
    decode = results["decode"]
    assert decode["count"] == 1
    assert Path(decode["out_path"]).is_file()
    assert decode["width"] == 64 and decode["height"] == 64
    assert Path(results["sample"]["latent_path"]).is_file()
    assert Path(results["clip"]["cond_path"]).is_file()


def test_graph_t2i_seed_minus_one_is_random(tiny_root, tmp_path):
    """ComfyUI 惯例 seed=-1 = 随机: 不崩溃, 且两次结果不同。

    回归: seed=-1 曾被当作合法种子传给 ``np.random.default_rng(-1)``,
    直接抛 ``ValueError`` 使导入的 KSampler 崩溃 (负 seed 是 ComfyUI 默认)。
    """
    def run(seed):
        data = {
            "nodes": [
                {"node_id": "loader", "ntype": "local_checkpoint_loader",
                 "params": {"model_path": str(tiny_root)}, "inputs": [],
                 "outputs": [_port("model")]},
                {"node_id": "t2i", "ntype": "local_t2i",
                 "params": {"prompt": "a cat", "width": 64, "height": 64,
                            "steps": 4, "cfg": 1.0, "seed": seed},
                 "inputs": [_port("model")], "outputs": [_port("image")]},
            ],
            "edges": [{"src_node": "loader", "src_port": "model",
                       "dst_node": "t2i", "dst_port": "model"}],
        }
        out = run_graph(data, workspace=str(tmp_path))
        return Path(out["results"]["t2i"]["out_path"]).read_bytes()

    a = run(-1)
    b = run(-1)
    assert a != b, "seed=-1 两次应产生不同随机图"
    assert run(42) == run(42), "固定正 seed 应确定"


def test_graph_model_scan(tiny_root, tmp_path):
    data = {
        "nodes": [
            {"node_id": "scan", "ntype": "local_model_scan",
             "params": {"dirs": [str(tiny_root)]}, "inputs": [],
             "outputs": [_port("models")]},
        ],
        "edges": [],
    }
    out = run_graph(data, workspace=str(tmp_path))
    scan = out["results"]["scan"]
    assert scan["count"] >= 1
    assert any(m["name"] == "tiny-sd15" for m in scan["models"])


def test_graph_t2i_one_shot(tiny_root, tmp_path):
    data = {
        "nodes": [
            {"node_id": "loader", "ntype": "local_checkpoint_loader",
             "params": {"model_path": str(tiny_root)}, "inputs": [],
             "outputs": [_port("model")]},
            {"node_id": "t2i", "ntype": "local_t2i",
             "params": {"prompt": "a cat", "width": 64, "height": 64,
                        "steps": 4, "cfg": 1.0, "seed": 7},
             "inputs": [_port("model")], "outputs": [_port("image")]},
        ],
        "edges": [{"src_node": "loader", "src_port": "model",
                   "dst_node": "t2i", "dst_port": "model"}],
    }
    out = run_graph(data, workspace=str(tmp_path))
    assert Path(out["results"]["t2i"]["out_path"]).is_file()


def test_graph_img2img(tiny_root, tmp_path):
    from PIL import Image

    src = tmp_path / "src.png"
    Image.fromarray(
        __import__("numpy").full((64, 64, 3), 128, dtype="uint8"), mode="RGB"
    ).save(src)
    data = {
        "nodes": [
            {"node_id": "loader", "ntype": "local_checkpoint_loader",
             "params": {"model_path": str(tiny_root)}, "inputs": [],
             "outputs": [_port("model")]},
            {"node_id": "i2i", "ntype": "local_img2img",
             "params": {"prompt": "a red square", "image_path": str(src),
                        "steps": 4, "cfg": 1.0, "denoise": 0.5, "seed": 3},
             "inputs": [_port("model")], "outputs": [_port("image")]},
        ],
        "edges": [{"src_node": "loader", "src_port": "model",
                   "dst_node": "i2i", "dst_port": "model"}],
    }
    out = run_graph(data, workspace=str(tmp_path))
    assert Path(out["results"]["i2i"]["out_path"]).is_file()


def test_graph_vae_encode_then_sample(tiny_root, tmp_path):
    from PIL import Image
    import numpy as np

    src = tmp_path / "src.png"
    Image.fromarray(np.full((64, 64, 3), 90, dtype=np.uint8), mode="RGB").save(src)
    data = {
        "nodes": [
            {"node_id": "loader", "ntype": "local_checkpoint_loader",
             "params": {"model_path": str(tiny_root)}, "inputs": [],
             "outputs": [_port("model")]},
            {"node_id": "enc", "ntype": "local_vae_encode",
             "params": {"image_path": str(src)}, "inputs": [_port("model")],
             "outputs": [_port("latent")]},
            {"node_id": "sample", "ntype": "local_ksampler",
             "params": {"prompt": "a cat", "steps": 4, "cfg": 1.0,
                        "seed": 1, "denoise": 0.5},
             "inputs": [_port("model"), _port("latent")],
             "outputs": [_port("latent")]},
            {"node_id": "decode", "ntype": "local_vae_decode", "params": {},
             "inputs": [_port("model"), _port("latent")],
             "outputs": [_port("image")]},
        ],
        "edges": [
            {"src_node": "loader", "src_port": "model",
             "dst_node": "enc", "dst_port": "model"},
            {"src_node": "loader", "src_port": "model",
             "dst_node": "sample", "dst_port": "model"},
            {"src_node": "enc", "src_port": "latent",
             "dst_node": "sample", "dst_port": "latent"},
            {"src_node": "loader", "src_port": "model",
             "dst_node": "decode", "dst_port": "model"},
            {"src_node": "sample", "src_port": "latent",
             "dst_node": "decode", "dst_port": "latent"},
        ],
    }
    out = run_graph(data, workspace=str(tmp_path))
    assert Path(out["results"]["decode"]["out_path"]).is_file()
    assert out["results"]["sample"]["denoise"] == 0.5


def test_graph_clip_encode_segments_wire_to_ksampler(tiny_root, tmp_path):
    """时间窗分段: local_clip_encode.segments → local_ksampler 重建 Conditioning。

    回归: 节点层此前把 conditioning 丢成裸张量 (只读 .npy), 使后端已接线的
    start_percent/end_percent 时间窗选择 (select_at) 在节点图路径形同虚设。
    现在 segments 走 JSON 安全描述, ksampler 重建容器并传给 model.sample。
    """
    data = {
        "nodes": [
            {"node_id": "loader", "ntype": "local_checkpoint_loader",
             "params": {"model_path": str(tiny_root)}, "inputs": [],
             "outputs": [_port("model")]},
            {"node_id": "clip", "ntype": "local_clip_encode",
             "params": {"text": "a cat",
                        "segments": [
                            {"text": "red sky", "start_percent": 0.0,
                             "end_percent": 0.4},
                            {"text": "blue ground", "start_percent": 0.6,
                             "end_percent": 1.0},
                        ]},
             "inputs": [_port("model")], "outputs": [_port("conditioning")]},
            {"node_id": "latent", "ntype": "local_empty_latent",
             "params": {"width": 64, "height": 64, "batch_size": 1},
             "inputs": [], "outputs": [_port("latent")]},
            {"node_id": "sample", "ntype": "local_ksampler",
             "params": {"steps": 4, "cfg": 7.0, "seed": 42,
                        "sampler": "euler"},
             "inputs": [_port("model"), _port("positive"), _port("latent")],
             "outputs": [_port("latent")]},
        ],
        "edges": [
            {"src_node": "loader", "src_port": "model",
             "dst_node": "clip", "dst_port": "model"},
            {"src_node": "loader", "src_port": "model",
             "dst_node": "sample", "dst_port": "model"},
            {"src_node": "clip", "src_port": "conditioning",
             "dst_node": "sample", "dst_port": "positive"},
            {"src_node": "latent", "src_port": "latent",
             "dst_node": "sample", "dst_port": "latent"},
        ],
    }
    out = run_graph(data, workspace=str(tmp_path))
    sample = out["results"]["sample"]
    # 容器被重建 (2 段), 时间窗真正驱动采样而非被丢弃
    assert sample["segment_count"] == 2
    assert "latent_path" in sample


def test_graph_clip_encode_segments_invalid_window_fail_closed(tiny_root, tmp_path):
    """非法时间窗 (start≥end) 必须在编码入口 fail-closed。

    回归: 此前时间窗直接塞 meta, 绕过 set_timestep_range 校验, 非法窗口会让
    select_at 永不命中 → 该段静默无效, 用户以为分段生效了其实没有。
    """
    data = {
        "nodes": [
            {"node_id": "loader", "ntype": "local_checkpoint_loader",
             "params": {"model_path": str(tiny_root)}, "inputs": [],
             "outputs": [_port("model")]},
            {"node_id": "clip", "ntype": "local_clip_encode",
             "params": {"text": "a cat",
                        "segments": [
                            {"text": "bad", "start_percent": 1.0,
                             "end_percent": 0.0},
                        ]},
             "inputs": [_port("model")], "outputs": [_port("conditioning")]},
        ],
        "edges": [
            {"src_node": "loader", "src_port": "model",
             "dst_node": "clip", "dst_port": "model"},
        ],
    }
    with pytest.raises(ValueError, match="时间窗非法"):
        run_graph(data, workspace=str(tmp_path))


def test_graph_missing_model_fail_closed(tmp_path):
    data = {
        "nodes": [
            {"node_id": "t2i", "ntype": "local_t2i",
             "params": {"prompt": "x"}, "inputs": [], "outputs": [_port("image")]},
        ],
        "edges": [],
    }
    with pytest.raises(ValueError, match="缺 model"):
        run_graph(data, workspace=str(tmp_path))


def test_graph_frames_t2i(tiny_root, tmp_path):
    data = {
        "nodes": [
            {"node_id": "loader", "ntype": "local_checkpoint_loader",
             "params": {"model_path": str(tiny_root)}, "inputs": [],
             "outputs": [_port("model")]},
            {"node_id": "frames", "ntype": "local_frames_t2i",
             "params": {"prompts": "a cat|a dog|a bird", "width": 64,
                        "height": 64, "steps": 2, "cfg": 1.0, "seed": 5,
                        "fps": 8},
             "inputs": [_port("model")], "outputs": [_port("frames")]},
        ],
        "edges": [{"src_node": "loader", "src_port": "model",
                   "dst_node": "frames", "dst_port": "model"}],
    }
    out = run_graph(data, workspace=str(tmp_path))
    res = out["results"]["frames"]
    json.dumps(res, ensure_ascii=False)
    assert res["count"] == 3 and res["fps"] == 8
    assert len(res["frames"]) == 3
    assert all(Path(p).is_file() for p in res["frames"])


def test_graph_frames_i2i(tiny_root, tmp_path):
    from PIL import Image
    import numpy as np

    paths = []
    for i, color in enumerate((60, 180)):
        p = tmp_path / f"f{i}.png"
        Image.fromarray(np.full((64, 64, 3), color, dtype=np.uint8),
                        mode="RGB").save(p)
        paths.append(str(p))
    data = {
        "nodes": [
            {"node_id": "loader", "ntype": "local_checkpoint_loader",
             "params": {"model_path": str(tiny_root)}, "inputs": [],
             "outputs": [_port("model")]},
            {"node_id": "restyle", "ntype": "local_frames_i2i",
             "params": {"prompt": "anime style", "frames": paths,
                        "steps": 2, "cfg": 1.0, "denoise": 0.5, "seed": 1},
             "inputs": [_port("model")], "outputs": [_port("frames")]},
        ],
        "edges": [{"src_node": "loader", "src_port": "model",
                   "dst_node": "restyle", "dst_port": "model"}],
    }
    out = run_graph(data, workspace=str(tmp_path))
    res = out["results"]["restyle"]
    assert res["count"] == 2 and res["src_count"] == 2
    assert all(Path(p).is_file() for p in res["frames"])


def test_graph_local_t2v_to_mp4(tiny_root, tmp_path):
    """完整本地链路: 逐帧扩散 → video_from_frames → mp4。"""
    from tuan_cli.web.code_anim_render import find_ffmpeg

    if not find_ffmpeg():
        pytest.skip("ffmpeg 不可用")
    data = {
        "nodes": [
            {"node_id": "loader", "ntype": "local_checkpoint_loader",
             "params": {"model_path": str(tiny_root)}, "inputs": [],
             "outputs": [_port("model")]},
            {"node_id": "frames", "ntype": "local_frames_t2i",
             "params": {"prompts": "a cat|a dog", "width": 64, "height": 64,
                        "steps": 2, "cfg": 1.0, "seed": 2, "fps": 4},
             "inputs": [_port("model")], "outputs": [_port("frames")]},
            {"node_id": "video", "ntype": "video_from_frames",
             "params": {"fps": 4},
             "inputs": [_port("frames",), _port("audio")],
             "outputs": [_port("video")]},
        ],
        "edges": [
            {"src_node": "loader", "src_port": "model",
             "dst_node": "frames", "dst_port": "model"},
            {"src_node": "frames", "src_port": "frames",
             "dst_node": "video", "dst_port": "frames"},
        ],
    }
    out = run_graph(data, workspace=str(tmp_path))
    video = out["results"]["video"]
    assert Path(video["out_path"]).is_file()
    assert Path(video["out_path"]).stat().st_size > 100


def test_graph_inpaint(tiny_root, tmp_path):
    from PIL import Image
    import numpy as np

    src = tmp_path / "src.png"
    Image.fromarray(np.full((64, 64, 3), 90, dtype=np.uint8), mode="RGB").save(src)
    mask = tmp_path / "mask.png"
    m = Image.new("L", (64, 64), 0)
    for x in range(24, 40):
        for y in range(24, 40):
            m.putpixel((x, y), 255)
    m.save(mask)
    data = {
        "nodes": [
            {"node_id": "loader", "ntype": "local_checkpoint_loader",
             "params": {"model_path": str(tiny_root)}, "inputs": [],
             "outputs": [_port("model")]},
            {"node_id": "inpaint", "ntype": "local_inpaint",
             "params": {"prompt": "a red flower", "image_path": str(src),
                        "mask_path": str(mask), "steps": 2, "cfg": 1.0,
                        "denoise": 0.5, "seed": 3},
             "inputs": [_port("model")], "outputs": [_port("image")]},
        ],
        "edges": [{"src_node": "loader", "src_port": "model",
                   "dst_node": "inpaint", "dst_port": "model"}],
    }
    out = run_graph(data, workspace=str(tmp_path))
    res = out["results"]["inpaint"]
    assert Path(res["out_path"]).is_file()
    assert res["src"] == str(src) and res["mask"] == str(mask)
    assert res["denoise"] == 0.5
