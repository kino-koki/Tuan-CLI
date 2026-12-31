# -*- coding: utf-8 -*-
"""v20 精准缓存失效与多 agent 共存演练。"""
import sys, os, io, json, unittest
_HERE = os.path.dirname(os.path.abspath(__file__))
for p in (_HERE, os.path.dirname(_HERE), os.path.join(_HERE,'standalone'),
          os.path.join(os.path.dirname(_HERE),'tuan_cli','tools')):
    sys.path.insert(0, p)

from cua import cache_coexistence_drill as ccd
from cua import adaptive, adaptive_smoke as asm, model_switch as ms
from cua import probe_stability as ps, vision_capability as vc
from cua import api_contract as ac
from cua.backends import build_agent
from cua.quality_gate import run_gate

class T01_CacheInvalidate(unittest.TestCase):
    def setUp(self): ps.CACHE.clear(); vc.CACHE.clear()
    def test_invalidate_one_key(self):
        ps.CACHE.put(("e", "a"), ps.StableProbeResult(has_vision=True), ps.StabilityState())
        ps.CACHE.put(("e", "b"), ps.StableProbeResult(has_vision=True), ps.StabilityState())
        self.assertEqual(ps.CACHE.invalidate(("e", "a")), 1)
        self.assertEqual(ps.CACHE.keys(), [("e", "b")])
    def test_invalidate_missing_key(self):
        self.assertEqual(ps.CACHE.invalidate(("x", "y")), 0)
    def test_invalidate_none_clears_all(self):
        ps.CACHE.put(("e", "a"), ps.StableProbeResult(), ps.StabilityState())
        ps.CACHE.put(("e", "b"), ps.StableProbeResult(), ps.StabilityState())
        self.assertEqual(ps.CACHE.invalidate(), 2)
        self.assertEqual(len(ps.CACHE), 0)
    def test_vision_cache_invalidate(self):
        vc.CACHE.put(("e", "a"), vc.VisionProbeResult(has_vision=True))
        vc.CACHE.put(("e", "b"), vc.VisionProbeResult(has_vision=True))
        self.assertEqual(vc.CACHE.invalidate(("e", "a")), 1)
        self.assertEqual(vc.CACHE.keys(), [("e", "b")])
    def test_keys_method(self):
        ps.CACHE.put(("e", "a"), ps.StableProbeResult(), ps.StabilityState())
        self.assertEqual(ps.CACHE.keys(), [("e", "a")])

class T02_SwitchPrecision(unittest.TestCase):
    def setUp(self): ps.CACHE.clear(); vc.CACHE.clear()
    def test_switch_reports_keys_not_global_clear(self):
        cfg = asm._Cfg("http://127.0.0.1:1/v1"); cfg.model = "m1"
        a, caps, d = adaptive.build_adaptive(cfg, mode="text_only")
        a.adaptive_config = cfg
        ps.CACHE.put(("http://other/v1", "other"),
                     ps.StableProbeResult(has_vision=True), ps.StabilityState())
        r = ms.switch(a, caps, cfg, model="m2", mode="text_only")
        ci = r.cache_invalidated
        self.assertFalse(ci["global_cleared"])
        self.assertEqual(len(ci["keys"]), 2)
        self.assertIn(["http://127.0.0.1:1/v1", "m2"], ci["keys"])
        self.assertIn(("http://other/v1", "other"), ps.CACHE.keys())
    def test_other_models_have_no_new_calls(self):
        cfg = asm._Cfg("http://127.0.0.1:1/v1"); cfg.model = "m1"
        a, caps, d = adaptive.build_adaptive(cfg, mode="text_only")
        a.adaptive_config = cfg
        ps.CACHE.put(("http://other/v1", "other"),
                     ps.StableProbeResult(has_vision=True), ps.StabilityState())
        before = ps.CACHE.stats["hits"]
        ms.switch(a, caps, cfg, model="m2")
        self.assertEqual(ps.CACHE.stats["hits"], before)
        self.assertGreaterEqual(len(ps.CACHE.keys()), 1)

class T03_Drill(unittest.TestCase):
    def test_all_ok(self):
        r = ccd.CoexistenceDrill().run().to_dict()
        self.assertTrue(r["all_ok"], r["checks"])
        self.assertTrue(all(r["checks"].values()), r["checks"])
    def test_isolation_evidence(self):
        r = ccd.CoexistenceDrill().run().to_dict()
        b = [k for k in r["keys_before"] if k[1] == "beta"][0]
        self.assertIn(b, r["keys_after"])
        old_a = [k for k in r["keys_before"] if k[1] == "alpha"][0]
        self.assertNotIn(old_a, r["keys_after"])
        self.assertTrue(any(k[1] == "alpha2" for k in r["keys_after"]))
        self.assertGreater(r["hits_after"], r["hits_before"])
    def test_endpoint_calls(self):
        r = ccd.CoexistenceDrill().run().to_dict()
        self.assertEqual(r["endpoint_calls"]["A"], 4)
        self.assertEqual(r["endpoint_calls"]["B"], 2)
        self.assertFalse(r["invalidated"]["global_cleared"])
    def test_report_shape(self):
        d = ccd.CoexistenceDrill().run().to_dict()
        for k in ("all_ok", "checks", "keys_before", "keys_after",
                  "invalidated", "endpoint_calls", "hits_before",
                  "hits_after", "elapsed_ms"):
            self.assertIn(k, d)
        self.assertGreater(d["elapsed_ms"], 0)

class T04_Regression(unittest.TestCase):
    def test_strict_gate(self):
        rep = run_gate("tuan_cli/tools/cua", strict=True)
        self.assertTrue(rep.passed, rep.findings)
    def test_verify_ok(self):
        a, caps = build_agent()
        self.assertTrue(ac.verify(agent=a, caps=caps)["ok"])

if __name__ == "__main__":
    unittest.main()
