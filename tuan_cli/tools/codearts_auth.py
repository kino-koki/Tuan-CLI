"""深度融入第五轮 - CodeArts Agent 认证协议 (参考 huaweicloud.authentication)。

能力参考: ``F:\\CodeArts Agent\\resources\\app\\extensions\\huaweicloud.authentication\\
dist\\plugin.js`` (IAM OAuth2 令牌流)。

能力面 (纯目录/状态机, 可离线校验; 实际认证需用户授权):
1. **IAM 主机面**: snapEngineApiHost (cn-north-4 / ap-southeast-1)、portalHost、
   iamStsHost、iamLogin。
2. **OAuth2 授权流**: ``authorization_code`` / ``refresh_token`` 授权于
   ``https://sts.cn-north-4.myhuaweicloud.com/v1/oauth2/tokens``; 本地回调
   ``/oauth/callback``; 联邦登录 ``iamLogin?loginType=idp&service=<encoded>``。
3. **令牌生命周期**: 30 天过期 (2592e6 ms)、刷新失败退避 10min、异常网络 1min、
   重试上限 (登录状态 10 次 / 回调 300 次)、JWT ``user_profile`` 解码、DPoP 头。
4. **登录状态机**: unsigned / signed / signing (LOGIN_STATUE)。

工具: ``codearts_auth_catalog`` / ``codearts_auth_token_url`` /
``codearts_auth_decode_profile`` / ``codearts_auth_refresh_plan``。
"""

from __future__ import annotations

import base64
import json
from typing import Any, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

# 参考 plugin.js module 41219 (主机面)
_HOSTS = {
    "snapEngineApiHost": "https://snap-access.cn-north-4.myhuaweicloud.com/snap-manager",
    "intlSnapEngineApiHost": "https://snap-access.ap-southeast-1.myhuaweicloud.com/snap-manager",
    "portalHost": "https://codearts.huaweicloud.com/portal",
    "iamStsHost": "https://sts.cn-north-4.myhuaweicloud.com",
    "iamLogin": "https://auth.huaweicloud.com/authui/login.html",
    "env": "prod",
}

# 参考常量面
_OAUTH = {
    "token_path": "/v1/oauth2/tokens",
    "token_url": _HOSTS["iamStsHost"] + "/v1/oauth2/tokens",
    "grant_types": {"authorization_code": "authorization_code",
                    "refresh_token": "refresh_token"},
    "redirect_path": "/oauth/callback",
    "federated_login": _HOSTS["iamLogin"] + "?loginType=idp&service=<encoded>",
    "dpop": "IAMRequestErrorCode.InvalidDPoPHeader (DPoP 头校验)",
}

# 参考令牌生命周期 (时间戳 ms)
_LIFECYCLE = {
    "expiry_ms": 2592_000_000,            # 30 天
    "refresh_fail_backoff_ms": 600_000,   # 10 min
    "abnormal_network_ms": 60_000,        # 1 min
    "max_login_state_tries": 10,
    "retry_ms": 2_000,
    "max_callback_tries": 300,
    "callback_retry_ms": 1_000,
    "max_message_length": 300,
    "timeout_flags": ["ECONNABORTED", "ERR_BAD_RESPONSE", "ETIMEDOUT"],
}

# 参考 LOGIN_STATUE
_LOGIN_STATUS = {"UNSIGNED": "unsigned", "SIGNED": "signed", "SIGNING": "signing"}


def codearts_auth_catalog(ctx: ToolContext) -> str:
    """CodeArts Agent IAM 认证协议目录 (参考 huaweicloud.authentication)。"""
    return json.dumps({
        "hosts": _HOSTS,
        "oauth": _OAUTH,
        "lifecycle": _LIFECYCLE,
        "login_status": _LOGIN_STATUS,
        "extension_id": "huaweicloud.authentication",
        "menu": "AccountsContext",
        "context_key": "login.status",
    }, ensure_ascii=False, indent=2)


def codearts_auth_token_url(ctx: ToolContext, grant_type: str = "authorization_code") -> str:
    """构造 IAM OAuth2 令牌端点 (参考 sts host + /v1/oauth2/tokens)。"""
    grant_type = (grant_type or "").lower()
    if grant_type not in ("authorization_code", "refresh_token"):
        return "[错误] grant_type 仅支持 authorization_code | refresh_token。"
    return json.dumps({
        "token_url": _OAUTH["token_url"],
        "grant_type": grant_type,
        "method": "POST",
        "content_type": "application/json",
        "dpop_header": "DPoP",
    }, ensure_ascii=False, indent=2)


def codearts_auth_decode_profile(ctx: ToolContext, refresh_token: str = "") -> str:
    """从 refresh_token 解码 JWT user_profile (参考 tryToResolveUserInfoFromRefreshToken)。"""
    if not refresh_token:
        return "[错误] 请提供 refresh_token。"
    parts = refresh_token.split(".")
    if len(parts) < 2:
        return "[错误] 不是合法 JWT (缺少 payload)。"
    try:
        padded = parts[1] + "=" * (-len(parts[1]) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded))
    except Exception as exc:  # noqa: BLE001
        return f"[错误] JWT payload 解码失败: {exc}"
    user = payload.get("user_profile")
    if isinstance(user, str):
        try:
            user = json.loads(base64.urlsafe_b64decode(user + "=" * (-len(user) % 4)))
        except Exception:
            user = None
    return json.dumps({
        "user_profile": user,
        "claims": {k: v for k, v in payload.items() if k != "user_profile"},
    }, ensure_ascii=False, indent=2)


def codearts_auth_refresh_plan(ctx: ToolContext, last_failed: bool = False,
                               abnormal_network: bool = False) -> str:
    """根据上次刷新结果给出重试计划 (参考生命周期退避常量)。"""
    if abnormal_network:
        interval = _LIFECYCLE["abnormal_network_ms"]
        reason = "异常网络 (1 min 退避)"
    elif last_failed:
        interval = _LIFECYCLE["refresh_fail_backoff_ms"]
        reason = "上次刷新失败 (10 min 退避)"
    else:
        interval = _LIFECYCLE["retry_ms"]
        reason = "正常 (2 s 轮询)"
    return json.dumps({
        "retry_interval_ms": interval,
        "reason": reason,
        "expiry_ms": _LIFECYCLE["expiry_ms"],
        "max_login_state_tries": _LIFECYCLE["max_login_state_tries"],
    }, ensure_ascii=False, indent=2)


_TOOL_SPECS = [
    ("codearts_auth_catalog", codearts_auth_catalog,
     "CodeArts Agent IAM 认证协议目录 (参考 huaweicloud.authentication): 主机面 + "
     "OAuth2 授权流 + 令牌生命周期 + 登录状态机。", {}),
    ("codearts_auth_token_url", codearts_auth_token_url,
     "构造 IAM OAuth2 令牌端点 (参考 sts host + /v1/oauth2/tokens)。",
     {"grant_type": "authorization_code|refresh_token"}),
    ("codearts_auth_decode_profile", codearts_auth_decode_profile,
     "从 refresh_token 解码 JWT user_profile (参考 tryToResolveUserInfoFromRefreshToken)。",
     {"refresh_token": "refresh token (JWT)"}),
    ("codearts_auth_refresh_plan", codearts_auth_refresh_plan,
     "根据上次刷新结果给出重试计划 (参考生命周期退避常量)。",
     {"last_failed": "上次刷新失败 (10 min 退避)", "abnormal_network": "异常网络 (1 min 退避)"}),
]


class CodeArtsAuthPlugin(Plugin):
    """参考 CodeArts huaweicloud.authentication (IAM OAuth2 令牌流)。"""

    name = "deep_integration.codearts_auth"
    requires = ["tool_registry"]

    def activate(self, kernel: Kernel) -> None:
        registry = kernel.require("tool_registry")
        for tool_name, handler, desc, props in _TOOL_SPECS:
            registry.register(Tool(
                name=tool_name,
                description=desc,
                parameters={
                    "type": "object",
                    "properties": {k: string_prop(v) for k, v in props.items()},
                    "required": [],
                },
                handler=handler, group="codearts_auth",
            ))


__all__ = [
    "CodeArtsAuthPlugin",
    "codearts_auth_catalog", "codearts_auth_token_url",
    "codearts_auth_decode_profile", "codearts_auth_refresh_plan",
]
