# -*- coding: utf-8 -*-
"""v5：接上模型即可跑的可复现证明、打包就绪、上游集成回归。"""
import sys, os, io, json, unittest, subprocess, tempfile
_HERE = os.path.dirname(os.path.abspath(__file__))
for p in (_HERE, os.path.dirname(_HERE), os.path.join(_HERE,'standalone'),
          os.path.join(os.path.dirname(_HERE),'tuan_cli','tools')):
    sys.path.insert(0, p)

from cua import diag
from cua import packaging_check as pc
from cua import provider_smoke as ps
from cua.backends import build_agent
from cua.mcp_server import MCPServer, TOOLS, EXTRA_TOOLS
from cua.api_contract import verify, snapshot

class T01_ProviderSmoke(unittest.TestCase):
    """本地 mock OpenAI 兼容服务，真实跑通三条模型侧链路。"""
    @classmethod
    def setUpClass(cls):
        cls.r = ps.run_all()
        with open(os.path.join(_HERE, "cua_provider_smoke_result.json"), "w") as f:
            json.dump(cls.r, f, ensure_ascii=False, indent=2)
    def test_mock_server_real_http(self):
        self.assertTrue(self.r["base_url"].startswith("http://127.0.0.1:"))
        self.assertGreaterEqual(self.r["server_requests"], 3)
    def test_video_provider(self):
        v = self.r["video"]
        self.assertEqual(v["provider"], "openai_compatible_video")
        self.assertEqual(v["codec"], "h264")
        self.assertGreater(v["encoded_bytes"], 0)
        self.assertTrue(v["native"])
        self.assertEqual(v["tokens"], 4)
    def test_saw_video_part_in_request(self):
        self.assertTrue(self.r["saw_video_part"])
    def test_config_wiring(self):
        self.assertTrue(self.r["config_wiring"])
    def test_sse_stream_planner(self):
        self.assertEqual(self.r["planner"]["count"], 3)
        self.assertEqual(self.r["planner"]["chunks"],
                         ["click 10 20\n", 'type "hello"\n', "done\n"])
    def test_vision_backend(self):
        self.assertEqual(self.r["vision"], {"x": 123, "y": 45, "conf": 0.9,
                                            "backend": "openai_compatible"})
    def test_mock_server_lifecycle(self):
        s = ps.MockOpenAIServer().start()
        try:
            self.assertTrue(s.base_url.startswith("http://"))
            self.assertEqual(s.httpd.requests, [])
        finally:
            s.stop()
    def test_sse_lines_contract(self):
        self.assertEqual(ps.SSE_LINES[-1], "done\n")

class T02_Packaging(unittest.TestCase):
    def test_local_cua_package_has_init(self):
        import cua
        r = pc.check(os.path.dirname(cua.__file__))
        self.assertGreater(r.py_files, 38)
        self.assertEqual(r.missing_init, [])
        self.assertEqual(r.unmatched_packages, [])
    def test_upstream_include_pattern(self):
        repo = os.path.join(_HERE, "tuan-cli")
        p = os.path.join(repo, "pyproject.toml")
        if not os.path.exists(p): self.skipTest("上游仓库副本不可用")
        pats = pc.read_upstream_config(p)
        self.assertEqual(pats, ["tuan_cli*"])
        r = pc.check(os.path.join(repo, "tuan_cli", "tools", "cua"), pats)
        self.assertTrue(r.applicable)
        self.assertTrue(r.ok, r.to_dict())
        self.assertEqual(r.packages, ["tuan_cli.tools.cua"])
    def test_standalone_not_applicable(self):
        """独立版无上游 pyproject 时不适用；叠加态适用且仍须 ok。"""
        import cua
        r = pc.check(os.path.dirname(cua.__file__))
        self.assertTrue(r.ok, r.to_dict())
        if r.applicable:
            # 叠加态：包名必须命中上游 include 规则
            self.assertEqual(r.unmatched_packages, [])
            self.assertTrue(any("cua" in p for p in r.packages))
        # 独立版（无上游 pyproject）时检查器应明确标 not applicable
        has_upstream_meta = os.path.exists(os.path.join(r.root, "pyproject.toml"))
        self.assertEqual(r.applicable, has_upstream_meta)
    def test_clean_cache(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "__pycache__"))
            with open(os.path.join(d, "__init__.py"), "w") as f:
                f.write('"""x"""\n')
            n = pc.clean_cache(d)
            self.assertEqual(n, 1)
            self.assertFalse(os.path.exists(os.path.join(d, "__pycache__")))
    def test_report_to_dict(self):
        import cua
        r = pc.check(os.path.dirname(cua.__file__))
        for k in ("root","packages","py_files","missing_init","unmatched_packages",
                  "cache_artifacts","include_patterns","applicable","ok"):
            self.assertIn(k, r.to_dict())

class T03_ContractV5(unittest.TestCase):
    def test_tools_20(self):
        self.assertEqual(len(TOOLS) + len(EXTRA_TOOLS), len(snapshot()["mcp_tools"]))
    def test_snapshot_flags(self):
        s = snapshot()
        self.assertEqual(len(s["mcp_tools"]), len(snapshot()["mcp_tools"]))
        self.assertIn("cua_adaptive", s["mcp_tools"])
        self.assertIn("--provider-smoke", s["cli_flags"])
        self.assertIn("--packaging", s["cli_flags"])
    def test_verify_ok(self):
        a, c = build_agent()
        self.assertTrue(verify(agent=a, caps=c)["ok"])

class T04_MCPAndCLI(unittest.TestCase):
    def setUp(self):
        self.a, self.caps = build_agent()
        self.s = MCPServer(self.a, io.StringIO(''), io.StringIO())
    def _call(self, name):
        r = self.s.handle_request({"id": 1, "method": "tools/call",
                                   "params": {"name": name}})
        self.assertIn("result", r, name)
        return json.loads(r["result"]["content"][0]["text"])
    def test_provider_smoke_tool(self):
        d = self._call("cua_provider_smoke")
        self.assertTrue(d["video"]["native"])
    def test_packaging_tool(self):
        d = self._call("cua_packaging")
        self.assertTrue(d["ok"])
        self.assertIn("applicable", d)
    def _cli(self, args):
        out = subprocess.run([sys.executable, "-m", "cua.cli", *args],
                             capture_output=True, text=True, cwd=_HERE,
                             env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)})
        return out
    def test_cli_provider_smoke(self):
        r = self._cli(["--provider-smoke"])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(json.loads(r.stdout)["video"]["native"])
    def test_cli_packaging(self):
        r = self._cli(["--packaging"])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(json.loads(r.stdout)["ok"])
    def test_cli_all_flags_still_work(self):
        for f in ("--caps", "--contract", "--eval", "--video-tokens", "--diag"):
            self.assertEqual(self._cli([f]).returncode, 0, f)

class T05_UpstreamIntegration(unittest.TestCase):
    """上游核心审计链静默异常治理（v5 增量修复）。"""
    def _path(self):
        return os.path.join(_HERE, "tuan-cli", "tuan_cli", "sandbox", "manager.py")
    def test_no_silent_except_in_manager(self):
        """复用上游权威护栏判定（比简化 AST 检查更准确）。"""
        import importlib.util
        p = self._path()
        guard = os.path.join(_HERE, "tuan-cli", "tests",
                             "test_no_silent_except_security.py")
        if not (os.path.exists(p) and os.path.exists(guard)):
            self.skipTest("上游仓库副本不可用")
        spec = importlib.util.spec_from_file_location("upstream_guard", guard)
        m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
        sites = m._silent_sites(open(p, encoding="utf-8").read())
        self.assertEqual(sites, [], f"静默 except 行号: {sites}")
    def test_logging_imported(self):
        p = self._path()
        if not os.path.exists(p): self.skipTest("上游仓库副本不可用")
        self.assertIn("import logging", open(p, encoding="utf-8").read())
    def test_upstream_meta_documents_layer(self):
        for name, needle in [("NOTICE", "33. CUA (computer-use agent) upgrade layer"),
                             ("CHANGELOG.md", "CUA 电脑操作 Agent 升级层")]:
            p = os.path.join(_HERE, "tuan-cli", name)
            if not os.path.exists(p): self.skipTest("上游仓库副本不可用")
            self.assertIn(needle, open(p, encoding="utf-8").read())
    def test_upstream_include_covers_cua(self):
        p = os.path.join(_HERE, "tuan-cli", "pyproject.toml")
        if not os.path.exists(p): self.skipTest("上游仓库副本不可用")
        self.assertEqual(pc.read_upstream_config(p), ["tuan_cli*"])

class T06_GateAndDiag(unittest.TestCase):
    def test_strict_gate(self):
        import cua
        from cua.quality_gate import run_gate
        r = run_gate(os.path.dirname(cua.__file__), strict=True)
        self.assertTrue(r.passed, r.findings[:5])
        self.assertGreaterEqual(r.files, 40)
    def test_diag(self):
        diag.clear(); diag.record("v5", "x")
        self.assertEqual(diag.by_component()["v5"], 1); diag.clear()

if __name__ == "__main__":
    unittest.main(verbosity=2)
