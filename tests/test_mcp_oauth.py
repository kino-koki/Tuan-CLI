"""B6 mcp_oauth: MCP OAuth 生命周期 (DCR + 授权码 + 刷新) 无网络单测。"""
import json

import pytest

from tuan_cli.ports.oauth import (
    McpOAuthConfig,
    McpOAuthManager,
    build_authorization_url,
    clear_token,
    exchange_code,
    load_token,
    make_pkce_pair,
    parse_mcp_token_response,
    refresh_token,
    register_client,
    save_token,
)
from tuan_cli.ports.oauth.errors import OAuthError, OAuthUnauthorizedError
from tuan_cli.ports.oauth.types import TokenInfo


def _resp(status: int, data: dict):
    from tuan_cli.ports.oauth.mcp_oauth import _Response

    return _Response(status, data, {})


def _cfg(**kw):
    return McpOAuthConfig(
        server_root="https://mcp.example.com/mcp",
        oauth_metadata={"client_id": "abc123", "client_secret": "s3cret"},
        **kw,
    )


# ---------------------------------------------------------------- DCR

def test_register_client_posts_metadata():
    captured = {}

    def fake_http(method, url, form):
        captured["method"] = method
        captured["url"] = url
        captured["form"] = form
        return _resp(201, {"client_id": "new-cid", "client_secret": "sec"})

    cfg = McpOAuthConfig(server_root="https://mcp.example.com/mcp")
    cid = register_client(cfg, http=fake_http)
    assert cid == "new-cid"
    assert captured["method"] == "POST"
    assert captured["url"].endswith("/register")
    assert captured["form"]["client_name"] == "tuan_cli"
    assert "authorization_code" in captured["form"]["grant_types"]
    assert "refresh_token" in captured["form"]["grant_types"]
    assert captured["form"]["token_endpoint_auth_method"] == "none"
    # 注册返回的 client_secret 回填
    assert cfg.client_secret == "sec"


def test_register_client_missing_client_id_fails_closed():
    def fake_http(method, url, form):
        return _resp(201, {})

    cfg = McpOAuthConfig(server_root="https://mcp.example.com/mcp")
    with pytest.raises(OAuthError):
        register_client(cfg, http=fake_http)


def test_register_client_http_error_raises():
    def fake_http(method, url, form):
        return _resp(400, {"error": "invalid_client_metadata", "error_description": "bad"})

    cfg = McpOAuthConfig(server_root="https://mcp.example.com/mcp")
    with pytest.raises(OAuthError):
        register_client(cfg, http=fake_http)


# ---------------------------------------------------------------- 授权 URL / PKCE

def test_build_authorization_url_contains_standard_params():
    cfg = _cfg()
    url = build_authorization_url(cfg, state="xyz", code_challenge="ch123")
    assert "response_type=code" in url
    assert "client_id=abc123" in url
    assert "redirect_uri=" in url
    assert "state=xyz" in url
    assert "code_challenge=ch123" in url
    assert "code_challenge_method=S256" in url


def test_build_authorization_url_no_pkce_when_no_challenge():
    cfg = _cfg()
    url = build_authorization_url(cfg, state="xyz")
    assert "code_challenge=" not in url


def test_make_pkce_pair_s256():
    verifier, challenge = make_pkce_pair()
    import hashlib

    assert hashlib.sha256(verifier.encode("ascii")).hexdigest() == challenge
    assert verifier != challenge


# ---------------------------------------------------------------- token 交换 / 刷新

def test_exchange_code_success():
    captured = {}

    def fake_http(method, url, form):
        captured["form"] = form
        return _resp(200, {"access_token": "at123", "refresh_token": "rt456",
                           "expires_in": 3600, "token_type": "Bearer"})

    cfg = _cfg()
    tok = exchange_code(cfg, code="code1", code_verifier="ver1", http=fake_http)
    assert tok.access_token == "at123"
    assert tok.refresh_token == "rt456"
    assert tok.expires_in == 3600
    assert captured["form"]["grant_type"] == "authorization_code"
    assert captured["form"]["code"] == "code1"
    assert captured["form"]["code_verifier"] == "ver1"
    assert captured["form"]["client_secret"] == "s3cret"


def test_exchange_code_refresh_token_optional():
    """MCP token 响应可省略 refresh_token (宽松解析)。"""

    def fake_http(method, url, form):
        return _resp(200, {"access_token": "at-only", "expires_in": 3600})

    cfg = _cfg()
    tok = exchange_code(cfg, code="code1", http=fake_http)
    assert tok.access_token == "at-only"
    assert tok.refresh_token == ""


def test_parse_mcp_token_response_rejects_non_object():
    with pytest.raises(OAuthError):
        parse_mcp_token_response({"error": "x"})  # 无 access_token


def test_refresh_token_success():
    captured = {}

    def fake_http(method, url, form):
        captured["form"] = form
        return _resp(200, {"access_token": "at-new", "refresh_token": "rt-new",
                           "expires_in": 7200})

    cfg = _cfg()
    old = TokenInfo(access_token="at-old", refresh_token="rt-old",
                    expires_at=100, expires_in=0)
    fresh = refresh_token(cfg, old, http=fake_http)
    assert fresh.access_token == "at-new"
    assert fresh.refresh_token == "rt-new"
    assert fresh.expires_in == 7200
    assert captured["form"]["grant_type"] == "refresh_token"
    assert captured["form"]["refresh_token"] == "rt-old"


def test_refresh_token_preserves_old_refresh_when_not_rotated():
    def fake_http(method, url, form):
        return _resp(200, {"access_token": "at-new", "expires_in": 3600})

    cfg = _cfg()
    old = TokenInfo(access_token="at-old", refresh_token="rt-old",
                    expires_at=100, expires_in=0)
    fresh = refresh_token(cfg, old, http=fake_http)
    assert fresh.refresh_token == "rt-old"


def test_refresh_token_no_refresh_raises_unauthorized():
    cfg = _cfg()
    tok = TokenInfo(access_token="at", refresh_token="", expires_at=100, expires_in=0)
    with pytest.raises(OAuthUnauthorizedError):
        refresh_token(cfg, tok)


def test_refresh_token_invalid_grant_raises_unauthorized():
    def fake_http(method, url, form):
        return _resp(400, {"error": "invalid_grant", "error_description": "expired"})

    cfg = _cfg()
    old = TokenInfo(access_token="at", refresh_token="rt", expires_at=100, expires_in=0)
    with pytest.raises(OAuthUnauthorizedError):
        refresh_token(cfg, old, http=fake_http)


def test_refresh_token_401_raises_unauthorized():
    def fake_http(method, url, form):
        return _resp(401, {"error": "invalid_token"})

    cfg = _cfg()
    old = TokenInfo(access_token="at", refresh_token="rt", expires_at=100, expires_in=0)
    with pytest.raises(OAuthUnauthorizedError):
        refresh_token(cfg, old, http=fake_http)


# ---------------------------------------------------------------- 持久化 (0600)

def test_save_and_load_token_roundtrip(tmp_path):
    p = str(tmp_path / "tok.json")
    tok = TokenInfo(access_token="at", refresh_token="rt", expires_at=9999999999,
                    scope="read", token_type="Bearer", expires_in=3600)
    save_token(p, tok)
    loaded = load_token(p)
    assert loaded is not None
    assert loaded.access_token == "at"
    assert loaded.refresh_token == "rt"
    assert loaded.expires_at == 9999999999


def test_load_missing_token_returns_none(tmp_path):
    assert load_token(str(tmp_path / "nope.json")) is None


def test_load_corrupt_token_returns_none(tmp_path):
    p = tmp_path / "bad.json"
    p.write_text("{not-json", encoding="utf-8")
    assert load_token(str(p)) is None


def test_clear_token_removes_file(tmp_path):
    p = str(tmp_path / "tok.json")
    save_token(p, TokenInfo(access_token="at", expires_at=1))
    clear_token(p)
    assert load_token(p) is None


def test_token_file_has_0600_permissions(tmp_path):
    import os

    p = str(tmp_path / "tok.json")
    save_token(p, TokenInfo(access_token="at", expires_at=1))
    if os.name == "posix":
        assert (tmp_path / "tok.json").stat().st_mode & 0o777 == 0o600


# ---------------------------------------------------------------- 管理器生命周期

def test_manager_ensure_client_skips_dcr_when_configured():
    called = {"dcr": False}

    def fake_dcr_http(method, url, form):
        called["dcr"] = True
        return _resp(201, {"client_id": "should-not-use"})

    cfg = _cfg()
    mgr = McpOAuthManager(cfg)
    cid = mgr.ensure_client(http=fake_dcr_http)
    assert cid == "abc123"
    assert called["dcr"] is False  # 已配置 client_id, 跳过 DCR


def test_manager_ensure_client_registers_when_missing(tmp_path):
    cfg = McpOAuthConfig(
        server_root="https://mcp.example.com/mcp",
        token_store_path=str(tmp_path / "tok.json"),
    )

    def fake_http(method, url, form):
        return _resp(201, {"client_id": "new-cid"})

    mgr = McpOAuthManager(cfg)
    cid = mgr.ensure_client(http=fake_http)
    assert cid == "new-cid"


def test_manager_get_valid_token_missing_raises(tmp_path):
    cfg = McpOAuthConfig(
        server_root="https://mcp.example.com/mcp",
        token_store_path=str(tmp_path / "tok.json"),
    )
    mgr = McpOAuthManager(cfg)
    with pytest.raises(OAuthUnauthorizedError):
        mgr.get_valid_token()


def test_manager_exchange_persists_and_get_valid(tmp_path):
    p = str(tmp_path / "tok.json")
    cfg = _cfg(token_store_path=p)

    def fake_http(method, url, form):
        if form.get("grant_type") == "authorization_code":
            return _resp(200, {"access_token": "at1", "refresh_token": "rt1",
                               "expires_in": 3600})
        return _resp(200, {"access_token": "at2", "refresh_token": "rt2",
                           "expires_in": 3600})

    mgr = McpOAuthManager(cfg)
    tok = mgr.exchange("code1", "ver1", http=fake_http)
    assert tok.access_token == "at1"
    loaded = load_token(p)
    assert loaded is not None
    assert loaded.access_token == "at1"
    # 未过期 → 直接返回
    valid = mgr.get_valid_token(http=fake_http)
    assert valid.access_token == "at1"


def test_manager_auto_refresh_on_expired(tmp_path):
    import time

    p = str(tmp_path / "tok.json")
    cfg = _cfg(token_store_path=p)

    def fake_http(method, url, form):
        return _resp(200, {"access_token": "at2", "refresh_token": "rt2",
                           "expires_in": 3600})

    save_token(p, TokenInfo(access_token="at1", refresh_token="rt1",
                            expires_at=int(time.time()) - 10, expires_in=0))
    mgr = McpOAuthManager(cfg)
    valid = mgr.get_valid_token(http=fake_http)
    assert valid.access_token == "at2"
    assert load_token(p).access_token == "at2"


def test_manager_logout_clears_token_and_client(tmp_path):
    p = str(tmp_path / "tok.json")
    cfg = McpOAuthConfig(server_root="https://mcp.example.com/mcp",
                         oauth_metadata={"client_id": "abc"},
                         token_store_path=p)
    mgr = McpOAuthManager(cfg)
    save_token(p, TokenInfo(access_token="at", expires_at=1))
    mgr.logout()
    assert load_token(p) is None
