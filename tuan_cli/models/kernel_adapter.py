"""KernelModelAdapter —— 把现有 ModelAdapter 接口桥接到 kernel ChatProvider。

目的：让 core/agent.py 的 Agent 与 cli/cmd_chat.py 在不改动的前提下，用上 Kimi 风格的
kernel provider 架构（统一 ChatProvider 接口 + 顶层 generate 聚合器 + ProviderService）。

接口契约（来自 models/base.ModelAdapter）：
    chat(messages, tools=None, stream=False, on_token=None, on_reason=None) -> ModelResponse

其中 messages 是 OpenAI 风格 dict 列表（role/content/tool_calls/tool_call_id），
tools 是 OpenAI 风格工具声明列表（含 function.{name,description,parameters}）。
"""

from __future__ import annotations

import asyncio
from typing import Any, Callable, Dict, List, Optional

from ..runtime.contract import (
    GenerateCallbacks,
    GenerateOptions,
    Message,
    Role,
    Tool,
    ToolCall,
    image_url_part,
    text_part,
)
from ..runtime import generate
from ..runtime.provider_service import ProviderConfig, build_provider
from ..models.base import ModelAdapter, ModelCapabilities, ModelResponse, ToolCall as _ToolCall
from .timeout_policy import resolve_read_timeout


def _to_kernel_message(d: dict[str, Any]) -> Message:
    role = Role(d.get("role", "user"))
    content = d.get("content", "")
    if isinstance(content, list):
        parts = []
        for p in content:
            ptype = p.get("type")
            if ptype == "text":
                parts.append(text_part(p.get("text", "")))
            elif ptype == "image_url" and isinstance(p.get("image_url"), dict):
                parts.append(image_url_part(p["image_url"].get("url", "")))
        content = parts or ""
    tcs: list[ToolCall] = []
    for tc in d.get("tool_calls", []) or []:
        fn = tc.get("function", {})
        if isinstance(fn, dict):
            tcs.append(
                ToolCall(id=tc.get("id", ""), name=fn.get("name", ""), arguments=fn.get("arguments", ""))
            )
        else:
            tcs.append(ToolCall(id=tc.get("id", ""), name=str(tc.get("name", "")), arguments=""))
    return Message(
        role=role,
        content=content,
        tool_calls=tcs,
        tool_call_id=d.get("tool_call_id"),
        name=d.get("name"),
    )


def _to_kernel_tool(t: dict[str, Any]) -> Tool:
    if "function" in t and isinstance(t["function"], dict):
        f = t["function"]
        return Tool(name=f.get("name", ""), description=f.get("description", ""), parameters=f.get("parameters", {}))
    return Tool(
        name=t.get("name", ""),
        description=t.get("description", ""),
        parameters=t.get("parameters", t.get("input_schema", {})),
    )


class KernelModelAdapter(ModelAdapter):
    """委托给一个 kernel ChatProvider 的 ModelAdapter 实现。"""

    def __init__(self, provider: Any, model: Optional[str] = None) -> None:
        self._provider = provider
        self.name = getattr(provider, "name", "kernel")
        self.model_name = getattr(provider, "model_name", model or "")
        self.capabilities = ModelCapabilities(
            tool_calling=True, function_calling=True, streaming=True,
            vision=getattr(provider, "supports_vision", False),
        )

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: Optional[list[dict[str, Any]]] = None,
        stream: bool = False,
        on_token: Optional[Callable[[str], None]] = None,
        on_reason: Optional[Callable[[str], None]] = None,
        response_format: Optional[dict[str, Any]] = None,
    ) -> ModelResponse:
        # 拆分 system / history（kernel 的 system 单独传）
        system_prompt = ""
        history: list[Message] = []
        for m in messages:
            if m.get("role") == "system" and not system_prompt:
                system_prompt = m.get("content", "") if isinstance(m.get("content"), str) else ""
            else:
                history.append(_to_kernel_message(m))

        kt = [_to_kernel_tool(t) for t in (tools or [])]
        # generate() 内部总是 ``async for part in streamed`` 聚合, stream=False
        # 时若不摘掉回调, token 仍会沿途发一遍, 而 ModelResponse 又带整段
        # content —— 调用方 (TuiUI.answer_md / REPL) 会再上屏一次, 表现为
        # 非流式模式输出重复。与 OpenAICompatAdapter 的契约对齐:
        # 只有 stream=True 才走 on_token / on_reasoning。
        callbacks = GenerateCallbacks(
            on_token=on_token if stream else None,
            on_reasoning=on_reason if stream else None,
        )
        options = GenerateOptions()

        # TUI / REPL / ACP 可能已在事件循环内: asyncio.run 会抛
        # "cannot be called from a running event loop", 表现为"换任何供应商
        # 都失败"。同步 chat() 契约不变, 改为在独立线程里跑聚合器。
        result = _run_generate(
            self._provider, system_prompt, kt, history, callbacks, options
        )

        msg = result.message
        content = msg.content if isinstance(msg.content, str) else msg.text_content()
        tool_calls = [
            _ToolCall(id=tc.id, name=tc.name, arguments=tc.arguments) for tc in msg.tool_calls
        ]
        return ModelResponse(
            content=content,
            tool_calls=tool_calls,
            finish_reason=str(result.finish_reason),
            usage=result.usage.to_dict(),
            reasoning="",
        )



def _run_generate(provider: Any, system_prompt: str, tools: list,
                  history: list, callbacks: Any, options: Any) -> Any:
    """在独立线程中构造 coroutine 并 asyncio.run, 兼容已运行的事件循环。"""
    import concurrent.futures

    def _worker() -> Any:
        return asyncio.run(generate(provider, system_prompt, tools,
                                    history, callbacks, options))

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(generate(provider, system_prompt, tools,
                                    history, callbacks, options))
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(_worker).result()


def create_kernel_adapter(config: Any) -> KernelModelAdapter:
    """从青小团 Config 构造 KernelModelAdapter（统一入口开关：model.backend=kernel）。"""
    # 透传三段式超时: 早先只传 max_tokens/temperature, 导致 kernel 后端拿不到
    # model.read_timeout, 退回 _http.build_client 的硬编码值（长上下文必超时）。
    # 口径统一走 timeout_policy (含下限兜底), 避免两个后端各写一份而漂移。
    model_name = str(config.get("model.model", "") or "")
    read_timeout = resolve_read_timeout(config.get("model.read_timeout", 300.0), model_name)

    base_url = config.get("model.base_url")
    # SenseNova 旧域名自动迁移 (2026-11): token.sensenova.cn 已停服,
    # 旧域名一律 400 OUT_OF_RANGE, 透明迁到 token.sensenova.ai。
    if isinstance(base_url, str) and "token.sensenova.cn" in base_url:
        base_url = base_url.replace("token.sensenova.cn", "token.sensenova.ai")
        if hasattr(config, "set_user"):
            try:
                config.set_user("model.base_url", base_url)
            except Exception:  # noqa: BLE001
                pass

    provider_cfg = ProviderConfig(
        type=config.get("model.provider", "openai"),
        model=model_name,
        base_url=base_url,
        api_key=config.api_key(),
        api_key_env=config.get("model.api_key_env"),
        protocol=config.get("model.kernel_protocol"),  # 可选：openai / openai_responses / anthropic
        max_tokens=config.get("model.max_tokens", 8192),
        temperature=config.get("model.temperature", 0.7),
        effort=config.get("agent.effort", "high"),
        timeout=float(config.get("model.timeout", 120) or 120),
        connect_timeout=float(config.get("model.connect_timeout", 10.0) or 10.0),
        read_timeout=read_timeout,
    )
    provider = build_provider(provider_cfg)
    return KernelModelAdapter(provider, model=provider_cfg.model)
