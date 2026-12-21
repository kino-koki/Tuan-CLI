# -*- coding: utf-8 -*-
"""自研本地图像 / latent / 条件 / ONNX 超分节点测试 (纯本地, 无网络)。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from tuan_cli.web.dataflow_graph import DataFlowGraph
from tuan_cli.web.graph_api import suite_exec_fn

pytest.importorskip("torch", reason="tiny ONNX 模型辅助需要 torch 导出")

from _tiny_onnx import build_tiny_model


def _run(ntype, params, inputs, ws):
    g = DataFlowGraph()
    n = g.add_node("n", ntype, params)
    return suite_exec_fn(n, inputs, {"graph": type("G", (), {"workspace": str(ws)})()})


def _img(path: Path, size=(64, 48), color=(120, 60, 30, 255)) -> str:
    Image.new("RGBA", size, color).save(path)
    return str(path)


def _npy(path: Path, arr) -> str:
    np.save(path, np.asarray(arr, dtype=np.float32))
    return str(path)


# ---------------------------------------------------------------------------
# 图像
# ---------------------------------------------------------------------------

def test_image_scale_modes(tmp_path):
    src = _img(tmp_path / "a.png")
    out = _run("local_image_scale", {"width": 32, "height": 32, "mode": "stretch"},
               {"image": src}, tmp_path)
    assert out["width"] == 32 and out["height"] == 32
    assert Path(out["out_path"]).is_file()
    fit = _run("local_image_scale", {"width": 32, "height": 32, "mode": "fit"},
               {"image": src}, tmp_path)
    assert fit["width"] <= 32 and fit["height"] <= 32
    pad = _run("local_image_scale", {"width": 32, "height": 32, "mode": "pad"},
               {"image": src}, tmp_path)
    assert pad["width"] == 32 and pad["height"] == 32


def test_image_scale_factor_and_fail_closed(tmp_path):
    src = _img(tmp_path / "a.png")
    out = _run("local_image_scale", {"factor": 0.5}, {"image": src}, tmp_path)
    assert out["width"] == 32 and out["height"] == 24
    with pytest.raises(ValueError, match="width"):
        _run("local_image_scale", {}, {"image": src}, tmp_path)


def test_image_crop_and_pad(tmp_path):
    src = _img(tmp_path / "a.png")
    out = _run("local_image_crop", {"x": 8, "y": 8, "width": 16, "height": 16},
               {"image": src}, tmp_path)
    assert out["width"] == 16 and out["height"] == 16
    pad = _run("local_image_crop",
               {"x": 0, "y": 0, "width": 16, "height": 16, "mode": "pad"},
               {"image": src}, tmp_path)
    assert pad["width"] == 16


def test_image_blend_and_invert(tmp_path):
    a = _img(tmp_path / "a.png", color=(255, 0, 0, 255))
    b = _img(tmp_path / "b.png", color=(0, 0, 255, 255))
    mixed = _run("local_image_blend", {"factor": 0.5},
                 {"image1": a, "image2": b}, tmp_path)
    assert Path(mixed["out_path"]).is_file()
    inv = _run("local_image_invert", {}, {"image": a}, tmp_path)
    px = Image.open(inv["out_path"]).getpixel((0, 0))
    assert px[0] < 20  # 255 → ~0


def test_image_composite_mask(tmp_path):
    base = _img(tmp_path / "base.png", color=(0, 0, 0, 255))
    over = _img(tmp_path / "over.png", color=(255, 255, 255, 255))
    mask = tmp_path / "mask.png"
    Image.new("L", (64, 48), 255).save(mask)
    out = _run("local_image_composite", {},
               {"image": base, "overlay": over, "mask": str(mask)}, tmp_path)
    assert Image.open(out["out_path"]).getpixel((0, 0))[0] > 200


def test_image_sharpen_blur(tmp_path):
    src = _img(tmp_path / "a.png")
    assert Path(_run("local_image_sharpen", {"radius": 1.5},
                     {"image": src}, tmp_path)["out_path"]).is_file()
    assert Path(_run("local_image_blur", {"radius": 1.5},
                     {"image": src}, tmp_path)["out_path"]).is_file()
    with pytest.raises(ValueError, match="radius"):
        _run("local_image_blur", {"radius": 0}, {"image": src}, tmp_path)


def test_image_mask_roundtrip(tmp_path):
    src = _img(tmp_path / "a.png", color=(128, 128, 128, 255))
    mask = _run("local_image_to_mask", {"channel": "luma"},
                {"image": src}, tmp_path)
    assert Path(mask["out_path"]).is_file()
    back = _run("local_mask_to_image", {}, {"mask": mask["out_path"]}, tmp_path)
    assert Path(back["out_path"]).is_file()
    inv = _run("local_image_to_mask", {"channel": "luma", "invert": True},
               {"image": src}, tmp_path)
    assert Image.open(inv["out_path"]).getpixel((0, 0))[0] < 140


def test_mask_composite(tmp_path):
    a = tmp_path / "a.png"
    b = tmp_path / "b.png"
    Image.new("L", (32, 32), 0).convert("RGB").save(a)
    Image.new("L", (32, 32), 255).convert("RGB").save(b)
    union = _run("local_mask_composite", {"op": "union"},
                 {"mask1": str(a), "mask2": str(b)}, tmp_path)
    assert Image.open(union["out_path"]).getpixel((0, 0))[0] > 200
    inter = _run("local_mask_composite", {"op": "intersect"},
                 {"mask1": str(a), "mask2": str(b)}, tmp_path)
    assert Image.open(inter["out_path"]).getpixel((0, 0))[0] < 10
    with pytest.raises(ValueError, match="mask 组合"):
        _run("local_mask_composite", {"op": "bogus"},
             {"mask1": str(a), "mask2": str(b)}, tmp_path)


# ---------------------------------------------------------------------------
# latent / conditioning
# ---------------------------------------------------------------------------

def test_latent_upscale_composite_repeat(tmp_path):
    z = np.random.randn(1, 4, 8, 8).astype(np.float32)
    p = _npy(tmp_path / "z.npy", z)
    up = _run("local_latent_upscale", {"factor": 2}, {"latent": p}, tmp_path)
    assert up["shape"] == [1, 4, 16, 16]
    assert np.load(up["latent_path"]).shape == (1, 4, 16, 16)
    mix = _run("local_latent_composite", {"factor": 0.25},
               {"latent1": p, "latent2": p}, tmp_path)
    assert np.allclose(np.load(mix["latent_path"]), z)
    rep = _run("local_latent_repeat", {"batch_size": 3}, {"latent": p}, tmp_path)
    assert rep["shape"] == [3, 4, 8, 8]
    with pytest.raises(ValueError, match="factor"):
        _run("local_latent_upscale", {"factor": 1}, {"latent": p}, tmp_path)


def test_conditioning_combine_and_average(tmp_path):
    c1 = np.ones((1, 77, 32), dtype=np.float32)
    c2 = np.zeros((1, 77, 32), dtype=np.float32)
    p1 = _npy(tmp_path / "c1.npy", c1)
    p2 = _npy(tmp_path / "c2.npy", c2)
    d1 = {"cond_path": p1, "uncond_path": p1}
    d2 = {"cond_path": p2, "uncond_path": p2}
    mixed = _run("local_conditioning_combine", {"ratio": 0.25},
                 {"conditioning1": d1, "conditioning2": d2}, tmp_path)
    assert np.allclose(np.load(mixed["cond_path"]), 0.75)
    avg = _run("local_conditioning_average", {},
               {"conditioning1": d1, "conditioning2": d2}, tmp_path)
    assert np.allclose(np.load(avg["cond_path"]), 0.5)


# ---------------------------------------------------------------------------
# ONNX 超分 / 模型校验
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def tiny_upscaler(tmp_path_factory):
    import torch
    import torch.nn as nn

    root = tmp_path_factory.mktemp("upscaler")

    class Up(nn.Module):
        def __init__(self):
            super().__init__()
            self.up = nn.ConvTranspose2d(3, 3, 2, stride=2)

        def forward(self, x):
            return torch.sigmoid(self.up(x))

    path = root / "up.onnx"
    torch.onnx.export(Up(), (torch.randn(1, 3, 16, 16),), str(path),
                      input_names=["image"], output_names=["out"],
                      opset_version=17, dynamo=False,
                      dynamic_axes={"image": {0: "b", 2: "h", 3: "w"},
                                    "out": {0: "b", 2: "oh", 3: "ow"}})
    return path


def test_upscale_onnx(tmp_path, tiny_upscaler):
    src = _img(tmp_path / "a.png", size=(16, 16))
    out = _run("local_upscale_onnx", {"model_path": str(tiny_upscaler)},
               {"image": src}, tmp_path)
    assert out["width"] == 32 and out["height"] == 32
    assert Path(out["out_path"]).is_file()
    with pytest.raises(ValueError, match="model_path"):
        _run("local_upscale_onnx", {}, {"image": src}, tmp_path)


@pytest.fixture(scope="module")
def local_upscaler(tmp_path_factory):
    """局部感受野超分模型 (PixelShuffle, 感受野=1): 分块应与整图逐像素一致。"""
    import torch
    import torch.nn as nn

    root = tmp_path_factory.mktemp("local_up")

    class Up(nn.Module):
        def __init__(self):
            super().__init__()
            self.conv = nn.Conv2d(3, 12, 3, padding=1)
            self.shuffle = nn.PixelShuffle(2)

        def forward(self, x):
            return torch.sigmoid(self.shuffle(self.conv(x)))

    path = root / "local_up.onnx"
    torch.onnx.export(Up(), (torch.randn(1, 3, 16, 16),), str(path),
                      input_names=["image"], output_names=["out"],
                      opset_version=17, dynamo=False,
                      dynamic_axes={"image": {0: "b", 2: "h", 3: "w"},
                                    "out": {0: "b", 2: "oh", 3: "ow"}})
    return path


def test_upscale_onnx_tiled_matches_whole(tmp_path, local_upscaler):
    """分块推理输出尺寸正确, 且 tile 内部与整图推理逐像素一致。"""
    import onnxruntime as ort

    from tuan_cli.local.model_management import (
        default_ort_providers, make_session_options)
    from tuan_cli.local.nodes_image import _infer_upscale, _upscale_tiled

    src = _img(tmp_path / "big.png", size=(37, 29))  # 非 tile 倍数, 测边界
    sess = ort.InferenceSession(str(local_upscaler),
                                sess_options=make_session_options(),
                                providers=default_ort_providers())
    img = np.asarray(Image.open(src).convert("RGB"), dtype=np.float32) / 255.0
    arr = np.transpose(img, (2, 0, 1))[None, ...]  # 1CHW, H=29, W=37
    whole = _infer_upscale(sess, arr, "image", "0-1")
    tiled = _upscale_tiled(sess, arr, "image", "0-1", 16, 4,
                           arr.shape[2], arr.shape[3])
    assert whole.shape == tiled.shape
    diff = np.abs(whole - tiled)
    scale = 2.0
    pad_px = int(4 * scale)
    core = diff[pad_px:-pad_px, pad_px:-pad_px]
    # 排除 tile 接缝 (tile_size*scale 处) —— 那是相邻 tile 核心贴回点。
    seam = int(16 * scale)
    mask = np.ones(core.shape[:2], dtype=bool)
    mask[::seam, :] = False
    mask[:, ::seam] = False
    inner = core[mask]
    assert float(inner.max()) < 1e-4, f"tile 内部不一致: {float(inner.max())}"

    # 节点级: tile_size 参数触发分块, 输出尺寸 = 整图 x2。
    out = _run("local_upscale_onnx",
               {"model_path": str(local_upscaler), "tile_size": 16},
               {"image": src}, tmp_path)
    # 37x29 源图 x2 -> 74x58。
    assert out["width"] == 74 and out["height"] == 58


def test_model_validate(tmp_path):
    root = build_tiny_model(tmp_path / "tiny")
    out = _run("local_model_validate", {"model_path": str(root)}, {}, tmp_path)
    assert out["ok"] is True
    assert out["components"]["unet"]["present"] is True
    names = {i["name"] for i in out["components"]["unet"]["inputs"]}
    assert {"sample", "timestep", "encoder_hidden_states"} <= names


def test_image_load(tmp_path):
    src = _img(tmp_path / "a.png")
    out = _run("local_image_load", {"image_path": src}, {}, tmp_path)
    assert out["loaded"] is True and out["width"] == 64 and out["height"] == 48
    assert Path(out["out_path"]).is_file()


def test_image_pad_and_rotate(tmp_path):
    src = _img(tmp_path / "a.png")
    pad = _run("local_image_pad",
               {"width": 80, "height": 80, "x": 8, "y": 8, "bg": "black"},
               {"image": src}, tmp_path)
    assert pad["width"] == 80 and pad["height"] == 80
    rot = _run("local_image_rotate", {"angle": 90}, {"image": src}, tmp_path)
    assert (rot["width"], rot["height"]) == (48, 64)
    flip = _run("local_image_rotate", {"angle": 0, "flip": "h"},
                {"image": src}, tmp_path)
    assert flip["width"] == 64
    with pytest.raises(ValueError, match="90 的倍数"):
        _run("local_image_rotate", {"angle": 45}, {"image": src}, tmp_path)


def test_mask_ops(tmp_path):
    mask = tmp_path / "m.png"
    img = Image.new("L", (32, 32), 0)
    for x in range(10, 22):
        for y in range(10, 22):
            img.putpixel((x, y), 255)
    img.convert("RGB").save(mask)
    src = str(mask)
    assert Path(_run("local_mask_blur", {"radius": 2}, {"mask": src},
                     tmp_path)["out_path"]).is_file()
    assert Path(_run("local_mask_grow", {"radius": 2}, {"mask": src},
                     tmp_path)["out_path"]).is_file()
    thr = _run("local_mask_threshold", {"threshold": 128}, {"mask": src}, tmp_path)
    assert Image.open(thr["out_path"]).getpixel((16, 16))[0] == 255
    inv = _run("local_mask_invert", {}, {"mask": src}, tmp_path)
    assert Image.open(inv["out_path"]).getpixel((16, 16))[0] == 0
    assert Image.open(inv["out_path"]).getpixel((0, 0))[0] == 255


def test_latent_batch(tmp_path):
    a = _npy(tmp_path / "a.npy", np.zeros((1, 4, 8, 8), dtype=np.float32))
    b = _npy(tmp_path / "b.npy", np.ones((1, 4, 8, 8), dtype=np.float32))
    out = _run("local_latent_batch", {}, {"latent1": a, "latent2": b}, tmp_path)
    assert out["shape"] == [2, 4, 8, 8]
    c = _npy(tmp_path / "c.npy", np.zeros((1, 4, 16, 16), dtype=np.float32))
    with pytest.raises(ValueError, match="形状"):
        _run("local_latent_batch", {}, {"latent1": a, "latent2": c}, tmp_path)
