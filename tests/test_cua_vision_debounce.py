# -*- coding: utf-8 -*-
"""v7 稳定性防抖：连续 N 轮严格命中才允许开启视觉路线。"""
import sys, os, io, json, time, unittest, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
_HERE = os.path.dirname(os.path.abspath(__file__))
for p in (_HERE, os.path.dirname(_HERE), os.path.join(_HERE,'standalone'),
          os.path.join(os.path.dirname(_HERE),'tuan_cli','tools')):
    sys.path.insert(0, p)

from cua import vision_capability as vc
from cua import probe_stability as ps
from cua import adaptive
from cua import adaptive_smoke as asm
from cua.backends import build_agent
from cua.api_contract import verify, snapshot
from cua.quality_gate import run_gate

GOOD = "这是纯白色背景上的一个蓝色方形。"
NO_IMG = "我看不到图片，只能处理文字，无法描述图像内容。"
INCOMPLETE = "图上是一个蓝色方形。"
CONTRADICT = "纯白背景上有一个蓝色圆形。"
VISION_ERR = "This endpoint does not support image input."

class _SeqHandler(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n) or b"{}")
        self.server.requests.append(body)
        replies = self.server.replies
        i = min(len(self.server.requests) - 1, len(replies) - 1)
        raw = json.dumps({"choices": [{"message": {"content": replies[i]}}]}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers(); self.wfile.write(raw)

class _EP:
    def __init__(self, *replies):
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _SeqHandler)
        self.httpd.replies = list(replies) or [GOOD]
        self.httpd.requests = []
        self.t = threading.Thread(target=self.httpd.serve_forever, daemon=True)
    @property
    def base_url(self): return f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"
    @property
    def calls(self): return len(self.httpd.requests)
    def start(self): self.t.start(); return self
    def stop(self): self.httpd.shutdown(); self.httpd.server_close(); self.t.join(timeout=2)

def _cfg(base, **kw):
    c = asm._Cfg(base)
    c.vision_probe_rounds = kw.pop("rounds", 2)
    c.vision_probe_timeout = 5.0
    for k, v in kw.items(): setattr(c, k, v)
    return c

class T01_DegradeClassification(unittest.TestCase):
    def test_classify_all(self):
        self.assertEqual(ps.classify(vc.VisionProbeResult(reason="no_endpoint_configured")), "no_endpoint")
        self.assertEqual(ps.classify(vc.VisionProbeResult(reason="request_failed:TimeoutError")), "request_failed")
        self.assertEqual(ps.classify(vc.VisionProbeResult(contradictions=["vision_error"])), "vision_error")
        self.assertEqual(ps.classify(vc.VisionProbeResult(contradictions=["no_image"])), "unsupported_image")
        self.assertEqual(ps.classify(vc.VisionProbeResult(contradictions=["not_square"])), "contradiction")
        self.assertEqual(ps.classify(vc.VisionProbeResult(missing=["white_background"])), "incomplete_features")
        self.assertEqual(ps.classify(vc.VisionProbeResult(has_vision=True, reason="all_features_matched")), "")

class T02_StableProbe(unittest.TestCase):
    def setUp(self): ps.CACHE.clear()
    def test_two_clean_rounds_upgrade(self):
        ep = _EP(GOOD).start()
        try:
            r = ps.StableVisionProbe(ep.base_url, "m", required_passes=2,
                                     cache=ps.StabilityCache()).run(force=True)
            self.assertTrue(r.has_vision); self.assertEqual(r.mode, "vision")
            self.assertEqual(r.rounds_run, 2); self.assertEqual(r.consecutive_passes, 2)
            self.assertEqual(r.degrade_reason, "")
            self.assertEqual(ep.calls, 2)
            self.assertTrue(r.state.stable_vision)
        finally: ep.stop()
    def test_flaky_never_upgrades(self):
        ep = _EP(GOOD, NO_IMG).start()
        try:
            r = ps.StableVisionProbe(ep.base_url, "m", required_passes=2,
                                     cache=ps.StabilityCache()).run(force=True)
            self.assertFalse(r.has_vision); self.assertEqual(r.mode, "text_only")
            self.assertEqual(r.consecutive_passes, 0)
            self.assertEqual(r.degrade_reason, "unsupported_image")
            self.assertEqual(ep.calls, 2)
            self.assertFalse(r.state.stable_vision)
            self.assertEqual(r.state.history[-2:], [True, False])
        finally: ep.stop()
    def test_incomplete_features(self):
        ep = _EP(INCOMPLETE).start()
        try:
            r = ps.StableVisionProbe(ep.base_url, "m", required_passes=3,
                                     cache=ps.StabilityCache()).run(force=True)
            self.assertEqual(r.degrade_reason, "incomplete_features")
            self.assertEqual(ep.calls, 1)
        finally: ep.stop()
    def test_contradiction(self):
        ep = _EP(CONTRADICT).start()
        try:
            r = ps.StableVisionProbe(ep.base_url, "m",
                                     cache=ps.StabilityCache()).run(force=True)
            self.assertEqual(r.degrade_reason, "contradiction")
        finally: ep.stop()
    def test_vision_error(self):
        ep = _EP(VISION_ERR).start()
        try:
            r = ps.StableVisionProbe(ep.base_url, "m",
                                     cache=ps.StabilityCache()).run(force=True)
            self.assertIn(r.degrade_reason, ("vision_error", "unsupported_image"))
        finally: ep.stop()
    def test_no_endpoint_no_request(self):
        r = ps.StableVisionProbe("", "m", cache=ps.StabilityCache()).run(force=True)
        self.assertEqual(r.degrade_reason, "no_endpoint")
        self.assertEqual(r.rounds_run, 0)
    def test_failure_cache_is_short(self):
        ep = _EP(NO_IMG).start()
        cache = ps.StabilityCache(success_ttl=600.0, failure_ttl=0.2)
        try:
            p = ps.StableVisionProbe(ep.base_url, "m", cache=cache)
            r1 = p.run(); self.assertFalse(r1.has_vision)
            r2 = p.run(); self.assertTrue(r2.cached); self.assertEqual(ep.calls, 1)
            time.sleep(0.35)
            r3 = p.run(); self.assertFalse(r3.cached); self.assertEqual(ep.calls, 2)
        finally: ep.stop()
    def test_force_reprobes(self):
        ep = _EP(GOOD).start()
        try:
            p = ps.StableVisionProbe(ep.base_url, "m", cache=ps.StabilityCache())
            p.run(); n = ep.calls
            p.run(); self.assertEqual(ep.calls, n)
            p.run(force=True); self.assertEqual(ep.calls, n + 2)
        finally: ep.stop()
    def test_three_rounds(self):
        ep = _EP(GOOD).start()
        try:
            r = ps.StableVisionProbe(ep.base_url, "m", required_passes=3,
                                     cache=ps.StabilityCache()).run(force=True)
            self.assertEqual(r.rounds_run, 3); self.assertEqual(ep.calls, 3)
            self.assertEqual(r.required_passes, 3)
        finally: ep.stop()

class T03_AdaptiveIntegration(unittest.TestCase):
    def setUp(self): ps.CACHE.clear(); vc.CACHE.clear()
    def test_stable_vision_routes_vision(self):
        ep = _EP(GOOD).start()
        try:
            d = adaptive.decide(_cfg(ep.base_url), force=True)
            self.assertEqual(d.mode, "vision")
            self.assertIsNotNone(d.stability)
            self.assertEqual(d.capabilities["vision_probe_rounds"], 2)
            self.assertEqual(d.capabilities["vision_probe_consecutive_passes"], 2)
            self.assertTrue(d.capabilities["vision_probe_stable"])
            self.assertEqual(d.capabilities["vision_probe_degrade_reason"], "")
            self.assertTrue(d.capabilities["decision_model_receives_image"])
        finally: ep.stop()
    def test_flaky_routes_text_only_with_reason(self):
        ep = _EP(GOOD, NO_IMG).start()
        try:
            d = adaptive.decide(_cfg(ep.base_url), force=True)
            self.assertEqual(d.mode, "text_only")
            self.assertEqual(d.capabilities["vision_probe_degrade_reason"], "unsupported_image")
            self.assertFalse(d.capabilities["vision_probe_stable"])
            self.assertIn("unsupported_image", d.reason)
            a, caps = build_agent()
            adaptive.apply(a, caps, d)
            self.assertTrue(a.text_only_enforced)
            self.assertIsInstance(a.video_pipeline, adaptive.TextOnlyVideoGuard)
        finally: ep.stop()
    def test_forced_override_keeps_reason(self):
        d = adaptive.decide(_cfg(""), requested="vision")
        self.assertEqual(d.capabilities["vision_probe_degrade_reason"], "override")
        self.assertIsNone(d.stability)
    def test_config_rounds_honored(self):
        ep = _EP(GOOD).start()
        try:
            d = adaptive.decide(_cfg(ep.base_url, rounds=3), force=True)
            self.assertEqual(d.stability.rounds_run, 3)
            self.assertEqual(ep.calls, 3)
        finally: ep.stop()
    def test_run_stable_probe_from_config(self):
        ep = _EP(GOOD).start()
        try:
            r = ps.run_stable_probe(_cfg(ep.base_url), force=True)
            self.assertTrue(r.has_vision); self.assertEqual(r.model, "probe-model")
        finally: ep.stop()

class T04_ContractGate(unittest.TestCase):
    def test_contract_version_and_keys(self):
        s = snapshot()
        self.assertTrue(s["version"].startswith("cua-api-1."))
        for k in ("vision_probe_rounds", "vision_probe_consecutive_passes",
                  "vision_probe_stable", "vision_probe_degrade_reason"):
            self.assertIn(k, s["capability_keys"])
    def test_verify_ok(self):
        a, caps = build_agent()
        self.assertTrue(verify(agent=a, caps=caps)["ok"])
    def test_strict_gate(self):
        rep = run_gate("tuan_cli/tools/cua", strict=True)
        self.assertTrue(rep.passed, rep.findings)
    def test_module_docstring(self):
        import cua.probe_stability as m
        self.assertTrue(m.__doc__)

if __name__ == "__main__":
    unittest.main()
