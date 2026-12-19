"""kernel ProviderService —— 轻量 provider 注册中心（按配置选协议与厂商）。

把「协议协议 + 厂商差异」简化为：给定 ProviderConfig(type, base_url, api_key, model, protocol)，
选择并构造一个 ChatProvider 实例。nvidia 判定复用 _http.is_nvidia_provider。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from .contract import ChatProvider
from .providers import (
    AnthropicChatProvider,
    KimiChatProvider,
    OpenAILegacyChatProvider,
    OpenAIResponsesChatProvider,
)
from .providers._http import is_nvidia_provider
import logging
import builtins
log = logging.getLogger(__name__)


# 各内置 provider 的默认 base_url（未知 openai-compatible 必须显式给 base_url）
_DEFAULT_BASE_URLS: dict[str, str] = {
    "openai": "https://api.openai.com/v1",
    "nvidia": "https://integrate.api.nvidia.com/v1",
    "deepseek": "https://api.deepseek.com/v1",
    "moonshot": "https://api.moonshot.ai/v1",
    "kimi": "https://api.moonshot.ai/v1",
}


@dataclass
class ProviderConfig:
    """一个 provider 的配置。"""

    type: str  # 'openai' | 'anthropic' | 'kimi' | 'nvidia' | 'openai-compatible' | ...
    model: str
    base_url: Optional[str] = None
    api_key: Optional[str] = None
    api_key_env: Optional[str] = None
    protocol: Optional[str] = None  # 'openai' | 'openai_responses' | 'anthropic'
    max_tokens: int = 8192
    temperature: float = 0.7
    extra_headers: Optional[dict[str, str]] = None
    effort: Optional[str] = None  # 推理投入 low/medium/high (Fable 5 等 always-on thinking 模型深度控制)
    # --- 超时三段式 (与 legacy 传输层保持一致, 见 models/openai_compat.py) ---
    # connect_timeout: 建连/写请求体/池等待的上限, 短即可;
    # read_timeout: **流式分片之间的最大空闲间隔**, 不是整轮总时长 —— 长上下文
    #   大模型首字慢、思考型模型静默思考很久, 用它当总超时会导致「总是超时」。
    timeout: float = 120.0
    connect_timeout: float = 10.0
    read_timeout: float = 300.0

    def resolve_api_key(self) -> Optional[str]:
        if self.api_key:
            return self.api_key
        if self.api_key_env:
            return os.environ.get(self.api_key_env)
        return None


def _resolve_protocol(cfg: ProviderConfig) -> str:
    """按 type / 显式 protocol 推断底层协议。"""
    if cfg.protocol:
        return cfg.protocol
    if cfg.type == "anthropic":
        return "anthropic"
    # 默认 OpenAI chat/completions（覆盖 openai / kimi / nvidia / deepseek / openai-compatible 等）
    return "openai"


def build_provider(cfg: ProviderConfig) -> ChatProvider:
    """按配置构造一个 ChatProvider 实例（统一入口）。"""
    base_url = cfg.base_url or _DEFAULT_BASE_URLS.get(cfg.type)
    api_key = cfg.resolve_api_key()
    # 超时三段式统一下发: 各 provider 内部再拆成 httpx 的 connect/read。
    timeouts = {
        "timeout": cfg.timeout,
        "connect_timeout": cfg.connect_timeout,
        "read_timeout": cfg.read_timeout,
    }
    if cfg.type == "anthropic" or _resolve_protocol(cfg) == "anthropic":
        return AnthropicChatProvider(
            base_url=base_url or "https://api.anthropic.com/v1",
            api_key=api_key,
            model=cfg.model,
            max_tokens=cfg.max_tokens,
            temperature=cfg.temperature,
            extra_headers=cfg.extra_headers,
            thinking_effort=cfg.effort,
            **timeouts,
        )
    if not base_url:
        raise ValueError(
            f"provider {cfg.type!r} 缺少 base_url（未知 OpenAI 兼容网关需显式配置 model.base_url）"
        )
    is_nv = is_nvidia_provider(cfg.type, base_url)
    if _resolve_protocol(cfg) == "openai_responses":
        return OpenAIResponsesChatProvider(
            base_url=base_url, api_key=api_key, model=cfg.model,
            max_tokens=cfg.max_tokens, temperature=cfg.temperature,
            is_nvidia=is_nv, extra_headers=cfg.extra_headers,
            **timeouts,
        )
    # 默认 OpenAILegacyChatProvider（Kimi 也走这条）
    if cfg.type == "kimi":
        return KimiChatProvider(
            base_url=base_url, api_key=api_key, model=cfg.model,
            max_tokens=cfg.max_tokens, temperature=cfg.temperature,
            extra_headers=cfg.extra_headers,
            **timeouts,
        )
    return OpenAILegacyChatProvider(
        base_url=base_url, api_key=api_key, model=cfg.model,
        max_tokens=cfg.max_tokens, temperature=cfg.temperature,
        is_nvidia=is_nv, extra_headers=cfg.extra_headers,
        **timeouts,
    )


class ProviderService:
    """provider 配置注册表）。

    维护一组 ProviderConfig，支持 CRUD 与变更订阅；build() 按当前激活配置构造 ChatProvider。
    """

    def __init__(self, active: Optional[ProviderConfig] = None) -> None:
        self._providers: dict[str, ProviderConfig] = {}
        self._active_id: Optional[str] = None
        self._listeners: list[Callable[[], None]] = []
        if active is not None:
            self.register("active", active)
            self._active_id = "active"

    # ---------------- 团组授权解析 (v0.4.2) ----------------
    def build_for_member(
        self, team_group: Any, grant_id: str, provider_id: str,
        member: str, model: Optional[str] = None, key_env: Optional[str] = None,
    ) -> ChatProvider:
        """按团组签名授权为某成员构造供应商客户端 (使用前验证, fail-closed)。

        关键约束 (对齐 goal「无云端传 key / key 所有者验证 / 时限」):
        - 先 ``team_group.verify_grant`` 验签+TTL+scope+成员有效性, 任一不满足即抛错;
        - 供应商 API key **不经过团组流转**, 而是从 key 所有者本机环境变量
          (``key_env`` 或默认 ``TUAN_GROUP_KEY_<PROVIDER>``) 读取后注入 ——
          团组内只流转「可否使用」的签名授权, 不流转凭证原文。
        """
        verdict = team_group.verify_grant(grant_id, provider_id, model=model)
        if not verdict.get("ok"):
            raise ValueError(f"团组授权验证未通过: {verdict}")
        env_name = key_env or f"TUAN_GROUP_KEY_{provider_id.upper()}"
        api_key = os.environ.get(env_name)
        if not api_key:
            raise ValueError(
                f"供应商凭证不可用: 环境变量 {env_name} 未设置 (key 原文留在所有者本机)"
            )
        # 复用团组登记的 provider 元数据 (type/model/base_url/protocol) 若有
        meta: dict[str, Any] = {}
        for entry in team_group.list_providers():
            if entry.get("provider_id") == provider_id:
                meta = dict(entry.get("meta") or {})
                break
        chosen_model = model or meta.get("model") or verdict.get("models", [None])[0]
        cfg = ProviderConfig(
            type=meta.get("type", provider_id),
            model=chosen_model or "",
            base_url=meta.get("base_url"),
            api_key=api_key,
            protocol=meta.get("protocol"),
        )
        return build_provider(cfg)

    def register(self, provider_id: str, cfg: ProviderConfig) -> None:
        self._providers[provider_id] = cfg
        self._active_id = self._active_id or provider_id
        self._notify()

    def unregister(self, provider_id: str) -> None:
        self._providers.pop(provider_id, None)
        if self._active_id == provider_id:
            self._active_id = next(iter(self._providers), None)
        self._notify()

    def set_active(self, provider_id: str) -> None:
        if provider_id not in self._providers:
            raise KeyError(f"未知 provider: {provider_id}")
        self._active_id = provider_id
        self._notify()

    def get(self, provider_id: Optional[str] = None) -> Optional[ProviderConfig]:
        pid = provider_id or self._active_id
        return self._providers.get(pid) if pid else None

    def list(self) -> builtins.list[str]:
        return list(self._providers.keys())

    def on_change(self, cb: Callable[[], None]) -> None:
        self._listeners.append(cb)

    def _notify(self) -> None:
        for cb in self._listeners:
            try:
                cb()
            except Exception as exc:  # noqa: BLE001
                log.warning("ProviderService._notify(): 非致命异常已忽略(设计内降级, 不改控制流): %s", exc)

    def build(self, provider_id: Optional[str] = None) -> ChatProvider:
        """构造当前激活（或指定）provider 的 ChatProvider 实例。"""
        cfg = self.get(provider_id)
        if cfg is None:
            raise RuntimeError("没有可用的 provider 配置")
        return build_provider(cfg)
