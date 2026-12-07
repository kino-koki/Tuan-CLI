"""Web API 端细化: 结构化错误码 + 请求 ID (只增字段, 向后兼容)。

冻结前错误响应只有一句中文 ``error`` 文案, 客户端只能靠字符串匹配分支。
本轮把错误码与请求 ID 补进 envelope, 且**全部集中在 ``_json`` 一处**,
49 处既有错误出口零改动就自动获得新字段。
"""
from __future__ import annotations

import http.client
import json
import re
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tuan_cli.web import server as ws_mod  # noqa: E402
from tuan_cli.web.server import API_ERROR_CODES, WebServer  # noqa: E402


@pytest.fixture()
def server(tmp_path):
    ws_mod._SESSIONS.clear()
    srv = WebServer(kernel=None, workspace=str(tmp_path), port=0)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    for _ in range(60):
        if srv._httpd is not None:
            break
        time.sleep(0.05)
    yield srv
    if srv._httpd is not None:
        try:
            srv._httpd.shutdown()
        except Exception:  # noqa: BLE001
            pass
        srv._httpd.server_close()
    ws_mod._SESSIONS.clear()


def _req(srv, method, path, *, token=None, extra=None,
         declared_length=None):
    conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=15)
    headers: dict[str, str] = {}
    if token:
        headers["X-Tuan-Token"] = token
    if extra:
        headers.update(extra)
    try:
        if declared_length is not None:
            headers["Content-Length"] = str(declared_length)
            conn.putrequest(method, path)
            for k, v in headers.items():
                conn.putheader(k, v)
            conn.endheaders()
        else:
            conn.request(method, path, headers=headers)
        r = conn.getresponse()
        return r.status, dict(r.getheaders()), r.read()
    finally:
        conn.close()


def _body(raw):
    return json.loads(raw.decode("utf-8"))


# ------------------------------------------------------------------ 错误码
@pytest.mark.parametrize("method,path,token,expected_status,expected_code", [
    ("GET", "/api/sessions", None, 401, "UNAUTHORIZED"),
    ("GET", "/api/no-such-endpoint", True, 404, "NOT_FOUND"),
    ("PATCH", "/api/sessions", True, 405, "METHOD_NOT_ALLOWED"),
])
def test_error_code_on_common_failures(server, method, path, token,
                                       expected_status, expected_code):
    tok = server.api_token if token else None
    status, h, raw = _req(server, method, path, token=tok)
    assert status == expected_status
    data = _body(raw)
    assert data["ok"] is False
    assert data["error"]
    assert data["code"] == expected_code
    assert h["X-Tuan-API-Version"] == "1"


def test_body_limit_and_bad_length_codes(server):
    status, _, raw = _req(server, "POST", "/api/sessions/clear",
                          token=server.api_token,
                          declared_length=ws_mod.MAX_API_BODY_BYTES + 1)
    assert status == 413 and _body(raw)["code"] == "PAYLOAD_TOO_LARGE"
    status, _, raw = _req(server, "POST", "/api/sessions/clear",
                          token=server.api_token,
                          declared_length="not-a-number")
    assert status == 400 and _body(raw)["code"] == "BAD_REQUEST"


def test_cross_origin_is_forbidden(server):
    status, _, raw = _req(server, "POST", "/api/stop", token=server.api_token,
                          extra={"Origin": "http://evil.example"})
    assert status == 403
    assert _body(raw)["code"] == "FORBIDDEN"


def test_uncaught_exception_code(server, monkeypatch):
    def boom():
        raise RuntimeError("injected")

    monkeypatch.setattr(server, "slash_commands", boom, raising=False)
    status, _, raw = _req(server, "GET", "/api/slash", token=server.api_token)
    assert status == 500
    assert _body(raw)["code"] == "INTERNAL_ERROR"


def test_success_payload_is_unchanged(server):
    """成功载荷一个字段都不加 —— 兼容性底线。"""
    status, _, raw = _req(server, "GET", "/api/sessions",
                          token=server.api_token)
    assert status == 200
    data = _body(raw)
    assert data["ok"] is True
    assert "code" not in data and "request_id" not in data


def test_meta_lists_error_codes(server):
    status, _, raw = _req(server, "GET", "/api/meta")
    assert status == 200
    data = _body(raw)
    assert data["error_codes"] == list(API_ERROR_CODES)
    assert "UNAUTHORIZED" in data["error_codes"]
    assert data["request_id_header"] == "X-Tuan-Request-Id"


def test_error_codes_are_stable_and_sorted():
    assert API_ERROR_CODES == tuple(sorted(API_ERROR_CODES))
    for code in ("UNAUTHORIZED", "NOT_FOUND", "METHOD_NOT_ALLOWED",
                 "PAYLOAD_TOO_LARGE", "INTERNAL_ERROR"):
        assert code in API_ERROR_CODES


# ------------------------------------------------------------------ 请求 ID
def test_request_id_header_and_payload(server):
    status, h, raw = _req(server, "GET", "/api/no-such",
                          token=server.api_token)
    assert status == 404
    rid = h.get("X-Tuan-Request-Id")
    assert rid and re.fullmatch(r"[0-9a-f]{12}", rid)
    assert _body(raw)["request_id"] == rid


def test_request_id_is_unique_per_request(server):
    ids = set()
    for _ in range(4):
        _, h, _ = _req(server, "GET", "/api/meta")
        ids.add(h.get("X-Tuan-Request-Id"))
    assert len(ids) == 4


def test_options_also_has_request_id(server):
    status, h, _ = _req(server, "OPTIONS", "/api/chat")
    assert status == 204
    assert re.fullmatch(r"[0-9a-f]{12}", h.get("X-Tuan-Request-Id", ""))


def test_error_envelope_keeps_legacy_keys(server):
    """新增字段不能挤掉 ok / error。"""
    status, _, raw = _req(server, "GET", "/api/sessions")
    assert status == 401
    data = _body(raw)
    assert data["ok"] is False
    assert isinstance(data["error"], str) and data["error"]
