"""深度融入 - Coze OpenAPI 工具 (Python 重写)。

能力参考: Coze 渲染层 API 层 (api.coze.cn / /v1/chat / workflow / knowledge)。
通过 tuan Agent 工具面调用 Coze 机器人/工作流/知识库/插件。
"""
from __future__ import annotations

import json
import logging
from typing import Any, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

log = logging.getLogger(__name__)


def _client(ctx: ToolContext):
    from ..integrations import CozeClient
    token = ctx.config("coze.token", "") if hasattr(ctx, "config") else ""
    return CozeClient(token=token or None)


class CozeApiPlugin(Plugin):
    """Coze OpenAPI 客户端插件。"""

    name = "deep_integration.coze_api"
    requires = ["tool_registry"]

    def activate(self, kernel: Kernel) -> None:
        registry = kernel.require("tool_registry")
        registry.register(Tool(
            name="coze_chat",
            description=("调用 Coze 机器人对话 (POST /v1/chat, 流式)。"
                         "参数 bot_id/user_id/message，需配置 COZE_API_TOKEN。"),
            parameters={"type": "object", "properties": {
                "bot_id": string_prop("Coze 机器人 ID"),
                "message": string_prop("用户消息文本"),
                "user_id": string_prop("用户 ID (默认 tuan)"),
                "conversation_id": string_prop("可选会话 ID (续聊)"),
            }, "required": ["bot_id", "message"]},
            handler=self._chat, group="coze_api", long_running=True,
        ))
        registry.register(Tool(
            name="coze_workflow",
            description=("调用 Coze 工作流 (POST /v1/workflow/run, 流式)。"
                         "参数 workflow_id/parameters(JSON)。"),
            parameters={"type": "object", "properties": {
                "workflow_id": string_prop("Coze 工作流 ID"),
                "parameters": string_prop("输入参数 JSON 字符串"),
            }, "required": ["workflow_id"]},
            handler=self._workflow, group="coze_api", long_running=True,
        ))
        registry.register(Tool(
            name="coze_knowledge_add",
            description=("向 Coze 知识库添加文档 (POST /v1/knowledge/document/create)。"
                         "参数 dataset_id/name/content。"),
            parameters={"type": "object", "properties": {
                "dataset_id": string_prop("知识库数据集 ID"),
                "name": string_prop("文档名"),
                "content": string_prop("文档文本内容"),
            }, "required": ["dataset_id", "name", "content"]},
            handler=self._knowledge, group="coze_api",
        ))
        registry.register(Tool(
            name="coze_plugin",
            description=("调用 Coze 插件/工具 (POST /v1/plugin/tool/run)。"
                         "参数 plugin_id/tool_name/parameters(JSON)。"),
            parameters={"type": "object", "properties": {
                "plugin_id": string_prop("插件 ID"),
                "tool_name": string_prop("工具名"),
                "parameters": string_prop("工具参数 JSON 字符串"),
            }, "required": ["plugin_id", "tool_name"]},
            handler=self._plugin, group="coze_api",
        ))

    def _chat(self, ctx: ToolContext, bot_id: str = "", message: str = "",
              user_id: str = "tuan", conversation_id: str = "", **kw) -> str:
        try:
            c = _client(ctx)
            msgs = [{"role": "user", "content": message, "content_type": "text"}]
            out = []
            for ev in c.chat(bot_id, user_id, msgs, stream=True,
                             conversation_id=conversation_id or None):
                if ev.get("type") == "message":
                    content = ev.get("content", "")
                    if isinstance(content, list):
                        content = "".join(p.get("text", "") for p in content)
                    out.append(content)
            return "".join(out) or json.dumps({"events": list(out)}, ensure_ascii=False)
        except Exception as e:  # noqa: BLE001
            return json.dumps({"error": f"{type(e).__name__}: {e}"}, ensure_ascii=False)

    def _workflow(self, ctx: ToolContext, workflow_id: str = "",
                  parameters: str = "", **kw) -> str:
        try:
            c = _client(ctx)
            params = json.loads(parameters) if parameters else None
            out = []
            for ev in c.workflow_run(workflow_id, params, stream=True):
                out.append(ev)
            return json.dumps({"events": out}, ensure_ascii=False, indent=2)
        except Exception as e:  # noqa: BLE001
            return json.dumps({"error": f"{type(e).__name__}: {e}"}, ensure_ascii=False)

    def _knowledge(self, ctx: ToolContext, dataset_id: str = "", name: str = "",
                   content: str = "", **kw) -> str:
        try:
            r = _client(ctx).knowledge_document_create(dataset_id, name, content)
            return json.dumps(r, ensure_ascii=False)
        except Exception as e:  # noqa: BLE001
            return json.dumps({"error": f"{type(e).__name__}: {e}"}, ensure_ascii=False)

    def _plugin(self, ctx: ToolContext, plugin_id: str = "", tool_name: str = "",
                parameters: str = "", **kw) -> str:
        try:
            c = _client(ctx)
            params = json.loads(parameters) if parameters else {}
            r = c.plugin_call(plugin_id, tool_name, params)
            return json.dumps(r, ensure_ascii=False)
        except Exception as e:  # noqa: BLE001
            return json.dumps({"error": f"{type(e).__name__}: {e}"}, ensure_ascii=False)


__all__ = ["CozeApiPlugin"]
