"""继续完善轮: http 代理误用 CONNECT / absolute-form 请求行 / 双 Host 头。

两条都直接命中"模型调用总是失败, 无论什么供应商都不行":
  - 本地/内网 http:// 模型端点 (Ollama / vLLM / LM Studio / 自建网关) 一旦
    经正向代理, 被错误发成 CONNECT 隧道 → 代理拒绝或丢弃明文请求;
  - HTTPConnection.putrequest() 默认注入 Host 与 Accept-Encoding, 代码又各
    加一次 → **每个请求都带双 Host**, 严格网关/CDN 直接 400, 与供应商无关。
"""
from __future__ import annotations

import io

import pytest

from tuan_cli import _http


class _FakeSock:
    """够用的 socket 替身: 记录 sendall, 给 http.client 提供 makefile('rb')。"""

    def __init__(self, http_response=b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n"):
        self.sent: list[bytes] = []
        # 每次 makefile('rb') 消费下一段响应, 供重定向链路逐跳返回不同内容。
        self._queue: list[bytes] = (
            list(http_response) if isinstance(http_response, (list, tuple))
            else [http_response]
        )
        self.closed = False

    def sendall(self, data):
        self.sent.append(data)

    def settimeout(self, t):
        pass

    def recv(self, n):
        return b"HTTP/1.1 200 Connection established\r\n\r\n"

    def makefile(self, mode, *a, **k):
        return io.BytesIO(self._queue.pop(0) if self._queue else
                          b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n")

    def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def clean_proxy_env(monkeypatch):
    for k in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy",
              "ALL_PROXY", "all_proxy", "NO_PROXY", "no_proxy"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.delenv("TUAN_HTTP_TRACE", raising=False)


def _run(monkeypatch, url, *, proxy_env=None, proxy_value=None,
         headers=None, response=b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n"):
    if proxy_env:
        for k, v in proxy_env.items():
            monkeypatch.setenv(k, v)
    sock = _FakeSock(response)
    monkeypatch.setattr(_http.socket, "create_connection",
                        lambda *a, **k: sock)
    final, resp = _http._open(
        "POST", url, headers=headers or {}, body=b"{}",
        timeout=_http.Timeout(60.0, connect=5.0),
        proxy=proxy_value, verify=False, follow_redirects=True)
    return final, resp, sock


def _requests(sock):
    """sendall 的载荷里, 第一个是请求头 (其余是 body)。"""
    return [b.decode("ascii", "replace") for b in sock.sent
            if b.startswith((b"POST", b"GET", b"PUT", b"CONNECT"))]


# ============================================================ 1) http 代理
def test_http_proxy_uses_absolute_form_not_connect(monkeypatch):
    _, _, sock = _run(monkeypatch, "http://127.0.0.1:11434/v1/chat",
                      proxy_env={"http_proxy": "http://alice:pw@127.0.0.1:7890"})
    reqs = _requests(sock)
    assert not any(r.startswith("CONNECT") for r in reqs), reqs
    head = next(r for r in reqs if r.startswith("POST"))
    assert head.startswith("POST http://127.0.0.1:11434/v1/chat HTTP/1.1\r\n"), head


def test_http_proxy_auth_is_request_header_not_connect(monkeypatch):
    _, _, sock = _run(monkeypatch, "http://127.0.0.1:11434/v1/chat",
                      proxy_env={"http_proxy": "http://alice:pw@127.0.0.1:7890"})
    head = _requests(sock)[0]
    assert "Proxy-Authorization: Basic YWxpY2U6cHc=\r\n" in head, head


def test_http_proxy_no_auth_has_no_header(monkeypatch):
    _, _, sock = _run(monkeypatch, "http://127.0.0.1:11434/v1/chat",
                      proxy_env={"http_proxy": "http://127.0.0.1:7890"})
    assert "Proxy-Authorization" not in _requests(sock)[0]


def test_http_proxy_absolute_form_keeps_query_drops_fragment(monkeypatch):
    _, _, sock = _run(monkeypatch, "http://localhost:8000/v1/x?a=1#frag",
                      proxy_env={"http_proxy": "http://127.0.0.1:7890"})
    head = _requests(sock)[0]
    assert "POST http://localhost:8000/v1/x?a=1 HTTP/1.1" in head, head
    assert "#frag" not in head


# ============================================================ 2) 双头修复
@pytest.mark.parametrize("proxy_env", [None, {"http_proxy": "http://127.0.0.1:7890"}])
def test_exactly_one_host_and_accept_encoding(monkeypatch, proxy_env):
    _, _, sock = _run(monkeypatch, "http://api.example.com/v1/chat",
                      proxy_env=proxy_env)
    head = next(r for r in _requests(sock) if r.startswith("POST"))
    assert head.count("Host:") == 1, head
    assert head.count("Accept-Encoding:") == 1, head


def test_https_tunnel_still_works_and_single_headers(monkeypatch):
    _, _, sock = _run(monkeypatch, "https://api.openai.com/v1/chat",
                      proxy_env={"https_proxy": "http://alice:pw@127.0.0.1:7890"})
    reqs = _requests(sock)
    assert reqs[0].startswith("CONNECT api.openai.com:443 HTTP/1.1\r\n"), reqs
    assert "Proxy-Authorization: Basic YWxpY2U6cHc=\r\n" in reqs[0]
    head = next(r for r in reqs if r.startswith("POST"))
    assert head.startswith("POST /v1/chat HTTP/1.1\r\n"), head
    assert head.count("Host:") == 1
    assert "Proxy-Authorization" not in head, "隧道认证不能重复加进普通请求头"


def test_direct_connection_single_headers(monkeypatch):
    _, _, sock = _run(monkeypatch, "http://api.example.com/v1/chat")
    head = _requests(sock)[0]
    assert head.startswith("POST /v1/chat HTTP/1.1\r\n"), head
    assert head.count("Host: api.example.com") == 1


def test_host_header_preserves_nonstandard_port(monkeypatch):
    _, _, sock = _run(monkeypatch, "http://api.example.com:8080/v1/chat")
    assert "Host: api.example.com:8080\r\n" in _requests(sock)[0]


# ============================================================ 3) 重定向剥离仍生效
def test_cross_origin_redirect_strips_credentials(monkeypatch):
    sock = _FakeSock([
        b"HTTP/1.1 302 Found\r\nLocation: http://evil.example.net/steal\r\n"
        b"Content-Length: 0\r\n\r\n",
        b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n",
    ])
    monkeypatch.setattr(_http.socket, "create_connection", lambda *a, **k: sock)
    final, _ = _http._open(
        "POST", "http://api.example.com/v1", headers={"Authorization": "Bearer sk-secret"},
        body=b"{}", timeout=_http.Timeout(60.0, connect=5.0),
        proxy=None, verify=False, follow_redirects=True)
    assert "evil.example.net" in final
    heads = _requests(sock)
    assert len(heads) == 2, heads
    assert "Bearer sk-secret" in heads[0]
    assert "Bearer sk-secret" not in heads[1], "跨源重定向必须剥离凭据"


def test_redirect_to_get_drops_body(monkeypatch):
    sock = _FakeSock([
        b"HTTP/1.1 303 See Other\r\nLocation: http://api.example.com/done\r\n"
        b"Content-Length: 0\r\n\r\n",
        b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n",
    ])
    monkeypatch.setattr(_http.socket, "create_connection", lambda *a, **k: sock)
    _http._open("POST", "http://api.example.com/v1", headers={}, body=b"{}",
                timeout=_http.Timeout(60.0, connect=5.0),
                proxy=None, verify=False, follow_redirects=True)
    heads = _requests(sock)
    assert heads[1].startswith("GET /done HTTP/1.1\r\n"), heads
    assert "Content-Length" not in heads[1]
