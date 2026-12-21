# -*- coding: utf-8 -*-
"""密码学后端门禁(优化.docx P1 第 8 条)。

「不装 cryptography 时用纯 Python PBKDF2+CTR+HMAC, 未经第三方评审, 仅日志警告」
本模块把「仅日志警告」改成 fail-closed:
    缺 cryptography 时拒绝处理密钥/审计加密 -> 除非显式开关 allow_pure_python_fallback
    开关必须带理由并记审计
    doctor 明示当前档位与风险, 非零退出由 CLI 层消费
"""
from __future__ import annotations

import time
from typing import Any

from .base import Backend, Health

try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: F401
    _HAS_CRYPTOGRAPHY = True
except Exception:
    _HAS_CRYPTOGRAPHY = False


class CryptoBackend(Backend):
    name = "crypto-gate"
    capability = "crypto"
    tier = "critical"

    def __init__(self, allow_pure_python_fallback: bool = False,
                 reason: str = "") -> None:
        self.allow_fallback = allow_pure_python_fallback
        self.reason = reason
        self.audit: list[dict[str, Any]] = []

    def healthcheck(self) -> Health:
        if _HAS_CRYPTOGRAPHY:
            return Health(True, "cryptography AES-GCM", {"provider": "cryptography"})
        if self.allow_fallback and self.reason.strip():
            return Health(True, "显式降级(纯 Python, 未经第三方评审)",
                          {"provider": "pure-python", "reason": self.reason,
                           "reviewed": False, "honest": True})
        return Health(False, "缺 cryptography: 拒绝处理密钥/审计加密",
                      {"provider": None,
                       "fix": "pip install cryptography, 或显式开关 + 理由",
                       "reviewed": False})

    def call(self, operation: str = "encrypt", **_: Any) -> dict[str, Any]:
        h = self.healthcheck()
        self.audit.append({"op": operation, "available": h.available,
                           "provider": h.detail.get("provider"), "ts": time.time()})
        if not h.available:
            return {"ok": False, "rule": "CRY-001", "reason": h.reason,
                    "fix": h.detail["fix"], "doctor_exit": 1}
        return {"ok": True, "provider": h.detail["provider"],
                "reviewed": h.detail.get("reviewed", True),
                "fallback": h.detail.get("provider") == "pure-python"}

    def doctor(self) -> dict[str, Any]:
        h = self.healthcheck()
        return {"backend": self.name, "health": h.to_dict(),
                "audit": len(self.audit),
                "policy": "缺 cryptography 一律拒绝, 除非显式降级开关+理由; 回退构造未经评审"}
