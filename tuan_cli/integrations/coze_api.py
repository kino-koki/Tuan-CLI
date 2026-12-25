"""深度融入 - Coze OpenAPI 客户端 (Python 重写)。

能力参考: H:\\Coze\\versions\\1.1.46\\resources\\app.asar -> renderer 中
Coze web 应用 (coze.cn) 的 API 层；确认基址 https://api.coze.cn (renderer
bundle 中可检索到 "api.coze.cn" / "/v1/chat" / "agent_id" / "bot_id" /
"conversation_id" / "workflow")。

本模块实现 Coze OpenAPI v1 客户端 (真实 HTTP + SSE 流式)：
  - chat      : POST /v1/chat (bot 对话, 流式)
  - workflow  : POST /v1/workflow/run (工作流执行, 流式)
  - knowledge : POST /v1/knowledge/document/... (知识库文档)
  - plugin    : POST /v1/plugin/... (插件/工具调用)
"""
from __future__ import annotations

import json
import os
import urllib.request
from typing import Any, Dict, Iterator, List, Optional

API_BASE = "https://api.coze.cn"
API_VERSION = "v1"


class CozeClient:
    """Coze OpenAPI v1 客户端。"""

    def __init__(self, token: Optional[str] = None, base: str = API_BASE,
                 timeout: float = 120.0) -> None:
        self.token = token or os.environ.get("COZE_API_TOKEN", "")
        self.base = base.rstrip("/")
        self.timeout = timeout
        if not self.token:
            raise ValueError("需要 Coze API Token (参数或 COZE_API_TOKEN 环境变量)")

    def _post(self, path: str, body: Dict[str, Any], stream: bool = False) -> Any:
        payload = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base}/{API_VERSION}{path}", data=payload,
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {self.token}",
                     "Accept": "text/event-stream" if stream else "application/json"},
            method="POST")
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            if not stream:
                return json.loads(resp.read().decode("utf-8"))
            # SSE: 返回事件流 (data: {...})
            return _read_sse(resp)

    # ---------- 对话 (bot chat) ----------

    def chat(self, bot_id: str, user_id: str, messages: List[Dict[str, Any]],
             stream: bool = True, additional_messages: Optional[List[Dict[str, Any]]] = None,
             auto_save_history: bool = True, conversation_id: Optional[str] = None,
             custom_variables: Optional[Dict[str, Any]] = None) -> Iterator[Dict[str, Any]]:
        """bot 对话。messages: [{"role":"user","content":"..."}]。
        流式: 逐条产出事件 dict (type=message/...)；非流式: 单条最终结果。"""
        body: Dict[str, Any] = {
            "bot_id": bot_id, "user_id": user_id,
            "stream": stream, "auto_save_history": auto_save_history,
            "additional_messages": messages,
        }
        if conversation_id:
            body["conversation_id"] = conversation_id
        if custom_variables:
            body["custom_variables"] = custom_variables
        if additional_messages:
            body["additional_messages"] = messages
        result = self._post("/chat", body, stream=stream)
        if stream:
            for ev in result:
                yield ev
        else:
            yield result

    # ---------- 工作流 ----------

    def workflow_run(self, workflow_id: str, parameters: Optional[Dict[str, Any]] = None,
                     stream: bool = True) -> Iterator[Dict[str, Any]]:
        """运行工作流 (chatflow/workflow)。"""
        body: Dict[str, Any] = {"workflow_id": workflow_id, "stream": stream}
        if parameters:
            body["parameters"] = parameters
        result = self._post("/workflow/run", body, stream=stream)
        if stream:
            for ev in result:
                yield ev
        else:
            yield result

    # ---------- 知识库 ----------

    def knowledge_document_create(self, dataset_id: str, name: str,
                                  content: str) -> Dict[str, Any]:
        # v71: _post 非 stream 分支返回 dict; 局部注解把 Any 收窄到契约,
        # 不再让 no-any-return 误报, 也不改 stream 分支的 Iterator 语义。
        out: Dict[str, Any] = self._post("/knowledge/document/create", {
            "dataset_id": dataset_id, "name": name,
            "document_meta": {"format": "txt", "text": content},
        })
        return out

    def knowledge_document_list(self, dataset_id: str, page: int = 1,
                                size: int = 20) -> Dict[str, Any]:
        out: Dict[str, Any] = self._post("/knowledge/document/list", {
            "dataset_id": dataset_id, "page": page, "size": size,
        })
        return out

    # ---------- 插件 ----------

    def plugin_call(self, plugin_id: str, tool_name: str,
                    parameters: Dict[str, Any]) -> Dict[str, Any]:
        out: Dict[str, Any] = self._post("/plugin/tool/run", {
            "plugin_id": plugin_id, "tool_name": tool_name,
            "tool_parameters": parameters,
        })
        return out


def _read_sse(resp) -> Iterator[Dict[str, Any]]:
    """读取 SSE 流，逐条解析 data: {...} 事件。"""
    buf = b""
    for chunk in iter(lambda: resp.read(4096), b""):
        buf += chunk
        while b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            s = line.decode("utf-8", errors="replace").strip()
            if s.startswith("data:"):
                data = s[5:].strip()
                if data and data != "[DONE]":
                    try:
                        yield json.loads(data)
                    except json.JSONDecodeError:
                        yield {"type": "raw", "data": data}
            elif s == "":
                continue


def build_default_llm_from_coze(bot_id: str, user_id: str = "tuan",
                                token: Optional[str] = None):
    """把 Coze bot 包装成 workflow 引擎的 llm_fn (供 tuan_cli.workflow 使用)。"""
    client = CozeClient(token=token)
    def _llm(model: str, messages: list, stream: bool, temperature: float = 0.7) -> str:
        # 把 OpenAI 风格消息转成 Coze additional_messages
        am = [{"role": m.get("role", "user"), "content": m.get("content", ""),
               "content_type": "text"} for m in messages]
        acc = []
        for ev in client.chat(bot_id, user_id, am, stream=True):
            if ev.get("type") == "message":
                content = ev.get("content", "")
                if isinstance(content, list):
                    content = "".join(p.get("text", "") for p in content)
                acc.append(content)
        return "".join(acc)
    return _llm


__all__ = ["CozeClient", "API_BASE", "build_default_llm_from_coze"]
