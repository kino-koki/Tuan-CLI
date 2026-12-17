# -*- coding: utf-8 -*-
"""轻量诊断留痕：任何被吞掉的异常都要可查，不允许无声 fail-open。

对齐 Tuan-CLI 的 audit_except / scan_failopen 思路：降级可以，但必须留痕，
事后能从 error_log() 看到哪个组件在什么时候降级过。
"""
from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass, asdict

@dataclass
class DiagRecord:
    t: float
    component: str
    error_type: str
    message: str
    context: str = ""

_MAX = 512
_log: deque[DiagRecord] = deque(maxlen=_MAX)
_lock = threading.Lock()

def record(component: str, exc: BaseException | str, context: str = "") -> DiagRecord:
    r = DiagRecord(time.monotonic(), component,
                   type(exc).__name__ if isinstance(exc, BaseException) else "str",
                   str(exc)[:240], context)
    with _lock:
        _log.append(r)
    return r

def error_log() -> list[dict]:
    with _lock:
        return [asdict(x) for x in _log]

def count() -> int:
    with _lock:
        return len(_log)

def clear() -> None:
    with _lock:
        _log.clear()

def by_component() -> dict[str, int]:
    out: dict[str, int] = {}
    for r in error_log():
        out[r["component"]] = out.get(r["component"], 0) + 1
    return out
