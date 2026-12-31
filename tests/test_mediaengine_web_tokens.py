"""本轮回归: Web 同源令牌 / Comfy 画布接入 / server 端点 / 真执行。"""
from __future__ import annotations

import json

import re
import tempfile
import time
from pathlib import Path

import pytest

from tuan_cli.mediaengine import (MediaEngineProtocol, capability_matrix,
                                  default_registry, render_canvas,
                                  render_html)
from tuan_cli.mediaengine import web_bridge, web_tokens

ROOT = Path(__file__).resolve().parents[1]
WEB_HTML = ROOT / "docs" / "preview" / "工作台_优化设计.html"
SERVER = ROOT / "tuan_cli" / "web" / "server.py"


def _web_tokens() -> dict:
    if not WEB_HTML.is_file():
        pytest.skip("Web 工作台 HTML 不在本环境")
    m = re.search(r":root\{\n.*?\n\}", WEB_HTML.read_text(encoding="utf-8"), re.S)
    assert m
    return {k: v.strip() for k, v in
            re.findall(r"(--[a-z0-9-]+)\s*:\s*([^;]+);", m.group(0))}


# ---------------------------------------------------------------- 令牌同源

def test_web_token_parity():
    ours, theirs = web_tokens.token_values(), _web_tokens()
    assert ours == theirs, "媒体引擎令牌与 Web 工作台 :root 漂移"
    for k in ("--canvas", "--ink", "--olive", "--lime", "--r-sm", "--sp-3",
              "--font-ui", "--font-mono"):
        assert ours[k] == theirs[k]
    css = web_tokens.full_css()
    assert "--canvas:#F4F0E4" in css and "TUAN-3PX-CSS-BEGIN" in css
    assert "data:image/png;base64," in web_tokens.brand_mark_css()


def test_canvas_and_showreel_share_web_tokens():
    from tuan_cli.mediaengine import TemplateLibrary
    c = render_canvas()
    v = render_html(TemplateLibrary().get("upscale_chain"), [])
    for h in (c, v):
        assert "--canvas:#F4F0E4" in h and "brand-mark" in h
        assert "http://" not in h and "https://" not in h
        assert "__WEB_TOKENS__" not in h and "/*__CATALOG__*/" not in h
    assert "<body lang-3px>" in c or 'class="lang-3px"' in c
    assert "var(--font-mono)" in v
    assert "TUAN-3PX-CSS-BEGIN" in c and "TUAN-3PX-CSS-BEGIN" in v


def test_brand_mask_matches_web():
    if not WEB_HTML.is_file():
        pytest.skip("Web 工作台 HTML 不在本环境")
    b64 = re.search(r"data:image/png;base64,([A-Za-z0-9+/=]+)",
                    WEB_HTML.read_text(encoding="utf-8")).group(1)
    assert web_tokens.BRAND_MASK_PNG_B64 == b64


# ---------------------------------------------------------------- 接入层标记

def test_web_workbench_layers():
    if not WEB_HTML.is_file():
        pytest.skip("Web 工作台 HTML 不在本环境")
    s = WEB_HTML.read_text(encoding="utf-8")
    for k in ("TUAN-ME-HOOK-BEGIN", "TUAN-ME-CSS-BEGIN", "TUAN-ME-JS-BEGIN",
              "/api/mediaengine/submit", "cfData()", "mePanel"):
        assert k in s, k
    assert s.count("</body>") == 1


# ---------------------------------------------------------------- 别名表

def test_alias_map_integrity():
    a = web_bridge.cf_alias_map()
    assert a["count"] >= 30 and a["unresolved"] == []
    known = {c["class_type"] for c in default_registry().catalog()}
    assert set(a["mappings"].values()) <= known
    assert len(web_bridge.CF_WIDGET_ORDER) >= 30


# ---------------------------------------------------------------- cfData 真转换

def _cfdata():
    return {"nodes": [
        {"node_id": "n1", "ntype": "text", "params": {"content": "青小团"},
         "inputs": [], "outputs": [{"name": "out"}]},
        {"node_id": "n2", "ntype": "identity", "params": {},
         "inputs": [{"name": "in"}], "outputs": [{"name": "out"}]},
        {"node_id": "n3", "ntype": "concat", "params": {"separator": " · "},
         "inputs": [{"name": "a"}, {"name": "b"}], "outputs": [{"name": "out"}]}],
        "edges": [
            {"src_node": "n1", "src_port": "out", "dst_node": "n2", "dst_port": "in"},
            {"src_node": "n2", "src_port": "out", "dst_node": "n3", "dst_port": "a"}]}


def test_comfy_data_to_prompt_real():
    c = web_bridge.litegraph_to_prompt(_cfdata())
    p = c["prompt"]["prompt"]
    assert set(c["mapped"].values()) == {"string_literal", "string_primitive",
                                        "string_concat"}
    assert p["n1"]["inputs"]["value"] == "青小团"
    assert p["n3"]["inputs"]["a"] == ["n2", 0]
    assert c["links_used"] == 2
    assert any("未采用" in w for w in c["warnings"])


def test_litegraph_shape_still_supported():
    c = web_bridge.litegraph_to_prompt({"nodes": [
        {"id": 1, "type": "checkpoint_loader", "widgets_values": ["m.ckpt"], "inputs": []},
        {"id": 2, "type": "clip_text_encode", "widgets_values": ["olive", ""],
         "inputs": [{"name": "clip", "link": 1}]}],
        "links": [[1, "1", 1, "2", "clip", "model"]]})
    assert c["prompt"]["prompt"]["2"]["inputs"]["clip"] == ["1", 1]
    assert c["prompt"]["prompt"]["2"]["inputs"]["text"] == "olive"


def test_unmapped_node_fails_closed():
    with pytest.raises(ValueError, match="未登记"):
        web_bridge.litegraph_to_prompt({"nodes": [
            {"node_id": "x", "ntype": "codeanim", "params": {}, "inputs": [],
             "outputs": []}], "edges": []})


def test_bridge_status_and_execution():
    b = web_bridge.MediaEngineWebBridge(workdir=tempfile.mkdtemp(), max_workers=1)
    st = b.status()
    assert st["self_developed"] and st["comfy_bridge"] is False
    assert st["node_types"] == len(default_registry().catalog())
    assert st["aliases"] == web_bridge.cf_alias_map()["count"]
    r = b.submit({"data": _cfdata()})
    assert r["source"] == "comfy-litegraph" and r["nodes"] == 3
    for _ in range(400):
        j = b.job(r["prompt_id"])
        if j["job"]["status"] in ("done", "error", "interrupted"):
            break
        time.sleep(0.02)
    assert j["job"]["status"] == "done", j["job"]["error"]
    assert len(b.events(r["prompt_id"])["events"]) >= 6
    assert b.queue()["total"] >= 1
    assert r["prompt_id"] in b.history()["history"]
    assert b.ops()["operators"] >= 31 and b.native()["contracts"][0]["ok"]
    with pytest.raises(ValueError):
        b.submit({"data": {"nodes": [{"node_id": "z", "ntype": "codeanim",
                                      "params": {}, "inputs": [], "outputs": []}],
                           "edges": []}})
    b.engine.shutdown()


def test_ops_graph_and_capabilities():
    b = web_bridge.MediaEngineWebBridge(workdir=tempfile.mkdtemp())
    r = b.ops_graph(__import__("tuan_cli.mediaengine.ops",
                               fromlist=["demo_graph"]).demo_graph())
    assert r["nodes_executed"] >= 7 and r["signature"]
    assert "架构面覆盖率" in b.capabilities()["markdown"]
    assert b.mux()["audio_track"]
    b.engine.shutdown()


# ---------------------------------------------------------------- server 端点

EXPECTED_GET = ["/api/mediaengine/status", "/api/mediaengine/object_info",
                "/api/mediaengine/ops", "/api/mediaengine/native",
                "/api/mediaengine/capabilities", "/api/mediaengine/mux",
                "/api/mediaengine/job", "/api/mediaengine/jobs",
                "/api/mediaengine/events", "/api/mediaengine/history"]
EXPECTED_POST = ["/api/mediaengine/submit", "/api/mediaengine/graph",
                 "/api/mediaengine/aliases"]


def test_server_endpoints_present():
    if not SERVER.is_file():
        pytest.skip("server.py 不在本环境")
    s = SERVER.read_text(encoding="utf-8")
    for p in EXPECTED_GET + EXPECTED_POST:
        assert 'if path == "%s"' % p in s, p
    assert "_mediaengine_bridge" in s and "_mediaengine_result" in s
    assert "8188" not in s
    assert "ComfyUI 进程" in s or "不桥接" in s


def test_endpoints_doc_updated():
    doc = ROOT / "docs" / "API_ENDPOINTS.md"
    if not doc.is_file():
        pytest.skip("端点文档不在本环境")
    s = doc.read_text(encoding="utf-8")
    for p in EXPECTED_GET + EXPECTED_POST:
        assert "`%s`" % p in s, p
    baseline = json.loads((ROOT / "bench/api-contract.json").read_text(encoding="utf-8"))
    n = len(baseline["faces"]["web_api"])
    assert "端点总数: **%d**" % n in s


def test_capability_matrix_v6():
    m = capability_matrix()
    assert m["architecture_coverage_pct"] >= 95.0
    assert m["counts"]["aligned"] >= 52 and m["counts"]["slot"] == 3
    assert m["internal_items"] >= 62
    assert any("Comfy 画布形状" in x for x in m["honest_caveats"])
    assert len(MediaEngineProtocol().routes()) >= 44
