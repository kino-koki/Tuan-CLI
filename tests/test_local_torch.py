# -*- coding: utf-8 -*-
"""自研 TorchScript 本地后端测试 (真实 torch.jit, 无网络)。"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("torch", reason="本地 TorchScript 测试需要 torch.jit")
import torch
import torch.nn as nn

from tuan_cli.local import torch_backend as tb
from tuan_cli.web.graph_api import run_graph


class _TextEncoder(nn.Module):
    def __init__(self):
        super().__init__()
        self.emb = nn.Embedding(100, 32)

    def forward(self, input_ids):
        return self.emb(input_ids)


class _UNet(nn.Module):
    def __init__(self):
        super().__init__()
        self.proj = nn.Linear(32, 4)

    def forward(self, sample, timestep, encoder_hidden_states):
        b = sample.shape[0]
        ctx = encoder_hidden_states.mean(dim=1)
        scale = self.proj(ctx).view(b, 4, 1, 1)
        t = timestep.float().view(b, 1, 1, 1) * 0.001
        return sample * 0.5 + scale + t


class _VAEDecoder(nn.Module):
    def __init__(self):
        super().__init__()
        self.up = nn.ConvTranspose2d(4, 3, 8, stride=8)

    def forward(self, latent):
        return torch.tanh(self.up(latent))


class _VAEEncoder(nn.Module):
    def __init__(self):
        super().__init__()
        self.down = nn.Conv2d(3, 4, 8, stride=8)

    def forward(self, image):
        return self.down(image)


def _script_save(module, path):
    """script 比 trace 快得多 (trace 首次调用可达 50s), 且支持动态 batch。"""
    scripted = torch.jit.script(module)
    scripted.eval()
    torch.jit.save(scripted, str(path))
    assert path.is_file() and path.stat().st_size > 0


@pytest.fixture(scope="module")
def ts_root(tmp_path_factory):
    import tempfile
    # torch.jit.save 在含中文的用户目录下会报 "Parent directory ... does not exist",
    # 测试统一用 ASCII 临时目录。
    root = Path(tempfile.mkdtemp(prefix="tuan_ts_", dir="C:/Temp"))
    torch.manual_seed(0)
    _script_save(_TextEncoder(), root / "text_encoder.pt")
    _script_save(_UNet(), root / "unet.pt")
    _script_save(_VAEDecoder(), root / "vae_decoder.pt")
    _script_save(_VAEEncoder(), root / "vae_encoder.pt")
    manifest = {
        "format": "tuan-torchscript-diffusion/v1",
        "name": "tiny-ts-sd15",
        "latent_format": "sd15",
        "prediction_type": "epsilon",
        "timestep_mode": "sigma",
        "components": {
            "text_encoder": "text_encoder.pt",
            "unet": "unet.pt",
            "vae_decoder": "vae_decoder.pt",
            "vae_encoder": "vae_encoder.pt",
        },
        "tokenizer": {"type": "simple", "vocab_size": 100, "max_length": 77},
        "defaults": {"width": 64, "height": 64, "steps": 3, "cfg": 1.0,
                     "sampler": "euler", "scheduler": "normal"},
        "sigma": {"min": 0.5, "max": 5.0},
    }
    (root / "tuan_model.json").write_text(json.dumps(manifest), encoding="utf-8")
    return root


def test_load_and_text_encode(ts_root):
    model = tb.load_torchscript_model(ts_root)
    assert isinstance(model, tb.TorchScriptDiffusionModel)
    emb = model.text_encode("a cat")
    assert emb.shape == (1, 77, 32) and np.isfinite(emb).all()


def test_text_to_image(ts_root):
    model = tb.load_torchscript_model(ts_root)
    result = model.text_to_image("a cat", width=64, height=64, steps=3,
                                 cfg=3.0, seed=42)
    assert result["images"][0].size == (64, 64)
    assert result["latent"].shape == (1, 4, 8, 8)


def test_same_seed_deterministic(ts_root):
    model = tb.load_torchscript_model(ts_root)
    a = model.text_to_image("a cat", width=64, height=64, steps=3, cfg=1.0, seed=7)
    b = model.text_to_image("a cat", width=64, height=64, steps=3, cfg=1.0, seed=7)
    assert np.array_equal(np.asarray(a["images"][0]), np.asarray(b["images"][0]))


def test_image_to_image(ts_root):
    from PIL import Image

    model = tb.load_torchscript_model(ts_root)
    img = Image.fromarray(np.full((64, 64, 3), 128, dtype=np.uint8), mode="RGB")
    result = model.image_to_image(img, "a red square", steps=3, cfg=1.0,
                                  denoise=0.5, seed=3)
    assert result["images"][0].size == (64, 64)


def test_factory_picks_torchscript(ts_root):
    from tuan_cli.local.nodes_local import load_local_model, unload_local_models

    unload_local_models()
    model = load_local_model(str(ts_root))
    assert isinstance(model, tb.TorchScriptDiffusionModel)
    unload_local_models()


def test_discover_and_validate(ts_root):
    from tuan_cli.local.onnx_backend import discover_models

    items = discover_models([str(ts_root)])
    item = next(x for x in items if x["name"] == "tiny-ts-sd15")
    assert item["format"] == "tuan-torchscript-diffusion/v1"
    assert item["backend"] == "torchscript"

    from tuan_cli.local.nodes_local import load_local_model
    model = load_local_model(str(ts_root))
    info = model.validate_components()
    assert info["ok"] is True and info["backend"] == "torchscript"


def test_graph_t2i_torchscript(ts_root, tmp_path):
    data = {
        "nodes": [
            {"node_id": "loader", "ntype": "local_checkpoint_loader",
             "params": {"model_path": str(ts_root)}, "inputs": [],
             "outputs": [{"name": "model", "ptype": "any"}]},
            {"node_id": "t2i", "ntype": "local_t2i",
             "params": {"prompt": "a cat", "width": 64, "height": 64,
                        "steps": 3, "cfg": 1.0, "seed": 5},
             "inputs": [{"name": "model", "ptype": "any"}],
             "outputs": [{"name": "image", "ptype": "any"}]},
        ],
        "edges": [{"src_node": "loader", "src_port": "model",
                   "dst_node": "t2i", "dst_port": "model"}],
    }
    out = run_graph(data, workspace=str(tmp_path))
    assert Path(out["results"]["t2i"]["out_path"]).is_file()
    assert out["results"]["loader"]["backend"] == "torchscript"


def test_missing_vae_encoder_fail_closed(ts_root):
    data = json.loads((ts_root / "tuan_model.json").read_text(encoding="utf-8"))
    data["root"] = str(ts_root)
    data["components"].pop("vae_encoder", None)
    from tuan_cli.local.onnx_backend import load_manifest

    model = tb.TorchScriptDiffusionModel(load_manifest(data))
    from PIL import Image

    with pytest.raises(ValueError, match="vae_encoder"):
        model.encode_image(Image.new("RGB", (64, 64)))


def test_missing_component_fail_closed(ts_root):
    data = json.loads((ts_root / "tuan_model.json").read_text(encoding="utf-8"))
    data["root"] = str(ts_root)
    data["components"]["unet"] = "ghost.pt"
    from tuan_cli.local.onnx_backend import load_manifest
    from tuan_cli.local.model_management import LocalBackendError

    with pytest.raises(LocalBackendError, match="不存在"):
        load_manifest(data)
