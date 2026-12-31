"""继续完善轮: 带认证代理 URL 不再被静默跳过 / CONNECT 407 修复。

根因: ``_PROXY_HOST_RE = [^/@:]+`` 明确排除 @ 与额外冒号, 企业/校园网常见的
``http://user:pass@proxy.corp:8080`` 候选直接失配并被跳过, 静默退回直连或
错误的 ALL_PROXY —— 是"无论什么供应商都不行"的又一条独立根因。即便解析成功,
CONNECT 请求也不带 Proxy-Authorization, 代理会回 407。
"""
from __future__ import annotations

import base64
import logging
import os

import pytest

from tuan_cli import _http


@pytest.fixture(autouse=True)
def clean_proxy_env(monkeypatch):
    for k in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy",
              "ALL_PROXY", "all_proxy", "NO_PROXY", "no_proxy"):
        monkeypatch.delenv(k, raising=False)


# ============================================================ 1) 解析
def test_authenticated_proxy_url_is_not_skipped(monkeypatch):
    monkeypatch.setenv("https_proxy", "http://alice:s3cr3t@proxy.corp:8080")
    got = _http._proxy_for("https://api.openai.com/v1", None)
    assert got is not None, "带认证代理候选被旧正则静默跳过了"
    assert got.host == "proxy.corp" and got.port == 8080
    expect = "Basic " + base64.b64encode(b"alice:s3cr3t").decode()
    assert got.auth == expect


def test_authenticated_proxy_explicit_arg(monkeypatch):
    got = _http._proxy_for("https://api.openai.com/v1",
                           "https://u:p@proxy.secure:4443")
    assert got is not None
    assert (got.host, got.port) == ("proxy.secure", 4443)
    assert got.auth == "Basic " + base64.b64encode(b"u:p").decode()


def test_https_proxy_default_port_and_percent_decode(monkeypatch):
    monkeypatch.setenv("https_proxy", "https://user%40corp:pa%3Ass@proxy.com")
    got = _http._proxy_for("https://api.openai.com/v1", None)
    assert got.port == 443
    assert got.auth == "Basic " + base64.b64encode(b"user@corp:pa:ss").decode()


def test_no_password_uses_empty_string(monkeypatch):
    monkeypatch.setenv("https_proxy", "http://alice@proxy.corp:3128")
    got = _http._proxy_for("https://api.openai.com/v1", None)
    assert got.auth == "Basic " + base64.b64encode(b"alice:").decode()


def test_plain_proxy_unchanged(monkeypatch):
    monkeypatch.setenv("https_proxy", "127.0.0.1:7890")
    assert _http._proxy_for("https://api.openai.com/v1", None) == \
        ("127.0.0.1", 7890, None)
    monkeypatch.setenv("https_proxy", "http://127.0.0.1:7890")
    assert _http._proxy_for("https://api.openai.com/v1", None) == \
        ("127.0.0.1", 7890, None)


def test_socks_still_skipped(monkeypatch):
    monkeypatch.setenv("https_proxy", "socks5://127.0.0.1:1080")
    assert _http._proxy_for("https://api.openai.com/v1", None) is None


def test_no_proxy_still_wins_with_auth(monkeypatch):
    monkeypatch.setenv("https_proxy", "http://alice:pw@proxy.corp:8080")
    monkeypatch.setenv("NO_PROXY", ".openai.com")
    assert _http._proxy_for("https://api.openai.com/v1", None) is None
    assert _http._proxy_for("https://api.deepseek.com/v1", None) is not None


# ============================================================ 2) CONNECT 头
def test_connect_request_carries_proxy_authorization(monkeypatch):
    monkeypatch.setenv("https_proxy", "http://alice:s3cr3t@proxy.corp:8080")
    pxy = _http._proxy_for("https://api.openai.com/v1", None)
    sent = []

    class _Sock:
        def sendall(self, data): sent.append(data.decode("ascii"))
        def settimeout(self, t): pass
        def recv(self, n): return b"HTTP/1.1 200 Connection established\r\n\r\n"

    monkeypatch.setattr(_http.socket, "create_connection",
                        lambda *a, **k: _Sock())
    sock = _http._connect_socket("api.openai.com", 443, "https",
                                 connect_timeout=5.0, read_timeout=60.0,
                                 proxy=pxy)
    assert sock is not None
    req = sent[0]
    assert req.startswith("CONNECT api.openai.com:443 HTTP/1.1\r\n")
    expected = "Basic " + base64.b64encode(b"alice:s3cr3t").decode()
    assert f"Proxy-Authorization: {expected}\r\n" in req
    assert req.endswith("\r\n\r\n")


def test_connect_without_auth_has_no_header(monkeypatch):
    sent = []

    class _Sock:
        def sendall(self, data): sent.append(data.decode("ascii"))
        def settimeout(self, t): pass
        def recv(self, n): return b"HTTP/1.1 200 Connection established\r\n\r\n"

    monkeypatch.setattr(_http.socket, "create_connection",
                        lambda *a, **k: _Sock())
    _http._connect_socket("api.openai.com", 443, "https",
                          connect_timeout=5.0, read_timeout=60.0,
                          proxy=_http._ProxyInfo("p", 8080, None))
    assert "Proxy-Authorization" not in sent[0]


def test_407_surfaces_clear_error(monkeypatch):
    class _Sock:
        def sendall(self, data): pass
        def settimeout(self, t): pass
        def recv(self, n): return b"HTTP/1.1 407 Proxy Authentication Required\r\n\r\n"

    monkeypatch.setattr(_http.socket, "create_connection",
                        lambda *a, **k: _Sock())
    with pytest.raises(_http.ConnectError, match="407"):
        _http._connect_socket("api.openai.com", 443, "https",
                              connect_timeout=5.0, read_timeout=60.0,
                              proxy=_http._ProxyInfo("p", 8080, None))


# ============================================================ 3) 诊断脱敏
def test_trace_diag_never_leaks_proxy_credentials(monkeypatch, tmp_path):
    """诊断文件只标记 (proxy-auth), 不写 Basic 值/明文口令。"""
    lg = logging.getLogger(_http._TRACE_LOGGER_NAME)
    saved = (lg.level, lg.propagate, list(lg.handlers),
             getattr(lg, "_tuan_trace_ready", False))
    trace_file = tmp_path / "trace.log"
    monkeypatch.setenv("TUAN_HTTP_TRACE_FILE", str(trace_file))
    if hasattr(lg, "_tuan_trace_ready"):
        del lg._tuan_trace_ready
    try:
        t = _http._trace_logger()
        t.info("HTTP POST https://x/v1 | proxy=%s | connect=10s",
               "proxy.corp:8080 (proxy-auth)")
        content = trace_file.read_text(encoding="utf-8")
        assert "proxy.corp:8080 (proxy-auth)" in content

        # 真正走 _open 的诊断路径: mock 掉 socket 后检查写入内容
        monkeypatch.setenv("TUAN_HTTP_TRACE", "1")
        monkeypatch.setenv("https_proxy", "http://alice:s3cr3t@proxy.corp:8080")

        class _Sock:
            def sendall(self, data): pass
            def settimeout(self, x): pass
            def recv(self, n): return b"HTTP/1.1 200 Connection established\r\n\r\n"

        monkeypatch.setattr(_http.socket, "create_connection",
                            lambda *a, **k: _Sock())
        # _open 会在 conn.getresponse() 处需要更多 socket 行为; 只验诊断已写出
        try:
            _http._open("POST", "https://api.openai.com/v1", headers={},
                        body=b"{}", timeout=_http.Timeout(60.0, connect=5.0),
                        proxy=None, verify=False, follow_redirects=True)
        except Exception:
            pass
        final = trace_file.read_text(encoding="utf-8")
        assert "(proxy-auth)" in final, final
        assert "s3cr3t" not in final, "明文口令不得进诊断文件"
        assert "Basic " not in final, "Basic 头值不得进诊断文件"
    finally:
        for h in list(lg.handlers):
            if h not in saved[2]:
                lg.removeHandler(h)
                try:
                    h.close()
                except Exception:
                    pass
        lg.setLevel(saved[0])
        lg.propagate = saved[1]
        if saved[3]:
            lg._tuan_trace_ready = True
        elif hasattr(lg, "_tuan_trace_ready"):
            del lg._tuan_trace_ready
