"""MCP OAuth 客户端注册与凭据生命周期 (B6 ``mcp_oauth`` 真补齐)。

差距口径: ``ports/oauth/`` 是 **provider (Kimi Code) 的 OAuth 客户端**,
与「MCP server 的 OAuth authentication」不是同一件事; 后者需要按 MCP 授权
规范做**动态客户端注册 (RFC 7591)** + 按 server 隔离的 token 生命周期。

设计约束:
1. **不发网络请求**: 本模块产出注册请求体 / 授权 URL 参数 / token 请求体,
   传输由既有 ``runtime/mcp/client_http.py`` 负责, 避免再开一条出网侧门。
2. **按 server 强隔离**: 每条凭据绑定 ``server_id``, 跨 server 取用一律拒绝,
   防止把 A server 的 token 送给 B server。
3. **落盘最小权限**: 0600 文件 + 0600 目录, 不打印 token; ``status()`` 只给
   指纹/过期信息。凭据内容从不出审计日志。
4. **刷新生命周期**: ``needs_refresh()`` / ``mark_refreshed()`` / ``revoke()``,
   过期前 60s 即判需刷新; 刷新失败保留旧状态, 不静默清空。
5. **失败闭合**: 坏文件/坏数据回落空状态并留可查计数, 不抛给调用方。

用法::

    broker = MCPOAuthBroker(home)
    body = broker.registration_body("https://mcp.example.com", ["http://127.0.0.1/cb"])
    broker.install_token("mcp-example", access_token="...", expires_in=3600)
    broker.bearer_for("mcp-example")
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Optional

log = logging.getLogger(__name__)

REFRESH_SKEW_SECONDS = 60.0
FILE_MODE = 0o600


def _fp(value: str) -> str:
    return hashlib.sha256(str(value).encode("utf-8", "replace")).hexdigest()[:12]


@dataclass
class OAuthCredential:
    """单 server 的凭据状态 (token 明文只在内存, 落盘也只在该文件 0600)。"""
    server_id: str
    client_id: str = ""
    access_token: str = ""
    refresh_token: str = ""
    token_type: str = "Bearer"
    scope: str = ""
    expires_at: float = 0.0
    registered_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {"server_id": self.server_id, "client_id": self.client_id,
                "access_token": self.access_token, "refresh_token": self.refresh_token,
                "token_type": self.token_type, "scope": self.scope,
                "expires_at": self.expires_at, "registered_at": self.registered_at}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "OAuthCredential":
        return cls(server_id=str(d.get("server_id") or ""),
                   client_id=str(d.get("client_id") or ""),
                   access_token=str(d.get("access_token") or ""),
                   refresh_token=str(d.get("refresh_token") or ""),
                   token_type=str(d.get("token_type") or "Bearer"),
                   scope=str(d.get("scope") or ""),
                   expires_at=float(d.get("expires_at") or 0),
                   registered_at=float(d.get("registered_at") or 0))


class MCPOAuthBroker:
    """按 server 隔离的 MCP OAuth 注册与凭据生命周期。"""

    def __init__(self, home: Optional[Path] = None, *, path: Optional[Path] = None) -> None:
        self.path = Path(path) if path is not None else Path(home or ".") / "mcp_oauth.json"
        self._creds: Dict[str, OAuthCredential] = {}
        self.failed_loads = 0
        self._load()

    # ------------------------------------------------------------ 注册 (RFC 7591)
    @staticmethod
    def registration_body(server: str, redirect_uris: list[str],
                          *, client_name: str = "tuan-cli") -> dict[str, Any]:
        """构造动态客户端注册请求体; 纯函数, 不联网。

        ``server`` 只用于入参校验 (不进协议体, 由调用方据此路由注册端点)。
        """
        if not str(server or "") or not redirect_uris:
            raise ValueError("server 与 redirect_uris 不能为空")
        return {
            "client_name": client_name,
            "redirect_uris": list(redirect_uris),
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",   # MCP 公共客户端 (PKCE)
            "scope": "mcp:tools mcp:resources",
        }

    @staticmethod
    def authorization_params(client_id: str, redirect_uri: str,
                            *, state: str, code_challenge: str) -> dict[str, str]:
        """构造授权 URL 参数 (PKCE S256)。"""
        return {"response_type": "code", "client_id": client_id,
                "redirect_uri": redirect_uri, "state": state,
                "code_challenge": code_challenge, "code_challenge_method": "S256",
                "scope": "mcp:tools mcp:resources"}

    @staticmethod
    def token_request_body(code: str, redirect_uri: str, client_id: str,
                           *, code_verifier: str) -> dict[str, str]:
        return {"grant_type": "authorization_code", "code": code,
                "redirect_uri": redirect_uri, "client_id": client_id,
                "code_verifier": code_verifier}

    # ------------------------------------------------------------ 持久化
    def _load(self) -> None:
        try:
            if not self.path.exists():
                return
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("凭据文件不是对象")
            for sid, d in raw.get("credentials", {}).items():
                if isinstance(d, dict) and str(sid) and d.get("server_id") == sid:
                    self._creds[str(sid)] = OAuthCredential.from_dict(d)
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            self.failed_loads += 1
            self._creds = {}
            log.warning("MCPOAuthBroker: 凭据文件不可读, 已回落空状态: %s",
                        type(exc).__name__)

    def _save(self) -> bool:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            payload = {"credentials": {k: v.to_dict() for k, v in self._creds.items()}}
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            os.chmod(tmp, FILE_MODE)
            os.replace(tmp, self.path)
            os.chmod(self.path, FILE_MODE)
            return True
        except (OSError, ValueError, TypeError) as exc:
            self.failed_loads += 1
            log.warning("MCPOAuthBroker: 凭据落盘失败 (不反噬主流程): %s",
                        type(exc).__name__)
            return False

    # ------------------------------------------------------------ 生命周期
    def register_client(self, server_id: str, client_id: str) -> bool:
        sid = str(server_id or "")
        if not sid or not str(client_id or ""):
            return False
        c = self._creds.get(sid) or OAuthCredential(server_id=sid)
        c.client_id = str(client_id)
        c.registered_at = time.time()
        self._creds[sid] = c
        return self._save()

    def install_token(self, server_id: str, *, access_token: str,
                      expires_in: float = 3600.0, refresh_token: str = "",
                      scope: str = "") -> bool:
        sid = str(server_id or "")
        if not sid or not access_token:
            return False
        c = self._creds.get(sid) or OAuthCredential(server_id=sid)
        c.access_token = str(access_token)
        c.refresh_token = str(refresh_token)
        c.scope = str(scope)
        c.expires_at = time.time() + max(0.0, float(expires_in))
        self._creds[sid] = c
        return self._save()

    def bearer_for(self, server_id: str) -> str:
        """取该 server 的 Bearer 头; 跨 server / 已过期一律空串 (fail-closed)。"""
        c = self._creds.get(str(server_id or ""))
        if c is None or not c.access_token:
            return ""
        if c.expires_at and time.time() >= c.expires_at:
            return ""
        return f"{c.token_type} {c.access_token}"

    def needs_refresh(self, server_id: str) -> bool:
        c = self._creds.get(str(server_id or ""))
        if c is None or not c.access_token:
            return False
        return (c.expires_at > 0
                and time.time() >= c.expires_at - REFRESH_SKEW_SECONDS)

    def mark_refreshed(self, server_id: str, *, access_token: str,
                       expires_in: float = 3600.0) -> bool:
        """刷新成功才推进; 参数非法时保留旧状态, 不静默清空。"""
        c = self._creds.get(str(server_id or ""))
        if c is None or not access_token:
            return False
        return self.install_token(server_id, access_token=access_token,
                                  expires_in=expires_in,
                                  refresh_token=c.refresh_token, scope=c.scope)

    def revoke(self, server_id: str) -> bool:
        if str(server_id or "") not in self._creds:
            return False
        del self._creds[str(server_id)]
        return self._save()

    def status(self) -> dict[str, Any]:
        """可查询态势; **绝不含 token 明文**, 只给指纹与过期信息。"""
        now = time.time()
        return {
            "path": str(self.path),
            "servers": sorted(self._creds),
            "failed_loads": self.failed_loads,
            "credentials": {
                sid: {"client_id": c.client_id,
                      "access_token_fp": _fp(c.access_token) if c.access_token else "",
                      "has_refresh_token": bool(c.refresh_token),
                      "scope": c.scope,
                      "expires_in": round(c.expires_at - now, 1) if c.expires_at else 0,
                      "needs_refresh": self.needs_refresh(sid)}
                for sid, c in sorted(self._creds.items())
            },
            "network": False,   # 注册/授权/token 请求体由调用方传输
        }


__all__ = ["MCPOAuthBroker", "OAuthCredential", "REFRESH_SKEW_SECONDS"]
