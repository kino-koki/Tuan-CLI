"""本轮完善项回归: CPU 张量运行时 / 视频容器 / 内存调度 / 可编辑画布 / 新路由。"""
from __future__ import annotations

import json
import struct
import time
from pathlib import Path

import pytest

from tuan_cli.mediaengine import (MediaEngine, MediaEngineProtocol, MemoryScheduler,
                                  Tensor, capability_matrix,
                                  canvas_catalog, conv2d, default_registry,
                                  encode_avi, encode_y4m, gelu, layernorm,
                                  linear, load_tensor, matmul, render_canvas,
                                  scaled_dot_attention, tiny_denoiser,
                                  validate_avi, validate_y4m, write_canvas,
                                  write_tiny_weights, write_video_container)
from tuan_cli.mediaengine import weights
from tuan_cli.mediaengine.pixels import Frame
from tuan_cli.mediaengine.types import NodeInstance, Workflow


def _wait(j, limit: int = 600) -> str:
    for _ in range(limit):
        if j.status in ("done", "error", "interrupted"):
            return j.status
        time.sleep(0.02)
    return j.status


def _engine(tmp_path: Path, workers: int = 1) -> MediaEngine:
    return MediaEngine(workdir=tmp_path, max_workers=workers)


def _fr(w: int = 16, h: int = 12, k: int = 0) -> Frame:
    return Frame(w, h, bytes(((i * 7 + y * 13 + x * 3 + k * 17) % 256)
                             for y in range(h) for x in range(w) for i in range(3)))


# ---------------------------------------------------------------- 张量运行时

def test_tensor_ops_real_math():
    a = Tensor((2, 3), [1, 2, 3, 4, 5, 6])
    b = Tensor((3, 2), [7, 8, 9, 10, 11, 12])
    y = matmul(a, b)
    assert y.shape == (2, 2) and y.data == [58.0, 64.0, 139.0, 154.0]
    w = Tensor((2, 3), [1] * 6)
    assert linear(a, w).data == [6.0, 6.0, 15.0, 15.0]
    assert gelu(Tensor((1,), [0.0])).data[0] == 0.0
    ln = layernorm(Tensor((1, 4), [1, 2, 3, 4]))
    assert abs(sum(ln.data)) < 1e-5
    with pytest.raises(ValueError):
        matmul(a, Tensor((2, 2), [1] * 4))


def test_tensor_attention_and_conv():
    q = Tensor((2, 4), [1, 0, 0, 1, 0, 1, 1, 0])
    out = scaled_dot_attention(q, q, q)
    assert out.shape == (2, 4) and out.sha256()
    assert abs(sum(out.data) - sum(q.data)) < 1e-4
    x = Tensor((1, 1, 4, 4), [1.0] * 16)
    w = Tensor((1, 1, 3, 3), [1.0] * 9)
    y = conv2d(x, w, pad=1)
    assert y.shape == (1, 1, 4, 4) and y.data[0] == 4.0 and y.data[5] == 9.0


def test_load_real_safetensors_tensor(tmp_path: Path):
    p = write_tiny_weights(tmp_path / "w.st", dim=8)
    m = weights.parse_safetensors_header(p)
    t = load_tensor(m, "denoiser.in.weight")
    assert t.shape == (8, 8) and t.dtype == "F32" and t.size == 64
    assert t.sha256() and min(t.data) >= -1
    with pytest.raises(ValueError):
        load_tensor(m, "nope")


def test_tiny_denoiser_real_and_deterministic(tmp_path: Path):
    p = write_tiny_weights(tmp_path / "w.st", dim=8)
    m = weights.parse_safetensors_header(p)
    x = Tensor((1, 8), [((i * 3) % 11 - 5) / 10 for i in range(8)])
    y = tiny_denoiser(x, m, cfg=7.0)
    assert y.sha256() == tiny_denoiser(x, m, cfg=7.0).sha256()
    assert y.sha256() != tiny_denoiser(x, m, cfg=1.0).sha256()
    assert y.to_dict()["max"] > 1.0
    p2 = write_tiny_weights(tmp_path / "w2.st", dim=8)
    assert weights.parse_safetensors_header(p2).tensor_count == 4


# ---------------------------------------------------------------- 视频容器

def test_avi_real_structure(tmp_path: Path):
    frs = [_fr(k=i) for i in range(3)]
    raw = encode_avi(frs, fps=12.0)
    assert raw[:4] == b"RIFF" and raw[8:12] == b"AVI "
    assert struct.unpack("<I", raw[4:8])[0] == len(raw) - 8
    assert b"avih" in raw and b"strh" in raw and b"idx1" in raw and b"00db" in raw
    p = tmp_path / "v.avi"; p.write_bytes(raw)
    m = validate_avi(p)
    assert m["frames"] == 3 and m["idx_entries"] == 3
    assert m["fps"] == 12.0 and (m["width"], m["height"]) == (16, 12)
    assert m["sha256"]


def test_avi_reject_corrupt(tmp_path: Path):
    p = tmp_path / "bad.avi"; p.write_bytes(b"RIFF" + b"\x00" * 20)
    with pytest.raises(ValueError):
        validate_avi(p)


def test_y4m_real_and_validation(tmp_path: Path):
    frs = [_fr(k=i) for i in range(3)]
    raw = encode_y4m(frs, fps=8.0)
    assert raw.startswith(b"YUV4MPEG2 W16 H12 F8:1")
    assert raw.count(b"FRAME\n") == 3
    p = tmp_path / "v.y4m"; p.write_bytes(raw)
    m = validate_y4m(p)
    assert m["frames"] == 3 and m["chroma"] == "420jpeg" and m["sha256"]
    with pytest.raises(ValueError):
        encode_y4m([_fr(15, 12)])
    p2 = tmp_path / "bad.y4m"; p2.write_bytes(b"YUV4MPEG2 W16 H12 F8:1 C420jpeg\nFRAME\nx")
    with pytest.raises(ValueError):
        validate_y4m(p2)


def test_write_video_container(tmp_path: Path):
    out = write_video_container(tmp_path, [_fr(k=i) for i in range(4)],
                                prefix="unit", fps=8.0)
    assert out["frames"] == 4
    assert Path(out["avi"]).exists() and Path(out["y4m"]).exists()
    man = json.loads(Path(out["manifest"]).read_text(encoding="utf-8"))
    assert man["avi"]["frames"] == man["y4m"]["frames"] == 4
    assert out["avi_sha256"] and out["y4m_sha256"]


# ---------------------------------------------------------------- 内存调度

def test_memory_scheduler_real_budget(tmp_path: Path):
    p = write_tiny_weights(tmp_path / "w.st", dim=16)
    m = weights.parse_safetensors_header(p)
    s = MemoryScheduler(m, budget_bytes=1200)
    names = [t.name for t in m.tensors]
    assert s.get(names[0]).sha256()
    assert s.stats()["loads"] == 1
    assert s.get(names[0]).sha256() and s.stats()["hits"] == 1
    st = s.execute_plan([names[:2], names[2:], names])
    assert st["steps"] == 3 and st["trace"]
    stt = s.stats()
    assert stt["bytes_used"] <= 1200 and stt["peak_bytes"] <= 1200
    assert stt["device"] == "cpu-process-memory (not GPU VRAM)"
    assert stt["loads"] >= 4 and stt["hits"] >= 1


def test_memory_scheduler_evicts_and_reloads(tmp_path: Path):
    p = write_tiny_weights(tmp_path / "w.st", dim=8)
    m = weights.parse_safetensors_header(p)
    s = MemoryScheduler(m, budget_bytes=320)
    names = [t.name for t in m.tensors]
    for n in names: s.get(n)
    st = s.stats()
    assert st["evictions"] >= 1 and st["bytes_used"] <= 320
    assert s.get(names[0]).sha256()  # 被驱逐后真从文件重载
    assert s.stats()["loads"] > st["loads"]


def test_memory_prefetch_skips_over_budget(tmp_path: Path):
    p = write_tiny_weights(tmp_path / "w.st", dim=16)
    m = weights.parse_safetensors_header(p)
    s = MemoryScheduler(m, budget_bytes=600)
    r = s.prefetch([t.name for t in m.tensors])
    assert r["requested"] == 4 and r["skipped"]


# ---------------------------------------------------------------- 画布

def test_canvas_catalog_and_render():
    cat = canvas_catalog(default_registry())
    assert len(cat) >= 186
    assert all("class_type" in c and "inputs" in c for c in cat)
    h = render_canvas()
    assert len(h) > 40000 and "--r-sm:3px" in h and "TUAN-3PX-CSS-BEGIN" in h
    assert "http://" not in h and "https://" not in h
    assert "/*__CATALOG__*/" not in h and "/*__GRAPH__*/" not in h
    assert "dragstart" in h and "promptShape" in h and "@keyframes" in h
    assert "导出节点图" in h and "执行演示" in h


def test_write_canvas(tmp_path: Path):
    out = write_canvas(tmp_path / "sub" / "index.html")
    assert Path(out["path"]).exists() and out["bytes"] > 40000
    assert out["catalog"] >= 186 and out["sha256"]


# ---------------------------------------------------------------- 节点与路由

def test_runtime_nodes(tmp_path: Path):
    d = tmp_path / "w.st"
    write_tiny_weights(d, dim=8)
    e = _engine(tmp_path / "e")
    e.models.register_weight_file(d, alias="tiny")
    wf = Workflow(nodes={
        "1": NodeInstance("1", "tensor_forward", {"weights": "tiny", "seed": 3}),
        "2": NodeInstance("2", "memory_plan", {"weights": "tiny", "budget": 1200}),
    })
    j = e.submit(wf)
    assert _wait(j) == "done", j.error
    assert len(j.result["assets"]) == 2
    for a in j.result["assets"]:
        obj = json.loads(Path(a["path"]).read_text(encoding="utf-8"))
        assert obj["topic"] in ("cpu-tensor-forward", "memory-scheduling")
    e.shutdown()


def test_video_container_node(tmp_path: Path):
    e = _engine(tmp_path)
    wf = Workflow(nodes={
        "1": NodeInstance("1", "checkpoint_loader", {}),
        "2": NodeInstance("2", "clip_text_encode", {"text": "container"}),
        "3": NodeInstance("3", "empty_video_latent",
                          {"width": 24, "height": 16, "length": 3}),
        "4": NodeInstance("4", "video_sampler", {"model": ["1", 0], "positive": ["2", 0],
                                                  "video_latent": ["3", 0],
                                                  "fps": 8.0, "steps": 2}),
        "5": NodeInstance("5", "create_video", {"frames": ["4", 0], "fps": 8.0}),
        "6": NodeInstance("6", "video_container_save", {"video": ["5", 0],
                                                         "filename_prefix": "unit"}),
    })
    j = e.submit(wf)
    assert _wait(j) == "done", j.error
    a = j.result["assets"][0]
    assert a["kind"] == "video" and a["metadata"]["frames"] >= 3
    assert Path(a["metadata"]["avi"]).exists() and Path(a["metadata"]["y4m"]).exists()
    assert validate_avi(a["metadata"]["avi"])["frames"] == a["metadata"]["frames"]
    e.shutdown()


def test_protocol_new_routes_v4():
    p = MediaEngineProtocol()
    for path in ("/tensor", "/memory", "/canvas", "/capabilities_md"):
        code, d = p.dispatch("GET", path)
        assert code == 200, (path, d)
    assert p.dispatch("GET", "/tensor")[1]["operators"]
    assert "html" in p.dispatch("GET", "/canvas")[1]["type"]
    assert "架构面覆盖率" in p.dispatch("GET", "/capabilities_md")[1]["text"]
    code, d = p.dispatch("POST", "/canvas/export")
    assert code == 200 and Path(d["path"]).exists() and d["catalog"] >= 186
    assert len(p.routes()) >= 38
    p.engine.shutdown()


def test_capability_matrix_v4():
    m = capability_matrix()
    assert m["architecture_coverage_pct"] >= 94.0
    assert m["counts"]["aligned"] >= 43 and m["counts"]["slot"] == 3
    assert m["internal_items"] >= 53
    assert any("CUDA" in x for x in m["honest_caveats"])
    assert any("Vue Nodes" in x for x in m["honest_caveats"])
