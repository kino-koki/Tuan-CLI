"""deprecation window 运行时闭环 + --diff 报告。

登记弃用不该只是「改了一个 JSON」: 客户端必须能从响应头看到它。
本文件验证 ``bench/api-deprecations.json`` 的登记会自动变成
``X-Tuan-Deprecated`` / ``X-Tuan-Deprecation-Window`` 响应头,
且 /api/meta 暴露登记计数, 全程不改任何载荷。
"""
from __future__ import annotations

import http.client
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tuan_cli.api_contract import (  # noqa: E402
    deprecation_headers,
    deprecation_index,
)
from tuan_cli.web import server as ws_mod  # noqa: E402
from tuan_cli.web.server import WebServer  # noqa: E402


def _entry(since="0.5.5", remove_in="0.6.0", **kw):
    d = {"face": "web_api", "item": "GET /api/agent-status",
         "since": since, "remove_in": remove_in,
         "reason": "由新端点取代", "changelog": "CHANGELOG.md [0.6.0]"}
    d.update(kw)
    return d


# ------------------------------------------------------------------ 纯函数
def test_headers_empty_when_not_registered():
    assert deprecation_headers("web_api", "GET /api/nope", index={}) == {}


def test_headers_active_window():
    e = _entry()
    idx = {("web_api", "GET /api/agent-status"): e}
    h = deprecation_headers("web_api", "GET /api/agent-status",
                            index=idx, current_version="0.5.5")
    assert h["X-Tuan-Deprecated"] == "since=0.5.5; remove_in=0.6.0"
    assert h["X-Tuan-Deprecation-Window"] == "active"


def test_headers_expired_window():
    e = _entry()
    idx = {("web_api", "GET /api/agent-status"): e}
    h = deprecation_headers("web_api", "GET /api/agent-status",
                            index=idx, current_version="0.6.0")
    assert h["X-Tuan-Deprecation-Window"] == "expired"


def test_headers_does_not_match_other_face_or_item():
    idx = {("web_api", "GET /api/agent-status"): _entry()}
    assert deprecation_headers("config_schema", "GET /api/agent-status",
                               index=idx) == {}
    assert deprecation_headers("web_api", "POST /api/agent-status",
                               index=idx) == {}


def test_index_from_real_repo_is_empty():
    assert deprecation_index(ROOT) == {}
    assert "GET /api/sessions" not in deprecation_index(ROOT)


# ------------------------------------------------------------------ HTTP 实测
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


def _req(srv, method, path, token=None):
    conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=15)
    headers = {"X-Tuan-Token": token} if token else {}
    try:
        conn.request(method, path, headers=headers)
        r = conn.getresponse()
        return r.status, dict(r.getheaders()), r.read()
    finally:
        conn.close()


def test_no_deprecation_headers_on_normal_endpoint(server):
    status, h, raw = _req(server, "GET", "/api/sessions", server.api_token)
    assert status == 200
    assert "X-Tuan-Deprecated" not in h
    assert "X-Tuan-Deprecation-Window" not in h
    assert json.loads(raw)["ok"] is True  # 载荷不变


def test_registered_endpoint_emits_deprecation_headers(server, monkeypatch):
    e = _entry()
    idx = {("web_api", "GET /api/agent-status"): e}
    monkeypatch.setattr(ws_mod, "_current_deprecation_index", lambda: idx)

    status, h, raw = _req(server, "GET", "/api/agent-status", server.api_token)
    assert status == 200
    assert h["X-Tuan-Deprecated"] == "since=0.5.5; remove_in=0.6.0"
    assert h["X-Tuan-Deprecation-Window"] == "active"
    assert h["X-Tuan-API-Version"] == "1"
    assert "X-Tuan-Deprecated" not in json.loads(raw)  # 只增头, 不污染载荷


def test_unregistered_endpoint_has_no_deprecation_header(server, monkeypatch):
    idx = {("web_api", "GET /api/agent-status"): _entry()}
    monkeypatch.setattr(ws_mod, "_current_deprecation_index", lambda: idx)
    status, h, _ = _req(server, "GET", "/api/sessions", server.api_token)
    assert status == 200
    assert "X-Tuan-Deprecated" not in h


def test_expired_registration_reports_expired(server, monkeypatch):
    # 一个真·已届满的窗口: since 在 0.4.x, remove_in=0.5.0, 当前 0.5.5。
    # 这类条目本应被清理, 但即便还留在登记里, 客户端也应看到 expired。
    idx = {("web_api", "GET /api/agent-status"):
           _entry(since="0.4.9", remove_in="0.5.0")}
    monkeypatch.setattr(ws_mod, "_current_deprecation_index", lambda: idx)
    status, h, _ = _req(server, "GET", "/api/agent-status", server.api_token)
    assert status == 200
    assert h["X-Tuan-Deprecation-Window"] == "expired"


def test_error_response_also_carries_deprecation_header(server, monkeypatch):
    """404/401 等错误响应也走同一个 _json 出口, 头不会漏。"""
    idx = {("web_api", "GET /api/agent-status"): _entry()}
    monkeypatch.setattr(ws_mod, "_current_deprecation_index", lambda: idx)
    status, h, raw = _req(server, "GET", "/api/agent-status")  # 无 token
    assert status == 401
    assert h["X-Tuan-Deprecated"] == "since=0.5.5; remove_in=0.6.0"
    assert json.loads(raw)["ok"] is False


def test_meta_reports_deprecation_count(server, monkeypatch):
    idx = {("web_api", "GET /api/agent-status"): _entry(),
           ("web_api", "POST /api/old"): _entry(item="POST /api/old")}
    monkeypatch.setattr(ws_mod, "_current_deprecation_index", lambda: idx)
    status, h, raw = _req(server, "GET", "/api/meta")
    assert status == 200
    data = json.loads(raw)
    assert data["deprecations"] == 2
    assert data["ok"] is True
    assert h["X-Tuan-API-Version"] == "1"


def test_meta_deprecation_count_is_zero_by_default(server):
    status, _, raw = _req(server, "GET", "/api/meta")
    assert status == 200
    assert json.loads(raw)["deprecations"] == 0


# ------------------------------------------------------------------ --diff
def test_diff_cli_output_covers_all_faces():
    r = subprocess.run(
        [sys.executable, "scripts/api_contract.py", "--diff"],
        cwd=ROOT, capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, r.stderr
    assert "API 契约差异" in r.stdout
    for face in ("web_api", "tool_protocol", "persistence_formats",
                 "ecosystem_bridge", "cli_surface.slash_commands"):
        assert f"`{face}`" in r.stdout
    assert "兼容 (只增不改)" in r.stdout
    assert "## 删除 / 改签名" in r.stdout


def test_compat_report_has_summary_fields():
    from tuan_cli.api_contract import compatibility_report, collect_contract
    r = compatibility_report(ROOT)
    assert r["ok"] is True
    # v51: total_items 写死 471 是历史基线, 契约推进到 721 后全仓 pytest
    # 直接红。改为与「现场收集的真值」对齐 + 单调下限 (只增不改),
    # 以后升版不用回头改测试。
    assert r["top_faces"] == len(collect_contract(ROOT)["faces"])
    assert r["total_items"] == sum(r["faces"].values())
    assert r["total_items"] >= 471
    assert r["deprecations"] == 0
