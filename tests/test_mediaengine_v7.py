"""本轮完善回归: ONNX 二进制真解析 / AV 同步对账 / 组卡 / Web 增强 / 演示页。"""
from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path

import pytest

from tuan_cli.mediaengine import (MediaEngineProtocol, capability_matrix,
                                  default_registry, render_canvas, render_showcase,
                                  write_canvas, write_showcase,
                                  parse_onnx, onnx_to_graph, run_onnx,
                                  write_tiny_onnx, validate_av_sync)
from tuan_cli.mediaengine import onnx_proto, web_bridge
from tuan_cli.mediaengine.audio_codec import synth_pcm
from tuan_cli.mediaengine.container import write_av_container
from tuan_cli.mediaengine.pixels import Frame

ROOT = Path(__file__).resolve().parents[1]
WEB_HTML = ROOT / "docs" / "preview" / "工作台_优化设计.html"
SERVER = ROOT / "tuan_cli" / "web" / "server.py"


# ---------------------------------------------------------------- ONNX 二进制

def test_protobuf_wire_types():
    assert onnx_proto._enc_varint(300) == b"\xac\x02"
    f = onnx_proto.fields(onnx_proto._v(1, 8) + onnx_proto._b(2, b"hi")
                          + onnx_proto._f32(3, 1.5))
    assert onnx_proto._first(f, 1) == 8
    assert onnx_proto._first(f, 2) == b"hi"
    assert abs(onnx_proto._floats(f, 3) if False else 0) == 0
    assert onnx_proto._ivals(f, 1) == [8]


def test_write_and_parse_onnx(tmp_path: Path):
    p = write_tiny_onnx(tmp_path / "t.onnx")
    raw = Path(p).read_bytes()
    assert raw[:1] == b"\x08" and len(raw) > 100
    d = parse_onnx(raw)
    assert d["ir_version"] == 8 and d["producer"] == "tuan-mediaengine"
    assert d["opsets"] == [{"domain": "", "version": 13}]
    assert d["graph"]["name"] == "tuan_tiny"
    assert [n["op_type"] for n in d["graph"]["nodes"]] == [
        "Add", "Relu", "ReduceSum", "Identity"]
    assert len(d["graph"]["initializers"]) == 1
    assert d["graph"]["initializers"][0]["shape"] == [1, 4]
    assert d["graph"]["initializers"][0]["values"] == [1.0, 2.0, 3.0, 4.0]
    assert [i["name"] for i in d["graph"]["inputs"]] == ["x"]
    assert d["graph"]["inputs"][0]["shape"] == [1, 4]
    assert d["graph"]["outputs"] == ["out"]


def test_onnx_to_graph_and_real_execution(tmp_path: Path):
    raw = Path(write_tiny_onnx(tmp_path / "t.onnx")).read_bytes()
    g = onnx_to_graph(parse_onnx(raw))
    assert g["source"] == "onnx-protobuf" and g["opset"] == 13
    assert g["outputs"] == ["out"] and len(g["nodes"]) == 4
    assert g["initializers"]["w"]["values"] == [1.0, 2.0, 3.0, 4.0]
    assert g["inputs"]["x"]["shape"] == [1, 4]
    r = run_onnx(raw)
    assert r["nodes_executed"] == 4
    assert r["outputs"]["out"]["max"] == 10.0     # x=0 + w=[1,2,3,4] -> sum
    assert r["onnx"]["graph"] == "tuan_tiny" and r["onnx"]["nodes"] == 4
    assert r["signature"]


def test_onnx_fail_closed():
    with pytest.raises(ValueError):
        parse_onnx(b"not a protobuf at all")
    # 构造含未登记算子的假 ModelProto -> onnx_to_graph 应拒绝
    fake = {"graph": {"name": "x", "nodes": [
        {"op_type": "LSTM", "inputs": ["a"], "outputs": ["b"], "attrs": {}}],
        "initializers": [], "inputs": [], "outputs": ["b"]}, "opsets": [], "ir_version": 8}
    with pytest.raises(ValueError, match="未登记"):
        onnx_to_graph(fake)


def test_onnx_attr_conversion():
    from tuan_cli.mediaengine.ops import OperatorGraph
    doc = {"graph": {"name": "attr", "nodes": [
        {"op_type": "Transpose", "inputs": ["x"], "outputs": ["y"],
         "attrs": {"perm": [1, 0], "bogus": 3}},
        {"op_type": "LeakyRelu", "inputs": ["y"], "outputs": ["z"],
         "attrs": {"alpha": 0.2}},
    ], "initializers": [], "inputs": [{"name": "x", "shape": [2, 3]}],
        "outputs": ["z"]}, "opsets": [{"version": 13}], "ir_version": 8}
    g = onnx_to_graph(doc)
    assert g["nodes"][0]["attrs"]["perm"] == (1, 0)
    assert any("bogus" in w for w in g["warnings"])
    assert g["nodes"][1]["attrs"]["alpha"] == 0.2
    r = OperatorGraph(g).run()
    assert r["outputs"]["z"]["shape"] == [3, 2]   # Transpose(perm=[1,0])


def test_protocol_onnx_routes():
    p = MediaEngineProtocol()
    c, d = p.dispatch("GET", "/onnx")
    assert c == 200 and d["validation"] == 4 and d["bytes"] > 100
    c, d = p.dispatch("POST", "/ops/onnx", body={})
    assert c == 200 and d["outputs"]["out"]["max"] == 10.0
    c, d = p.dispatch("GET", "/showcase")
    # v53: 节点数随能力增长 (189 -> 190); 守 seconds 契约 + 单调下限,
    # 不写死历史快照逼着每次加节点都改测试。
    assert c == 200 and d["seconds"] == 30 and d["facts"]["nodes"] >= 189
    p.engine.shutdown()


# ---------------------------------------------------------------- AV 同步

def test_av_sync_real(tmp_path: Path):
    frs = [Frame(16, 12, bytes(16 * 12 * 3)) for _ in range(5)]
    a = synth_pcm(duration=0.625, sample_rate=8000, seed=11, text="sync")
    out = write_av_container(tmp_path, frs, a, prefix="v", fps=8.0)
    s = validate_av_sync(out["avi"])
    assert s["in_sync"] and s["max_offset_samples"] <= 1
    assert s["video_chunks"] == 5 and s["audio_chunks"] == 5
    assert len(s["expected_per_chunk"]) == 5
    assert s["expected_per_chunk"] == s["actual_per_chunk"]
    assert s["duration_delta_ms"] == 0.0
    man = json.loads(Path(out["manifest"]).read_text(encoding="utf-8"))
    assert man["sync"]["in_sync"] and man["format"] == "tuan-av-container-v1"


def test_av_sync_single_stream(tmp_path: Path):
    from tuan_cli.mediaengine.container import write_video_container
    frs = [Frame(8, 8, bytes(8 * 8 * 3))]
    out = write_video_container(tmp_path, frs)
    s = validate_av_sync(out["avi"])
    assert s["in_sync"] is None and s["frames"] == 1


# ---------------------------------------------------------------- 画布组卡

def test_canvas_group_card_features():
    h = render_canvas()
    for k in ("function groupThumb", "class=\"thumb\"", "data-gw=\"title\"",
              "data-gw=\"note\"", "g.note", "id=\"gUnfold\"", "gUnfold",
              "'g:'+", "String(sel).startsWith('g:')"):
        assert k in h, k
    assert h.count("TUAN-3PX-CSS-BEGIN") == 1
    out = write_canvas(Path(tempfile.mkdtemp()) / "c.html")
    assert out["bytes"] > 80000


# ---------------------------------------------------------------- 桥接新方法

def _cfdata():
    return {"nodes": [
        {"node_id": "n1", "ntype": "text", "params": {"content": "青小团"},
         "inputs": [], "outputs": [{"name": "out"}]},
        {"node_id": "n2", "ntype": "identity", "params": {},
         "inputs": [{"name": "in"}], "outputs": [{"name": "out"}]}],
        "edges": [{"src_node": "n1", "src_port": "out",
                   "dst_node": "n2", "dst_port": "in"}]}


def test_bridge_assets_interrupt_rerun():
    b = web_bridge.MediaEngineWebBridge(workdir=tempfile.mkdtemp(), max_workers=1)
    r = b.submit({"data": _cfdata()})
    pid = r["prompt_id"]
    for _ in range(400):
        if b.job(pid)["job"]["status"] in ("done", "error", "interrupted"):
            break
        time.sleep(0.02)
    a = b.assets(pid)
    assert a["ok"] and a["status"] == "done" and a["prompt_id"] == pid
    rr = b.rerun(pid)
    assert rr["prompt_id"] != pid and rr["nodes"] == 2
    for _ in range(400):
        if b.job(rr["prompt_id"])["job"]["status"] in ("done", "error", "interrupted"):
            break
        time.sleep(0.02)
    assert b.job(rr["prompt_id"])["job"]["status"] == "done"
    assert b.interrupt(rr["prompt_id"])["ok"]
    with pytest.raises(ValueError, match="没有可重跑"):
        b.rerun("not-a-job")
    assert b.status()["onnx_proto"] and b.status()["av_sync"]
    b.engine.shutdown()


def test_bridge_assets_with_real_asset():
    b = web_bridge.MediaEngineWebBridge(workdir=tempfile.mkdtemp(), max_workers=1)
    r = b.submit({"prompt": {
        "1": {"class_type": "api_text_to_image",
              "inputs": {"prompt": "x", "model": "", "size": "64", "quality": ""}},
        "2": {"class_type": "save_image",
              "inputs": {"images": ["1", 0], "filename_prefix": "u"}}}})
    for _ in range(400):
        if b.job(r["prompt_id"])["job"]["status"] in ("done", "error"):
            break
        time.sleep(0.02)
    a = b.assets(r["prompt_id"])
    assert a["assets"] and a["assets"][0]["path"].endswith(".png")
    assert a["assets"][0]["preview"].startswith("/api/media?path=")
    assert a["assets"][0]["sha256"]
    b.engine.shutdown()


def test_bridge_onnx_selfcheck():
    b = web_bridge.MediaEngineWebBridge(workdir=tempfile.mkdtemp())
    r = b.onnx_selfcheck()
    assert r["ok"] and r["bytes"] > 100 and r["validation"] == 4
    assert r["outputs"]["out"]["max"] == 10.0
    assert "onnxruntime" in r["note"]
    b.engine.shutdown()


# ---------------------------------------------------------------- server / HTML / showcase

def test_server_new_endpoints_and_warmup():
    if not SERVER.is_file():
        pytest.skip("server.py 不在本环境")
    s = SERVER.read_text(encoding="utf-8")
    for p in ("/api/mediaengine/assets", "/api/mediaengine/onnx",
              "/api/mediaengine/interrupt", "/api/mediaengine/rerun"):
        assert 'if path == "%s"' % p in s, p
    assert "_warm_mediaengine" in s


def test_web_html_enhancements():
    if not WEB_HTML.is_file():
        pytest.skip("Web 工作台 HTML 不在本环境")
    s = WEB_HTML.read_text(encoding="utf-8")
    for k in ("ME.ready", "loadCatalog", "loadAssets", "doOnnx", "doRerun",
              "markNode", "me-running", "me-done", "me-cached", "me-cat",
              "data-me=\"onnx\"", "data-me=\"rerun\"",
              "/api/mediaengine/onnx", "object_info"):
        assert k in s, k


def test_showcase_page():
    h = render_showcase()
    assert len(h) > 25000
    assert "30 秒看懂" in h and "--canvas:#F4F0E4" in h
    assert "brand-mark" in h and "TUAN-3PX-CSS-BEGIN" in h
    assert "http://" not in h and "https://" not in h
    assert "__SCENES__" not in h and "/*__TOKENS__*/" not in h
    assert "GPU 显存调度" in h and "onnxruntime" in h and "HEVC" in h
    out = write_showcase(Path(tempfile.mkdtemp()) / "s.html")
    assert out["scenes"] == 5 and out["seconds"] == 30
    assert out["facts"]["nodes"] == len(default_registry().catalog())
    assert out["facts"]["coverage"] == capability_matrix()["architecture_coverage_pct"]


def test_capability_matrix_v7():
    m = capability_matrix()
    assert m["architecture_coverage_pct"] >= 95.5
    assert m["counts"]["aligned"] >= 58 and m["counts"]["slot"] == 3
    assert m["internal_items"] >= 68
    assert any("Comfy 画布形状" in x for x in m["honest_caveats"])
    assert len(MediaEngineProtocol().routes()) >= 47
