# -*- coding: utf-8 -*-
"""v14 运行时热切换与迁移缺陷回归。"""
import sys, os, io, json, time, unittest, subprocess, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
_HERE = os.path.dirname(os.path.abspath(__file__))
for p in (_HERE, os.path.dirname(_HERE), os.path.join(_HERE,'standalone'),
          os.path.join(os.path.dirname(_HERE),'tuan_cli','tools')):
    sys.path.insert(0, p)

from cua import adaptive, adaptive_smoke as asm
from cua import model_switch as ms
from cua import probe_stability as ps, vision_capability as vc
from cua import api_contract as ac
from cua.backends import build_agent
from cua.mcp_server import MCPServer
from cua.acp_bridge import ACPBridge
from cua.quality_gate import run_gate

GOOD = "这是纯白色背景上的一个蓝色方形。"
NO_IMG = "我看不到图片，只能处理文字，无法描述图像内容。"

class _Handler(BaseHTTPRequestHandler):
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
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.httpd.replies = list(replies) or [GOOD]; self.httpd.requests = []
        self.t = threading.Thread(target=self.httpd.serve_forever, daemon=True)
    @property
    def base_url(self): return f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"
    @property
    def calls(self): return len(self.httpd.requests)
    def start(self): self.t.start(); return self
    def stop(self): self.httpd.shutdown(); self.httpd.server_close(); self.t.join(timeout=2)

def _items():
    return [{"name": "保存", "box": {"x": 100, "y": 30, "w": 40, "h": 20}},
            {"name": "TreeTarget", "center": [550, 320]}]

def _cfg(base="http://127.0.0.1:1/v1"):
    c = asm._Cfg(base)
    c.vision_model = "probe-vision"
    c.vision_probe_rounds = 2
    c.vision_probe_timeout = 5.0
    return c

class T01_MigrationDefects(unittest.TestCase):
    def setUp(self): ps.CACHE.clear(); vc.CACHE.clear()
    def _agent(self):
        cfg = _cfg()
        a, caps = build_agent(config=cfg, ax_provider=lambda: _items())
        a.adaptive_config = cfg
        return a, caps, cfg
    def test_ax_provider_layer_fixed(self):
        a, caps, _ = self._agent()
        adaptive.apply(a, caps, adaptive.decide(_cfg(), requested="text_only"))
        self.assertEqual(caps["text_observation_nodes"], 2)
        self.assertIn("[1] 保存", a.text_locator.render())
        self.assertEqual(a.text_locator.click_command("#2").args, {"x": 550, "y": 320})
    def test_vision_backend_restored_on_migration(self):
        a, caps, cfg = self._agent()
        self.assertTrue(a.runtime.vision.backend)
        adaptive.apply(a, caps, adaptive.decide(cfg, requested="text_only"))
        self.assertIsNone(a.runtime.vision.backend)
        self.assertIsNotNone(a._stashed_vision_backend)
        adaptive.apply(a, caps, adaptive.decide(cfg, requested="vision"))
        self.assertTrue(a.runtime.vision.backend)
        self.assertNotIsInstance(a.video_pipeline, adaptive.TextOnlyVideoGuard)
        self.assertTrue(caps["decision_model_receives_image"])
    def test_caps_reset_on_vision(self):
        a, caps, cfg = self._agent()
        adaptive.apply(a, caps, adaptive.decide(cfg, requested="text_only"))
        self.assertTrue(caps["text_observation_numbering"])
        adaptive.apply(a, caps, adaptive.decide(cfg, requested="vision"))
        self.assertFalse(caps["text_observation_numbering"])
        self.assertEqual(caps["text_observation_nodes"], 0)
    def test_audit_history_survives_reapply(self):
        a, caps, cfg = self._agent()
        adaptive.apply(a, caps, adaptive.decide(cfg, requested="text_only"))
        a.hybrid._event("pre_switch", reason="x")
        n = len(a.hybrid.events)
        adaptive.apply(a, caps, adaptive.decide(cfg, requested="vision"))
        self.assertGreaterEqual(len(a.hybrid.events), n)
        self.assertIn("pre_switch", [e["kind"] for e in a.hybrid.events])
        self.assertEqual(a.hybrid._seq, max(e["seq"] for e in a.hybrid.events))

class T02_Switch(unittest.TestCase):
    def setUp(self): ps.CACHE.clear(); vc.CACHE.clear()
    def _build(self, ep, model="m-initial"):
        cfg = _cfg(ep.base_url); cfg.model = model; cfg.api_key = ""
        cfg.vision_base_url = ep.base_url
        a, caps, d = adaptive.build_adaptive(cfg, ax_provider=lambda: _items())
        return a, caps, cfg, d
    def test_switch_vision_to_text_only(self):
        good, bad = _EP(GOOD).start(), _EP(NO_IMG).start()
        try:
            a, caps, cfg, d = self._build(good)
            self.assertEqual(d.mode, "vision")
            good_calls = good.calls
            r = ms.switch(a, caps, cfg, model="text-model", base_url=bad.base_url)
            self.assertTrue(r.ok); self.assertEqual(r.before, "vision")
            self.assertEqual(r.after, "text_only")
            self.assertEqual(r.model_after, "text-model")
            self.assertFalse(caps["decision_model_receives_image"])
            self.assertTrue(r.wiring["text_only_enforced"])
            self.assertTrue(r.wiring["video_guard"])
            self.assertFalse(r.wiring["vision_backend"])
            self.assertEqual(r.wiring["text_locator_nodes"], 2)
            self.assertEqual(r.wiring["hybrid_mode"], "text_only")
            self.assertTrue(r.image_exits["clean"])
            self.assertEqual(bad.calls, 1)  # 首轮即失败，不再多探
            self.assertEqual(good.calls, good_calls)  # 旧端点不再被探测
        finally: good.stop(); bad.stop()
    def test_switch_back_restores_vision(self):
        good, bad = _EP(GOOD).start(), _EP(NO_IMG).start()
        try:
            a, caps, cfg, d = self._build(good)
            ms.switch(a, caps, cfg, model="text-model", base_url=bad.base_url)
            r2 = ms.switch(a, caps, cfg, model="vision-model", base_url=good.base_url)
            self.assertTrue(r2.ok); self.assertEqual(r2.before, "text_only")
            self.assertEqual(r2.after, "vision")
            self.assertTrue(caps["decision_model_receives_image"])
            self.assertFalse(r2.wiring["video_guard"])
            self.assertTrue(r2.wiring["vision_backend"])
            self.assertEqual(r2.wiring["text_locator_nodes"], 0)
            self.assertTrue(a.runtime.vision.backend)
        finally: good.stop(); bad.stop()
    def test_cache_cleared_on_switch(self):
        good, bad = _EP(GOOD).start(), _EP(NO_IMG).start()
        try:
            a, caps, cfg, d = self._build(good)
            self.assertGreater(len(ps.CACHE), 0)
            ms.switch(a, caps, cfg, model="other", base_url=bad.base_url)
            self.assertEqual(len(vc.CACHE), 0)
            self.assertEqual(len(ps.CACHE), 1)  # 只留新 key 的失败结论
        finally: good.stop(); bad.stop()
    def test_audit_event_and_timeline(self):
        good, bad = _EP(GOOD).start(), _EP(NO_IMG).start()
        try:
            a, caps, cfg, d = self._build(good)
            a.hybrid._event("pre", reason="x")
            r = ms.switch(a, caps, cfg, model="text-model", base_url=bad.base_url)
            kinds = [e["kind"] for e in a.hybrid.events]
            self.assertIn("pre", kinds); self.assertIn("model_switch", kinds)
            self.assertGreater(r.audit_events, 1)
            rows = a.hybrid_audit.query(kind="model_switch")
            self.assertEqual(rows[-1]["detail"]["from_mode"], "vision")
            self.assertEqual(rows[-1]["detail"]["to_mode"], "text_only")
        finally: good.stop(); bad.stop()
    def test_switch_explicit_override(self):
        good = _EP(GOOD).start()
        try:
            a, caps, cfg, d = self._build(good)
            r = ms.switch(a, caps, cfg, model="m2", mode="text_only")
            self.assertEqual(r.after, "text_only")
            self.assertEqual(r.stability, {})  # 显式覆盖不做稳定性探测
        finally: good.stop()
    def test_no_endpoint_fail_closed(self):
        good = _EP(GOOD).start()
        try:
            a, caps, cfg, d = self._build(good)
            r = ms.switch(a, caps, cfg, model="m2", base_url="http://127.0.0.1:1/v1")
            self.assertTrue(r.ok); self.assertEqual(r.after, "text_only")
            self.assertIn(r.stability.get("degrade_reason"),
                          ("no_endpoint", "request_failed"))
        finally: good.stop()
    def test_to_dict_shape(self):
        good = _EP(GOOD).start()
        try:
            a, caps, cfg, d = self._build(good)
            r = ms.switch(a, caps, cfg, model="m2").to_dict()
            for k in ("ok", "before", "after", "model_before", "model_after",
                      "reason", "probe", "stability", "capabilities", "wiring",
                      "image_exits", "audit_events", "latency_ms"):
                self.assertIn(k, r)
        finally: good.stop()

class T03_Protocols(unittest.TestCase):
    def test_contract_entries(self):
        s = ac.snapshot()
        self.assertTrue(s["version"].startswith("cua-api-1."))
        for k, v in (("mcp_tools", "cua_adaptive_switch"),
                     ("acp_methods", "adaptive/switch"),
                     ("cli_flags", "--adaptive-switch")):
            self.assertIn(v, s[k])
    def test_history_ok(self):
        self.assertTrue(ac.verify_history()["ok"])
        self.assertEqual(ac.COMPATIBILITY_BASELINES["cua-api-1.6"],
                         {"mcp_tools": 27, "acp_methods": 20,
                          "cli_flags": 25, "capability_keys": 39})
    def test_mcp_tool(self):
        a, _ = build_agent()
        r = MCPServer(a, io.StringIO(""), io.StringIO(""))._call_tool(
            "cua_adaptive_switch", {"model": "m", "mode": "text_only"})
        self.assertTrue(r["ok"]); self.assertEqual(r["after"], "text_only")
    def test_acp_method(self):
        a, _ = build_agent()
        r = ACPBridge(a).handle({"id": 1, "method": "adaptive/switch",
                                 "params": {"model": "m", "mode": "text_only"}})
        self.assertEqual(r["result"]["after"], "text_only")
    def test_cli_flag(self):
        env = dict(os.environ, PYTHONPATH=".:tuan_cli/tools")
        out = subprocess.run([sys.executable, "-m", "cua.cli",
                              "--adaptive-switch", "cli-model", "--base-url",
                              "http://127.0.0.1:1/v1"],
                             capture_output=True, text=True, env=env,
                             cwd=os.path.dirname(_HERE))
        self.assertEqual(out.returncode, 0, out.stderr)
        d = json.loads(out.stdout)
        self.assertEqual(d["switch"]["model_after"], "cli-model")
        self.assertEqual(d["switch"]["after"], "text_only")
    def test_verify_ok(self):
        a, caps = build_agent()
        self.assertTrue(ac.verify(agent=a, caps=caps)["ok"])
    def test_strict_gate(self):
        rep = run_gate("tuan_cli/tools/cua", strict=True)
        self.assertTrue(rep.passed, rep.findings)

if __name__ == "__main__":
    unittest.main()
