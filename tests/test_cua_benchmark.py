# -*- coding: utf-8 -*-
"""v27 契约 1.11、三入口协议与对标基准诚实口径。"""
import sys, os, io, json, unittest, subprocess
_HERE = os.path.dirname(os.path.abspath(__file__))
for p in (_HERE, os.path.dirname(_HERE), os.path.join(_HERE,'standalone'),
          os.path.join(os.path.dirname(_HERE),'tuan_cli','tools')):
    sys.path.insert(0, p)

from cua import api_contract as ac
from cua import skydive_benchmark as sb, voice_preemption_drill as vpd
from cua.backends import build_agent
from cua.mcp_server import MCPServer
from cua.acp_bridge import ACPBridge
from cua.quality_gate import run_gate

class T01_Contract(unittest.TestCase):
    def test_version_and_counts(self):
        s = ac.snapshot()
        self.assertTrue(s["version"].startswith("cua-api-1."))
        self.assertGreaterEqual(len(s["mcp_tools"]), 37)
        self.assertGreaterEqual(len(s["acp_methods"]), 30)
        self.assertGreaterEqual(len(s["cli_flags"]), 35)
        self.assertGreaterEqual(len(s["capability_keys"]), 49)
    def test_new_entries(self):
        s = ac.snapshot()
        for k, v in (("mcp_tools", "cua_audio_gateway"),
                     ("mcp_tools", "cua_voice_drill"),
                     ("mcp_tools", "cua_skydive_benchmark"),
                     ("acp_methods", "audio/gateway"),
                     ("acp_methods", "voice/drill"),
                     ("acp_methods", "benchmark/skydive"),
                     ("cli_flags", "--audio-gateway"),
                     ("cli_flags", "--voice-drill"),
                     ("cli_flags", "--skydive-benchmark"),
                     ("capability_keys", "audio_input_gateway"),
                     ("capability_keys", "streaming_preemption"),
                     ("capability_keys", "skydive_benchmark")):
            self.assertIn(v, s[k])
    def test_history_ok(self):
        h = ac.verify_history()
        self.assertTrue(h["ok"], h["results"])
        self.assertEqual(ac.COMPATIBILITY_BASELINES["cua-api-1.11"],
                         {"mcp_tools": 37, "acp_methods": 30,
                          "cli_flags": 35, "capability_keys": 49})
    def test_verify_ok(self):
        a, caps = build_agent()
        self.assertTrue(ac.verify(agent=a, caps=caps)["ok"])

class T02_Benchmark(unittest.TestCase):
    def test_all_dimensions(self):
        r = sb.SkydiveBenchmark(iterations=6).run().to_dict()
        self.assertEqual(len(r["dimensions"]), 5)
        self.assertEqual(len(r["notes"]), 6)
        self.assertTrue(r["verdict"])
        self.assertNotIn("benchmark_failed", " ".join(r["notes"]))
        for d in r["dimensions"].values():
            self.assertGreaterEqual(d["n"], 5)
            self.assertGreaterEqual(d["p95"], d["p50"])
    def test_reference_and_caveats(self):
        r = sb.SkydiveBenchmark(iterations=6).run().to_dict()
        self.assertEqual(r["reference"]["skydive_fast_first_click_ms"], 502.0)
        self.assertEqual(r["reference"]["skydive_fast_grid_clicks_per_min"], 322.0)
        # 口径不对等：所有对照项都明确标注不可直接排名
        self.assertTrue(all(c["comparable"] is False for c in r["comparisons"]))
        self.assertTrue(any("dry-run" in n for n in r["notes"]))
        self.assertTrue(any("不构成" in n or "不可直接排名" in n for n in r["notes"]))
    def test_capabilities_honest(self):
        c = sb.SkydiveBenchmark(iterations=6).run().to_dict()["capabilities"]
        self.assertFalse(c["model_native_video"])
        self.assertFalse(c["model_native_audio"])
        self.assertFalse(c["internal_activation_access"])
        self.assertTrue(c["offline_local_provider"])
        self.assertTrue(c["full_action_audit"])
    def test_throughput_and_json(self):
        r = sb.SkydiveBenchmark(iterations=6).run().to_dict()
        self.assertGreater(r["throughput_actions_per_min"], 0)
        self.assertTrue(json.dumps(r))
    def test_report_shape(self):
        r = sb.SkydiveBenchmark(iterations=6).run()
        self.assertIsInstance(r, sb.BenchmarkReport)

class T03_Protocols(unittest.TestCase):
    def test_mcp_tools(self):
        a, _ = build_agent()
        srv = MCPServer(a, io.StringIO(""), io.StringIO(""))
        self.assertIn("name", srv._call_tool("cua_audio_gateway", {}))
        self.assertTrue(srv._call_tool("cua_voice_drill", {})["all_ok"])
        self.assertTrue(srv._call_tool("cua_skydive_benchmark",
                                      {"iterations": 5})["verdict"])
    def test_acp_methods(self):
        a, _ = build_agent()
        b = ACPBridge(a)
        self.assertIn("name", b.handle({"id": 1, "method": "audio/gateway"})["result"])
        self.assertTrue(b.handle({"id": 2, "method": "voice/drill"})["result"]["all_ok"])
        self.assertTrue(b.handle({"id": 3, "method": "benchmark/skydive",
                                  "params": {"iterations": 5}})["result"]["verdict"])
    def test_cli_flags(self):
        env = dict(os.environ, PYTHONPATH=".:tuan_cli/tools")
        cwd = os.path.dirname(_HERE)
        for args, key in ((["--audio-gateway"], "name"),
                          (["--voice-drill"], "all_ok")):
            out = subprocess.run([sys.executable, "-m", "cua.cli", *args],
                                 capture_output=True, text=True, env=env, cwd=cwd)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertIn(key, json.loads(out.stdout))

class T04_Delivery(unittest.TestCase):
    def test_ci_15_steps(self):
        p = os.path.join(os.path.dirname(_HERE), "scripts", "cua_ci.sh")
        with open(p, encoding="utf-8") as f: s = f.read()
        import re as _re
        self.assertIn("CUA_CI_OK", s)
        self.assertTrue(_re.search(r'echo "\[1/\d+\]', s))
        self.assertIn("--voice-drill", s)
        self.assertIn("--skydive-benchmark", s)
        self.assertIn("ensure_display", s)
        self.assertIn("CUA_CI_OK", s)
    def test_drill_reproducible(self):
        self.assertTrue(vpd.VoicePreemptionDrill().run().to_dict()["all_ok"])
    def test_strict_gate(self):
        rep = run_gate("tuan_cli/tools/cua", strict=True)
        self.assertTrue(rep.passed, rep.findings)

if __name__ == "__main__":
    unittest.main()
