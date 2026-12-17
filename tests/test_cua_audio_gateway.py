# -*- coding: utf-8 -*-
"""v25 音频输入网关：真实接线、零图像出口、话未说完短路。"""
import sys, os, io, json, unittest
_HERE = os.path.dirname(os.path.abspath(__file__))
for p in (_HERE, os.path.dirname(_HERE), os.path.join(_HERE,'standalone'),
          os.path.join(os.path.dirname(_HERE),'tuan_cli','tools')):
    sys.path.insert(0, p)

from cua import audio_input_gateway as aig
from cua import adaptive, adaptive_smoke as asm
from cua import api_contract as ac
from cua.backends import build_agent
from cua.audio_token import synth_pcm

def _utterance(duration=0.6):
    """一句真实语音 + 句尾静音：让 VAD 端点判定成立。"""
    return synth_pcm(duration) + b"\x00" * 16000
from cua.perception import Frame
from cua.quality_gate import run_gate

def _seed_frames(a, n=3):
    import numpy as np
    from PIL import Image
    for i in range(n):
        b = io.BytesIO()
        Image.fromarray(np.full((240, 320, 3), 20+i*8,
                               dtype=np.uint8)).save(b, format="PNG")
        a.runtime.ring.push(Frame(b.getvalue(), 320, 240, ts=i*0.1))

class T01_AudioTokens(unittest.TestCase):
    def setUp(self):
        self.a, self.caps = build_agent()
        _seed_frames(self.a)
        self.g = self.a.audio_gateway
    def test_gateway_attached_by_build_agent(self):
        self.assertIsInstance(self.g, aig.AudioInputGateway)
        self.assertIs(aig.attach(self.a), self.g)
    def test_pcm_produces_real_tokens(self):
        r = self.g.feed_pcm(synth_pcm(0.6)).to_dict()
        self.assertTrue(r["ok"])
        self.assertEqual(r["kind"], "pcm")
        self.assertGreaterEqual(r["audio_tokens"], 20)
        self.assertEqual(r["video_tokens"], 3)
        self.assertGreaterEqual(r["aligned_pairs"], 1)
        self.assertEqual(r["unified_tokens"],
                         r["audio_tokens"] + r["video_tokens"])
    def test_unified_payload_has_no_pixels(self):
        self.g.feed_pcm(synth_pcm(0.4))
        p = self.g.last_payload
        s = json.dumps(p)
        self.assertNotIn("image_url", s)
        self.assertNotIn("data:image", s)
        self.assertFalse(self.g.report()["payload_has_image_parts"])
        self.assertIn("audio_tokens", s)
    def test_vad_speech_start_recorded(self):
        r = self.g.feed_pcm(synth_pcm(0.6)).to_dict()
        self.assertIn("speech_start", [e["kind"] for e in r["events"]])
        self.assertGreaterEqual(self.g.stats["speech_start"], 1)
    def test_transcribed_final_reaches_handle(self):
        g = aig.AudioInputGateway(self.a, transcriber=lambda b: "向下滚动")
        r = g.feed_pcm(_utterance()).to_dict()
        finals = [e for e in r["events"] if e["kind"] == "final"]
        self.assertTrue(finals)
        self.assertEqual(finals[0]["handle"]["handle_path"], "shortcut")
    def test_no_transcriber_does_not_invent_intent(self):
        r = self.g.feed_pcm(synth_pcm(0.6)).to_dict()
        self.assertEqual(r.get("handle_path", ""), "")
        self.assertEqual(self.g.stats["handles"], 0)
    def test_report_shape(self):
        self.g.feed_pcm(synth_pcm(0.2))
        r = self.g.report()
        for k in ("name", "stats", "hook_status", "payload_has_image_parts",
                  "vad_events", "recent"):
            self.assertIn(k, r)

class T02_PartialIntent(unittest.TestCase):
    def setUp(self):
        self.a, self.caps = build_agent()
        self.g = self.a.audio_gateway
    def test_partial_shortcut_really_executes(self):
        r = self.g.feed_partial("向下滚动").to_dict()
        self.assertTrue(r["shortcut"])
        self.assertEqual(r["handle_path"], "shortcut")
        self.assertLess(r["latency_ms"], 50.0)   # 不等待语句结束/模型
        self.assertIn("scroll -3", [str(t.get("cmd", ""))
                                    for t in self.a.history[-1].report.trace])
    def test_unknown_partial_does_not_execute(self):
        r = self.g.feed_partial("嗯……我想想")
        self.assertFalse(r.shortcut)
        self.assertEqual(self.a.history, [])
    def test_partial_is_recorded_in_vad(self):
        self.g.feed_partial("向下滚动")
        self.assertIn("partial", [e.kind for e in self.g.vad.events])
    def test_final_uses_formal_handle(self):
        r = self.g.feed_final("向下滚动")
        self.assertEqual(r.handle_path, "shortcut")
        self.assertEqual(self.g.stats["handles"], 1)

class T03_TextOnlyAndHooks(unittest.TestCase):
    def test_text_only_gateway_keeps_image_exits_clean(self):
        a, caps, d = adaptive.build_adaptive(asm._Cfg(""), mode="text_only")
        g = a.audio_gateway
        r = g.feed_partial("向下滚动")
        self.assertTrue(r.shortcut)
        g.feed_pcm(synth_pcm(0.4))
        self.assertTrue(a.hybrid.image_exits().clean)
        self.assertFalse(caps["decision_model_receives_image"])
    def test_hooks_feed_controller(self):
        a, caps = build_agent()
        g = a.audio_gateway
        self.assertFalse(g.hooks.on_pointer(10, 10))
        self.assertTrue(g.hooks.on_pointer(50, 50))
        self.assertTrue(a.controller.state.paused)
        a.controller.resume()
        g.hooks.on_key("esc")
        self.assertFalse(a.controller.state.stopped)
        g.hooks.on_key("esc")
        self.assertEqual(a.controller.state.reason, "double_esc")
    def test_start_hooks_status(self):
        a, caps = build_agent()
        st = a.audio_gateway.start_hooks()
        self.assertIn("backend", st)
        self.assertIn("active", st)
        a.audio_gateway.stop_hooks()
    def test_no_image_parts_after_many_feeds(self):
        a, caps, d = adaptive.build_adaptive(asm._Cfg(""), mode="vision")
        _seed_frames(a)
        for _ in range(3): a.audio_gateway.feed_pcm(synth_pcm(0.2))
        self.assertFalse(a.audio_gateway.report()["payload_has_image_parts"])
        self.assertTrue(a.hybrid.image_exits().clean)

class T04_Regression(unittest.TestCase):
    def test_strict_gate(self):
        rep = run_gate("tuan_cli/tools/cua", strict=True)
        self.assertTrue(rep.passed, rep.findings)
    def test_verify_ok(self):
        a, caps = build_agent()
        self.assertTrue(ac.verify(agent=a, caps=caps)["ok"])

if __name__ == "__main__":
    unittest.main()
