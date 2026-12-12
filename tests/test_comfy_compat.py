# -*- coding: utf-8 -*-
"""ComfyUI API workflow → Tuan 本地节点图 转换测试。"""

from __future__ import annotations

import pytest

from tuan_cli.local.comfy_compat import convert_api_workflow, export_api_workflow
from tuan_cli.web.graph_api import build_runner


def _workflow() -> dict:
    return {
        "1": {"class_type": "CheckpointLoaderSimple",
              "inputs": {"ckpt_name": "sd15.safetensors"}},
        "2": {"class_type": "CLIPTextEncode",
              "inputs": {"text": "a cat", "clip": ["1", 1]}},
        "7": {"class_type": "CLIPTextEncode",
              "inputs": {"text": "", "clip": ["1", 1]}},
        "3": {"class_type": "EmptyLatentImage",
              "inputs": {"width": 512, "height": 512, "batch_size": 1}},
        "4": {"class_type": "KSampler",
              "inputs": {"seed": 42, "steps": 20, "cfg": 7.0,
                         "sampler_name": "euler", "scheduler": "normal",
                         "denoise": 1.0, "model": ["1", 0],
                         "positive": ["2", 0], "negative": ["7", 0],
                         "latent_image": ["3", 0]}},
        "5": {"class_type": "VAEDecode",
              "inputs": {"samples": ["4", 0], "vae": ["1", 2]}},
        "6": {"class_type": "SaveImage",
              "inputs": {"filename_prefix": "out", "images": ["5", 0]}},
    }


def test_convert_core_chain():
    out = convert_api_workflow(_workflow())
    ntypes = {n["node_id"]: n["ntype"] for n in out["nodes"]}
    assert ntypes["1"] == "local_checkpoint_loader"
    assert ntypes["2"] == "local_clip_encode"
    assert ntypes["3"] == "local_empty_latent"
    assert ntypes["4"] == "local_ksampler"
    assert ntypes["5"] == "local_vae_decode"
    assert ntypes["6"] == "image_save"
    sampler = next(n for n in out["nodes"] if n["node_id"] == "4")["params"]
    assert sampler["sampler"] == "euler" and sampler["steps"] == 20
    assert sampler["seed"] == 42 and sampler["cfg"] == 7.0
    # 9 条连线 (含 vae→model)
    assert len(out["edges"]) == 9
    # 结果必须能被 GraphRunner 重建
    build_runner({"nodes": out["nodes"], "edges": out["edges"]})


def test_convert_warns_checkpoint_path():
    out = convert_api_workflow(_workflow())
    assert any("ckpt_name" in w for w in out["warnings"])


def test_unsupported_strict_fail_closed():
    wf = _workflow()
    wf["9"] = {"class_type": "LoraLoader", "inputs": {}}
    with pytest.raises(ValueError, match="未支持"):
        convert_api_workflow(wf, strict=True)


def test_unsupported_non_strict_skips():
    wf = _workflow()
    wf["9"] = {"class_type": "LoraLoader", "inputs": {}}
    out = convert_api_workflow(wf, strict=False)
    assert all(n["node_id"] != "9" for n in out["nodes"])
    assert any("跳过未支持节点" in w for w in out["warnings"])


def test_ui_format_rejected():
    with pytest.raises(ValueError, match="UI 格式"):
        convert_api_workflow({"nodes": [], "links": []})


def test_unknown_sampler_rejected():
    wf = _workflow()
    wf["4"]["inputs"]["sampler_name"] = "dpmpp_sde"
    with pytest.raises(ValueError, match="sampler_name"):
        convert_api_workflow(wf)


def test_unknown_sampler_non_strict_skips_instead_of_crashing():
    """strict=False 遇到未支持 sampler 应跳过并记录, 而不是让整个转换崩溃。

    回归: _map_node 对未支持 sampler 抛 LocalBackendError, 但调用方未捕获,
    导致 strict=False 的「跳过并记录」承诺形同虚设 (仍炸掉转换)。
    """
    wf = _workflow()
    wf["4"]["inputs"]["sampler_name"] = "dpmpp_sde"
    out = convert_api_workflow(wf, strict=False)
    assert all(n["node_id"] != "4" for n in out["nodes"])
    assert any("dpmpp_sde" in w for w in out["warnings"])


def test_empty_workflow_rejected():
    with pytest.raises(ValueError, match="非空"):
        convert_api_workflow({})


def test_roundtrip_convert_then_export():
    tuan = convert_api_workflow(_workflow())
    out = export_api_workflow({"nodes": tuan["nodes"], "edges": tuan["edges"]},
                              strict=False)
    wf = out["workflow"]
    assert wf["1"]["class_type"] == "CheckpointLoaderSimple"
    assert wf["2"]["class_type"] == "CLIPTextEncode"
    assert wf["4"]["class_type"] == "KSampler"
    assert wf["5"]["class_type"] == "VAEDecode"
    assert wf["6"]["class_type"] == "SaveImage"
    assert wf["4"]["inputs"]["positive"] == ["2", 0]
    assert wf["4"]["inputs"]["negative"] == ["7", 0]
    assert wf["5"]["inputs"]["samples"] == ["4", 0]
    assert wf["5"]["inputs"]["vae"] == ["1", 2]
    assert wf["4"]["inputs"]["sampler_name"] == "euler"


def test_export_unsupported_strict_and_skip():
    tuan = convert_api_workflow(_workflow())
    tuan["nodes"].append({
        "node_id": "9", "ntype": "local_latent_upscale", "params": {"factor": 2},
        "inputs": [{"name": "latent", "ptype": "any"}],
        "outputs": [{"name": "latent", "ptype": "any"}]})
    with pytest.raises(ValueError, match="没有 ComfyUI 等价"):
        export_api_workflow({"nodes": tuan["nodes"], "edges": tuan["edges"]},
                            strict=True)
    out = export_api_workflow({"nodes": tuan["nodes"], "edges": tuan["edges"]},
                              strict=False)
    assert "9" not in out["workflow"]
    assert any("跳过无法导出" in w for w in out["warnings"])
