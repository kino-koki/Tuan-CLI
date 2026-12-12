# -*- coding: utf-8 -*-
"""本地 ComfyUI 客户端测试 —— 用假 HTTP 服务模拟官方 API, 不依赖真实 ComfyUI。

覆盖:
  * /system_stats 健康探测 (在线/离线)
  * /prompt 提交 → /history 轮询 → /view 下载 的完整链路
  * 多输出选择 (视频优先) / only_nodes 过滤
  * UI 格式 workflow 拒绝 / 缺 class_type 拒绝 / JSON 解析
  * 提交被拒 (node_errors) / 执行失败 / 超时 / 连接失败 (fail-closed)
  * 占位符注入 ({{prompt}} / {{image}} / 任意 key)
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from tuan_cli.media.comfy_client import (
    ComfyUIClient,
    ComfyUIError,
    load_api_workflow,
    substitute_placeholders,
)

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"png-body"
MP4_BYTES = b"\x00\x00\x00\x18ftypmp42" + b"mp4-body"


class _FakeComfy:
    """可配置的假 ComfyUI 服务 (ThreadingHTTPServer + 状态字典)。"""

    def __init__(self) -> None:
        self.state: dict = {
            "system_stats": {"system": {"comfyui_version": "0.3.40"},
                             "devices": [{"name": "cuda:0"}]},
            "prompt_response": {"prompt_id": "p1"},
            "prompt_status": 200,
            "history": {},          # prompt_id -> entry (None = 未完成)
            "submitted": None,
            "files": {"out.png": PNG_BYTES, "out.mp4": MP4_BYTES},
            "polls": 0,
        }
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # noqa: N802
                pass

            def _send(self, code: int, body: bytes = b"",
                      ctype: str = "application/json") -> None:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):  # noqa: N802
                st = outer.state
                if self.path == "/system_stats":
                    return self._send(200, json.dumps(st["system_stats"]).encode())
                if self.path.startswith("/history/"):
                    st["polls"] += 1
                    pid = self.path.rsplit("/", 1)[-1]
                    entry = st["history"].get(pid)
                    payload = {} if entry is None else {pid: entry}
                    return self._send(200, json.dumps(payload).encode())
                if self.path.startswith("/view"):
                    from urllib.parse import parse_qs, urlparse
                    qs = parse_qs(urlparse(self.path).query)
                    name = (qs.get("filename") or [""])[0]
                    raw = st["files"].get(name)
                    if raw is None:
                        return self._send(404, b"{}")
                    return self._send(200, raw, "application/octet-stream")
                return self._send(404, b"{}")

            def do_POST(self):  # noqa: N802
                st = outer.state
                length = int(self.headers.get("Content-Length", 0) or 0)
                raw = self.rfile.read(length) if length else b"{}"
                if self.path == "/prompt":
                    st["submitted"] = json.loads(raw.decode())
                    return self._send(st["prompt_status"],
                                      json.dumps(st["prompt_response"]).encode())
                if self.path in ("/interrupt", "/queue"):
                    return self._send(200, b"{}")
                return self._send(404, b"{}")

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_port
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def client(self, **kw) -> ComfyUIClient:
        kw.setdefault("poll_interval", 0.01)
        kw.setdefault("timeout", 5.0)
        return ComfyUIClient(self.url, **kw)

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture()
def fake():
    server = _FakeComfy()
    yield server
    server.close()


WORKFLOW = {"3": {"class_type": "KSampler", "inputs": {"seed": 1}}}


def _history(image: str = "", video: str = "") -> dict:
    outputs: dict = {}
    if image:
        outputs["1"] = {"images": [{"filename": image, "subfolder": "", "type": "output"}]}
    if video:
        outputs["2"] = {"videos": [{"filename": video, "subfolder": "", "type": "output"}]}
    return {"outputs": outputs, "status": {"status_str": "success", "completed": True}}


# ---------------------------------------------------------------------------
# 健康 / 提交 / 下载
# ---------------------------------------------------------------------------

def test_available_ok(fake):
    ok, detail = fake.client().available()
    assert ok and "0.3.40" in detail and "cuda:0" in detail


def test_available_offline():
    # 指向一个必然拒绝的端口: available() 不抛异常, 返回 (False, 原因)
    ok, detail = ComfyUIClient("http://127.0.0.1:1", timeout=0.5).available()
    assert ok is False and "无法连接" in detail


def test_run_downloads_outputs_and_prefers_video(fake, tmp_path):
    fake.state["history"]["p1"] = _history(image="out.png", video="out.mp4")
    result = fake.client().run(WORKFLOW, str(tmp_path), timeout=5, prefix="t")
    assert result["prompt_id"] == "p1"
    assert result["kind"] == "video"
    assert result["out_path"].endswith(".mp4")
    assert result["video"] == result["out_path"]
    assert result["count"] == 2
    assert Path(result["out_path"]).read_bytes() == MP4_BYTES
    assert result["media_rel"].startswith("t_")
    # 提交的 workflow 原样透传 (外加 client_id)
    assert fake.state["submitted"]["prompt"] == WORKFLOW


def test_only_nodes_filters_outputs(fake, tmp_path):
    fake.state["history"]["p1"] = _history(image="out.png", video="out.mp4")
    result = fake.client().run(WORKFLOW, str(tmp_path), timeout=5,
                               only_nodes=["1"])
    assert result["kind"] == "image"
    assert result["count"] == 1
    assert result["image"].endswith(".png")


def test_download_writes_into_workspace_media(fake, tmp_path):
    fake.state["history"]["p1"] = _history(image="out.png")
    result = fake.client().run(WORKFLOW, str(tmp_path), timeout=5)
    out = Path(result["out_path"])
    assert out.parent == (tmp_path / "media").resolve()


# ---------------------------------------------------------------------------
# fail-closed
# ---------------------------------------------------------------------------

def test_submit_rejected_by_node_errors(fake, tmp_path):
    fake.state["prompt_status"] = 400
    fake.state["prompt_response"] = {"error": "bad", "node_errors": {"3": "boom"}}
    with pytest.raises(ComfyUIError, match="node_errors"):
        fake.client().run(WORKFLOW, str(tmp_path), timeout=2)


def test_submit_without_prompt_id_fail_closed(fake, tmp_path):
    fake.state["prompt_response"] = {"number": 0}
    with pytest.raises(ComfyUIError, match="prompt_id"):
        fake.client().run(WORKFLOW, str(tmp_path), timeout=2)


def test_execution_error_status_raises(fake, tmp_path):
    fake.state["history"]["p1"] = {
        "outputs": {},
        "status": {"status_str": "error",
                   "messages": [["execution_error", {"node_id": "3"}]]},
    }
    with pytest.raises(ComfyUIError, match="执行失败"):
        fake.client().run(WORKFLOW, str(tmp_path), timeout=2)


def test_timeout_raises(fake, tmp_path):
    # history 永远为空 → 轮询到超时
    with pytest.raises(ComfyUIError, match="超时"):
        fake.client().run(WORKFLOW, str(tmp_path), timeout=0.15)


def test_no_outputs_fail_closed(fake, tmp_path):
    fake.state["history"]["p1"] = {"outputs": {}, "status": {"completed": True}}
    with pytest.raises(ComfyUIError, match="无 outputs|可下载文件"):
        fake.client().run(WORKFLOW, str(tmp_path), timeout=2)


def test_connection_refused_raises():
    with pytest.raises(ComfyUIError, match="无法连接"):
        ComfyUIClient("http://127.0.0.1:1", timeout=0.5).submit(WORKFLOW)


# ---------------------------------------------------------------------------
# workflow 校验 / 占位符
# ---------------------------------------------------------------------------

def test_ui_workflow_rejected():
    with pytest.raises(ComfyUIError, match="UI 格式"):
        load_api_workflow({"nodes": [{"id": 1}], "links": []})


def test_missing_class_type_rejected():
    with pytest.raises(ComfyUIError, match="class_type"):
        load_api_workflow({"1": {"inputs": {}}})


def test_empty_workflow_rejected():
    with pytest.raises(ComfyUIError, match="为空"):
        load_api_workflow({})


def test_load_workflow_from_json_string_and_path(tmp_path):
    text = json.dumps(WORKFLOW)
    assert load_api_workflow(text) == WORKFLOW
    fp = tmp_path / "wf.json"
    fp.write_text(text, encoding="utf-8")
    assert load_api_workflow(str(fp)) == WORKFLOW
    assert load_api_workflow("wf.json", str(tmp_path)) == WORKFLOW


def test_invalid_json_fail_closed():
    with pytest.raises(ComfyUIError, match="JSON"):
        load_api_workflow("{not-json")


def test_substitute_placeholders_deep():
    wf = {
        "1": {"class_type": "CLIPTextEncode",
              "inputs": {"text": "draw {{prompt}} from {{image}}",
                         "list": ["{{prompt}}", 3]}},
        "2": {"class_type": "X", "inputs": {"keep": "{{missing}}"}},
    }
    out = substitute_placeholders(wf, {"prompt": "a cat", "image": "/a.png"})
    assert out["1"]["inputs"]["text"] == "draw a cat from /a.png"
    assert out["1"]["inputs"]["list"] == ["a cat", 3]
    # 未知占位符原样保留 (交由 ComfyUI 暴露), 不静默清空
    assert out["2"]["inputs"]["keep"] == "{{missing}}"
    # 原图不被修改
    assert wf["1"]["inputs"]["text"] == "draw {{prompt}} from {{image}}"


def test_cancel_best_effort(fake):
    client = fake.client()
    assert client.interrupt() is True
    assert client.cancel("p1") is True
