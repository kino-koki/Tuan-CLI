# -*- coding: utf-8 -*-
"""后端基类与统一注册表。

仓库里「后端」散落在 workflow/backends.py、core/sandbox_provider.py、
harden/crypto_provider.py、ecs/ExecutionPlane、space 的调度层、Web 的 API 层。
本包把它们收编成同一套可插拔契约:

    Backend.name / .tier / .healthcheck() / .call() / .describe()
    BackendRegistry.register / .doctor / .best Available / .chain

不破坏任何既有裁决路径; 所有后端 opt-in, 默认「观察模式」可先跑 healthcheck。
"""
from __future__ import annotations

import abc
import time
from dataclasses import dataclass, field
from typing import Any, Iterable

POLICY_VERSION = "backends-p0-1"


@dataclass(frozen=True)
class Health:
    """健康检查结论。available=False 必须带 reason, 绝不静默降级。"""
    available: bool
    reason: str = ""
    detail: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"available": self.available, "reason": self.reason,
                "detail": self.detail}


@dataclass(frozen=True)
class BackendResult:
    ok: bool
    data: Any = None
    backend: str = ""
    enforced: bool = True      # False = 降级/未生效, 调用方应视为失败
    error: str = ""
    elapsed_ms: float = 0.0
    evidence: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "backend": self.backend, "enforced": self.enforced,
                "error": self.error, "elapsed_ms": round(self.elapsed_ms, 2),
                "evidence": list(self.evidence),
                "data": self.data if isinstance(self.data, (dict, list, str, int, float, type(None))) else str(self.data)}


class Backend(abc.ABC):
    """所有后端的统一契约。"""

    name: str = "backend"
    tier: str = ""            # 执行面档位 / 能力层级
    capability: str = ""      # 服务对象: workflow / execution / audit / provider / api / crypto

    @abc.abstractmethod
    def healthcheck(self) -> Health:
        """只探测, 不产生副作用, 可在任意时刻跑。"""

    def call(self, *args: Any, **kwargs: Any) -> Any:
        raise NotImplementedError

    def describe(self) -> dict[str, Any]:
        h = self.healthcheck()
        return {"name": self.name, "tier": self.tier, "capability": self.capability,
                "health": h.to_dict(), "policy_version": POLICY_VERSION}


class BackendRegistry:
    """注册表 + doctor + 可用后端选择 + 显式降级链。"""

    def __init__(self) -> None:
        self._items: dict[str, Backend] = {}
        self.chains: dict[str, list[str]] = {}
        self.events: list[dict[str, Any]] = []

    def register(self, b: Backend, chain: str = "") -> Backend:
        self._items[b.name] = b
        if chain:
            self.chains.setdefault(chain, [])
            if b.name not in self.chains[chain]:
                self.chains[chain].append(b.name)
        self.events.append({"kind": "backend.registered", "name": b.name,
                            "chain": chain, "ts": time.time()})
        return b

    def get(self, name: str) -> Backend | None:
        return self._items.get(name)

    def all(self) -> list[Backend]:
        return list(self._items.values())

    def chain(self, name: str) -> list[Backend]:
        return [self._items[n] for n in self.chains.get(name, []) if n in self._items]

    def best(self, chain: str) -> tuple[Backend | None, list[str]]:
        """按链顺序选第一个 healthcheck 通过的后端; 返回 (后端, 降级记录)。"""
        degraded: list[str] = []
        for i, b in enumerate(self.chain(chain)):
            h = b.healthcheck()
            if h.available:
                if degraded:
                    self.events.append({"kind": "backend.degraded", "chain": chain,
                                        "selected": b.name, "skipped": degraded,
                                        "ts": time.time()})
                return b, degraded
            degraded.append("%s(%s)" % (b.name, h.reason or "unavailable"))
        self.events.append({"kind": "backend.chain_exhausted", "chain": chain,
                            "skipped": degraded, "ts": time.time()})
        return None, degraded

    def doctor(self) -> dict[str, Any]:
        items = [b.describe() for b in self._items.values()]
        chains = {}
        for name in self.chains:
            chosen, degraded = self.best(name)
            chains[name] = {"selected": chosen.name if chosen else None,
                            "degraded": degraded,
                            "honest": True,
                            "note": "绝不静默降级" if degraded else "首选档位可用"}
        return {"policy_version": POLICY_VERSION,
                "count": len(items), "backends": items, "chains": chains,
                "events": len(self.events),
                "unchanged_assets": ["API 契约快照", "README 数字机器生成+CI 校验",
                                     "十语种 key 零漂移门禁"]}


def timed(fn, *args: Any, **kwargs: Any) -> BackendResult:
    """把任意后端 call 包成 BackendResult, 统一计时与错误语义。"""
    t0 = time.time()
    try:
        d = fn(*args, **kwargs)
        return BackendResult(ok=True, data=d, elapsed_ms=(time.time() - t0) * 1000)
    except Exception as exc:
        return BackendResult(ok=False, error="%s: %s" % (type(exc).__name__, exc),
                             enforced=False, elapsed_ms=(time.time() - t0) * 1000)
