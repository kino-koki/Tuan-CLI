"""kernel provider 共享 HTTP 工具（httpx 直连，零额外依赖）。

含上游 0.29→0.39 仍未修复缺陷的强制修复：
- nvidia 系 provider 在请求体发出前必须剔除 `prompt_cache_key`（该字段会让 NVIDIA OpenAI 兼容
  接口直接报错）。青小团对该缺陷的 Python 侧修复。
- 空值保护：请求体为空 / 非 dict / 字段不存在时直接跳过，不改变其它 provider 的请求结构。
"""

from __future__ import annotations

import json
import re
from typing import Any, AsyncIterator, Dict, Optional, Tuple

from ... import _http as httpx  # 零依赖传输层 (stdlib 实现 httpx 表面)
from ..contract import APIConnectionError, APIStatusError, APITimeoutError, classify_api_error
import logging
log = logging.getLogger(__name__)


# NVIDIA 兼容端点的主机后缀（用于按 baseUrl 判定 nvidia，兼顾“OpenAI 兼容方式指向 NVIDIA”的情况）
_NVIDIA_HOST_RE = re.compile(r"(^|\.)nvidia\.(com|net|io|ai)$", re.IGNORECASE)

# 服务端 400 报 "Unrecognized request argument: stream_options" / "unknown field: xxx"
# 之类时，从中提取被拒字段名，供发送方自动剔除后重试一次 (自愈)。
_UNRECOGNIZED_FIELD_RE = re.compile(
    r"(?:unrecognized request argument|unrecognized key|invalid parameter"
    r"|unknown field|unsupported parameter|unexpected field)"
    r"[:\s]*[\"']?([a-zA-Z_][a-zA-Z0-9_.]*)[\"']?",
    re.IGNORECASE,
)


def rejected_field(body: Any) -> Optional[str]:
    """从 400 错误体提取被拒字段名 (unrecognized/unknown argument)。

    严格 OpenAI 兼容网关 (SenseNova/SiliconFlow/通义/GLM/one-api 等) 会以
    400 拒绝 stream_options 等扩展字段。提取字段名让上层剔除后重试。
    """
    text = ""
    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, dict):
            text = str(err.get("message") or err.get("code") or "")
        elif isinstance(err, str):
            text = err
        elif isinstance(body.get("message"), str):
            text = body["message"]
        elif isinstance(body.get("detail"), str):
            text = body["detail"]
    elif isinstance(body, str):
        text = body
    m = _UNRECOGNIZED_FIELD_RE.search(text)
    return m.group(1) if m else None

# OpenAI 推理模型 (o1/o3/o4/gpt-5/codex-mini 系列) 的 Chat Completions 参数限制:
# temperature 只能取默认值 (1)、max_tokens 必须换成 max_completion_tokens, 否则 400。
# 网关模型名常带 "openai/" 前缀, 判定前先剥离。
_OPENAI_REASONING_RE = re.compile(r"^(?:o[1-9]|gpt-5|codex-mini)(?:$|[-._])")


def is_openai_reasoning_model(model: Optional[str]) -> bool:
    """按模型名判定是否需要使用推理模型的参数口径。"""
    name = (model or "").strip().lower()
    if "/" in name:
        name = name.rsplit("/", 1)[-1]
    return bool(_OPENAI_REASONING_RE.match(name))


def is_nvidia_provider(type_: Optional[str], base_url: Optional[str]) -> bool:
    """判定 provider 是否为 nvidia（上游缺陷修复的触发条件）。

    Args:
        type_: ProviderConfig.type（如 "nvidia"）。
        base_url: provider 的 baseUrl（可能指向 NVIDIA 网关）。
    """
    if type_ == "nvidia":
        return True
    if isinstance(base_url, str) and base_url:
        try:
            from urllib.parse import urlparse

            host = urlparse(base_url).hostname or ""
            if _NVIDIA_HOST_RE.search(host):
                return True
        except Exception as exc:  # noqa: BLE001 - 非法 URL 按非 nvidia 处理
            log.debug("is_nvidia_provider(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
            return False
    return False


def strip_prompt_cache_key(body: Any) -> None:
    """发出请求前剔除 `prompt_cache_key`（仅对 nvidia 调用）。

    空值保护：body 为空 / 非 dict / 字段不存在时直接跳过，绝不改动其它结构。
    """
    if body is None or not isinstance(body, dict):
        return
    if "prompt_cache_key" in body:
        # 沿用仓库既有 eslint 风格意图：显式 del（Python 无对应 lint 限制）
        del body["prompt_cache_key"]


def build_client(
    base_url: str,
    api_key: Optional[str],
    *,
    timeout: float = 120.0,
    connect_timeout: float = 10.0,
    read_timeout: Optional[float] = None,
    extra_headers: Optional[dict[str, str]] = None,
) -> httpx.AsyncClient:
    """构造一个带默认超时与鉴权头的 httpx 异步客户端。

    超时按三段拆分（**关键**）:
    - ``connect``/``write``/``pool``: 建连与写请求体, 短超时即可, 快速失败;
    - ``read``: 流式场景下是**分片之间的最大空闲间隔**, 不是整轮总时长。

    早先这里只写 ``httpx.Timeout(timeout, connect=connect_timeout)``, 把 read
    也钉死在 120s —— 长上下文 + 思考型模型静默思考常超过该值, 于是表现为
    「模型响应总是超时」。现在 read 走独立参数, 默认取 ``max(timeout, 300)``。
    """
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    if extra_headers:
        headers.update(extra_headers)
    read = float(read_timeout) if read_timeout else max(float(timeout), 300.0)
    return httpx.AsyncClient(
        base_url=base_url.rstrip("/"),
        headers=headers,
        timeout=httpx.Timeout(
            read, connect=connect_timeout, write=connect_timeout, pool=connect_timeout
        ),
    )


async def iter_sse(response: httpx.Response) -> AsyncIterator[tuple[str, str]]:
    """逐条解析 SSE 流，yield (event, data_str)。

    OpenAI 流式只用 `data:`（event 默认 "message"）；Anthropic 用 `event:` + `data:`。
    `data: [DONE]` 不会在此 yield（由调用方按内容判断停止）。
    """
    event = "message"
    data_lines: list = []
    async for line in response.aiter_lines():
        if not line:  # 空行 = 一条事件结束
            if data_lines:
                data_str = "\n".join(data_lines)
                if data_str.strip() != "[DONE]":
                    yield event, data_str
            event = "message"
            data_lines = []
            continue
        if line.startswith(":"):  # SSE 注释
            continue
        if line.startswith("event:"):
            event = line[len("event:"):].strip()
        elif line.startswith("data:"):
            data_lines.append(line[len("data:"):].lstrip())
    # 残留在缓冲区的最后一条
    if data_lines:
        data_str = "\n".join(data_lines)
        if data_str.strip() != "[DONE]":
            yield event, data_str


def _status_message(status_code: int, body: Any) -> str:
    """把 provider 返回的具体错误原因透出 (400 时尤其需要, 便于定位坏消息)。"""
    detail = ""
    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, dict):
            detail = err.get("message") or err.get("code") or ""
        elif isinstance(err, str):
            detail = err
        elif isinstance(body.get("message"), str):
            detail = body["message"]
        if not detail and isinstance(body.get("detail"), str):
            detail = body["detail"]
    elif isinstance(body, str) and body.strip():
        detail = body.strip()[:300]
    if detail:
        return f"模型接口错误 (HTTP {status_code}): {detail}"
    return f"模型接口错误 (HTTP {status_code})"


def raise_for_status(response: httpx.Response) -> None:
    """把非 2xx 响应归一为 ChatProviderError 子类。"""
    if response.is_success:
        return
    try:
        body = response.json()
    except Exception:  # noqa: BLE001
        body = response.text
    err = classify_api_error(
        response.status_code,
        body,
        message=_status_message(response.status_code, body),
        request_id=response.headers.get("x-request-id"),
        headers=dict(response.headers),
    )
    raise err


def _wrap_http_errors(fn: Any) -> Any:
    """把 httpx 连接/超时异常归一为 ChatProviderError（供 provider 复用）。"""

    async def _wrapped(*args: Any, **kwargs: Any) -> Any:
        try:
            return await fn(*args, **kwargs)
        except APIStatusError:
            raise
        except httpx.TimeoutException as exc:
            raise APITimeoutError(f"请求超时: {exc}") from exc
        except httpx.HTTPError as exc:
            raise APIConnectionError(f"连接错误: {exc}") from exc

    return _wrapped
