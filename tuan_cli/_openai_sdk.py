"""最小 OpenAI SDK 替身 —— 只实现 OpenAICompatAdapter 真正用到的调用表面。

``openai`` 包及其传递依赖 (distro / jiter / tqdm / colorama / sniffio) 共占 6 个
安装包, 其中 jiter 是编译产物。而本仓库只用到一个入口:

    client = OpenAI(base_url=..., api_key=..., timeout=..., max_retries=0)
    resp   = client.chat.completions.create(model=..., messages=..., stream=...)
    for chunk in resp: ...   # stream=True 时返回可迭代的 SSE 块

本模块用 :mod:`tuan_cli._http` 实现同样的表面, 让 OpenAI 兼容传输层零额外依赖。

**扩展约定**: 以后若需要 SDK 的新能力 (embeddings / assistants / file 上传等),
先在这里按同样方式补, 而不是把 ``openai`` 重新加回核心依赖 —— 否则这次减依赖
的成果会被一个功能点整体抹掉。
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, Iterator, List, Literal, Optional

from . import _http

import logging
log = logging.getLogger(__name__)

# 服务端 400 报 "Unrecognized request argument: stream_options" / "invalid field: stream_options"
# 之类时，从中提取被拒字段名，供发送方自动剔除重试。
_UNRECOGNIZED_FIELD_RE = re.compile(
    r"(?:unrecognized request argument|unrecognized key|invalid parameter"
    r"|unknown field|unsupported parameter|unexpected field)"
    r"[:\s]*[\"']?([a-zA-Z_][a-zA-Z0-9_.]*)[\"']?",
    re.IGNORECASE,
)
_SENTINEL = object()  # 标记字段不存在，区别于 pop 出来的真实 None 值

# 400 自愈只允许剔除「可选扩展字段」。旧实现直接 ``body.pop(field)`` 且
# ``while True`` 无上限: 网关若把 ``Unrecognized request argument: model``
# 之类的文本回在 400 里, 核心字段会被逐个剔掉再重发残缺请求, 甚至反复循环。
# 白名单之外一律不重试、直接抛原始错误 (信息比静默猜字段更可信)。
_DROPPABLE_FIELDS = frozenset({
    "stream_options", "include_usage", "response_format", "seed",
    "temperature", "top_p", "top_k", "max_tokens", "max_completion_tokens",
    "presence_penalty", "frequency_penalty", "logit_bias", "logprobs",
    "top_logprobs", "stop", "n", "user", "tools", "tool_choice",
    "reasoning_effort", "thinking", "enable_thinking", "repetition_penalty",
    "min_p", "metadata", "service_tier", "parallel_tool_calls",
})
_MAX_FIELD_RETRIES = 3


def _resp_error_text(resp: _http.Response) -> str:
    """尽力从 400 响应中取出错误正文，用于字段名提取。"""
    try:
        body = resp.json()
        if isinstance(body, dict):
            err = body.get("error")
            if isinstance(err, dict):
                return str(err.get("message") or err.get("code") or "")
            if isinstance(err, str):
                return err
            if isinstance(body.get("message"), str):
                return body["message"]  # type: ignore[no-any-return]
            if isinstance(body.get("detail"), str):
                return body["detail"]  # type: ignore[no-any-return]
    except Exception as exc:  # noqa: BLE001
        log.debug("响应体不是可解析 JSON, 回退纯文本: %s", exc)
    try:
        return resp.text[:400]
    except Exception as exc:  # noqa: BLE001
        log.debug("读取响应文本失败: %s", exc)
        return ""

# OpenAI SDK 的 base_url 语义: 用户给 "https://api.openai.com/v1", SDK 在其后拼接
# "/chat/completions"。这里保持一致, 不要替用户猜 /v1 是否存在。


# --------------------------------------------------------------------------- #
# 响应对象 —— 属性视图, 缺失字段返回 None (对齐 pydantic 模型的可选字段行为)
# --------------------------------------------------------------------------- #
class _Usage:
    """token 用量。用 getattr 读取, 因为上层 _extract_usage 按属性名逐个取。"""

    def __init__(self, data: Any) -> None:
        self._d: dict[str, Any] = data if isinstance(data, dict) else {}

    def __getattr__(self, key: str) -> Any:
        if key.startswith("_"):
            raise AttributeError(key)
        return self._d.get(key)

    def __bool__(self) -> bool:
        return bool(self._d)

    def __repr__(self) -> str:  # pragma: no cover - 仅用于日志
        return f"_Usage({self._d!r})"


class _Function:
    def __init__(self, data: Any) -> None:
        d = data if isinstance(data, dict) else {}
        self.name = d.get("name")
        self.arguments = d.get("arguments")
        self.description = d.get("description")

    def __bool__(self) -> bool:
        return bool(self.name or self.arguments)


class _ToolCall:
    """消息里的完整工具调用, 或流式 delta 里的增量 (含 index)。"""

    def __init__(self, data: Any) -> None:
        d = data if isinstance(data, dict) else {}
        self.id = d.get("id")
        self.type = d.get("type") or "function"
        self.function = _Function(d.get("function"))
        self.index = d.get("index")


class _Message:
    """assistant 消息与流式 delta 共用同一形状 (delta 只是字段更少)。"""

    def __init__(self, data: Any) -> None:
        d = data if isinstance(data, dict) else {}
        self.role = d.get("role")
        self.content = d.get("content")
        self.name = d.get("name")
        self.tool_call_id = d.get("tool_call_id")
        self.refusal = d.get("refusal")
        # DeepSeek / OpenCode Zen 的推理内容字段, 非标准但广泛存在
        self.reasoning_content = d.get("reasoning_content")
        self.tool_calls: list[_ToolCall] = [_ToolCall(x) for x in (d.get("tool_calls") or [])]


class _Choice:
    def __init__(self, data: Any) -> None:
        d = data if isinstance(data, dict) else {}
        self.index = d.get("index", 0)
        self.finish_reason = d.get("finish_reason")
        self.logprobs = d.get("logprobs")
        self.delta: Optional[_Message] = None
        self.message: Optional[_Message] = None
        if "delta" in d:
            self.delta = _Message(d.get("delta"))
        else:
            self.message = _Message(d.get("message"))


class _Completion:
    """``create()`` 的返回值: 非流式是单个块, 流式是逐块的同一个类型。"""

    def __init__(self, data: Any) -> None:
        d = data if isinstance(data, dict) else {}
        self.id = d.get("id")
        self.object = d.get("object")
        self.model = d.get("model")
        self.system_fingerprint = d.get("system_fingerprint")
        self.choices: list[_Choice] = [_Choice(c) for c in (d.get("choices") or [])]
        self.usage = _Usage(d.get("usage"))


# --------------------------------------------------------------------------- #
# 异常 —— 带 status_code, 让上层 classify_error 的状态码分支生效
# --------------------------------------------------------------------------- #
class OpenAIError(Exception):
    def __init__(self, message: str, *, status_code: Optional[int] = None,
                 response: Optional[Any] = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.response = response


# --------------------------------------------------------------------------- #
# 客户端
# --------------------------------------------------------------------------- #
class _Completions:
    def __init__(self, client: OpenAI) -> None:
        self._client = client

    def create(self, **kwargs: Any) -> Any:
        if kwargs.pop("stream", False):
            return self._stream(kwargs)
        body = dict(kwargs)
        body.pop("stream_options", None)
        resp = self._client._request("/chat/completions", body)
        if not resp.is_success:
            raise _status_error(resp)
        return _Completion(resp.json())

    def _stream(self, kwargs: dict[str, Any]) -> Iterator[_Completion]:
        body = dict(kwargs)
        body["stream"] = True
        retries = 0
        while True:
            with self._client._http.stream(
                "POST", self._client._endpoint("/chat/completions"),
                json=body, headers=self._client._headers(True),
                timeout=self._client._timeout,
            ) as resp:
                if resp.is_success:
                    yield from _iter_sse_completions(resp.iter_lines())
                    return
                # 自愈式重试：严格网关可能不认 stream_options 等扩展字段，返回
                # 400 Unrecognized request argument: xxx。提取被拒字段名，剔除后重试一次。
                rejected = _UNRECOGNIZED_FIELD_RE.search(_resp_error_text(resp))
                if (rejected and resp.status_code == 400
                        and retries < _MAX_FIELD_RETRIES):
                    field = rejected.group(1)
                    if field in _DROPPABLE_FIELDS:
                        removed = body.pop(field, _SENTINEL)
                        if removed is not _SENTINEL:
                            retries += 1
                            log.info("剔除被拒字段 %r 后重试 (端点不支持该扩展, %d/%d)",
                                     field, retries, _MAX_FIELD_RETRIES)
                            continue
                    else:
                        log.debug("400 提到的字段 %r 不在可剔除白名单, 不重试", field)
                raise _status_error(resp)


class _Chat:
    def __init__(self, client: OpenAI) -> None:
        self.completions = _Completions(client)


def _status_error(resp: _http.Response) -> OpenAIError:
    """把非 2xx 响应转成带 status_code 的异常, 错误信息尽量透出服务端原因。"""
    text = ""
    try:
        text = resp.text[:400]
    except Exception as exc:  # noqa: BLE001 - 错误信息缺失不应掩盖原始状态码
        log.warning("_status_error(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
    detail = ""
    try:
        body = resp.json()
        err = body.get("error") if isinstance(body, dict) else None
        if isinstance(err, dict):
            detail = err.get("message") or err.get("code") or ""
        elif isinstance(err, str):
            detail = err
        elif isinstance(body.get("message"), str):
            detail = body["message"]
        elif isinstance(body.get("detail"), str):
            detail = body["detail"]
    except Exception as exc:  # noqa: BLE001
        log.warning("_status_error(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)
    msg = detail or (text.strip()[:200] if text else "")
    return OpenAIError(
        f"OpenAI 兼容接口错误 (HTTP {resp.status_code}): {msg}".strip(": "),
        status_code=resp.status_code,
        response=resp,
    )


def _sse_error_message(payload: str) -> str:
    """从流中错误帧里尽力取出可读原因 (常见 error.message / message / detail)。"""
    try:
        body = json.loads(payload)
    except json.JSONDecodeError:
        return payload.strip()[:400] or "未知流式错误"
    if not isinstance(body, dict):
        return str(body)[:400]
    err = body.get("error")
    if isinstance(err, dict):
        return str(err.get("message") or err.get("code") or err)[:400]
    if isinstance(err, str) and err:
        return err[:400]
    for k in ("message", "detail", "msg"):
        val = body.get(k)
        if isinstance(val, str) and val:
            return val[:400]
    return payload.strip()[:400]


def _completion_from_frame(payload: str, event_type: str) -> Optional[_Completion]:
    """把一帧 SSE data 解析为 _Completion; 流中错误帧直接抛 OpenAIError。

    返回 None 表示 [DONE] / 非 JSON 心跳, 调用方应结束或跳过。
    旧实现完全忽略 ``event:`` 行, 也不检查 data 里的 error 字段: 不少兼容
    网关用 ``event: error`` + ``data: {"error":...}`` 在**流中间**报错, 这里会
    yield 一个无 choices 的空 _Completion, 上层什么也不做 —— 表现为"模型
    输出突然没了、也没有任何报错", 正是最难排查的那类失败。
    """
    if payload.strip() == "[DONE]":
        return None
    try:
        body = json.loads(payload)
    except json.JSONDecodeError:
        if event_type in ("error", "error_event"):
            raise OpenAIError(f"流式响应错误 (SSE event: {event_type}): "
                              f"{_sse_error_message(payload)}")
        return None
    if event_type in ("error", "error_event") or (
            isinstance(body, dict) and body.get("error") and not body.get("choices")):
        raise OpenAIError(f"流式响应错误: {_sse_error_message(payload)}")
    return _Completion(body)


def _iter_sse_completions(lines: Iterator[str]) -> Iterator[_Completion]:
    """按 SSE 帧解析: 累积 data: 行, 空行结束一帧; ``data: [DONE]`` 结束流。

    同时跟踪 ``event:`` 字段: error 类事件或带 error 且无 choices 的数据帧
    会抛 OpenAIError 把服务端原因透出, 不再静默吞成空 chunk。
    """
    data_lines: list[str] = []
    event_type = ""
    for raw in lines:
        line = raw.rstrip("\r")
        if not line:
            if data_lines:
                payload = "\n".join(data_lines)
                data_lines = []
                etype, event_type = event_type, ""
                if payload.strip() == "[DONE]":
                    return
                chunk = _completion_from_frame(payload, etype)
                if chunk is not None:
                    yield chunk
            else:
                event_type = ""   # 空帧: 事件类型不跨帧留存
            continue
        if line.startswith(":"):  # SSE 注释 / 心跳
            continue
        if line.startswith("event:"):
            event_type = line[6:].strip().lower()
            continue
        if line.startswith("data:"):
            data_lines.append(line[5:].lstrip())
        # 其余 SSE 字段 (id / retry 等): 按规范忽略
    if data_lines:  # 服务端未以空行结尾的最后一帧
        payload = "\n".join(data_lines)
        chunk = _completion_from_frame(payload, event_type)
        if chunk is not None:
            yield chunk


class OpenAI:
    """``openai.OpenAI`` 的最小替身。

    参数只接受 OpenAICompatAdapter 实际传入的那几个; 未知参数一律忽略,
    这样以后 SDK 加了新参数也不会让这里崩溃。
    """

    def __init__(
        self,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        timeout: Any = None,
        max_retries: int = 0,
        **_: Any,
    ) -> None:
        self._base_url = (base_url or "").rstrip("/")
        self._api_key = api_key
        self._max_retries = max_retries
        if isinstance(timeout, _http.Timeout):
            self._timeout = timeout
        elif isinstance(timeout, (int, float)):
            self._timeout = _http.Timeout(float(timeout), connect=float(timeout))
        else:
            self._timeout = _http.Timeout(120.0, connect=10.0)
        self._http = _http.Client(
            base_url=self._base_url,
            timeout=self._timeout,
        )
        self.chat = _Chat(self)

    # -- 内部 ------------------------------------------------------------- #
    def _endpoint(self, path: str) -> str:
        return f"{self._base_url}{path}"

    def _headers(self, stream: bool = False) -> dict[str, str]:
        # 修复: 旧实现无条件发 Accept: text/event-stream, 连非流式请求也带;
        # 严格网关按 SSE 语义回包, 落到 _Completion(resp.json()) 直接炸。
        h: dict[str, str] = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream" if stream else "application/json",
        }
        if self._api_key:
            # Azure OpenAI 的 API key 走 "api-key" 头; 发 Bearer 会被 401 拒绝。
            # 其余端点维持 OpenAI 惯例的 Bearer。
            from urllib.parse import urlparse
            host = urlparse(self._base_url).hostname or ""
            if host.endswith(".openai.azure.com"):
                h["api-key"] = self._api_key
            else:
                h["Authorization"] = f"Bearer {self._api_key}"
        return h

    def _request(self, path: str, body: dict[str, Any]) -> _http.Response:
        return self._http.post(
            self._endpoint(path), json=body, headers=self._headers(False),
            timeout=self._timeout,
        )

    def close(self) -> None:
        try:
            self._http.close()
        except Exception as exc:  # noqa: BLE001
            log.warning("OpenAI.close(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)

    def __enter__(self) -> OpenAI:
        return self

    def __exit__(self, *exc: Any) -> Literal[False]:
        self.close()
        return False
