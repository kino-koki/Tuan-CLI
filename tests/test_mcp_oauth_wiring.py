"""B6 mcp_oauth 接线: build_remote_headers 在 auth="oauth" 时注入 access_token。

验证 ``auth: "oauth"`` 的 MCP server 配置在请求头层真实消费 OAuth token
store (非孤立实现)。用临时 home 派生确定性 token 路径, 写 token 后断言
Authorization 头被注入; 未登录时注入空头 (让上层 401 触发 OAuth 流程)。
"""
import json

import pytest

from tuan_cli.ports.oauth import McpOAuthManager, load_token, save_token
from tuan_cli.ports.oauth.mcp_oauth import McpOAuthConfig, mcp_oauth_token_path
from tuan_cli.ports.oauth.types import TokenInfo
from tuan_cli.runtime.mcp.config import build_remote_headers


def _server_cfg(url, **extra):
    cfg = {"transport": "http", "url": url, "name": "demo"}
    cfg.update(extra)
    return cfg


def test_oauth_injects_access_token_from_store(tmp_path, monkeypatch):
    url = "https://mcp.example.com/mcp"
    token_path = str(mcp_oauth_token_path(url, home=tmp_path))
    save_token(token_path, TokenInfo(access_token="at-oauth", expires_at=9999999999,
                                     expires_in=3600))
    headers = build_remote_headers(_server_cfg(url, auth="oauth"), home=tmp_path)
    assert headers is not None
    assert headers.get("Authorization") == "Bearer at-oauth"


def test_oauth_not_logged_in_returns_empty_auth(tmp_path):
    url = "https://mcp.example.com/mcp"
    # 未写 token → get_valid_token 抛 OAuthUnauthorizedError → 注入空头
    headers = build_remote_headers(_server_cfg(url, auth="oauth"), home=tmp_path)
    assert headers is None or "Authorization" not in headers


def test_oauth_expired_token_auto_refresh_fails_closed(tmp_path):
    import time

    url = "https://mcp.example.com/mcp"
    token_path = str(mcp_oauth_token_path(url, home=tmp_path))
    save_token(token_path, TokenInfo(access_token="at-old", refresh_token="rt",
                                     expires_at=int(time.time()) - 10, expires_in=0))

    def fake_http(method, url, form):
        from tuan_cli.ports.oauth.mcp_oauth import _Response

        return _Response(400, {"error": "invalid_grant"}, {})

    headers = build_remote_headers(_server_cfg(url, auth="oauth"), home=tmp_path,
                                   http=fake_http)
    # 刷新返回 invalid_grant → OAuthUnauthorizedError → 注入空头 (fail-closed)
    assert headers is None or "Authorization" not in headers


def test_oauth_expired_token_refresh_success_injects_new_token(tmp_path):
    import time

    url = "https://mcp.example.com/mcp"
    token_path = str(mcp_oauth_token_path(url, home=tmp_path))
    save_token(token_path, TokenInfo(access_token="at-old", refresh_token="rt",
                                     expires_at=int(time.time()) - 10, expires_in=0))

    def fake_http(method, url, form):
        from tuan_cli.ports.oauth.mcp_oauth import _Response

        assert form.get("grant_type") == "refresh_token"
        return _Response(200, {"access_token": "at-fresh", "refresh_token": "rt2",
                              "expires_in": 3600}, {})

    headers = build_remote_headers(_server_cfg(url, auth="oauth"), home=tmp_path,
                                   http=fake_http)
    assert headers is not None
    assert headers.get("Authorization") == "Bearer at-fresh"
    # 刷新后的 token 已回写 token store
    assert load_token(token_path).access_token == "at-fresh"


def test_bearer_env_still_works():
    headers = build_remote_headers(
        _server_cfg("https://x.com/mcp", bearerTokenEnvVar="MY_TOKEN"),
        env_lookup=lambda n: "tok-env" if n == "MY_TOKEN" else "",
    )
    assert headers.get("Authorization") == "Bearer tok-env"


def test_bearer_env_missing_raises():
    from tuan_cli.runtime.mcp.errors import McpStartupError

    with pytest.raises(McpStartupError):
        build_remote_headers(
            _server_cfg("https://x.com/mcp", bearerTokenEnvVar="MY_TOKEN"),
            env_lookup=lambda n: "",
        )


def test_no_auth_returns_configured_headers_only():
    headers = build_remote_headers(
        _server_cfg("https://x.com/mcp", headers={"X-Trace": "t1"}))
    assert headers == {"X-Trace": "t1"}


def test_oauth_explicit_headers_preserved(tmp_path):
    url = "https://mcp.example.com/mcp"
    headers = build_remote_headers(
        _server_cfg(url, auth="oauth", headers={"X-Trace": "keep"}), home=tmp_path)
    # 未登录 → 保留显式头, Authorization 不被误注入
    assert headers is not None
    assert headers.get("X-Trace") == "keep"
