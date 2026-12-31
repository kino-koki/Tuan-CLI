"""本轮完善项回归: ONNX 风格算子图 / 后端契约 / 双流 mux / 画布 Undo 与折叠。"""
from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path

import pytest

from tuan_cli.mediaengine import (OP_REGISTRY, BackendContract, MediaEngine,
                                  MediaEngineProtocol, NativeBackendRegistry,
                                  OperatorBackend, OperatorGraph, capability_matrix,
                                  demo_graph,
                                  encode_avi_av, op_catalog, op_families,
                                  render_canvas, validate_avi, validate_y4m,
                                  write_av_container, write_canvas)
from tuan_cli.mediaengine import ops
from tuan_cli.mediaengine.audio_codec import synth_pcm
from tuan_cli.mediaengine.pixels import Frame
from tuan_cli.mediaengine.tensor import Tensor
from tuan_cli.mediaengine.types import NodeInstance, Workflow


def _wait(j, limit: int = 600) -> str:
    for _ in range(limit):
        if j.status in ("done", "error", "interrupted"):
            return j.status
        time.sleep(0.02)
    return j.status


def _fr(w: int = 16, h: int = 12, k: int = 0) -> Frame:
    return Frame(w, h, bytes(((i * 7 + y * 13 + x * 3 + k * 17) % 256)
                             for y in range(h) for x in range(w) for i in range(3)))


# ---------------------------------------------------------------- 算子注册表

def test_op_registry_catalog():
    assert len(OP_REGISTRY) >= 31
    assert len(op_families()) >= 10
    cat = op_catalog()
    assert all("name" in x and "family" in x and "attrs" in x for x in cat)
    assert {"MatMul", "Conv", "Softmax", "Attention", "LayerNormalization",
            "RMSNorm", "MaxPool", "UpsampleNearest"} <= set(OP_REGISTRY)


def test_op_graph_real_execution():
    g = OperatorGraph(demo_graph())
    assert g.errors == [] and g.signature()
    r = g.run()
    assert r["nodes_executed"] == 7 and len(r["trace"]) == 7
    assert r["outputs"]["out"]["max"] == pytest.approx(1.0, abs=1e-5)
    assert sum(1 for t in r["trace"] if t["op"] == "MatMul") == 1
    assert g.signature() == OperatorGraph(demo_graph()).signature()


def test_op_graph_validation_fail_closed():
    bad = demo_graph()
    bad["nodes"] = [{"op": "NotAnOp", "inputs": ["x"], "outputs": ["y"]}]
    g = OperatorGraph(bad)
    assert g.errors and any("未知算子" in e for e in g.errors)
    with pytest.raises(ValueError):
        g.run()
    bad2 = demo_graph()
    bad2["nodes"][0]["attrs"] = {"bogus": 1}
    assert any("未声明属性" in e for e in OperatorGraph(bad2).errors)


def test_op_families_real_math():
    x = Tensor((1, 4), [-2.0, 0.0, 1.0, 3.0])
    assert ops.op_relu(x).data == [0, 0, 1, 3]
    assert ops.op_silu(x).data[3] > 2.8
    assert ops.op_softmax(x).data[-1] > 0.8
    assert sum(ops.op_softmax(x).data) == pytest.approx(1.0)
    assert ops.op_rmsnorm(x).shape == (1, 4)
    assert ops.op_clip(x, min=-1, max=2).data == [-1, 0, 1, 2]
    assert ops.op_reduce_mean(x).data == [0.5]
    assert ops.op_transpose(Tensor((2, 3), [1, 2, 3, 4, 5, 6]),
                            perm=(1, 0)).data == [1, 4, 2, 5, 3, 6]
    assert ops.op_concat(x, x, axis=1).shape == (1, 8)
    assert ops.op_concat(x, x, axis=0).shape == (2, 4)
    v = Tensor((1, 1, 4, 4), [float(i) for i in range(16)])
    assert ops.op_maxpool(v).shape == (1, 1, 2, 2)
    assert ops.op_maxpool(v).data[0] == 5.0
    assert ops.op_avgpool(v).shape == (1, 1, 2, 2)
    assert ops.op_global_avg_pool(v).data == [7.5]
    assert ops.op_upsample_nearest(v, factor=2).shape == (1, 1, 8, 8)
    assert ops.op_reshape(x, shape=(2, 2)).shape == (2, 2)
    assert ops.op_flatten(v).shape == (1, 16)


# ---------------------------------------------------------------- 后端契约

def test_backend_contract_and_registry():
    reg = NativeBackendRegistry()
    assert reg.stats()["active"] == "tuan-operator-cpu"
    reports = reg.check_all()
    assert reports[0]["ok"] and reports[0]["passed"] == reports[0]["total"] == 10
    b = OperatorBackend()
    report = BackendContract().check(b)
    assert report.ok and len(report.checks) == 10
    assert any(c["check"] == "demo_graph" and c["ok"] for c in report.checks)


def test_native_backend_run_and_fail_closed(tmp_path: Path):
    from tuan_cli.mediaengine import write_tiny_weights
    b = OperatorBackend()
    p = write_tiny_weights(tmp_path / "w.st", dim=8)
    m = b.load_manifest(p)
    assert m["tensor_count"] == 4
    assert "MatMul" in b.supported_ops()
    r = b.run_graph(demo_graph())
    assert r["backend"] == b.name and r["nodes_executed"] == 7
    assert b.device_info()["vram"] is False
    assert b.memory_budget()["manifests"] == 1
    assert b.unload()["unloaded_manifests"] == 1
    reg = NativeBackendRegistry()
    assert reg.unregister("tuan-operator-cpu")
    with pytest.raises(Exception):
        reg.current()


def test_bad_backend_contract():
    class Bad(OperatorBackend):
        name = "bad"
        def supported_ops(self): return ["MatMul"]
    r = BackendContract().check(Bad())
    assert not r.ok and any(c["check"] == "required_ops" and not c["ok"]
                            for c in r.checks)


# ---------------------------------------------------------------- 双流 mux

def test_encode_avi_av_real(tmp_path: Path):
    frs = [_fr(k=i) for i in range(4)]
    a = synth_pcm(duration=0.5, sample_rate=8000, seed=2, text="mux")
    raw = encode_avi_av(frs, a, fps=8.0)
    assert raw[:4] == b"RIFF" and raw[8:12] == b"AVI "
    assert b"auds" in raw and b"01wb" in raw and b"00db" in raw
    p = tmp_path / "av.avi"; p.write_bytes(raw)
    m = validate_avi(p)
    assert m["streams"] == 2 and m["frames"] == 4 and m["idx_entries"] == 8
    assert m["audio"]["format"] == "PCM16" and m["audio"]["sample_rate"] == 8000
    assert m["audio"]["declared_samples"] == len(a.samples)
    assert m["audio"]["chunks"] == 4 and m["audio"]["bits_per_sample"] == 16


def test_write_av_container(tmp_path: Path):
    frs = [_fr(k=i) for i in range(3)]
    a = synth_pcm(duration=0.4, sample_rate=16000, seed=3)
    out = write_av_container(tmp_path, frs, a, prefix="unit", fps=8.0)
    assert out["frames"] == 3 and out["audio"]["chunks"] == 3
    for k in ("avi", "y4m", "wav", "manifest"):
        assert Path(out[k]).exists()
    man = json.loads(Path(out["manifest"]).read_text(encoding="utf-8"))
    assert man["format"] == "tuan-av-container-v1"
    assert man["avi"]["audio"]["chunks"] == 3
    assert validate_y4m(out["y4m"])["frames"] == 3
    assert out["avi_sha256"] and out["y4m_sha256"]


# ---------------------------------------------------------------- 画布

def test_canvas_undo_fold_features():
    h = render_canvas()
    for k in ("function pushHistory", "function doUndo", "function doRedo",
              "function foldSelected", "function unfoldAll", "function unfoldGroup",
              "function groupOf", "id=\"bFold\"", "id=\"bUndo\"", "id=\"bRedo\"",
              "className='group'", "path.gw", "Ctrl+Z"):
        assert k in h, k
    assert "http://" not in h and "https://" not in h
    assert len(h) > 60000
    out = write_canvas(Path(tempfile.mkdtemp()) / "c.html")
    assert out["catalog"] >= 189 and out["bytes"] > 60000


# ---------------------------------------------------------------- 节点与协议

def test_new_nodes(tmp_path: Path):
    e = MediaEngine(workdir=tmp_path, max_workers=1)
    wf = Workflow(nodes={
        "1": NodeInstance("1", "onnx_graph_run", {"graph": "demo"}),
        "2": NodeInstance("2", "native_backend_probe", {"backend": "auto"}),
    })
    j = e.submit(wf)
    assert _wait(j) == "done", j.error
    docs = [json.loads(Path(a["path"]).read_text(encoding="utf-8"))
            for a in j.result["assets"]]
    assert any(d.get("topic") == "native-backend-contract" for d in docs)
    assert any(d.get("runtime") == "tuan-mediaengine-ops" for d in docs)
    e.shutdown()


def test_av_mux_node(tmp_path: Path):
    e = MediaEngine(workdir=tmp_path, max_workers=1)
    wf = Workflow(nodes={
        "1": NodeInstance("1", "checkpoint_loader", {}),
        "2": NodeInstance("2", "clip_text_encode", {"text": "mux"}),
        "3": NodeInstance("3", "empty_video_latent",
                          {"width": 24, "height": 16, "length": 3}),
        "4": NodeInstance("4", "video_sampler", {"model": ["1", 0], "positive": ["2", 0],
                                                  "video_latent": ["3", 0],
                                                  "fps": 8.0, "steps": 2}),
        "5": NodeInstance("5", "create_video", {"frames": ["4", 0], "fps": 8.0}),
        "6": NodeInstance("6", "audio_structure",
                          {"duration": 0.4, "sample_rate": 8000, "text": "amb"}),
        "7": NodeInstance("7", "av_mux", {"video": ["5", 0], "audio": ["6", 0],
                                          "fps": 8.0}),
    })
    j = e.submit(wf)
    assert _wait(j) == "done", j.error
    a = j.result["assets"][0]
    assert a["kind"] == "video" and Path(a["path"]).exists()
    man = json.loads(Path(a["path"]).read_text(encoding="utf-8"))
    assert man["avi"]["streams"] == 2 and man["avi"]["audio"]["chunks"] >= 3
    assert Path(man["wav"]["path"]).read_bytes()[:4] == b"RIFF"
    e.shutdown()


def test_protocol_v5_routes():
    p = MediaEngineProtocol()
    for path in ("/ops", "/native", "/mux", "/capabilities_md"):
        code, d = p.dispatch("GET", path)
        assert code == 200, (path, d)
    assert p.dispatch("GET", "/ops")[1]["operators"] >= 31
    assert p.dispatch("GET", "/native")[1]["contracts"][0]["ok"]
    assert "WAVEFORMATEX" in p.dispatch("GET", "/mux")[1]["audio_track"]
    code, r = p.dispatch("POST", "/ops/graph", body={"graph": demo_graph()})
    assert code == 200 and r["nodes_executed"] == 7
    code, r = p.dispatch("POST", "/native/check", body={"backend": "tuan-operator-cpu"})
    assert code == 200 and r["ok"]
    assert p.dispatch("POST", "/native/check", body={"backend": "missing"})[0] == 404
    assert len(p.routes()) >= 43
    p.engine.shutdown()


def test_capability_matrix_v5():
    m = capability_matrix()
    assert m["architecture_coverage_pct"] >= 94.5
    assert m["counts"]["aligned"] >= 48 and m["counts"]["slot"] == 3
    assert m["internal_items"] >= 58
    assert any("onnxruntime" in x for x in m["honest_caveats"])
    assert any("接口约定" in x for x in m["honest_caveats"])
