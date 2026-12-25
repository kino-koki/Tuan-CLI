"""深度融入 - CodeArts 代码智能任务 (Python 重写)。

能力参考: F:\\CodeArts Agent\\resources\\app\\extensions\\vscode-codebot
  (codearts-snap) 的 src\\gpt\\promptGPTsList.json (agent: Pangu_Doer_in_CodeArts
  "Ask" / CodeAgent "Agent") 与 src\\agents\\example\\example.gpt.json。
  CodeArts 的 "Ask" 智能体任务注册表：
    chat / code-explain / code-comment / code-debug / code-optimize / ut-generate
  任务参数: code_snippet (必填/可选), user_query (可选)。

本模块实现这些代码智能任务，注入 LLM 回调执行 (真实实现)。
"""
from __future__ import annotations

import json
import logging
from typing import Any, Dict, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

log = logging.getLogger(__name__)


# CodeArts 任务注册表 (对齐 promptGPTsList.json)
CODEARTS_AGENTS = {
    "Ask": {
        "name": "Pangu_Doer_in_CodeArts",
        "zh_name": "智能问答", "en_name": "Ask",
        "description": "精通代码，即问即答",
        "tasks": [
            {"alias": "chat", "name": "chat", "desc": "问答"},
            {"alias": "explain", "name": "code-explain", "desc": "代码解释"},
            {"alias": "comment", "name": "code-comment", "desc": "代码注释"},
            {"alias": "debug", "name": "code-debug", "desc": "代码调试"},
            {"alias": "optimize", "name": "code-optimize", "desc": "代码优化"},
            {"alias": "tests", "name": "ut-generate", "desc": "单元测试"},
        ],
    },
    "Agent": {
        "name": "CodeAgent",
        "zh_name": "智能体", "en_name": "Agent",
        "description": "自主规划与执行，完成复杂开发任务",
        "tasks": [{"alias": "chat", "name": "chat", "desc": "问答"}],
    },
    # CodeMate (对齐 innerPromptGPTList.json) — R&D Code Q&A Agent (formerly CodeMate)
    "CodeMate": {
        "name": "CodeMate",
        "zh_name": "研发代码问答", "en_name": "ask",
        "description": "R&D Code Q&A Agent (formerly CodeMate)",
        "tasks": [
            {"alias": "chat", "name": "chat", "desc": "问答"},
            {"alias": "explain", "name": "code-explain", "desc": "代码解释"},
            {"alias": "comment", "name": "code-comment", "desc": "代码注释"},
            {"alias": "optimize", "name": "code-optimize", "desc": "代码优化"},
            {"alias": "tests", "name": "ut-generate", "desc": "单元测试"},
        ],
    },
}

_TASK_PROMPTS = {
    "chat": "请回答关于以下代码的问题。",
    "code-explain": "请用清晰的语言解释以下代码的功能、逻辑与关键点。",
    "code-comment": "请为以下代码生成规范的中文注释（行内/函数/模块级），直接返回带注释的代码。",
    "code-debug": "请分析以下代码中的潜在 bug、边界条件与资源泄漏问题，指出位置并给出修复建议。",
    "code-optimize": "请优化以下代码（性能/可读性/健壮性），返回优化后的代码并说明改动理由。",
    "ut-generate": "请为以下代码生成单元测试（pytest / unittest），覆盖主要分支与边界条件，返回测试代码。",
}


def _llm_call(model: str, prompt: str, system: str = "") -> str:
    """默认 LLM 调用 (OpenAI 兼容 /chat/completions)。"""
    import os
    import urllib.request
    base = os.environ.get("TUAN_LLM_BASE", "").rstrip("/")
    key = os.environ.get("TUAN_LLM_KEY", "")
    if not base or not key:
        return "错误：未配置 LLM（设置 TUAN_LLM_BASE / TUAN_LLM_KEY）"
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    payload = json.dumps({"model": model, "messages": messages, "stream": False}).encode("utf-8")
    req = urllib.request.Request(f"{base}/chat/completions", data=payload,
                                 headers={"Content-Type": "application/json",
                                          "Authorization": f"Bearer {key}"},
                                 method="POST")
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    try:
        text: str = data["choices"][0]["message"]["content"]
        return text
    except (KeyError, IndexError):
        return json.dumps(data, ensure_ascii=False)


class CodeIntelPlugin(Plugin):
    """CodeArts 代码智能任务插件。"""

    name = "deep_integration.code_intel"
    requires = ["tool_registry"]

    def activate(self, kernel: Kernel) -> None:
        registry = kernel.require("tool_registry")
        specs = [
            ("code_explain", "解释代码 (CodeArts code-explain)。",
             {"code": "代码片段", "query": "可选问题"}),
            ("code_comment", "生成代码注释 (CodeArts code-comment)。",
             {"code": "代码片段", "query": "可选要求"}),
            ("code_debug", "分析代码 bug (CodeArts code-debug)。",
             {"code": "代码片段", "query": "可选现象"}),
            ("code_optimize", "优化代码 (CodeArts code-optimize)。",
             {"code": "代码片段", "query": "可选目标"}),
            ("ut_generate", "生成单元测试 (CodeArts ut-generate)。",
             {"code": "代码片段", "query": "可选测试框架要求"}),
            ("code_intel_agents", "列出 CodeArts 智能体与任务注册表。", {}),
        ]
        for name, desc, props in specs:
            registry.register(Tool(
                name=name, description=desc,
                parameters={"type": "object",
                            "properties": {k: string_prop(v) for k, v in props.items()},
                            "required": ["code"] if "code" in props else []},
                handler=self._make_handler(name, desc),
                group="code_intel",
                read_only=name in ("code_intel_agents",),
            ))

    def _make_handler(self, name: str, desc: str):
        def _h(ctx: ToolContext, code: str = "", query: str = "", **kw) -> str:
            if name == "code_intel_agents":
                return json.dumps(CODEARTS_AGENTS, ensure_ascii=False, indent=2)
            task = {"code_explain": "code-explain", "code_comment": "code-comment",
                    "code_debug": "code-debug", "code_optimize": "code-optimize",
                    "ut_generate": "ut-generate"}.get(name, "chat")
            if not code.strip():
                return "错误：缺少 code 参数"
            prompt = f"{_TASK_PROMPTS.get(task, _TASK_PROMPTS['chat'])}\n\n```\n{code}\n```"
            if query:
                prompt += f"\n\n要求/问题：{query}"
            model = ctx.config("model", "deepseek-chat") if hasattr(ctx, "config") else "deepseek-chat"
            try:
                return _llm_call(model, prompt)
            except Exception as e:  # noqa: BLE001
                return f"错误：{type(e).__name__}: {e}"
        return _h


__all__ = ["CodeIntelPlugin", "CODEARTS_AGENTS"]
