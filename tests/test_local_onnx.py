# -*- coding: utf-8 -*-
"""自研 ONNX 扩散内核测试 —— 用 torch 现场导出 tiny ONNX 模型, 真实跑 ORT。

不依赖网络/大模型:
  * text_encoder: Embedding(100, 32) → [B,77,32]
  * unet: 线性投影 + 残差 → epsilon
  * vae_decoder: ConvTranspose2d(4→3, stride 8)
  * vae_encoder: Conv2d(3→4, stride 8)

覆盖: 清单发现/校验、文本编码、t2i、i2i、CFG、种子确定性、失败路径。
"""

from __future__ import annotations

import json

import numpy as np
import pytest

# 无 torch 的环境 (CI 基础镜像 / 纯 Python 沙盒) 应优雅跳过, 不让采集
# ERROR 拖垮全仓体检; 有 torch 时行为逐字不变。
pytest.importorskip("torch", reason="本地 ONNX 测试需要 torch 现场导出 tiny 模型")
import torch
import torch.nn as nn

from tuan_cli.local import onnx_backend as ob
from tuan_cli.local.model_management import LocalBackendError


# ---------------------------------------------------------------------------
# tiny ONNX 模型
# ---------------------------------------------------------------------------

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


@pytest.fixture(scope="module")
def tiny_model_dir(tmp_path_factory):
    root = tmp_path_factory.mktemp("tiny_sd")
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


@pytest.fixture(scope="module")
def model(tiny_model_dir):
    return ob.OnnxDiffusionModel(ob.load_manifest(tiny_model_dir))


# ---------------------------------------------------------------------------
# 清单 / 发现
# ---------------------------------------------------------------------------

def test_load_manifest(tiny_model_dir):
    m = ob.load_manifest(tiny_model_dir)
    assert m.name == "tiny-sd15" and m.latent_format == "sd15"
    assert m.unet.is_file() and m.vae_encoder and m.vae_encoder.is_file()
    assert m.defaults["steps"] == 4 and m.sigma_max == 5.0


def test_discover_models(tiny_model_dir):
    items = ob.discover_models([str(tiny_model_dir)])
    names = {x["name"] for x in items}
    assert "tiny-sd15" in names
    item = next(x for x in items if x["name"] == "tiny-sd15")
    assert item["has_vae_encoder"] is True
    assert item["latent_format"] == "sd15"


def test_discover_skips_bad_manifest(tmp_path, tiny_model_dir):
    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "tuan_model.json").write_text("{not-json", encoding="utf-8")
    items = ob.discover_models([str(bad), str(tiny_model_dir)])
    assert any(x["name"] == "tiny-sd15" for x in items)


def test_auto_manifest_from_standard_dir(tmp_path, tiny_model_dir):
    # 只复制标准三件套 (无清单) → 自动清单
    auto = tmp_path / "auto"
    auto.mkdir()
    for name in ("text_encoder.onnx", "unet.onnx", "vae_decoder.onnx"):
        (auto / name).write_bytes((tiny_model_dir / name).read_bytes())
    m = ob.load_manifest(auto)
    assert m.name == "auto" and m.latent_format == "sd15"


def test_missing_component_fail_closed(tmp_path):
    (tmp_path / "tuan_model.json").write_text(
        json.dumps({"components": {"unet": "u.onnx"}}), encoding="utf-8")
    with pytest.raises(LocalBackendError, match="缺组件"):
        ob.load_manifest(tmp_path)


def test_unknown_prediction_type_fail_closed(tiny_model_dir):
    data = json.loads((tiny_model_dir / "tuan_model.json").read_text(encoding="utf-8"))
    data["prediction_type"] = "bogus"
    with pytest.raises(LocalBackendError, match="prediction_type"):
        ob.load_manifest(data, check_files=False)


def test_missing_component_file_fail_closed(tiny_model_dir):
    data = json.loads((tiny_model_dir / "tuan_model.json").read_text(encoding="utf-8"))
    data["components"]["unet"] = "ghost.onnx"
    with pytest.raises(LocalBackendError, match="不存在"):
        ob.load_manifest(data)


# ---------------------------------------------------------------------------
# 推理
# ---------------------------------------------------------------------------

def test_text_encode_shape(model):
    emb = model.text_encode("a cat")
    assert emb.shape == (1, 77, 32)
    assert np.isfinite(emb).all()


def test_simple_tokenizer_stable():
    tok = ob.SimpleTokenizer(100, 77)
    a, b = tok("a cat"), tok("a cat")
    assert a.shape == (1, 77) and np.array_equal(a, b)
    assert np.array_equal(a, tok("a  cat"))  # 空白归一化


def test_text_to_image_end_to_end(model):
    result = model.text_to_image("a cat", width=64, height=64, steps=4,
                                 cfg=1.0, seed=42)
    imgs = result["images"]
    assert len(imgs) == 1
    assert imgs[0].size == (64, 64) and imgs[0].mode == "RGB"
    assert result["latent"].shape == (1, 4, 8, 8)
    assert np.isfinite(result["latent"]).all()


def test_same_seed_is_deterministic(model):
    a = model.text_to_image("a cat", width=64, height=64, steps=4, cfg=1.0, seed=7)
    b = model.text_to_image("a cat", width=64, height=64, steps=4, cfg=1.0, seed=7)
    assert np.array_equal(np.asarray(a["images"][0]), np.asarray(b["images"][0]))


def test_cfg_runs(model):
    result = model.text_to_image("a cat", "blurry", width=64, height=64,
                                 steps=4, cfg=3.0, seed=1)
    assert result["images"][0].size == (64, 64)
    assert result["cfg"] == 3.0


@pytest.mark.parametrize("sampler", ["euler", "heun", "ddim", "dpmpp_2m", "lms"])
def test_all_samplers_end_to_end(model, sampler):
    result = model.text_to_image("a cat", width=64, height=64, steps=3,
                                 cfg=1.0, seed=2, sampler_name=sampler)
    assert result["images"][0].size == (64, 64)


def test_image_to_image(model):
    from PIL import Image

    img = Image.fromarray(np.full((64, 64, 3), 128, dtype=np.uint8), mode="RGB")
    result = model.image_to_image(img, "a red square", steps=4, cfg=1.0,
                                  denoise=0.5, seed=3)
    assert result["images"][0].size == (64, 64)


def test_encode_image_requires_encoder(tiny_model_dir):
    data = json.loads((tiny_model_dir / "tuan_model.json").read_text(encoding="utf-8"))
    data["root"] = str(tiny_model_dir)
    data["components"].pop("vae_encoder", None)
    m = ob.OnnxDiffusionModel(ob.load_manifest(data))
    from PIL import Image

    img = Image.new("RGB", (64, 64))
    with pytest.raises(LocalBackendError, match="vae_encoder"):
        m.encode_image(img)


def test_clip_skip_requires_4d_output(tiny_model_dir):
    data = json.loads((tiny_model_dir / "tuan_model.json").read_text(encoding="utf-8"))
    data["root"] = str(tiny_model_dir)
    data["clip_skip"] = 2
    m = ob.OnnxDiffusionModel(ob.load_manifest(data))
    with pytest.raises(LocalBackendError, match="clip_skip"):
        m.text_encode("a cat")


def test_denoise_conversion_v_prediction(tiny_model_dir):
    data = json.loads((tiny_model_dir / "tuan_model.json").read_text(encoding="utf-8"))
    data["root"] = str(tiny_model_dir)
    data["prediction_type"] = "v_prediction"
    m = ob.OnnxDiffusionModel(ob.load_manifest(data))
    x = np.ones((1, 4, 8, 8), dtype=np.float32)
    cond = m.text_encode("x")
    out = m.denoise(x, 1.0, cond)
    assert out.shape == x.shape and np.isfinite(out).all()


def test_init_manifest_from_standard_dir(tmp_path, tiny_model_dir):
    import shutil
    from tuan_cli.local.onnx_backend import init_manifest

    root = tmp_path / "fresh"
    root.mkdir()
    for name in ("text_encoder.onnx", "unet.onnx", "vae_decoder.onnx",
                 "vae_encoder.onnx"):
        shutil.copy2(tiny_model_dir / name, root / name)
    out = init_manifest(root, name="fresh-sd15")
    assert out["name"] == "fresh-sd15"
    assert out["format"] == "tuan-onnx-diffusion/v1"
    assert (root / "tuan_model.json").is_file()
    m = ob.load_manifest(root)
    assert m.name == "fresh-sd15" and m.latent_format == "sd15"
    with pytest.raises(LocalBackendError, match="已存在"):
        init_manifest(root)
    out2 = init_manifest(root, name="fresh-sd15", force=True)
    assert out2["name"] == "fresh-sd15"


def test_init_manifest_missing_components(tmp_path):
    from tuan_cli.local.onnx_backend import init_manifest

    with pytest.raises(LocalBackendError, match="缺组件"):
        init_manifest(tmp_path)
