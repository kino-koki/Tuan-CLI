# -*- coding: utf-8 -*-
"""v13 审计时间线真实性、护栏全出口封闭、抖动归因与文档一致性。"""
import sys, os, io, json, time, unittest, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
_HERE = os.path.dirname(os.path.abspath(__file__))
for p in (_HERE, os.path.dirname(_HERE), os.path.join(_HERE,'standalone'),
          os.path.join(os.path.dirname(_HERE),'tuan_cli','tools')):
    sys.path.insert(0, p)

from cua import adaptive, adaptive_smoke as asm
from cua import hybrid_runtime as hr, hybrid_audit as ha
from cua import probe_stability as ps, vision_capability as vc
from cua import api_contract as ac
from cua.perception import Observation, Frame
from cua.backends import build_agent
from cua.video_token_pipeline import VideoTokenPipeline
from cua.quality_gate import run_gate

GOOD = "这是纯白色背景上的一个蓝色方形。"
NO_IMG = "我看不到图片，只能处理文字，无法描述图像内容。"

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
        self.httpd.replies = list(replies) or [GOOD]; self.httpd.requests = []
        self.t = threading.Thread(target=self.httpd.serve_forever, daemon=True)
    @property
    def base_url(self): return f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"
    def start(self): self.t.start(); return self
    def stop(self): self.httpd.shutdown(); self.httpd.server_close(); self.t.join(timeout=2)

class T01_AuditTimeline(unittest.TestCase):
    def _agent(self):
        a, caps = build_agent()
        adaptive.apply(a, caps, adaptive.decide(asm._Cfg(""), requested="text_only"))
        return a
    def test_event_has_real_ts_and_seq(self):
        a = self._agent()
        t0 = time.time()
        a.hybrid._event("first", reason="r1")
        time.sleep(0.01)
        a.hybrid._event("second", reason="r2")
        e1, e2 = a.hybrid.events[-2:]
        self.assertGreaterEqual(e1["ts"], t0); self.assertGreater(e2["ts"], e1["ts"])
        self.assertEqual(e2["seq"], e1["seq"] + 1)
        self.assertEqual(e1["kind"], "first")
    def test_bus_event_carries_ts(self):
        a = self._agent()
        a.hybrid._event("x")
        evs = a.bus.by_topic("audit")
        self.assertTrue(any("ts" in (e.payload or {}) for e in evs))
    def test_audit_preserves_real_order(self):
        a = self._agent()
        a.hybrid._event("e1", reason="a")
        time.sleep(0.01)
        a.hybrid._event("e2", reason="b")
        a.hybrid_audit.collect()
        rows = [r for r in a.hybrid_audit.query() if r["kind"] in ("e1", "e2")]
        self.assertEqual([r["kind"] for r in rows], ["e1", "e2"])
        self.assertGreater(rows[1]["ts"], rows[0]["ts"])
        self.assertNotIn("seq", rows[0]["detail"])  # seq 不重复塞进 detail
    def test_timeline_not_all_same_timestamp(self):
        a = self._agent()
        a.handle("canvas 动效")
        time.sleep(0.01)
        a.handle("向下滚动")
        a.hybrid_audit.collect()
        ts = [e.ts for e in a.hybrid_audit.events]
        self.assertGreater(len(set(ts)), 1, ts)
    def test_image_exits_reports_real_frames(self):
        a = self._agent()
        # 真实往 perception 历史塞一个像素帧
        a.runtime.perception.states.append(
            Observation(Frame(b"x", 320, 240), reason="test_frame"))
        ex = a.hybrid.image_exits().to_dict()["exits"]
        self.assertTrue(ex["observation_frame"])
        self.assertEqual(ex["frames_seen"], 1)
        self.assertTrue(a.hybrid.image_exits().clean)  # 采集帧不等于送模型出口
    def test_summary_records(self):
        a = self._agent()
        a.hybrid_audit.collect()
        self.assertEqual(a.hybrid_audit.summary()["records"],
                         len(a.hybrid_audit.events))

class T02_GuardSealed(unittest.TestCase):
    def test_provider_is_none(self):
        a, caps = build_agent()
        adaptive.apply(a, caps, adaptive.decide(asm._Cfg(""), requested="text_only"))
        self.assertIsNone(a.video_pipeline.provider)
    def test_complete_rejects(self):
        a, caps = build_agent()
        adaptive.apply(a, caps, adaptive.decide(asm._Cfg(""), requested="text_only"))
        r = a.video_pipeline.complete({"frames": [1, 2, 3], "messages": []})
        self.assertTrue(r["blocked"]); self.assertEqual(r["frames_discarded"], 3)
    def test_sealed_attrs_not_transparent(self):
        vp = VideoTokenPipeline()
        g = adaptive.TextOnlyVideoGuard(vp)
        for name in ("provider", "complete"):
            self.assertIsNot(getattr(g, name, None), getattr(vp, name, None))
        self.assertEqual(g.stats["blocked"], 0)
    def test_non_image_attrs_still_transparent(self):
        vp = VideoTokenPipeline()
        g = adaptive.TextOnlyVideoGuard(vp)
        self.assertEqual(g.max_frames, vp.max_frames)
    def test_run_still_blocks_and_counts(self):
        a, caps = build_agent()
        adaptive.apply(a, caps, adaptive.decide(asm._Cfg(""), requested="text_only"))
        g = a.video_pipeline
        g.run([1, 2]); g.complete({"frames": [3]})
        self.assertEqual(g.stats["blocked"], 2)

class T03_FlakyAttribution(unittest.TestCase):
    def setUp(self): ps.CACHE.clear()
    def test_flaky_flag(self):
        ep = _EP(GOOD, NO_IMG).start()
        try:
            r = ps.StableVisionProbe(ep.base_url, "m", cache=ps.StabilityCache()).run(force=True)
            self.assertFalse(r.has_vision)
            self.assertTrue(r.flaky)
            self.assertEqual(r.degrade_reason, "unsupported_image")  # 具体原因不丢
            self.assertTrue(r.to_dict()["flaky"])
            self.assertEqual(r.state.history[-2:], [True, False])
        finally: ep.stop()
    def test_clean_failure_not_flaky(self):
        ep = _EP(NO_IMG).start()
        try:
            r = ps.StableVisionProbe(ep.base_url, "m",
                                     cache=ps.StabilityCache()).run(force=True)
            self.assertFalse(r.flaky)
        finally: ep.stop()
    def test_stable_vision_not_flaky(self):
        ep = _EP(GOOD).start()
        try:
            r = ps.StableVisionProbe(ep.base_url, "m",
                                     cache=ps.StabilityCache()).run(force=True)
            self.assertTrue(r.has_vision); self.assertFalse(r.flaky)
        finally: ep.stop()

class T04_Consistency(unittest.TestCase):
    def test_no_red_circle_residue_in_code(self):
        import glob
        for f in glob.glob(os.path.join(os.path.dirname(_HERE), "tuan_cli",
                                        "tools", "cua", "*.py")):
            with open(f, encoding="utf-8") as fh: src = fh.read()
            self.assertNotIn("红色圆形", src, f)
            self.assertNotIn("红圆/白底", src, f)
    def test_smoke_docstring_matches_reply(self):
        self.assertIn("蓝色方形", asm.__doc__)
        self.assertEqual(asm.GOOD_REPLY, GOOD)
        self.assertNotIn("红", asm.GOOD_REPLY)
    def test_contract_verify_acp_capabilities(self):
        a, caps = build_agent()
        d = ac.verify(agent=a, caps=caps)
        self.assertTrue(d["checks"]["acp_capabilities"], d)
        self.assertTrue(d["ok"])
    def test_strict_gate(self):
        rep = run_gate("tuan_cli/tools/cua", strict=True)
        self.assertTrue(rep.passed, rep.findings)

if __name__ == "__main__":
    unittest.main()
