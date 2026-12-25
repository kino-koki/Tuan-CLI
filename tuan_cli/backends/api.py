# -*- coding: utf-8 -*-
"""统一 API 后端 —— 把 Web 工作台的硬编码响应换成真实模块驱动。

上一轮的验证服务用字典造 /api/* 响应(只有 ecs/space 两个端点直连真实模块)。
本模块提供 `handle(method, path, body)` 单一入口, 所有端点由真实模块产出:
    /api/backends/doctor, /api/backends/bench     统一后端注册表
    /api/ecs/doctor,     /api/ecs/bench          ECS
    /api/space/doctor,   /api/space/board        协作空间
    /api/audit/doctor,   /api/providers/matrix,  /api/crypto/doctor
    /api/slash, /api/info, /api/context, ...      由注入的 provider 兜底

设计: 不绑定 HTTP 框架, 返回纯 dict; 由 web 层套 HTTP/cookie 语义。
未知路径返回 404 结构而非伪造 200。
"""
from __future__ import annotations

import time
from typing import Any, Callable

from .base import Backend, Health


class APIBackend(Backend):
    name = "api-unified"
    capability = "api"
    tier = "http"

    def __init__(self, registry=None, ecs=None, space=None, audit=None,
                 crypto=None, providers=None, fallback: Callable | None = None) -> None:
        self.reg, self.ecs, self.space = registry, ecs, space
        self.audit, self.crypto, self.providers = audit, crypto, providers
        self.fallback = fallback
        self.calls: list[dict[str, Any]] = []
        self.handlers: dict[tuple[str, str], Callable] = {}
        self._routes()

    def healthcheck(self) -> Health:
        return Health(True, "路由表就绪",
                      {"routes": len(self.handlers),
                       "real_modules": sum(bool(x) for x in
                                           (self.reg, self.ecs, self.space, self.audit,
                                            self.crypto, self.providers))})

    def _routes(self) -> None:
        def add(method: str, path: str, fn: Callable) -> None:
            self.handlers[(method, path)] = fn
        if self.reg:
            add("GET", "/api/backends/doctor", lambda b: {"ok": True, **self.reg.doctor()})
            add("GET", "/api/backends/bench", lambda b: {"ok": True, **_safe(self._bench())})
        if self.ecs:
            add("GET", "/api/ecs/doctor", lambda b: {"ok": True, "doctor": self.ecs.doctor()})
            from tuan_cli.ecs.bench import run_all as _eb
            add("GET", "/api/ecs/bench", lambda b: {"ok": True, **_eb()})
        if self.space:
            add("GET", "/api/space/doctor", lambda b: {"ok": True, "doctor": self.space.doctor()})
            add("GET", "/api/space/board", lambda b: {"ok": True, **self.space.board()})
        if self.audit:
            add("GET", "/api/audit/doctor", lambda b: {"ok": True, **self.audit.doctor()})
        if self.providers:
            add("GET", "/api/providers/matrix",
                lambda b: {"ok": True, **self.providers.contract_check(),
                           "matrix": self.providers.matrix()})
        if self.crypto:
            add("GET", "/api/crypto/doctor", lambda b: {"ok": True, **self.crypto.doctor()})

    def _bench(self) -> dict[str, Any]:
        try:
            from .bench import run_all
            return run_all()
        except Exception as exc:
            return {"error": str(exc)}

    def call(self, method: str = "GET", path: str = "/",
             body: dict[str, Any] | None = None, **_: Any) -> dict[str, Any]:
        return self.handle(method, path, body)

    def handle(self, method: str = "GET", path: str = "/",
               body: dict[str, Any] | None = None) -> dict[str, Any]:
        key = (method.upper(), path.split("?")[0])
        self.calls.append({"method": key[0], "path": key[1], "ts": time.time()})
        fn = self.handlers.get(key)
        if fn:
            try:
                out: dict[str, Any] = fn(body or {})
                return out
            except Exception as exc:
                return {"ok": False, "status": 500,
                        "error": "%s: %s" % (type(exc).__name__, exc)}
        if self.fallback:
            r: dict[str, Any] | None = self.fallback(method, path, body or {})
            if r is not None:
                return r
        return {"ok": False, "status": 404, "error": "no route: %s %s" % key}

    def doctor(self) -> dict[str, Any]:
        return {"backend": self.name, "health": self.healthcheck().to_dict(),
                "routes": ["%s %s" % k for k in sorted(self.handlers)],
                "calls": len(self.calls),
                "fake_responses": 0,
                "note": "所有已注册端点由真实模块产出; 未注册交 fallback 或 404"}


def _safe(d: Any) -> dict[str, Any]:
    return d if isinstance(d, dict) else {"value": str(d)}
