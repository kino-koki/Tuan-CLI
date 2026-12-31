"""本轮完善回归: 模板双向桥接 / ONNX 覆盖 / AV 负例 / 演示页交互 / 20 端点。"""
from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path

import pytest

from tuan_cli.mediaengine import (MediaEngineProtocol, capability_matrix,
                                  default_registry, onnx_coverage,
                                  render_canvas, render_showcase,
                                  template_catalog, template_names,
                                  template_to_cfdata, validate_av_sync,
                                  write_av_container, ENGINE_TO_CF)
from tuan_cli.mediaengine import onnx_proto, web_bridge
from tuan_cli.mediaengine.audio_codec import synth_pcm
from tuan_cli.mediaengine.container import encode_avi_av
from tuan_cli.mediaengine.pixels import Frame

ROOT = Path(__file__).resolve().parents[1]
WEB_HTML = ROOT / "docs" / "preview" / "工作台_优化设计.html"
SERVER = ROOT / "tuan_cli" / "web" / "server.py"


# ---------------------------------------------------------------- 模板双向桥接

def test_engine_to_cf_map():
    assert len(ENGINE_TO_CF) >= 29
    known = {c["class_type"] for c in default_registry().catalog()}
    assert set(ENGINE_TO_CF) <= known
    assert ENGINE_TO_CF["checkpoint_loader"] == "checkpoint_loader"
    assert ENGINE_TO_CF["empty_latent_image"] == "latent_empty"
    assert ENGINE_TO_CF["api_text_to_image"] == "diffusion_image"


def test_template_catalog_and_all_convertible():
    c = template_catalog()
    assert c["count"] == 9 and c["ok"]
    assert {t["name"] for t in c["templates"]} == set(template_names())
    for x in c["templates"]:
        assert x["nodes"] > 0 and x["types"]
    for name in template_names():
        d = template_to_cfdata(name)
        assert d["nodes"] and d["links"] >= 0 and d["positions"]
        assert len(d["positions"]) == len(d["nodes"])
        assert d["cf_mapped"] + d["native_passthrough"] == len(d["nodes"])
        assert all("node_id" in n and "ntype" in n and "params" in n
                   and "inputs" in n and "outputs" in n for n in d["nodes"])
        assert all("src_node" in e and "dst_node" in e for e in d["edges"])
        c2 = web_bridge.litegraph_to_prompt(
            {"nodes": d["nodes"], "edges": d["edges"]})
        assert len(c2["prompt"]["prompt"]) == len(d["nodes"])


def test_template_to_canvas_to_engine_execution():
    """真闭环: 模板 → cfData → 引擎 prompt → 真执行 → 产物。"""
    b = web_bridge.MediaEngineWebBridge(workdir=tempfile.mkdtemp(), max_workers=1)
    d = template_to_cfdata("text_to_image")
    r = b.submit({"data": {"nodes": d["nodes"], "edges": d["edges"]}})
    assert r["ok"] and r["nodes"] == len(d["nodes"])
    for _ in range(600):
        j = b.job(r["prompt_id"])["job"]
        if j["status"] in ("done", "error", "interrupted"): break
        time.sleep(0.01)
    assert j["status"] == "done", j["error"]
    a = b.assets(r["prompt_id"])
    assert a["assets"] and a["assets"][0]["path"].endswith(".png")
    assert a["assets"][0]["preview"].startswith("/api/media?path=")
    assert a["assets"][0]["sha256"]
    assert b.templates()["count"] == 9
    assert b.template("upscale_chain")["ok"]
    with pytest.raises(ValueError, match="未知模板"):
        b.template("no_such_template")
    b.engine.shutdown()


def test_native_passthrough_and_fail_closed():
    known = {c["class_type"] for c in default_registry().catalog()}
    c = web_bridge.litegraph_to_prompt({
        "nodes": [{"node_id": "z", "ntype": "save_image",
                   "params": {"filename_prefix": "u.png"},
                   "inputs": [], "outputs": [{"name": "out"}]}],
        "edges": []})
    assert c["prompt"]["prompt"]["z"]["class_type"] == "save_image"
    assert "save_image" in known
    with pytest.raises(ValueError, match="未登记"):
        web_bridge.litegraph_to_prompt({"nodes": [
            {"node_id": "q", "ntype": "totally_unknown", "params": {},
             "inputs": [], "outputs": []}], "edges": []})


# ---------------------------------------------------------------- ONNX 覆盖

def test_onnx_coverage_full():
    c = onnx_coverage()
    assert c["operators"] == 31
    assert c["direct"] == 30 and c["composed"] == 1 and c["self_only"] == 0
    assert c["direct"] + c["composed"] + c["self_only"] == c["operators"]
    assert c["onnx_ops"] == 31
    silu = next(r for r in c["rows"] if r["op"] == "SiLU")
    assert silu["mode"] == "composed" and silu["composed_of"] == ["Sigmoid", "Mul"]
    assert all(r["onnx_op"] for r in c["rows"] if r["mode"] == "direct")
    assert len(c["rows"]) == 31
    assert "onnxruntime" in c["note"]
    assert onnx_proto.ONNX_TO_OP["RMSNorm"] == "RMSNorm"
    assert onnx_proto.ONNX_TO_OP["Upsample"] == "UpsampleNearest"
    assert onnx_proto.ONNX_TO_OP["Attention"] == "Attention"


def test_onnx_attr_dtype_and_coverage_route():
    p = MediaEngineProtocol()
    c, d = p.dispatch("GET", "/onnx/coverage")
    assert c == 200 and d["direct"] == 30
    # FLOAT(1) 与 I64(7) 初值都能真解
    raw = onnx_proto._tensor_pb("w", [2], [1.0, 2.0])
    t = onnx_proto._tensor(raw)
    assert t["dtype"] == "F32" and t["values"] == [1.0, 2.0]
    p.engine.shutdown()


def test_bridge_onnx_coverage():
    b = web_bridge.MediaEngineWebBridge(workdir=tempfile.mkdtemp())
    r = b.onnx_coverage()
    assert r["ok"] and r["direct"] == 30 and r["composed"] == 1
    assert b.status()["template_bridge"] and b.status()["onnx_coverage"]
    b.engine.shutdown()


# ---------------------------------------------------------------- AV 负例

def test_av_sync_detects_real_skew(tmp_path: Path):
    frs = [Frame(8, 8, bytes(8 * 8 * 3)) for _ in range(4)]
    a = synth_pcm(duration=0.5, sample_rate=8000, seed=9, text="skew")
    good = write_av_container(tmp_path, frs, a, prefix="good", fps=8.0)
    assert validate_av_sync(good["avi"])["in_sync"]
    bad = write_av_container(tmp_path, frs, a, prefix="bad", fps=8.0,
                             skew_samples=120)
    r = validate_av_sync(bad["avi"])
    assert r["in_sync"] is False
    assert r["max_offset_samples"] == 120
    assert r["max_offset_ms"] == 15.0
    assert len(r["offset_samples"]) == 4
    assert sum(r["offset_samples"]) == 0
    man = json.loads(Path(bad["manifest"]).read_text(encoding="utf-8"))
    assert man["sync"]["in_sync"] is False
    raw = encode_avi_av(frs, a, fps=8.0, skew_samples=120)
    assert raw[:4] == b"RIFF"


# ---------------------------------------------------------------- 演示页 / 画布 / 契约

def test_showcase_keyboard_and_track():
    h = render_showcase()
    for k in ("keydown", "ArrowRight", "ArrowLeft", "Home", "Spacebar",
              "document.querySelector('.me-track').onclick", "空格暂停 · ← → 切镜"):
        assert k in h, k
    assert "30 秒看懂" in h and "--canvas:#F4F0E4" in h
    assert "http://" not in h and "https://" not in h


def test_canvas_unchanged_parity():
    h = render_canvas()
    assert "groupThumb" in h and "data-gw" in h and "TUAN-3PX-CSS-BEGIN" in h


def test_web_html_template_layers():
    if not WEB_HTML.is_file():
        pytest.skip("Web 工作台 HTML 不在本环境")
    s = WEB_HTML.read_text(encoding="utf-8")
    for k in ("cfLoadData", "loadTemplates", "loadTemplate", "doCoverage",
              "meTpl", "/api/mediaengine/template", "/api/mediaengine/templates",
              "/api/mediaengine/onnx/coverage", "data-me=\"template\"",
              "data-me=\"coverage\"", "模板</b>"):
        assert k in s, k


def test_server_20_endpoints_and_contract():
    if not SERVER.is_file():
        pytest.skip("server.py 不在本环境")
    s = SERVER.read_text(encoding="utf-8")
    assert s.count('if path == "/api/mediaengine/') == 20
    for p in ("/api/mediaengine/templates", "/api/mediaengine/template",
              "/api/mediaengine/onnx/coverage", "/api/mediaengine/rerun"):
        assert 'if path == "%s"' % p in s, p
    doc = ROOT / "docs" / "API_ENDPOINTS.md"
    if doc.is_file():
        # 端点总数不硬编码: 与契约快照 web_api 面现场真值比对
        import json
        contract = json.loads((ROOT / "bench/api-contract.json").read_text(encoding="utf-8"))
        face = contract["faces"]["web_api"]
        n = len(face["items"]) if isinstance(face, dict) else len(face)
        t = doc.read_text(encoding="utf-8")
        assert ("端点总数: **%d**" % n) in t


def test_capability_matrix_v8():
    m = capability_matrix()
    assert m["architecture_coverage_pct"] >= 95.9
    assert m["counts"]["aligned"] >= 63 and m["counts"]["slot"] == 3
    assert m["internal_items"] >= 73
    assert any("ONNX protobuf 只解标准字段子集" in x for x in m["honest_caveats"])
    assert any("Comfy 画布形状" in x for x in m["honest_caveats"])
    assert len(MediaEngineProtocol().routes()) >= 48
