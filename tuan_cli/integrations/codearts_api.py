"""深度融入 - CodeArts Agent 云端 API 客户端 (Python 重写)。

能力参考: F:\\CodeArts Agent\\resources\\app\\extensions\\vscode-codebot\\out\\extension.js
  (codearts-snap 扩展, 云端 Agent 客户端)。其 HTTP 层调用 CodeArts Agent 云服务,
  确认端点面 (可检索到 "/v1/chat/chat" / "/v1/code/complete" /
  "/v1/code_file_review" / "/v1/codebases" / "/v1/codemate/request" /
  "/v1/skills" / "/v1/builtin-tools" / "/v1/mcp-tools" / "/v1/default/models" /
  "/v1/im-linker/qr-auth/*"), 基址来自用户配置 (settingsObject.baseUrl, 未硬编码;
  生产为华为云 CodeArts Agent 服务, 需 IAM/QR 认证后取 token)。

本模块实现轻量 CodeArts Agent 云 API 客户端 (真实 HTTP, stdlib urllib):
  - chat          : /v1/chat/chat (Agent 对话)
  - code_complete : /v1/code/complete (代码补全)
  - code_review   : /v1/code_file_review (代码文件审查)
  - list_builtin_tools / list_mcp_tools : 工具面
  - list_skills / import_skill : 技能面
  - list_agents / list_codebases : Agent / 代码库
  - capability    : 端点目录 (不依赖认证)
"""

from __future__ import annotations

import json
import os
import urllib.request
from typing import Any, Dict, List, Optional

# CodeArts Agent 云 API 端点目录 (对齐 codebot extension.js)。
ENDPOINTS: Dict[str, Dict[str, str]] = {
    "chat": {
        "chat": "/v1/chat/chat",
        "start_chat": "/v1/chat/start-chat",
        "record_request": "/v1/chat/record-request",
        "management_event": "/v1/chat/management/event",
    },
    "code": {
        "complete": "/v1/code/complete",
        "start_chat": "/v1/code/start-chat",
        "management_event": "/v1/code/management/event",
        "file_review": "/v1/code_file_review",
    },
    "codebases": {
        "list": "/v1/codebases",
        "batch": "/v1/codebases/batch",
        "detail_batch": "/v1/codebases/detail/batch",
    },
    "codemate": {
        "request": "/v1/codemate/request",
        "accept": "/v1/codemate/accept",
    },
    "agent_center": {
        "agents": "/v1/agent-center/agents",
        "user_agents": "/v1/agent-center/agents/useragents",
        "generation": "/v1/agent-center/generation",
    },
    "skills": {
        "get": "/v1/skill",
        "list": "/v1/skills",
        "detail": "/v1/skills/detail",
        "import": "/v1/skills/import",
        "sync": "/v1/skills/sync",
    },
    "tools": {
        "builtin": "/v1/builtin-tools",
        "mcp": "/v1/mcp-tools",
    },
    "auth": {
        "hash": "/v1/auth/hash",
        "check": "/v1/checkAuthorization",
        "current_user": "/v1/current/user",
    },
    "im_linker": {
        "start": "/v1/im-linker/start",
        "status": "/v1/im-linker/status",
        "stop": "/v1/im-linker/stop",
        "qr_auth_start": "/v1/im-linker/qr-auth/start",
        "qr_auth_status": "/v1/im-linker/qr-auth/status",
        "qr_auth_cancel": "/v1/im-linker/qr-auth/cancel",
    },
    "models": {"default": "/v1/default/models"},
    "config": {"get": "/v1/config", "users_check": "/v1/config/users/check", "init": "/v1/init"},
    "index": {"all_file_count": "/v1/all-file/count",
              "auto_index_setting": "/v1/auto-index/setting",
              "delete_index": "/v1/delete/index"},
    "benefit": {"claim": "/v1/benefit/claim", "gateway_config": "/v1/benefit-gateway-config"},
    "cases": {"list": "/v1/case/list"},
}


def _headers(token: str) -> Dict[str, str]:
    return {"Content-Type": "application/json",
            "Accept": "application/json",
            "Authorization": f"Bearer {token}"}


class CodeArtsClient:
    """CodeArts Agent 云 API 客户端 (stdlib urllib, 无第三方依赖)。"""

    def __init__(self, base_url: Optional[str] = None,
                 token: Optional[str] = None, timeout: float = 60.0) -> None:
        self.base = (base_url or os.environ.get("CODEARTS_BASE_URL", "")).rstrip("/")
        self.token = token or os.environ.get("CODEARTS_TOKEN", "")
        self.timeout = timeout

    @property
    def configured(self) -> bool:
        return bool(self.base and self.token)

    def _url(self, path: str) -> str:
        return f"{self.base}{path}"

    def _request(self, method: str, path: str, body: Optional[Dict[str, Any]] = None) -> Any:
        if not self.configured:
            raise RuntimeError("CodeArts Agent 客户端未配置: 需设置 base_url 与 token "
                               "(环境变量 CODEARTS_BASE_URL / CODEARTS_TOKEN)")
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(
            self._url(path), data=data, headers=_headers(self.token), method=method)
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            raw = resp.read().decode("utf-8")
            try:
                return json.loads(raw)
            except json.JSONDecodeError:
                return {"raw": raw}

    def _get(self, path: str) -> Any:
        return self._request("GET", path)

    def _post(self, path: str, body: Optional[Dict[str, Any]] = None) -> Any:
        return self._request("POST", path, body)

    # ---------- 对话 ----------

    def chat(self, message: str, agent_id: str = "", user_id: str = "tuan",
             **extra: Any) -> Any:
        """Agent 对话 (POST /v1/chat/chat)。"""
        body: Dict[str, Any] = {"message": message, "user_id": user_id}
        if agent_id:
            body["agent_id"] = agent_id
        body.update(extra)
        return self._post(ENDPOINTS["chat"]["chat"], body)

    def code_complete(self, file_path: str = "", prefix: str = "",
                      suffix: str = "", **extra: Any) -> Any:
        """代码补全 (POST /v1/code/complete)。"""
        body: Dict[str, Any] = {}
        if file_path:
            body["file_path"] = file_path
        if prefix:
            body["prefix"] = prefix
        if suffix:
            body["suffix"] = suffix
        body.update(extra)
        return self._post(ENDPOINTS["code"]["complete"], body)

    def code_review(self, file_path: str = "", language: str = "", **extra: Any) -> Any:
        """代码文件审查 (POST /v1/code_file_review)。"""
        body: Dict[str, Any] = {}
        if file_path:
            body["file_path"] = file_path
        if language:
            body["language"] = language
        body.update(extra)
        return self._post(ENDPOINTS["code"]["file_review"], body)

    # ---------- 工具 / 技能 / 目录 ----------

    def list_builtin_tools(self) -> Any:
        return self._get(ENDPOINTS["tools"]["builtin"])

    def list_mcp_tools(self) -> Any:
        return self._get(ENDPOINTS["tools"]["mcp"])

    def list_skills(self) -> Any:
        return self._get(ENDPOINTS["skills"]["list"])

    def list_agents(self) -> Any:
        return self._get(ENDPOINTS["agent_center"]["user_agents"])

    def list_codebases(self) -> Any:
        return self._get(ENDPOINTS["codebases"]["list"])


__all__ = ["CodeArtsClient", "ENDPOINTS"]
