# -*- coding: utf-8 -*-
"""多 agent 缓存共存演练：热切换一个 agent 不得污染另一个 agent 的探测结论。

全局两级缓存按 (endpoint, model) 索引，是多 agent 宿主的正确设计；但
此前 `switch()` 用 `CACHE.clear()` 全清，切一个模型会把同进程内所有
其他模型的结论一起抹掉，导致无谓的重复送图（校准图也是图像调用）。
本演练用两个真实本地端点验证精准失效的隔离性。
"""
from __future__ import annotations

from typing import Any

import json
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import adaptive, adaptive_smoke as asm
from . import model_switch as ms
from . import probe_stability as ps
from . import vision_capability as vc
from . import diag

GOOD = "这是纯白色背景上的一个蓝色方形。"

class _DrillHTTPServer(ThreadingHTTPServer):
    """演练服务: calls 是正式字段 (v70, 与 switch_drill 同构)。"""
    def __init__(self, *a: Any, **kw: Any) -> None:
        super().__init__(*a, **kw)
        self.calls: int = 0

class _Handler(BaseHTTPRequestHandler):
    server: _DrillHTTPServer  # v70: 覆盖基类的 BaseServer 标注
    def log_message(self, *a): pass
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        self.rfile.read(n)
        self.server.calls += 1
        raw = json.dumps({"choices": [{"message": {"content": GOOD}}]}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(raw)))
        self.end_headers(); self.wfile.write(raw)

class _Endpoint:
    def __init__(self, label: str) -> None:
        self.label = label
        self.httpd = _DrillHTTPServer(("127.0.0.1", 0), _Handler)
        self.t = threading.Thread(target=self.httpd.serve_forever, daemon=True)
    @property
    def base_url(self): return f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"
    @property
    def calls(self): return self.httpd.calls
    def start(self): self.t.start(); return self
    def stop(self): self.httpd.shutdown(); self.httpd.server_close(); self.t.join(timeout=2)

@dataclass
class CoexistenceReport:
    all_ok: bool = False
    checks: dict = field(default_factory=dict)
    keys_before: list = field(default_factory=list)
    keys_after: list = field(default_factory=list)
    invalidated: dict = field(default_factory=dict)
    endpoint_calls: dict = field(default_factory=dict)
    hits_before: int = 0
    hits_after: int = 0
    elapsed_ms: float = 0.0

    def to_dict(self) -> dict:
        return {"all_ok": self.all_ok, "checks": self.checks,
                "keys_before": [list(k) for k in self.keys_before],
                "keys_after": [list(k) for k in self.keys_after],
                "invalidated": self.invalidated,
                "endpoint_calls": self.endpoint_calls,
                "hits_before": self.hits_before, "hits_after": self.hits_after,
                "elapsed_ms": round(self.elapsed_ms, 2)}

class CoexistenceDrill:
    """两个 agent、两套 (endpoint, model) key，切换其一验证隔离。"""
    def run(self) -> CoexistenceReport:
        t0 = time.monotonic()
        rep = CoexistenceReport()
        ps.CACHE.clear(); vc.CACHE.clear()
        ps.CACHE.stats["hits"] = 0
        ea, eb = _Endpoint("A").start(), _Endpoint("B").start()
        try:
            ca = asm._Cfg(ea.base_url); ca.model = "alpha"; ca.vision_probe_rounds = 2
            cb = asm._Cfg(eb.base_url); cb.model = "beta"; cb.vision_probe_rounds = 2
            aa, capsa, da = adaptive.build_adaptive(ca)
            ab, capsb, db = adaptive.build_adaptive(cb)
            key_a = (ea.base_url, "alpha"); key_b = (eb.base_url, "beta")
            rep.keys_before = list(ps.CACHE.keys())
            rep.hits_before = ps.CACHE.stats["hits"]

            # 切换 A 到新模型；B 的结论必须原封不动
            r = ms.switch(aa, capsa, ca, model="alpha2", base_url=ea.base_url)
            rep.invalidated = r.cache_invalidated
            rep.keys_after = list(ps.CACHE.keys())
            calls_b_before = eb.calls

            # B 再次决策：应命中缓存，不产生任何新的端点调用
            db2 = adaptive.decide(cb, force=False)
            rep.hits_after = ps.CACHE.stats["hits"]
            rep.endpoint_calls = {"A": ea.calls, "B": eb.calls}
            rep.checks = {
                "both_agents_vision": da.mode == "vision" and db.mode == "vision",
                "switch_ok": r.ok,
                "key_b_preserved": key_b in rep.keys_after,
                "old_key_a_removed": key_a not in rep.keys_after,
                "new_key_a_present": (ea.base_url, "alpha2") in rep.keys_after,
                "no_global_clear": not r.cache_invalidated.get("global_cleared", True),
                "b_reused_cache": rep.hits_after > rep.hits_before,
                "b_no_new_endpoint_calls": eb.calls == calls_b_before,
                "b_still_vision": db2.mode == "vision",
            }
            rep.all_ok = all(rep.checks.values())
            rep.elapsed_ms = (time.monotonic() - t0) * 1000
            return rep
        except Exception as ex:
            diag.record("cache_coexistence_drill", ex)
            rep.checks = {"exception": type(ex).__name__}
            rep.elapsed_ms = (time.monotonic() - t0) * 1000
            return rep
        finally:
            ea.stop(); eb.stop()
