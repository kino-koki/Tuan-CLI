# -*- coding: utf-8 -*-
"""测试辅助: 现场导出 tiny ONNX 扩散模型 (text/unet/vae) 供本地后端测试。"""

from __future__ import annotations

import json
from pathlib import Path

import torch
import torch.nn as nn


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


def _export(mod, args, path, in_names, out_names, dyn):
    torch.onnx.export(
        mod, args, str(path), input_names=in_names, output_names=out_names,
        opset_version=17, dynamo=False, dynamic_axes=dyn)
    assert path.is_file() and path.stat().st_size > 0


def build_tiny_model(root: Path) -> Path:
    """在 root 下生成四个 ONNX + tuan_model.json, 返回 root。"""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    torch.manual_seed(0)
    _export(_TextEncoder(), (torch.randint(0, 100, (1, 77), dtype=torch.long),),
            root / "text_encoder.onnx", ["input_ids"], ["last_hidden_state"],
            {"input_ids": {0: "batch"}, "last_hidden_state": {0: "batch"}})
    _export(_UNet(),
            (torch.randn(2, 4, 8, 8), torch.tensor([1.0, 2.0]),
             torch.randn(2, 77, 32)),
            root / "unet.onnx", ["sample", "timestep", "encoder_hidden_states"],
            ["out"], {"sample": {0: "batch", 2: "h", 3: "w"},
                      "timestep": {0: "batch"},
                      "encoder_hidden_states": {0: "batch"},
                      "out": {0: "batch", 2: "h", 3: "w"}})
    _export(_VAEDecoder(), (torch.randn(1, 4, 8, 8),), root / "vae_decoder.onnx",
            ["latent"], ["image"], {"latent": {0: "batch", 2: "h", 3: "w"},
                                    "image": {0: "batch", 2: "oh", 3: "ow"}})
    _export(_VAEEncoder(), (torch.randn(1, 3, 64, 64),), root / "vae_encoder.onnx",
            ["image"], ["latent"], {"image": {0: "batch", 2: "h", 3: "w"},
                                    "latent": {0: "batch", 2: "oh", 3: "ow"}})
    manifest = {
        "format": "tuan-onnx-diffusion/v1",
        "name": "tiny-sd15",
        "latent_format": "sd15",
        "prediction_type": "epsilon",
        "timestep_mode": "sigma",
        "components": {
            "text_encoder": "text_encoder.onnx",
            "unet": "unet.onnx",
            "vae_decoder": "vae_decoder.onnx",
            "vae_encoder": "vae_encoder.onnx",
        },
        "tokenizer": {"type": "simple", "vocab_size": 100, "max_length": 77},
        "defaults": {"width": 64, "height": 64, "steps": 4, "cfg": 1.0,
                     "sampler": "euler", "scheduler": "normal"},
        "sigma": {"min": 0.5, "max": 5.0},
    }
    (root / "tuan_model.json").write_text(json.dumps(manifest), encoding="utf-8")
    return root
