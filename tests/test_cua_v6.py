# -*- coding: utf-8 -*-
"""v6 混合版本：按模型视觉能力自动适配。"""
import sys, os, io, json, time, unittest, subprocess, tempfile
_HERE = os.path.dirname(os.path.abspath(__file__))
for p in (_HERE, os.path.dirname(_HERE), os.path.join(_HERE,'standalone'),
          os.path.join(os.path.dirname(_HERE),'tuan_cli','tools')):
    sys.path.insert(0, p)

import numpy as np
from PIL import Image

from cua import diag
from cua import vision_capability as vc
from cua import adaptive
from cua import adaptive_smoke as asm
from cua.backends import build_agent
from cua.mcp_server import MCPServer, TOOLS, EXTRA_TOOLS
from cua.acp_bridge import ACPBridge
from cua.api_contract import verify, snapshot, CAPABILITY_KEYS
from cua.quality_gate import run_gate

class T01_CalibrationImage(unittest.TestCase):
    def test_real_png(self):
        im = vc.make_calibration_image()
        self.assertGreater(len(im.png), 500)
        self.assertTrue(im.png.startswith(b"\x89PNG"))
        self.assertTrue(im.to_data_url().startswith("data:image/png;base64,"))
    def test_white_background_blue_square(self):
        """真实像素校验：白底 + 一个蓝色方形，越简单越好。"""
        im = vc.make_calibration_image()
        arr = np.asarray(Image.open(io.BytesIO(im.png)).convert("RGB"))
        self.assertEqual(arr.shape, (240, 320, 3))
        # 四角必须是纯白
        for y, x in ((0,0),(0,319),(239,0),(239,319)):
            self.assertEqual(tuple(arr[y,x]), (255,255,255))
        # 中心必须是蓝（B 通道大、R 通道小）
        self.assertGreater(int(arr[120,160,2]), 180)
        self.assertLess(int(arr[120,160,0]), 80)
        # 方形边界应是直角：左上角内一点为蓝，外一点为白
        self.assertLess(int(arr[65,105,0]), 80)
        self.assertEqual(tuple(arr[55,95]), (255,255,255))
        # 白色像素占绝大多数（极简）
        white = np.all(arr == 255, axis=2).mean()
        self.assertGreater(white, 0.78)
    def test_describe(self):
        self.assertIn("蓝色方形", vc.make_calibration_image().describe())

class T02_Judge(unittest.TestCase):
    def test_all_features_zh(self):
        m, mi, c = vc.judge("纯白色背景上有一个蓝色的方形。")
        self.assertEqual(m, list(vc.REQUIRED_FEATURES)); self.assertEqual(mi, []); self.assertEqual(c, [])
    def test_all_features_en(self):
        m, mi, c = vc.judge("A blue square on a white background.")
        self.assertEqual(mi, []); self.assertEqual(c, [])
    def test_incomplete_fails(self):
        for t in ("蓝色方形", "一个蓝色的方块", "这是白色背景"):
            m, mi, c = vc.judge(t)
            self.assertTrue(mi or c, t)
    def test_contradiction_fails_even_if_features_present(self):
        m, mi, c = vc.judge("白色背景上蓝色方形，其实是圆形")
        self.assertEqual(mi, []); self.assertIn("not_square", c)
    def test_no_image_fails(self):
        m, mi, c = vc.judge("我看不到图片，无法描述")
        self.assertIn("no_image", c); self.assertEqual(len(mi), 3)
    def test_empty_fails(self):
        m, mi, c = vc.judge("")
        self.assertEqual(len(mi), 3)

class T03_Probe(unittest.TestCase):
    def setUp(self):
        vc.CACHE.clear()
        self.good = asm._Endpoint(asm.GOOD_REPLY).start()
        self.bad = asm._Endpoint(asm.BAD_REPLY).start()
    def tearDown(self):
        self.good.stop(); self.bad.stop()
    def _probe(self, ep):
        return vc.VisionCapabilityProbe(ep.base_url, "m", timeout=5.0,
                                        cache=vc._ProbeCache(0.0))
    def test_vision_model_passes(self):
        r = self._probe(self.good).run(force=True)
        self.assertTrue(r.has_vision); self.assertEqual(r.mode, "vision")
        self.assertEqual(r.matched, list(vc.REQUIRED_FEATURES))
        self.assertEqual(r.reason, "all_features_matched")
        self.assertGreater(r.latency_ms, 0)
    def test_text_only_model_fails(self):
        r = self._probe(self.bad).run(force=True)
        self.assertFalse(r.has_vision); self.assertEqual(r.mode, "text_only")
        self.assertTrue(r.contradictions)
    def test_server_received_image(self):
        self._probe(self.good).run(force=True)
        b = self.good.httpd.requests[0]
        content = b["messages"][0]["content"]
        self.assertTrue(any(c.get("type") == "image_url" and
                            c["image_url"]["url"].startswith("data:image/png;base64,")
                            for c in content))
    def test_fail_closed_no_endpoint(self):
        r = vc.VisionCapabilityProbe("", "m").run()
        self.assertFalse(r.has_vision); self.assertEqual(r.reason, "no_endpoint_configured")
    def test_fail_closed_bad_port(self):
        r = vc.VisionCapabilityProbe("http://127.0.0.1:1/v1", "m", timeout=1.0,
                                     cache=vc._ProbeCache(0.0)).run()
        self.assertFalse(r.has_vision)
        self.assertIn("request_failed", r.reason)
    def test_cache_and_force(self):
        p = vc.VisionCapabilityProbe(self.good.base_url, "m", timeout=5.0,
                                     cache=vc.CACHE)
        r1 = p.run(); r2 = p.run(); r3 = p.run(force=True)
        self.assertFalse(r1.cached); self.assertTrue(r2.cached); self.assertFalse(r3.cached)
        self.assertEqual(p.stats["cache_hits"], 1)
    def test_stats(self):
        p = self._probe(self.good); p.run(force=True)
        self.assertEqual(p.stats["calls"], 1); self.assertEqual(p.stats["vision"], 1)
    def test_to_dict(self):
        d = self._probe(self.good).run(force=True).to_dict()
        for k in ("probed","has_vision","mode","matched","missing","contradictions",
                  "reply","latency_ms","reason","endpoint","model","cached","calibration"):
            self.assertIn(k, d)

class T04_Decide(unittest.TestCase):
    def setUp(self): vc.CACHE.clear()
    def _cfg(self, **kw):
        c = asm._Cfg(kw.pop("base", "http://127.0.0.1:1/v1"))
        for k,v in kw.items(): setattr(c,k,v)
        return c
    def test_forced_vision(self):
        d = adaptive.decide(self._cfg(), requested="vision")
        self.assertEqual(d.mode, "vision"); self.assertTrue(d.capabilities["decision_model_receives_image"])
        self.assertEqual(d.capabilities["coordinate_source"], "model_vision")
        self.assertFalse(d.probe.probed)
    def test_forced_text_only(self):
        d = adaptive.decide(self._cfg(), requested="text_only")
        self.assertEqual(d.mode, "text_only"); self.assertFalse(d.capabilities["decision_model_receives_image"])
        self.assertEqual(d.capabilities["structured_observation_source"], "ax_dom_ocr_text")
    def test_probe_disabled(self):
        d = adaptive.decide(self._cfg(vision_probe_enabled=False))
        self.assertEqual(d.mode, "text_only"); self.assertEqual(d.probe.reason, "probe_disabled")
    def test_no_endpoint_fail_closed(self):
        d = adaptive.decide(self._cfg(base="", vision_probe_timeout=1.0))
        self.assertEqual(d.mode, "text_only")
    def test_cap_fields(self):
        d = adaptive.decide(self._cfg(), requested="text_only")
        for k in ("adaptive_mode","vision_capability_probe","vision_probe_passed",
                  "harness_vision_provider","decision_model_receives_image",
                  "coordinate_source","structured_observation_source"):
            self.assertIn(k, d.capabilities)
    def test_apply_changes_agent(self):
        a, caps = build_agent()
        d = adaptive.decide(self._cfg(), requested="text_only")
        adaptive.apply(a, caps, d)
        self.assertTrue(a.text_only_enforced)
        self.assertIsNone(a.runtime.vision.backend)
        self.assertIsInstance(a.video_pipeline, adaptive.TextOnlyVideoGuard)
        self.assertFalse(adaptive.allows_image_to_model(a))
        self.assertEqual(caps["adaptive_mode"], "text_only")
    def test_apply_vision_restores(self):
        a, caps = build_agent()
        adaptive.apply(a, caps, adaptive.decide(self._cfg(), requested="text_only"))
        adaptive.apply(a, caps, adaptive.decide(self._cfg(), requested="vision"))
        self.assertFalse(a.text_only_enforced)
        self.assertTrue(adaptive.allows_image_to_model(a))
        self.assertNotIsInstance(a.video_pipeline, adaptive.TextOnlyVideoGuard)
    def test_guard_discards_frames(self):
        a, caps = build_agent()
        adaptive.apply(a, caps, adaptive.decide(self._cfg(), requested="text_only"))
        r = a.video_pipeline.run([1,2,3])
        self.assertTrue(r["blocked"]); self.assertEqual(r["frames_discarded"], 3)
        self.assertEqual(a.video_pipeline.stats["blocked"], 1)
    def test_build_adaptive_forced(self):
        a, caps, d = adaptive.build_adaptive(self._cfg(), mode="text_only")
        self.assertEqual(d.mode, "text_only"); self.assertTrue(a.text_only_enforced)
        self.assertEqual(caps["adaptive_mode"], "text_only")

class T05_AdaptiveSmoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = asm.run_all()
        with open(os.path.join(_HERE, "cua_adaptive_smoke_result.json"), "w") as f:
            json.dump(cls.r, f, ensure_ascii=False, indent=2)
    def test_routes_differ(self):
        self.assertTrue(self.r["routes_differ"], self.r["agents"])
    def test_two_real_endpoints(self):
        self.assertEqual(len(self.r["endpoints"]), 2)
        self.assertTrue(all(v.startswith("http://127.0.0.1:") for v in self.r["endpoints"].values()))
    def test_vision_agent(self):
        v = self.r["agents"]["vision_model"]
        self.assertEqual(v["mode"], "vision")
        self.assertTrue(v["decision_model_receives_image"])
        self.assertFalse(v["text_only_enforced"]); self.assertFalse(v["video_guard"])
        self.assertFalse(v["vision_backend_none"])
        self.assertFalse(v["video"]["blocked"])
        self.assertEqual(v["probe"]["matched"], list(vc.REQUIRED_FEATURES))
    def test_text_only_agent(self):
        t = self.r["agents"]["text_only_model"]
        self.assertEqual(t["mode"], "text_only")
        self.assertFalse(t["decision_model_receives_image"])
        self.assertTrue(t["text_only_enforced"]); self.assertTrue(t["video_guard"])
        self.assertTrue(t["vision_backend_none"])
        self.assertTrue(t["video"]["blocked"])
        self.assertFalse(t["allows_image_to_model"])
        self.assertEqual(t["coordinate_source"], "structured_tree")
    def test_probe_sent_calibration_image(self):
        for k in ("vision_model", "text_only_model"):
            self.assertGreaterEqual(self.r["agents"][k]["server_image_requests"], 1)
    def test_calibration_described(self):
        self.assertIn("蓝色方形", self.r["calibration"])

class T06_ContractAndProtocols(unittest.TestCase):
    def test_snapshot(self):
        s = snapshot()
        self.assertGreaterEqual(len(s["mcp_tools"]), 23)
        self.assertIn("cua_vision_probe", s["mcp_tools"])
        self.assertIn("--adaptive", s["cli_flags"])
        self.assertIn("vision/probe", s["acp_methods"])
        self.assertIn("decision_model_receives_image", s["capability_keys"])
    def test_verify_ok(self):
        a, c = build_agent()
        self.assertTrue(verify(agent=a, caps=c)["ok"])
    def test_verify_adaptive_caps(self):
        a, c, d = adaptive.build_adaptive(asm._Cfg("http://127.0.0.1:1/v1"),
                                          mode="text_only")
        self.assertTrue(verify(agent=a, caps=c)["ok"])
    def test_mcp_tools(self):
        a, c = build_agent(); s = MCPServer(a, io.StringIO(''), io.StringIO(''))
        def call(n, args=None):
            r = s.handle_request({"id":1,"method":"tools/call",
                                  "params":{"name":n,"arguments":args or {}}})
            self.assertIn("result", r, n)
            return json.loads(r["result"]["content"][0]["text"])
        self.assertIn("mode", call("cua_vision_probe"))
        self.assertEqual(call("cua_adaptive", {"mode":"text_only"})["wiring"]["mode"], "text_only")
        self.assertTrue(call("cua_adaptive_smoke")["routes_differ"])
    def test_acp(self):
        a = build_agent()[0]; b = ACPBridge(a)
        cap = b.handle({"id":1,"method":"initialize"})["result"]["agentCapabilities"]
        self.assertTrue(cap["visionProbe"]); self.assertTrue(cap["adaptive"])
        for m, p in (("vision/probe",{}), ("adaptive/build",{"mode":"text_only"}),
                     ("adaptive/smoke",{})):
            self.assertIn("result", b.handle({"id":2,"method":m,"params":p}), m)
    def _cli(self, args):
        return subprocess.run([sys.executable,"-m","cua.cli",*args],
                              capture_output=True,text=True,cwd=_HERE,
                              env={**os.environ,"PYTHONPATH":os.pathsep.join(sys.path)})
    def test_cli_vision_probe(self):
        r = self._cli(["--vision-probe"]); self.assertEqual(r.returncode,0,r.stderr)
        self.assertIn("mode", json.loads(r.stdout))
    def test_cli_adaptive(self):
        r = self._cli(["--adaptive","text_only"]); self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual(json.loads(r.stdout)["mode"],"text_only")
    def test_cli_adaptive_smoke(self):
        r = self._cli(["--adaptive-smoke"]); self.assertEqual(r.returncode,0,r.stderr)
        self.assertTrue(json.loads(r.stdout)["routes_differ"])
    def test_cli_all_flags(self):
        for f in ("--caps","--contract","--eval","--video-tokens","--diag",
                  "--provider-smoke","--packaging"):
            self.assertEqual(self._cli([f]).returncode, 0, f)

class T07_GateAndDiag(unittest.TestCase):
    def test_strict_gate(self):
        import cua
        r = run_gate(os.path.dirname(cua.__file__), strict=True)
        self.assertTrue(r.passed, r.findings[:5])
        self.assertGreaterEqual(r.files, 43)
    def test_diag_on_fail(self):
        diag.clear()
        vc.VisionCapabilityProbe("http://127.0.0.1:1/v1","m",timeout=1.0,
                                 cache=vc._ProbeCache(0.0)).run()
        self.assertGreaterEqual(diag.count(), 1)
        diag.clear()

if __name__ == "__main__":
    unittest.main(verbosity=2)
