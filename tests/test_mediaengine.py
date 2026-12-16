"""自研媒体引擎回归测试 (纯 stdlib, 无网络/无 GPU/无 torch/Pillow)。"""
from __future__ import annotations

import time
from pathlib import Path

import pytest

from tuan_cli.mediaengine import (BackendError, MediaEngine, MediaEngineAPI,
                                 NodeInstance, PortType, ProviderRegistry,
                                 ReferenceBackend, Workflow, WorkflowError,
                                 cache_key, default_providers, default_registry,
                                 diff_workflows, topological_order,
                                 validate_workflow)
from tuan_cli.mediaengine import pixels
from tuan_cli.mediaengine.backends import (ModelManager, PrecisionPolicy,
                                          SparseAttentionPolicy)
from tuan_cli.mediaengine.graph import resolve_inputs
from tuan_cli.mediaengine.nodes import Clip, Conditioning, Latent


def _wf_t2i(tmp_path: Path, seed: int = 7) -> Workflow:
    wf = Workflow(client_id="test")
    wf.nodes["1"] = NodeInstance("1", "checkpoint_loader",
                                 {"ckpt_name": "reference-diffusion"})
    wf.nodes["2"] = NodeInstance("2", "clip_text_encode",
                                 {"clip": ["1", 1], "text": "olive paper"})
    wf.nodes["3"] = NodeInstance("3", "empty_latent_image",
                                 {"width": 64, "height": 48, "seed": seed})
    wf.nodes["4"] = NodeInstance("4", "ksampler",
                                 {"model": ["1", 0], "positive": ["2", 0],
                                  "latent_image": ["3", 0], "seed": seed,
                                  "steps": 3, "cfg": 5.0})
    wf.nodes["5"] = NodeInstance("5", "save_image",
                                 {"images": ["4", 0], "filename_prefix": "unit"})
    return wf


def _wf_t2v(tmp_path: Path, frames: int = 6) -> Workflow:
    wf = Workflow(client_id="test")
    wf.nodes["1"] = NodeInstance("1", "checkpoint_loader",
                                 {"ckpt_name": "reference-video"})
    wf.nodes["2"] = NodeInstance("2", "clip_text_encode", {"text": "slow pan"})
    wf.nodes["3"] = NodeInstance("3", "empty_video_latent",
                                 {"width": 48, "height": 32, "length": frames})
    wf.nodes["4"] = NodeInstance("4", "video_sampler",
                                 {"model": ["1", 0], "positive": ["2", 0],
                                  "video_latent": ["3", 0], "fps": 8.0,
                                  "steps": 2})
    wf.nodes["5"] = NodeInstance("5", "create_video", {"frames": ["4", 0], "fps": 8.0})
    wf.nodes["6"] = NodeInstance("6", "save_video", {"video": ["5", 0]})
    return wf


# ---------------------------------------------------------------- 像素层

def test_synth_frame_deterministic():
    a = pixels.synth_frame(32, 24, seed=3, phase=0.2, prompt="x")
    b = pixels.synth_frame(32, 24, seed=3, phase=0.2, prompt="x")
    c = pixels.synth_frame(32, 24, seed=4, phase=0.2, prompt="x")
    assert a.data == b.data and a.sha256() == b.sha256()
    assert a.data != c.data


def test_png_roundtrip_and_apng(tmp_path: Path):
    fr = pixels.synth_frame(24, 16, seed=1)
    p = tmp_path / "a.png"
    pixels.write_png(p, fr)
    assert p.exists() and p.read_bytes().startswith(b"\x89PNG")
    assert pixels.file_sha256(p)
    frames = [pixels.synth_frame(24, 16, seed=1, phase=i * 0.1) for i in range(4)]
    ap = tmp_path / "a.apng"
    pixels.write_apng(ap, frames, fps=8.0)
    raw = ap.read_bytes()
    assert b"acTL" in raw and b"fcTL" in raw and b"fdAT" in raw
    files = pixels.write_frames(tmp_path / "fr", frames)
    assert len(files) == 4 and all(Path(x).exists() for x in files)


def test_resize_blend():
    a = pixels.synth_frame(16, 12, seed=1)
    b = pixels.resize(a, 32, 24)
    assert (b.width, b.height) == (32, 24)
    m = pixels.blend(a, a, 0.5)
    assert m.data == a.data


# ---------------------------------------------------------------- 图与校验

def test_topological_order_independent_of_insertion():
    wf = _wf_t2i(Path("."))
    order = topological_order(wf)
    assert order is not None and order.index("5") > order.index("4") > order.index("3")
    assert order == ["1", "2", "3", "4", "5"]


def test_validate_rejects_unknown_and_bad_slots(tmp_path: Path):
    wf = Workflow(nodes={"a": NodeInstance("a", "nope", {})})
    errs = validate_workflow(wf, default_registry())
    assert "a" in errs
    wf2 = _wf_t2i(tmp_path)
    wf2.nodes["4"].inputs["positive"] = ["2", 9]
    assert "4" in validate_workflow(wf2, default_registry())


def test_cycle_detection():
    wf = Workflow(nodes={
        "a": NodeInstance("a", "int_literal", {"value": ["b", 0]}),
        "b": NodeInstance("b", "int_literal", {"value": ["a", 0]}),
    })
    assert topological_order(wf) is None


def test_diff_and_cache_key():
    a, b = _wf_t2i(Path(".")), _wf_t2i(Path("."))
    b.nodes["4"].inputs["steps"] = 9
    d = diff_workflows(a, b)
    assert d["changed"]["4"]["inputs"]["steps"] == [3, 9]
    reg = default_registry()
    spec = reg.get("int_literal")
    k1 = cache_key(NodeInstance("x", "int_literal", {"value": 1}), spec,
                   {"value": 1}, {})
    k2 = cache_key(NodeInstance("x", "int_literal", {"value": 2}), spec,
                   {"value": 2}, {})
    assert k1 != k2


# ---------------------------------------------------------------- 引擎

def test_t2i_real_asset(tmp_path: Path):
    e = MediaEngine(workdir=tmp_path, max_workers=1)
    job = e.submit(_wf_t2i(tmp_path))
    for _ in range(100):
        if job.status in ("done", "error", "interrupted"):
            break
        time.sleep(0.02)
    assert job.status == "done", job.error
    assets = job.result["assets"]
    assert len(assets) == 1 and Path(assets[0]["path"]).exists()
    assert assets[0]["sha256"] and assets[0]["width"] == 64
    ev = [x["event"] for x in e.events(job.id)]
    assert "execution_start" in ev and "executing" in ev and "execution_success" in ev
    assert "progress" in ev
    e.shutdown()


def test_t2v_real_apng_and_manifest(tmp_path: Path):
    e = MediaEngine(workdir=tmp_path, max_workers=1)
    job = e.submit(_wf_t2v(tmp_path, frames=5))
    for _ in range(150):
        if job.status in ("done", "error", "interrupted"):
            break
        time.sleep(0.02)
    assert job.status == "done", job.error
    assets = job.result["assets"]
    assert len(assets) == 1 and assets[0]["kind"] == "video"
    assert assets[0]["frames"] == 5 and assets[0]["fps"] == 8.0
    p = Path(assets[0]["path"])
    assert p.exists() and b"acTL" in p.read_bytes()
    manifest = Path(assets[0]["metadata"]["manifest"])
    assert manifest.exists() and "frame_files" in manifest.read_text()
    e.shutdown()


def test_partial_reexecution_uses_cache(tmp_path: Path):
    e = MediaEngine(workdir=tmp_path, max_workers=1)
    wf = _wf_t2i(tmp_path, seed=11)
    j1 = e.submit(wf)
    for _ in range(100):
        if j1.status == "done": break
        time.sleep(0.02)
    wf2 = _wf_t2i(tmp_path, seed=11)
    wf2.nodes["4"].inputs["steps"] = 4   # 只改采样步数
    j2 = e.submit(wf2)
    for _ in range(100):
        if j2.status == "done": break
        time.sleep(0.02)
    assert j1.status == j2.status == "done"
    assert "execution_cached" in [x["event"] for x in e.events(j2.id)]
    assert "1" in j2.result["cached_nodes"]
    e.shutdown()


def test_interrupt(tmp_path: Path):
    e = MediaEngine(workdir=tmp_path, max_workers=1)
    wf = _wf_t2v(tmp_path, frames=120)
    job = e.submit(wf)
    time.sleep(0.03)
    assert e.interrupt(job.id) == 1
    for _ in range(150):
        if job.status in ("interrupted", "done", "error"): break
        time.sleep(0.02)
    assert job.status == "interrupted"
    assert "execution_interrupted" in [x["event"] for x in e.events(job.id)]
    e.shutdown()


def test_concurrent_workflows(tmp_path: Path):
    e = MediaEngine(workdir=tmp_path, max_workers=3)
    jobs = [e.submit(_wf_t2v(tmp_path, frames=4)) for _ in range(3)]
    for _ in range(200):
        if all(j.status in ("done", "error", "interrupted") for j in jobs): break
        time.sleep(0.02)
    assert all(j.status == "done" for j in jobs)
    assert len(set(j.id for j in jobs)) == 3
    e.shutdown()


def test_fail_closed_unknown_backend_capability(tmp_path: Path):
    e = MediaEngine(workdir=tmp_path, max_workers=1)
    wf = Workflow(nodes={"a": NodeInstance("a", "audio_stub", {"text": "x"})})
    j = e.submit(wf)
    for _ in range(100):
        if j.status in ("error", "done"): break
        time.sleep(0.02)
    assert j.status == "error" and "fail-closed" in (j.error or "")
    e.shutdown()


def test_bypass_node(tmp_path: Path):
    e = MediaEngine(workdir=tmp_path, max_workers=1)
    wf = _wf_t2i(tmp_path)
    wf.nodes["5"].mode = "bypass"
    j = e.submit(wf)
    for _ in range(100):
        if j.status in ("done", "error"): break
        time.sleep(0.02)
    assert j.status == "done"
    e.shutdown()


# ---------------------------------------------------------------- 调度/精度/模型

def test_precision_policy():
    p = PrecisionPolicy(default="fp16", per_node={"ksampler": "fp8"})
    assert p.for_node("ksampler") == "fp8" and p.for_node("x") == "fp16"
    assert p.for_node("x", "fp32") == "fp32"
    with pytest.raises(BackendError):
        p.for_node("x", "int4")


def test_model_manager_prefetch_and_caches():
    m = ModelManager()
    with pytest.raises(BackendError):
        m.resolve("nope")
    from tuan_cli.mediaengine import ModelRef
    m.register(ModelRef(name="m", kind="diffusion"))
    assert m.prefetch("m") in ("prefetched", "disabled")
    m.prompt_cache_put("k", {"v": 1})
    assert m.prompt_cache_get("k") == {"v": 1}
    assert m.compile_cache_get("x") is None
    m.compile_cache_put("x", "artifact")
    assert m.compile_cache_get("x") == "artifact"


def test_sparse_attention_policy():
    s = SparseAttentionPolicy(enabled=False)
    assert s.vendor_agnostic is True
    s.enabled = True
    assert s.to_dict()["enabled"] is True


# ---------------------------------------------------------------- 供应商

def test_provider_registry_separate_from_llm_catalog():
    r = default_providers()
    assert r.get("deepseek") is None
    assert r.get("local-reference") is not None
    assert r.select("t2v", offline=True).name == "local-reference"
    assert r.list(task="audio")[0].name == "local-native"
    assert all(not p.name.startswith("comfy") for p in r.list())


def test_provider_offline_fail_closed():
    r = default_providers()
    with pytest.raises(BackendError):
        r.select("t2i", offline=True, preferred="selfhost-image")
    with pytest.raises(BackendError):
        r.select("t2i", preferred="selfhost-image")   # 未 configure
    r.configure("selfhost-image", base_url="http://127.0.0.1:9", api_key="k")
    assert r.select("t2i", preferred="selfhost-image").name == "selfhost-image"
    with pytest.raises(BackendError):
        r.select("nope")


def test_task_matrix():
    m = default_providers().task_matrix()
    assert "t2v" in m and "audio" in m
    assert "local-reference" in m["t2v"]


# ---------------------------------------------------------------- API

def test_api_submit_and_features(tmp_path: Path):
    api = MediaEngineAPI(MediaEngine(workdir=tmp_path, max_workers=1))
    f = api.features()
    assert f["self_developed"] is True and f["comfy_bridge"] is False
    assert f["node_types"] >= 30
    r = api.submit(_wf_t2i(tmp_path).to_dict())
    assert "prompt_id" in r and r["node_errors"] == {}
    bad = api.submit({"prompt": {"x": {"class_type": "unknown"}}})
    assert bad["error"] and "x" in bad["node_errors"]
    assert api.object_info() and api.models() is not None
    assert api.task_matrix()["t2v"]
    assert api.view("/etc/passwd")["error"]
    api.engine.shutdown()


def test_api_diff_and_events(tmp_path: Path):
    api = MediaEngineAPI(MediaEngine(workdir=tmp_path, max_workers=1))
    a, b = _wf_t2i(tmp_path), _wf_t2i(tmp_path)
    b.nodes["4"].inputs["cfg"] = 9.0
    assert api.diff(a.to_dict(), b.to_dict())["changed"]["4"]["inputs"]["cfg"] == [5.0, 9.0]
    r = api.submit(a.to_dict())
    j = api.engine.get(r["prompt_id"])
    for _ in range(100):
        if j.status in ("done", "error"): break
        time.sleep(0.02)
    assert api.history(r["prompt_id"]) and api.events(r["prompt_id"])
    asset = j.result["assets"][0]["path"]
    assert api.view(asset)["sha256"]
    api.engine.shutdown()
