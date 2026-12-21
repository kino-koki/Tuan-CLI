"""MCP OAuth 2.1 标准流程 (RFC 7591 DCR + RFC 6749 授权码 + refresh grant)。

对标 Claude Code 对 MCP server 的 OAuth 处理: 远端 MCP server 声明
``auth: "oauth"`` 后, 客户端需完成:

1. **DCR (Dynamic Client Registration, RFC 7591)**: POST ``/register`` 注册
   客户端, 拿到 ``client_id`` (与可选 ``client_secret``)。
2. **授权码 (RFC 6749 §4.1)**: 拼授权 URL, 用户浏览器授权, 服务器回调
   ``redirect_uri`` 带 ``code``。
3. **换 token (RFC 6749 §4.1.3)**: POST ``/token`` 用 code 换 access_token /
   refresh_token。
4. **刷新 (RFC 6749 §6)**: access_token 过期后 POST ``/token`` 用
   ``refresh_token`` 续期。

设计要点:
  * 纯 stdlib (``urllib.request``) 发网络请求, 短超时 + fail-closed (出错抛异常,
    绝不挂住调用线程)。
  * DCR / 授权码 / 刷新都是**可单独调用**的纯函数, 便于无网络单测 (注入 transport)。
  * token 持久化走 ``token_store_path`` (JSON, 写后 chmod 0600 收紧), 不落日志、
    不进任何返回体。
  * 端点发现: 优先显式 ``oauth_metadata`` 里的端点 URL, 否则按 MCP OAuth 规范从
    ``server_metadata`` (RFC 8414 ``/.well-known/oauth-authorization-server``)
    解析, 再回落到 server 根 URL 的常见路径。
  * 与 ``ports/oauth/error_classification`` 复用 ``parse_token_response`` /
    ``classify_refresh_error``; 但 MCP token 响应可省略 ``refresh_token``
    (只下发 access_token), 故提供宽松解析变体 ``parse_mcp_token_response``。

本模块不引入任何 Anthropic 专有源码, 只实现公开 OAuth RFC 契约。
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from .error_classification import classify_refresh_error, parse_token_response
from .errors import OAuthConnectionError, OAuthError, OAuthUnauthorizedError
from .types import TokenInfo, token_from_wire, token_to_wire
from .utils import is_record

_HTTP_TIMEOUT = 15  # 秒: OAuth 端点都是短超时, 出错快速失败
_USER_AGENT = "tuan_cli-mcp-oauth"

# MCP OAuth 规范建议的默认端点路径 (RFC 8414 相对根)。
_DEFAULT_TOKEN_PATH = "/token"
_DEFAULT_AUTH_PATH = "/authorize"
_DEFAULT_DCR_PATH = "/register"


# ================================================================ 数据结构

@dataclass
class McpOAuthConfig:
    """MCP OAuth 客户端/服务端配置。

    ``oauth_metadata`` 是 server 声明的 OAuth 元数据 (MCP ``initialize`` 响应的
    ``capabilities.oauth`` 或 server 侧配置), 可含:
      - ``client_id`` / ``client_secret``: 已注册客户端的静态凭据 (跳过 DCR);
      - ``authorize_url`` / ``token_url`` / ``register_url``: 显式端点覆盖;
      - ``redirect_uri``: 本地回调 (缺省 ``http://127.0.0.1:{port}/callback``);
      - ``code_challenge_method``: "S256" (默认) / "plain"。
    未显式给出的端点按 RFC 8414 从 ``server_metadata`` 解析, 再回落到
    ``server_root`` 的常见路径。
    """

    server_root: str = ""
    oauth_metadata: dict[str, Any] = field(default_factory=dict)
    server_metadata: dict[str, Any] = field(default_factory=dict)
    token_store_path: Optional[str] = None
    http_timeout: int = _HTTP_TIMEOUT

    @property
    def client_id(self) -> str:
        v = self.oauth_metadata.get("client_id")
        return str(v) if isinstance(v, str) else ""

    @property
    def client_secret(self) -> str:
        v = self.oauth_metadata.get("client_secret")
        return str(v) if isinstance(v, str) else ""

    @property
    def redirect_uri(self) -> str:
        v = self.oauth_metadata.get("redirect_uri")
        return str(v) if isinstance(v, str) and v else "http://127.0.0.1:0/callback"

    @property
    def code_challenge_method(self) -> str:
        v = self.oauth_metadata.get("code_challenge_method")
        return str(v) if isinstance(v, str) and v in ("S256", "plain") else "S256"

    @property
    def authorize_url(self) -> str:
        v = self.oauth_metadata.get("authorize_url") or self.server_metadata.get("authorization_endpoint")
        if isinstance(v, str) and v:
            return v
        return self._join(self.server_root, _DEFAULT_AUTH_PATH)

    @property
    def token_url(self) -> str:
        v = self.oauth_metadata.get("token_url") or self.server_metadata.get("token_endpoint")
        if isinstance(v, str) and v:
            return v
        return self._join(self.server_root, _DEFAULT_TOKEN_PATH)

    @property
    def register_url(self) -> str:
        v = self.oauth_metadata.get("register_url") or self.server_metadata.get("registration_endpoint")
        if isinstance(v, str) and v:
            return v
        return self._join(self.server_root, _DEFAULT_DCR_PATH)

    @staticmethod
    def _join(base: str, path: str) -> str:
        if not base:
            return path
        return base.rstrip("/") + path


# ================================================================ 纯函数: URL 拼接 / 序列化

def mcp_oauth_token_path(server_url: str, home: Optional[Any] = None) -> Path:
    """按 MCP server URL 派生确定性的 token store 路径。

    路径: ``<home>/mcp_oauth/<sha256(url)[:16]>.json``。home 缺省取
    ``tuan_cli.config.home_dir()``。URL 归一化: 去掉末尾斜杠与 fragment,
    使 ``https://x/mcp`` 与 ``https://x/mcp/`` 指向同一 token。
    """
    from ...config import home_dir  # 惰性: 避免 ports 层反向依赖

    root = Path(home) if home else home_dir()
    normalized = str(server_url or "").strip().rstrip("/").split("#", 1)[0]
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]
    return root / "mcp_oauth" / f"{digest}.json"


def build_authorization_url(
    config: McpOAuthConfig,
    state: str,
    code_challenge: str = "",
) -> str:
    """构造授权端点 URL (RFC 6749 §4.1.1 查询参数)。

    含 ``response_type=code``、``client_id``、``redirect_uri``、``state``;
    有 ``code_challenge`` 时附 PKCE 参数 (RFC 7636)。
    """
    params: dict[str, str] = {
        "response_type": "code",
        "client_id": config.client_id,
        "redirect_uri": config.redirect_uri,
        "state": state,
    }
    if code_challenge:
        params["code_challenge"] = code_challenge
        params["code_challenge_method"] = config.code_challenge_method
    return _add_query(config.authorize_url, params)


def make_pkce_pair() -> tuple[str, str]:
    """生成 PKCE ``(verifier, challenge)`` (RFC 7636 §4.1, S256 默认)。"""
    verifier = secrets.token_urlsafe(48)
    challenge = hashlib.sha256(verifier.encode("ascii")).hexdigest()
    return verifier, challenge


def _add_query(url: str, params: dict[str, str]) -> str:
    if not params:
        return url
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}{urllib.parse.urlencode(params)}"


# ================================================================ HTTP 传输 (可注入)

@dataclass
class _Response:
    status: int
    data: dict[str, Any]
    headers: dict[str, str]


# (method, url, form) —— 与 _default_http 及各调用点一致; 旧定义把 url/form 顺序写反。
HttpFn = Callable[[str, str, dict[str, Any]], _Response]


def _default_http(method: str, url: str, form: dict[str, Any]) -> _Response:
    """stdlib POST/GET form, 返回 (status, json|{}, headers)。"""
    body = urllib.parse.urlencode(form).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body if method.upper() == "POST" else None,
        headers={
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": _USER_AGENT,
        },
        method=method.upper(),
    )
    try:
        with urllib.request.urlopen(req, timeout=_HTTP_TIMEOUT) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            headers = {k.lower(): v for k, v in resp.getheaders()}
            return _Response(resp.getcode(), _safe_json(raw), headers)
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        headers = {k.lower(): v for k, v in exc.headers.items()} if exc.headers else {}
        return _Response(exc.code, _safe_json(raw), headers)
    except Exception as exc:  # noqa: BLE001 - DNS/TLS/refused
        raise OAuthConnectionError(f"MCP OAuth 网络错误: {exc}") from exc


def _safe_json(raw: str) -> dict[str, Any]:
    try:
        data = json.loads(raw)
    except Exception:  # noqa: BLE001
        return {}
    return data if is_record(data) else {}


# ================================================================ DCR (RFC 7591)

def register_client(
    config: McpOAuthConfig,
    http: HttpFn = _default_http,
    client_name: str = "tuan_cli",
    scope: str = "",
) -> str:
    """动态客户端注册 (RFC 7591), 返回 ``client_id``。

    POST ``/register``, body 为客户端元数据 (redirect_uris / client_name /
    grant_types / response_types / token_endpoint_auth_method)。服务器返回
    ``client_id`` 与可选 ``client_secret``。缺省 client_id 时抛
    :class:`OAuthError` (fail-closed)。
    """
    metadata = config.oauth_metadata.get("registration_metadata") or {}
    if not isinstance(metadata, dict):
        metadata = {}
    body: dict[str, Any] = {
        "client_name": str(metadata.get("client_name") or client_name),
        "redirect_uris": [config.redirect_uri],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": str(
            metadata.get("token_endpoint_auth_method") or "none"),
    }
    if scope:
        body["scope"] = scope
    resp = http("POST", config.register_url, body)
    if not (200 <= resp.status < 300):
        raise OAuthError(
            f"MCP OAuth DCR 注册失败 (HTTP {resp.status}): "
            f"{resp.data.get('error_description') or resp.data.get('error') or 'unknown'}"
        )
    client_id = resp.data.get("client_id")
    if not isinstance(client_id, str) or not client_id:
        raise OAuthError("MCP OAuth DCR 响应缺少 client_id")
    # 注册返回的 client_secret 回填到 config, 供后续 token 交换用。
    secret = resp.data.get("client_secret")
    if isinstance(secret, str) and secret:
        config.oauth_metadata["client_secret"] = secret
    return client_id


# ================================================================ 授权码交换

def parse_mcp_token_response(payload: dict[str, Any], now: float | None = None) -> TokenInfo:
    """宽松解析 MCP token 端点响应 (refresh_token 可省略)。

    MCP OAuth 的 ``/token`` 响应遵循 RFC 6749 §5.1, 但 server 可只下发
    ``access_token`` (不带 refresh_token)。严格 ``parse_token_response`` 会
    因缺 refresh_token 抛错, 故这里按 MCP 语义宽松化。
    """
    if not is_record(payload):
        raise OAuthError("MCP OAuth token 响应不是 JSON 对象")
    access_token = payload.get("access_token")
    if not isinstance(access_token, str) or not access_token:
        raise OAuthError("MCP OAuth token 响应缺少 access_token")
    base = time.time() if now is None else now
    raw_expires_in = payload.get("expires_in")
    expires_in = 0
    if isinstance(raw_expires_in, (int, float)) and raw_expires_in > 0:
        expires_in = int(raw_expires_in)
    _rt = payload.get("refresh_token")
    raw_scope = payload.get("scope")
    raw_token_type = payload.get("token_type")
    return TokenInfo(
        access_token=access_token,
        refresh_token=_rt if isinstance(_rt, str) else "",
        expires_at=int(base) + expires_in if expires_in else 0,
        scope=raw_scope if isinstance(raw_scope, str) else "",
        token_type=raw_token_type if isinstance(raw_token_type, str) else "Bearer",
        expires_in=expires_in,
    )


def exchange_code(
    config: McpOAuthConfig,
    code: str,
    code_verifier: str = "",
    http: HttpFn = _default_http,
) -> TokenInfo:
    """用授权码换 token (RFC 6749 §4.1.3)。

    POST ``/token``, grant_type=authorization_code, 附 code / redirect_uri /
    client_id (与 PKCE verifier)。返回解析后的 :class:`TokenInfo`。
    """
    form: dict[str, str] = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": config.redirect_uri,
        "client_id": config.client_id,
    }
    if code_verifier:
        form["code_verifier"] = code_verifier
    if config.client_secret:
        form["client_secret"] = config.client_secret
    resp = http("POST", config.token_url, form)
    if not (200 <= resp.status < 300):
        raise classify_refresh_error(resp.status,
                                     str(resp.data.get("error") or ""),
                                     str(resp.data.get("error_description") or ""))
    return parse_mcp_token_response(resp.data)


def refresh_token(
    config: McpOAuthConfig,
    token: TokenInfo,
    http: HttpFn = _default_http,
) -> TokenInfo:
    """用 refresh_token 续期 (RFC 6749 §6)。

    POST ``/token``, grant_type=refresh_token。返回新 :class:`TokenInfo`;
    401/403 或 ``invalid_grant`` 抛 :class:`OAuthUnauthorizedError` (需重新登录)。
    """
    if not token.refresh_token:
        raise OAuthUnauthorizedError("MCP OAuth: 无 refresh_token, 无法续期")
    form: dict[str, str] = {
        "grant_type": "refresh_token",
        "refresh_token": token.refresh_token,
        "client_id": config.client_id,
    }
    if config.client_secret:
        form["client_secret"] = config.client_secret
    resp = http("POST", config.token_url, form)
    if not (200 <= resp.status < 300):
        raise classify_refresh_error(resp.status,
                                     str(resp.data.get("error") or ""),
                                     str(resp.data.get("error_description") or ""))
    fresh = parse_mcp_token_response(resp.data)
    # 刷新响应未带新 refresh_token 时保留旧值 (RFC 6749 §6 允许不轮换)。
    if not fresh.refresh_token and token.refresh_token:
        fresh.refresh_token = token.refresh_token
    return fresh


# ================================================================ token 持久化 (0600)

def load_token(token_store_path: Optional[str]) -> Optional[TokenInfo]:
    """从磁盘读 token, 文件不存在/损坏返回 None。"""
    if not token_store_path:
        return None
    path = Path(token_store_path)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - 损坏即视为未登录
        return None
    return token_from_wire(data)


def save_token(token_store_path: Optional[str], token: TokenInfo) -> None:
    """写 token 到磁盘, 写后收紧权限 (POSIX 0600, Windows attrib 隐藏)。"""
    if not token_store_path:
        return
    path = Path(token_store_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(token_to_wire(token), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    try:
        os.chmod(path, 0o600)
    except OSError:  # pragma: no cover - 某些文件系统不支持 chmod
        pass


def clear_token(token_store_path: Optional[str]) -> None:
    """删除 token 文件 (登出)。"""
    if not token_store_path:
        return
    path = Path(token_store_path)
    if path.is_file():
        try:
            path.unlink()
        except OSError:  # pragma: no cover
            pass


# ================================================================ 组合管理器

class McpOAuthManager:
    """组合 DCR + 授权码 + 刷新 + 持久化的管理器 (每 MCP server 一个实例)。

    生命周期:
      ``ensure_client()`` -> 若已注册 (client_id 存在) 直接复用; 否则 DCR 注册
      并把 client_id 落盘。
      ``build_authorize_url()`` -> 生成带 PKCE 的授权 URL。
      ``exchange(code, verifier)`` -> 换 token 并持久化。
      ``get_valid_token()`` -> 返回未过期 token, 过期则自动刷新; 无法续期抛
      :class:`OAuthUnauthorizedError`。
    """

    def __init__(self, config: McpOAuthConfig) -> None:
        self.config = config

    # -- DCR -----------------------------------------------------------------

    def ensure_client(self, http: HttpFn = _default_http, scope: str = "") -> str:
        """确保有 client_id: 已注册 (配置或落盘) 直接返回; 否则 DCR 注册。"""
        cid = self.config.client_id
        if not cid:
            stored = self._load_client_id()
            if stored:
                self.config.oauth_metadata["client_id"] = stored
                cid = stored
        if not cid:
            cid = register_client(self.config, http=http, scope=scope)
            self.config.oauth_metadata["client_id"] = cid
            self._save_client_id(cid)
        return cid

    def _load_client_id(self) -> str:
        path = self.config.token_store_path
        if not path:
            return ""
        token = load_token(path)
        if token is None:
            return ""
        return self.config.client_id or ""

    def _save_client_id(self, client_id: str) -> None:
        # client_id 与 token 同文件共放 (字段 client_id), 由 save_token 持久化。
        path = self.config.token_store_path
        if not path:
            return
        token = load_token(path) or TokenInfo()
        token.access_token = token.access_token  # 保留现有 access_token
        self.config.oauth_metadata["client_id"] = client_id
        # 单独存一个 client 注册文件, 避免把 access_token 语义混淆。
        p = Path(path).with_name(Path(path).stem + ".client.json")
        p.write_text(
            json.dumps({"client_id": client_id,
                        "client_secret": self.config.client_secret},
                       ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        try:
            os.chmod(p, 0o600)
        except OSError:  # pragma: no cover
            pass

    def build_authorize_url(self, state: str) -> tuple[str, str]:
        """生成 ``(authorize_url, code_verifier)``。PKCE verifier 由调用方保存。"""
        verifier, challenge = make_pkce_pair()
        url = build_authorization_url(self.config, state, challenge)
        return url, verifier

    # -- token 生命周期 --------------------------------------------------------

    def exchange(self, code: str, code_verifier: str = "",
                 http: Optional[HttpFn] = None) -> TokenInfo:
        """授权码换 token 并持久化。"""
        token = exchange_code(self.config, code, code_verifier, http=http or _default_http)
        save_token(self.config.token_store_path, token)
        return token

    def get_valid_token(self, http: Optional[HttpFn] = None) -> TokenInfo:
        """返回未过期 token; 过期则刷新; 缺失/无法续期抛异常。"""
        token = load_token(self.config.token_store_path)
        if token is None:
            raise OAuthUnauthorizedError("MCP OAuth: 未登录, 需重新授权")
        now = int(time.time())
        if token.expires_at and token.expires_at - now > 60:
            return token
        fresh = refresh_token(self.config, token, http=http or _default_http)
        save_token(self.config.token_store_path, fresh)
        return fresh

    def logout(self) -> None:
        """清除持久化 token 与 client 注册文件。"""
        clear_token(self.config.token_store_path)
        if self.config.token_store_path:
            p = Path(self.config.token_store_path).with_name(
                Path(self.config.token_store_path).stem + ".client.json")
            if p.is_file():
                try:
                    p.unlink()
                except OSError:  # pragma: no cover
                    pass


__all__ = [
    "McpOAuthConfig",
    "McpOAuthManager",
    "build_authorization_url",
    "make_pkce_pair",
    "register_client",
    "exchange_code",
    "refresh_token",
    "parse_mcp_token_response",
    "load_token",
    "save_token",
    "clear_token",
]
