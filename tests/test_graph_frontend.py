# -*- coding: utf-8 -*-
"""阶段 13 —— 数据流图前端闭环测试 (/web/graph 页面 + /api/media 媒体回放护栏)。"""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request

from tuan_cli.web.graph_frontend import GRAPH_HTML


def _make_server(tmp_path):
    from tuan_cli.web import server as ws_mod
    from tuan_cli.web.server import WebServer

    ws_mod._SESSIONS.clear()
    srv = WebServer(kernel=None, workspace=str(tmp_path), port=0)
    srv.set_agent_factory(lambda: None)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    for _ in range(50):
        if srv._httpd is not None:
            break
        time.sleep(0.05)
    return srv


def _get(url, timeout=10):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.status, r.read()


def test_graph_frontend_served(tmp_path):
    """GET /web/graph → 200 + 三栏工作台 HTML (含画布/结果面板)。"""
    srv = _make_server(tmp_path)
    try:
        status, body = _get(f"http://127.0.0.1:{srv.port}/web/graph")
        assert status == 200
        text = body.decode("utf-8")
        assert "数据流图工作台" in text
        assert 'id="canvas"' in text
        assert 'id="results"' in text
        assert "/api/graph/run" in text
        assert "/api/graph/save" in text
        assert "/api/graph/list" in text
        assert "llm_call" in text and "codeanim" in text
    finally:
        srv._httpd.shutdown()
        srv._httpd.server_close()


def test_graph_frontend_no_cdn():
    """页面零外部 CDN (断网可用, 自包含)。"""
    assert "cdn." not in GRAPH_HTML.lower()
    assert "https://" not in GRAPH_HTML.replace("https://www.w3.org", "")


def test_workbench_cross_navigation():
    """主工作台与数据流图工作台应互相可达, 不靠手输 URL。

    回归: 两个工作台长期各自独立, 主界面无入口进 /web/graph, 图工作台
    也无返回主界面的链接 —— 用户必须手动输入 URL 才能切换。
    """
    from tuan_cli.web.frontend import FRONTEND_HTML
    # 主工作台: 顶部视图切换器 + 侧栏 footer 均应有指向数据流图工作台的入口
    assert 'href="/web/graph"' in FRONTEND_HTML
    assert 'web.graph_workbench' in FRONTEND_HTML
    assert 'data-view-target="team"' in FRONTEND_HTML  # 视图切换器存在
    # 图工作台: 头部应有返回主工作台的链接
    assert '<a href="/" class="backlink"' in GRAPH_HTML


def test_api_media_serves_workspace_file(tmp_path):
    """GET /api/media?path=<rel> 回放 workspace/media/ 下产物 (png 200)。"""
    srv = _make_server(tmp_path)
    try:
        media = tmp_path / "media"
        media.mkdir(parents=True, exist_ok=True)
        png = media / "frame.png"
        png.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
        status, body = _get(
            f"http://127.0.0.1:{srv.port}/api/media?path=frame.png")
        assert status == 200
        assert body.startswith(b"\x89PNG")
    finally:
        srv._httpd.shutdown()
        srv._httpd.server_close()


def test_api_media_path_traversal_rejected(tmp_path):
    """GET /api/media?path=../ → 400 (路径逃逸护栏)。"""
    srv = _make_server(tmp_path)
    try:
        try:
            status, _ = _get(
                f"http://127.0.0.1:{srv.port}/api/media?path=..%2Fsecret.txt")
        except urllib.error.HTTPError as e:
            status = e.code
        assert status == 400
    finally:
        srv._httpd.shutdown()
        srv._httpd.server_close()


def test_api_media_missing_404(tmp_path):
    """GET /api/media?path=ghost.mp4 → 404。"""
    srv = _make_server(tmp_path)
    try:
        try:
            status, _ = _get(
                f"http://127.0.0.1:{srv.port}/api/media?path=ghost.mp4")
        except urllib.error.HTTPError as e:
            status = e.code
        assert status == 404
    finally:
        srv._httpd.shutdown()
        srv._httpd.server_close()


# ---------------------------------------------------------------------------
# 媒体上传 + 异步图运行 + 本地 ComfyUI 状态 (本轮新增)
# ---------------------------------------------------------------------------

def _post(url, body=b"", headers=None, timeout=15):
    import urllib.request
    h = {"X-Tuan-Token": headers.pop("token")} if headers and "token" in headers else {}
    h.update(headers or {})
    data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST", headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


def test_frontend_has_video_pro_controls():
    """前端应包含后台运行/取消/上传/ComfyUI 状态与新节点。"""
    for marker in ('id="runAsyncBtn"', 'id="cancelBtn"', 'id="uploadBtn"',
                   'id="comfyStatus"', 'data-type="comfyui_run"',
                   'data-type="video_transition"', 'data-type="video_add_audio"',
                   "/api/media/upload", "/api/graph/submit"):
        assert marker in GRAPH_HTML, f"前端缺少 {marker}"


def test_media_upload_roundtrip(tmp_path):
    from pathlib import Path

    srv = _make_server(tmp_path)
    try:
        raw = b"\x89PNG\r\n\x1a\n" + b"uploaded-bytes"
        status, res = _post(
            f"http://127.0.0.1:{srv.port}/api/media/upload", raw,
            {"token": srv.api_token, "X-Tuan-Filename": "clip.png",
             "Content-Type": "application/octet-stream"})
        assert status == 200 and res["ok"]
        assert res["kind"] == "image" and res["size"] == len(raw)
        target = Path(res["path"])
        assert target.is_file() and target.read_bytes() == raw
        assert target.parent.name == "uploads"
        # 上传产物可经 /api/media 回放
        status, body = _get(
            f"http://127.0.0.1:{srv.port}/api/media?path={res['media_rel']}")
        assert status == 200 and body == raw
    finally:
        srv._httpd.shutdown()
        srv._httpd.server_close()


def test_media_upload_rejects_bad_extension(tmp_path):
    srv = _make_server(tmp_path)
    try:
        status, res = _post(
            f"http://127.0.0.1:{srv.port}/api/media/upload", b"x",
            {"token": srv.api_token, "X-Tuan-Filename": "evil.exe"})
        assert status == 400 and not res["ok"]
    finally:
        srv._httpd.shutdown()
        srv._httpd.server_close()


def test_media_upload_rejects_empty(tmp_path):
    srv = _make_server(tmp_path)
    try:
        status, res = _post(
            f"http://127.0.0.1:{srv.port}/api/media/upload", b"",
            {"token": srv.api_token, "X-Tuan-Filename": "empty.mp4"})
        assert status == 400 and not res["ok"]
    finally:
        srv._httpd.shutdown()
        srv._httpd.server_close()


def _simple_graph():
    return {
        "nodes": [
            {"node_id": "a", "ntype": "text", "params": {"content": "青小团"},
             "inputs": [], "outputs": [{"name": "out", "ptype": "any"}]},
        ],
        "edges": [],
    }


def test_graph_submit_and_poll_done(tmp_path):
    srv = _make_server(tmp_path)
    try:
        base = f"http://127.0.0.1:{srv.port}"
        status, sub = _post(base + "/api/graph/submit",
                            {"data": _simple_graph(), "graph_id": "g",
                             "name": "g"},
                            {"token": srv.api_token,
                             "Content-Type": "application/json"})
        assert status == 200 and sub["ok"]
        jid = sub["job_id"]
        job = {}
        for _ in range(100):
            status, r = _get_json(base + f"/api/graph/job?id={jid}", srv.api_token)
            job = r.get("job") or {}
            if job.get("status") in ("done", "error"):
                break
            time.sleep(0.05)
        assert job.get("status") == "done", job
        assert job["result"]["results"]["a"] == "青小团"
        # 轮询快照不应携带整张图 (params.data)
        assert "data" not in job.get("params", {})
    finally:
        srv._httpd.shutdown()
        srv._httpd.server_close()


def _get_json(url, token):
    import urllib.error
    import urllib.request
    req = urllib.request.Request(url, headers={"X-Tuan-Token": token})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        # 4xx/5xx 也带 JSON body (如 {ok: false, error}), 让断言能读到 error
        return exc.code, json.loads(exc.read().decode("utf-8"))


def test_graph_submit_bad_data(tmp_path):
    srv = _make_server(tmp_path)
    try:
        status, res = _post(
            f"http://127.0.0.1:{srv.port}/api/graph/submit", {"data": "nope"},
            {"token": srv.api_token, "Content-Type": "application/json"})
        assert status == 400 and not res["ok"]
    finally:
        srv._httpd.shutdown()
        srv._httpd.server_close()


def test_graph_cancel_unknown(tmp_path):
    srv = _make_server(tmp_path)
    try:
        status, res = _post(
            f"http://127.0.0.1:{srv.port}/api/graph/cancel",
            {"job_id": "job_nope"},
            {"token": srv.api_token, "Content-Type": "application/json"})
        assert status == 404 and not res["ok"]
    finally:
        srv._httpd.shutdown()
        srv._httpd.server_close()


def test_comfy_status_endpoint(tmp_path):
    """GET /api/comfy/status: 无论本机是否装了 ComfyUI, 都返回稳定结构。"""
    srv = _make_server(tmp_path)
    try:
        status, res = _get_json(
            f"http://127.0.0.1:{srv.port}/api/comfy/status", srv.api_token)
        assert status == 200 and res["ok"]
        assert isinstance(res["available"], bool)
        assert "detail" in res and "url" in res
    finally:
        srv._httpd.shutdown()
        srv._httpd.server_close()


# ---------------------------------------------------------------------------
# 自研本地推理后端 API (status / models / register / unload)
# ---------------------------------------------------------------------------

def test_local_status_endpoint(tmp_path):
    srv = _make_server(tmp_path)
    try:
        status, res = _get_json(
            f"http://127.0.0.1:{srv.port}/api/local/status", srv.api_token)
        assert status == 200 and res["ok"]
        assert isinstance(res["ready"], bool)
        assert "versions" in res and "ort_providers" in res
    finally:
        srv._httpd.shutdown()
        srv._httpd.server_close()


def test_local_models_register_and_unload(tmp_path):
    import urllib.parse
    from _tiny_onnx import build_tiny_model

    tiny = build_tiny_model(tmp_path / "tiny")
    srv = _make_server(tmp_path)
    try:
        base = f"http://127.0.0.1:{srv.port}"
        status, res = _get_json(
            base + "/api/local/models?dirs=" + urllib.parse.quote(str(tiny), safe=""),
            srv.api_token)
        assert status == 200 and res["ok"] and res["count"] >= 1
        assert any(m["name"] == "tiny-sd15" for m in res["models"])

        status, res = _get_json(
            base + "/api/local/model?id=" + urllib.parse.quote(str(tiny), safe=""),
            srv.api_token)
        assert status == 200 and res["ok"]
        assert res["model"]["name"] == "tiny-sd15"

        status, res = _post(
            base + "/api/local/model/register",
            {"path": str(tiny)},
            {"token": srv.api_token, "Content-Type": "application/json"})
        assert status == 200 and res["ok"]

        status, res = _post(
            base + "/api/local/unload", {},
            {"token": srv.api_token, "Content-Type": "application/json"})
        assert status == 200 and res["ok"] and "unloaded" in res
    finally:
        srv._httpd.shutdown()
        srv._httpd.server_close()


def test_local_safetensors_inspect_endpoint(tmp_path):
    """GET /api/local/safetensors?path=: 体检 .safetensors, 不物化张量。

    坏文件/缺 path → 400 (fail-closed), 绝不返回空摘要假装成功。
    """
    import struct
    import urllib.parse

    # 合成一个 2 张量 safetensors
    header = {
        "w": {"dtype": "F32", "shape": [2, 2], "data_offsets": [0, 16]},
        "b": {"dtype": "I64", "shape": [2], "data_offsets": [16, 32]},
    }
    hb = json.dumps(header).encode("utf-8")
    st = tmp_path / "m.safetensors"
    st.write_bytes(struct.pack("<Q", len(hb)) + hb + b"\x00" * 32)

    srv = _make_server(tmp_path)
    try:
        base = f"http://127.0.0.1:{srv.port}"
        status, res = _get_json(
            base + "/api/local/safetensors?path=" + urllib.parse.quote(str(st), safe=""),
            srv.api_token)
        assert status == 200 and res["ok"]
        info = res["info"]
        assert info["tensor_count"] == 2
        assert info["data_bytes"] == 32
        assert set(info["names"]) == {"w", "b"}
        assert info["dtypes"] == {"F32": 1, "I64": 1}

        # 缺 path → 400
        status, res = _get_json(base + "/api/local/safetensors", srv.api_token)
        assert status == 400 and not res["ok"]

        # 坏文件 → 400
        bad = tmp_path / "bad.safetensors"
        bad.write_bytes(b"\x00\x01")
        status, res = _get_json(
            base + "/api/local/safetensors?path=" + urllib.parse.quote(str(bad), safe=""),
            srv.api_token)
        assert status == 400 and not res["ok"]
    finally:
        srv._httpd.shutdown()
        srv._httpd.server_close()


def test_frontend_has_all_local_node_types():
    """自研本地推理节点必须同时出现在调色板与检查器元数据中。"""
    from tuan_cli.local.nodes_image import IMAGE_NODE_TYPES
    from tuan_cli.local.nodes_local import LOCAL_NODE_TYPES

    for ntype in tuple(LOCAL_NODE_TYPES) + tuple(IMAGE_NODE_TYPES):
        assert f'data-type="{ntype}"' in GRAPH_HTML, f"调色板缺 {ntype}"
        assert f"{ntype}:{{i:" in GRAPH_HTML, f"检查器元数据缺 {ntype}"


def test_graph_run_targets_subset(tmp_path):
    """POST /api/graph/run 的 targets: 只跑目标及上游, 下游不执行。"""
    srv = _make_server(tmp_path)
    try:
        graph = {
            "nodes": [
                {"node_id": "a", "ntype": "text", "params": {"content": "hi"},
                 "inputs": [], "outputs": [{"name": "out", "ptype": "any"}]},
                {"node_id": "b", "ntype": "identity", "params": {},
                 "inputs": [{"name": "in", "ptype": "any"}],
                 "outputs": [{"name": "out", "ptype": "any"}]},
                {"node_id": "c", "ntype": "identity", "params": {},
                 "inputs": [{"name": "in", "ptype": "any"}],
                 "outputs": [{"name": "out", "ptype": "any"}]},
            ],
            "edges": [
                {"src_node": "a", "src_port": "out", "dst_node": "b", "dst_port": "in"},
                {"src_node": "b", "src_port": "out", "dst_node": "c", "dst_port": "in"},
            ],
        }
        status, res = _post(
            f"http://127.0.0.1:{srv.port}/api/graph/run",
            {"data": graph, "graph_id": "g", "name": "g", "targets": ["b"]},
            {"token": srv.api_token, "Content-Type": "application/json"})
        assert status == 200 and res["ok"]
        assert res["results"]["b"] == "hi"
        assert "c" not in res["results"]
    finally:
        srv._httpd.shutdown()
        srv._httpd.server_close()


def test_comfy_workflow_convert_endpoint(tmp_path):
    """POST /api/local/workflow/convert: ComfyUI API workflow → Tuan 图。"""
    srv = _make_server(tmp_path)
    try:
        wf = {
            "1": {"class_type": "CheckpointLoaderSimple",
                  "inputs": {"ckpt_name": "sd15.safetensors"}},
            "2": {"class_type": "CLIPTextEncode",
                  "inputs": {"text": "a cat", "clip": ["1", 1]}},
            "3": {"class_type": "EmptyLatentImage",
                  "inputs": {"width": 512, "height": 512, "batch_size": 1}},
            "4": {"class_type": "KSampler",
                  "inputs": {"seed": 1, "steps": 4, "cfg": 1.0,
                             "sampler_name": "euler", "scheduler": "normal",
                             "model": ["1", 0], "positive": ["2", 0],
                             "latent_image": ["3", 0]}},
            "5": {"class_type": "VAEDecode",
                  "inputs": {"samples": ["4", 0], "vae": ["1", 2]}},
        }
        status, res = _post(
            f"http://127.0.0.1:{srv.port}/api/local/workflow/convert",
            {"workflow": wf, "strict": False},
            {"token": srv.api_token, "Content-Type": "application/json"})
        assert status == 200 and res["ok"]
        assert res["mapped_nodes"] == 5
        assert any(n["ntype"] == "local_ksampler" for n in res["nodes"])
    finally:
        srv._httpd.shutdown()
        srv._httpd.server_close()


def test_graph_cache_across_runs_and_clear(tmp_path):
    """跨运行节点缓存: 第二次命中 cache_hit; 清缓存后重新执行。"""
    srv = _make_server(tmp_path)
    try:
        base = f"http://127.0.0.1:{srv.port}"
        graph = {
            "nodes": [
                {"node_id": "a", "ntype": "text", "params": {"content": "hi"},
                 "inputs": [], "outputs": [{"name": "out", "ptype": "any"}]},
            ],
            "edges": [],
        }
        body = {"data": graph, "graph_id": "g", "name": "g"}
        status, first = _post(base + "/api/graph/run", body,
                              {"token": srv.api_token,
                               "Content-Type": "application/json"})
        assert status == 200 and first["ok"]
        assert not any(l.get("cache_hit") for l in first["logs"])
        status, second = _post(base + "/api/graph/run", body,
                               {"token": srv.api_token,
                                "Content-Type": "application/json"})
        assert status == 200 and second["ok"]
        assert any(l.get("cache_hit") for l in second["logs"])
        status, cleared = _post(base + "/api/graph/cache/clear", {},
                                {"token": srv.api_token,
                                 "Content-Type": "application/json"})
        assert status == 200 and cleared["cleared"] >= 1
        status, third = _post(base + "/api/graph/run", body,
                              {"token": srv.api_token,
                               "Content-Type": "application/json"})
        assert status == 200 and third["ok"]
        assert not any(l.get("cache_hit") for l in third["logs"])
    finally:
        srv._httpd.shutdown()
        srv._httpd.server_close()


def test_local_progress_endpoint(tmp_path):
    """同步运行返回 run_id, /api/local/progress 可读到最后状态。"""
    srv = _make_server(tmp_path)
    try:
        base = f"http://127.0.0.1:{srv.port}"
        graph = {"nodes": [
            {"node_id": "a", "ntype": "text", "params": {"content": "hi"},
             "inputs": [], "outputs": [{"name": "out", "ptype": "any"}]}],
            "edges": []}
        status, res = _post(base + "/api/graph/run",
                            {"data": graph, "graph_id": "g", "name": "g"},
                            {"token": srv.api_token,
                             "Content-Type": "application/json"})
        assert status == 200 and res["ok"] and res.get("run_id")
        status, pr = _get_json(
            base + "/api/local/progress?key=" + res["run_id"], srv.api_token)
        assert status == 200 and pr["ok"]
        assert pr["progress"]["message"] == "done"
        try:
            status, _ = _get_json(base + "/api/local/progress?key=nope",
                                  srv.api_token)
        except urllib.error.HTTPError as exc:
            status = exc.code
        assert status == 404
    finally:
        srv._httpd.shutdown()
        srv._httpd.server_close()


def test_comfy_workflow_export_endpoint(tmp_path):
    """POST /api/local/workflow/export: Tuan 图 → ComfyUI API workflow。"""
    srv = _make_server(tmp_path)
    try:
        base = f"http://127.0.0.1:{srv.port}"
        graph = {"nodes": [
            {"node_id": "1", "ntype": "local_checkpoint_loader",
             "params": {"model_path": "sd15.safetensors"},
             "inputs": [], "outputs": [{"name": "model", "ptype": "any"}]},
            {"node_id": "2", "ntype": "local_clip_encode",
             "params": {"text": "a cat"},
             "inputs": [{"name": "model", "ptype": "any"}],
             "outputs": [{"name": "conditioning", "ptype": "any"}]},
            {"node_id": "3", "ntype": "local_empty_latent",
             "params": {"width": 512, "height": 512, "batch_size": 1},
             "inputs": [], "outputs": [{"name": "latent", "ptype": "any"}]},
            {"node_id": "4", "ntype": "local_ksampler",
             "params": {"steps": 4, "cfg": 1.0, "seed": 1,
                        "sampler": "euler", "scheduler": "normal"},
             "inputs": [{"name": "model", "ptype": "any"},
                        {"name": "positive", "ptype": "any"},
                        {"name": "latent", "ptype": "any"}],
             "outputs": [{"name": "latent", "ptype": "any"}]},
        ], "edges": [
            {"src_node": "1", "src_port": "model",
             "dst_node": "2", "dst_port": "model"},
            {"src_node": "1", "src_port": "model",
             "dst_node": "4", "dst_port": "model"},
            {"src_node": "2", "src_port": "conditioning",
             "dst_node": "4", "dst_port": "positive"},
            {"src_node": "3", "src_port": "latent",
             "dst_node": "4", "dst_port": "latent"},
        ]}
        status, res = _post(base + "/api/local/workflow/export",
                            {"graph": graph, "strict": False},
                            {"token": srv.api_token,
                             "Content-Type": "application/json"})
        assert status == 200 and res["ok"]
        wf = res["workflow"]
        assert wf["1"]["class_type"] == "CheckpointLoaderSimple"
        assert wf["4"]["class_type"] == "KSampler"
        assert wf["4"]["inputs"]["positive"] == ["2", 0]
        assert wf["4"]["inputs"]["model"] == ["1", 0]
    finally:
        srv._httpd.shutdown()
        srv._httpd.server_close()


def test_frontend_has_groups_and_node_colors():
    """ComfyUI 式节点分组与颜色编辑入口。"""
    for marker in ('id="newGroupBtn"', "data-gdrag", "data-gdel",
                   "data-color", "groups = []", "groups: groups.map"):
        assert marker in GRAPH_HTML, f"前端缺少 {marker}"


def test_local_model_init_endpoint(tmp_path):
    """POST /api/local/model/init: 标准组件目录 → tuan_model.json。"""
    import shutil
    from _tiny_onnx import build_tiny_model

    src = build_tiny_model(tmp_path / "src")
    target = tmp_path / "model_dir"
    target.mkdir()
    for name in ("text_encoder.onnx", "unet.onnx", "vae_decoder.onnx",
                 "vae_encoder.onnx"):
        shutil.copy2(src / name, target / name)
    srv = _make_server(tmp_path)
    try:
        base = f"http://127.0.0.1:{srv.port}"
        status, res = _post(base + "/api/local/model/init",
                            {"dir": str(target), "name": "api-model"},
                            {"token": srv.api_token,
                             "Content-Type": "application/json"})
        assert status == 200 and res["ok"]
        assert res["model"]["name"] == "api-model"
        assert (target / "tuan_model.json").is_file()
        status, res = _post(base + "/api/local/model/init",
                            {"dir": str(target)},
                            {"token": srv.api_token,
                             "Content-Type": "application/json"})
        assert status == 400 and not res["ok"]
    finally:
        srv._httpd.shutdown()
        srv._httpd.server_close()
