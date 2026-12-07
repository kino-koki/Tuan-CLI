"""API 冻结准备 · 契约快照 + 兼容性回归 (docs/API_FREEZE.md §7)。

冻结前必须能证明三件事:
  1. 契约面是什么、有没有被破坏性改动 (静态快照 + 只增不改比对);
  2. 旧客户端/旧配置/旧插件还能不能用 (兼容性断言);
  3. Web API 的 HTTP 表面是否稳定 (版本头 / meta / 404 / 405 / 413 实测)。
"""
from __future__ import annotations

import http.client
import importlib.util
import json
import os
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
    API_VERSION,
    BASELINE,
    CONTRACT_SCHEMA_VERSION,
    ENDPOINTS_DOC,
    FACES,
    PACKAGE_EXPORTS_FROZEN,
    SAFETY_REDLINE_FROZEN,
    check_endpoints_doc,
    collect_contract,
    compare_contract,
    compatibility_report,
    load_baseline,
    render_endpoints_doc,
)
from tuan_cli.web import server as ws_mod  # noqa: E402
from tuan_cli.web.server import (  # noqa: E402
    MAX_API_BODY_BYTES,
    WebServer,
)


@pytest.fixture(scope="module")
def contract():
    return collect_contract(ROOT)


# ------------------------------------------------------------------ 契约快照
def test_all_faces_present_and_non_empty(contract):
    assert set(contract["faces"]) == set(FACES)
    flat = {}
    for key, value in contract["faces"].items():
        if isinstance(value, dict):
            for sub, items in value.items():
                flat[f"{key}.{sub}"] = items
        else:
            flat[key] = value
    for name, items in flat.items():
        assert isinstance(items, list) and len(items) >= 5, f"{name} 为空"
        assert items == sorted(items), f"{name} 未排序 (快照不确定)"


def test_contract_is_deterministic(contract):
    assert collect_contract(ROOT) == contract
    assert contract["api_version"] == API_VERSION
    assert contract["schema_version"] == CONTRACT_SCHEMA_VERSION


def test_baseline_is_compatible(contract):
    report = compare_contract(contract, load_baseline(ROOT))
    assert report["ok"], report["breaking"]
    assert report["breaking"] == []


def test_compatibility_report_ok():
    r = compatibility_report(ROOT)
    assert r["ok"] is True, r
    assert r["doc_drift"] == []
    assert r["breaking"] == []


def test_endpoints_doc_matches_snapshot(contract):
    assert check_endpoints_doc(contract, ROOT) == []
    doc = (ROOT / ENDPOINTS_DOC).read_text(encoding="utf-8")
    assert doc == render_endpoints_doc(contract)
    assert "自动生成" in doc and "/api/meta" in doc


def test_cli_check_exits_zero():
    r = subprocess.run(
        [sys.executable, "scripts/api_contract.py", "--check"],
        cwd=ROOT, capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, (r.stdout, r.stderr)


def test_cli_declaration_drift_empty(contract):
    spec = importlib.util.spec_from_file_location(
        "api_contract_cli", ROOT / "scripts" / "api_contract.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.declaration_drift(contract) == []


def test_compare_detects_deleted_endpoint(contract):
    baseline = load_baseline(ROOT)
    cur = json.loads(json.dumps(contract))
    victim = cur["faces"]["web_api"][0]
    cur["faces"]["web_api"].remove(victim)
    r = compare_contract(cur, baseline)
    assert not r["ok"]
    assert any("删除/改签名" in x and victim in x for x in r["breaking"])


def test_compare_detects_signature_change(contract):
    cur = json.loads(json.dumps(contract))
    idx = cur["faces"]["plugin_contract"].index("plugin(name,version,provides,requires)")
    cur["faces"]["plugin_contract"][idx] = "plugin(name,version,provides)"
    r = compare_contract(cur, load_baseline(ROOT))
    assert not r["ok"]
    assert any("plugin(name,version,provides,requires)" in x for x in r["breaking"])


def test_compare_allows_additions(contract):
    cur = json.loads(json.dumps(contract))
    cur["faces"]["web_api"].append("GET /api/new-future-endpoint")
    cur["faces"]["package_exports"].append("FutureSymbol")
    r = compare_contract(cur, load_baseline(ROOT))
    assert r["ok"] is True
    assert len(r["additions"]) == 2


def test_compare_rejects_api_version_change(contract):
    cur = json.loads(json.dumps(contract))
    cur["api_version"] = "2"
    r = compare_contract(cur, load_baseline(ROOT))
    assert not r["ok"]
    assert any("api_version" in x for x in r["breaking"])


def test_compare_rejects_missing_face(contract):
    cur = json.loads(json.dumps(contract))
    del cur["faces"]["config_schema"]
    r = compare_contract(cur, load_baseline(ROOT))
    assert not r["ok"]
    assert any("整体消失" in x for x in r["breaking"])


# ------------------------------------------------------------------ 声明与实现
def test_frozen_exports_are_declared(contract):
    exports = set(contract["faces"]["package_exports"])
    assert set(PACKAGE_EXPORTS_FROZEN) <= exports
    assert "__version__" in exports


def test_lazy_exports_actually_resolve():
    import tuan_cli
    from tuan_cli.core.kernel import Kernel as RealKernel
    assert tuan_cli.Kernel is RealKernel
    assert tuan_cli.Plugin is not None
    assert callable(tuan_cli.plugin)
    assert tuan_cli.ServiceContainer is not None
    assert tuan_cli.MiddlewareEventBus is not None
    assert all(n in dir(tuan_cli) for n in PACKAGE_EXPORTS_FROZEN)


def test_import_tuan_cli_stays_light():
    """PEP 562: `import tuan_cli` 不应连带拉起 core.kernel (冻结面不能拖慢启动)。"""
    r = subprocess.run(
        [sys.executable, "-c",
         "import sys, tuan_cli; "
         "print('tuan_cli.core.kernel' in sys.modules)"],
        cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "False"


def test_safety_redline_frozen_signatures(contract):
    sigs = {s.split("(", 1)[0]: s for s in contract["faces"]["safety_redline"]}
    assert set(sigs) == set(SAFETY_REDLINE_FROZEN)
    assert sigs["is_hard_redline"] == "is_hard_redline(command)"
    assert sigs["is_benign_dev_command"] == "is_benign_dev_command(text)"


# ------------------------------------------------------------------ 兼容性
def test_legacy_config_still_readable(tmp_path, monkeypatch):
    """0.4.x 形状的最小配置在新版本里必须还能读。"""
    home = tmp_path / "home"
    home.mkdir()
    (home / "config.yaml").write_text(
        "model:\n  default: gpt-4o-mini\nmode:\n  default: sync\n",
        encoding="utf-8")
    monkeypatch.setenv("TUAN_HOME", str(home))
    from tuan_cli.config import loader
    cfg = loader.Config()
    assert cfg.get("model.default") == "gpt-4o-mini"
    assert cfg.get("mode.default") == "sync"


def test_config_schema_top_keys_stable(contract):
    schema = json.loads((ROOT / "config.schema.json").read_text(encoding="utf-8"))
    assert sorted(schema["properties"]) == contract["faces"]["config_schema"]
    assert schema["type"] == "object"


def test_legacy_plugin_contract_still_works(contract):
    """冻结的插件协议签名必须真的能实例化并跑通 provide/require。"""
    from tuan_cli import Kernel, Plugin, ServiceContainer, MiddlewareEventBus, plugin

    sc = ServiceContainer()
    sc.provide("demo.service", 42)
    assert sc.require("demo.service") == 42
    assert sc.get("missing", "fallback") == "fallback"

    k = Kernel()
    assert callable(k.register) and callable(k.provide) and callable(k.emit)

    bus = MiddlewareEventBus()
    assert callable(bus.add_middleware) and callable(bus.process)

    class Demo(Plugin):
        def activate(self, kernel):
            self.activated = True

        def deactivate(self, kernel):
            self.activated = False

    d = Demo()
    d.activate(k)
    assert d.activated is True
    d.deactivate(k)
    assert d.activated is False
    assert callable(plugin)

    sigs = set(contract["faces"]["plugin_contract"])
    assert "plugin(name,version,provides,requires)" in sigs
    assert "ServiceContainer.provide(self,service,impl,owner)" in sigs
    assert "Kernel.register(self,plugin)" in sigs


# ------------------------------------------------------------------ Web API 实测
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


def _req(srv, method, path, *, token=None, body=None, extra=None,
         declared_length=None):
    """真实 HTTP 请求, 返回 (status, headers dict, body bytes)。"""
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
        elif body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
            conn.request(method, path, body=data, headers=headers)
        else:
            conn.request(method, path, headers=headers)
        r = conn.getresponse()
        raw = r.read()
        return r.status, dict(r.getheaders()), raw
    finally:
        conn.close()


def _json_body(raw):
    return json.loads(raw.decode("utf-8"))


def test_version_headers_on_success(server):
    status, h, raw = _req(server, "GET", "/api/sessions", token=server.api_token)
    assert status == 200
    assert h.get("X-Tuan-API-Version") == API_VERSION
    assert h.get("X-Tuan-Contract") == str(CONTRACT_SCHEMA_VERSION)
    assert _json_body(raw)["ok"] is True


def test_meta_is_public_and_versioned(server):
    status, h, raw = _req(server, "GET", "/api/meta")  # 故意不带 token
    assert status == 200, raw[:200]
    assert h.get("X-Tuan-API-Version") == API_VERSION
    data = _json_body(raw)
    assert data["ok"] is True
    assert data["api_version"] == API_VERSION
    assert data["contract_schema_version"] == CONTRACT_SCHEMA_VERSION
    assert data["server_version"]
    assert data["auth"] == "token"
    assert data["baseline"] == BASELINE
    assert data["endpoints_doc"] == ENDPOINTS_DOC


def test_unknown_endpoint_is_json_404(server):
    status, h, raw = _req(server, "GET", "/api/definitely-not-exist",
                          token=server.api_token)
    assert status == 404
    assert h.get("X-Tuan-API-Version") == API_VERSION
    assert h.get("Content-Type", "").startswith("application/json")
    data = _json_body(raw)
    assert data["ok"] is False and "error" in data


def test_unauthenticated_is_json_401(server):
    status, h, raw = _req(server, "GET", "/api/sessions")
    assert status == 401
    assert h.get("X-Tuan-API-Version") == API_VERSION
    assert _json_body(raw)["ok"] is False


def test_error_envelope_is_stable(server):
    for path in ("/api/definitely-not-exist",):
        status, _, raw = _req(server, "GET", path, token=server.api_token)
        assert status == 404
        assert set(_json_body(raw)) >= {"ok", "error"}


def test_patch_returns_405_with_allow(server):
    status, h, raw = _req(server, "PATCH", "/api/sessions",
                          token=server.api_token)
    assert status == 405
    assert h.get("X-Tuan-API-Version") == API_VERSION
    assert "OPTIONS" in h.get("Allow", "")
    data = _json_body(raw)
    assert data["ok"] is False and data["error"] == "method not allowed"
    assert data["code"] == "METHOD_NOT_ALLOWED"


def test_options_preflight_204(server):
    status, h, raw = _req(server, "OPTIONS", "/api/chat")
    assert status == 204
    assert raw == b""
    assert h.get("X-Tuan-API-Version") == API_VERSION
    assert "GET" in h.get("Allow", "") and "OPTIONS" in h.get("Allow", "")


def test_body_too_large_413(server):
    status, h, raw = _req(
        server, "POST", "/api/sessions/clear", token=server.api_token,
        declared_length=MAX_API_BODY_BYTES + 1)
    assert status == 413
    assert h.get("X-Tuan-API-Version") == API_VERSION
    data = _json_body(raw)
    assert data["ok"] is False and "过大" in data["error"]


def test_bad_content_length_400(server):
    status, h, raw = _req(
        server, "POST", "/api/sessions/clear", token=server.api_token,
        declared_length="not-a-number")
    assert status == 400
    assert _json_body(raw)["ok"] is False


def test_uncaught_exception_becomes_json_500(server, monkeypatch):
    """_guard_api: owner 抛异常时返回 500 JSON, 而不是把连接直接掐断。"""
    def boom():
        raise RuntimeError("injected for contract test")

    monkeypatch.setattr(server, "slash_commands", boom, raising=False)
    status, h, raw = _req(server, "GET", "/api/slash", token=server.api_token)
    assert status == 500
    assert h.get("X-Tuan-API-Version") == API_VERSION
    data = _json_body(raw)
    assert data["ok"] is False and "内部错误" in data["error"]


def test_legacy_endpoint_payload_unchanged(server):
    """加固不能改变既有载荷形状 (冻结前的兼容性底线)。"""
    status, _, raw = _req(server, "GET", "/api/trust", token=server.api_token)
    assert status == 200
    data = _json_body(raw)
    assert data["ok"] is True
    assert "X-Tuan-API-Version" not in data  # 版本只走响应头, 不污染载荷
