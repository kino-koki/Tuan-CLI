# -*- coding: utf-8 -*-
"""v2 全量测试：总线/队列/时间线/抢占/帧差/VAD/输入钩子/planner/运行时/策略/账本/配置/评测/门面。"""
import sys, io, os, json, time, unittest, array
import os
_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
sys.path.insert(0, os.path.dirname(_HERE))
sys.path.insert(0, os.path.join(os.path.dirname(_HERE), 'tuan_cli', 'tools'))
sys.path.insert(0, os.path.join(os.path.dirname(_HERE), 'standalone'))
sys.path.insert(0, os.path.join(_HERE, 'standalone'))
import numpy as np
from PIL import Image

from cua.bus import EventBus
from cua.queues import BoundedQueue, QueueSet, DropPolicy
from cua.timeline import Timeline
from cua.override import PreemptionManager, State
from cua.interrupt import InterruptController
from cua.frame_diff import FrameDifferencer
from cua.vad import EnergyVAD
from cua.input_hooks import InputHooks
from cua.planner_providers import (ScriptedPlanner, PlannerRouter, build_prompt,
                                   OpenAICompatibleStreamPlanner, CodexCLIPlanner,
                                   OllamaPlanner)
from cua.runtime import Runtime
from cua.policy import PolicyEngine, Risk, safe_alternative
from cua.ledger import UndoLedger
from cua.safety_gate import SafetyGate
from cua.config import CuaConfig, from_config
from cua.eval_harness import EvalHarness, TASKS
from cua.agent import CuaAgent
from cua.mcp_server import MCPServer
from cua.protocol import parse_line, Command
from cua.perception import Perception, Frame, Observation
from cua.executor import Executor
from cua.vision_fallback import VisionFallback, CallableBackend

def png(v=20, box=None, size=(224, 168)):
    a = np.full((size[1], size[0]), v, dtype=np.uint8)
    if box:
        x1, y1, x2, y2 = box; a[y1:y2, x1:x2] = 220
    b = io.BytesIO(); Image.fromarray(a).convert('RGB').save(b, format='PNG')
    return b.getvalue()

class T01_Bus(unittest.TestCase):
    def test_subscribe_emit(self):
        b = EventBus(); got = []
        b.subscribe("visual", lambda e: got.append(e.kind))
        b.emit("visual", "frame", {"a": 1})
        self.assertEqual(got, ["frame"])

    def test_any_and_unsub(self):
        b = EventBus(); got = []
        un = b.subscribe("action", lambda e: got.append("a"))
        b.subscribe_any(lambda e: got.append("*"))
        b.emit("action", "execute"); un(); b.emit("action", "execute")
        self.assertEqual(got, ["a", "*", "*"])

    def test_seq_epoch_and_key(self):
        b = EventBus(); b.set_epoch(3)
        e1 = b.emit("input", "utterance", {"text": "x"}, key="k1")
        e2 = b.emit("review", "enqueue", key="k2")
        self.assertEqual((e1.seq, e2.seq), (1, 2))
        self.assertEqual(e1.epoch, 3)
        self.assertTrue(b.seen("k1"))

    def test_since_topic_snapshot(self):
        b = EventBus()
        b.emit("visual", "frame"); b.emit("action", "execute"); b.emit("visual", "frame")
        self.assertEqual(len(b.since(0, "visual")), 2)
        self.assertEqual(b.snapshot()["topics"]["action"], 1)

    def test_causal_chain(self):
        b = EventBus()
        a = b.emit("visual", "frame")
        c = b.emit("review", "allow", parent=a.seq)
        d = b.emit("action", "execute", parent=c.seq)
        self.assertEqual([e.kind for e in b.causal_chain(d.seq)], ["frame", "allow", "execute"])

    def test_replay(self):
        b = EventBus(); e = b.emit("audit", "run_complete", key="kk")
        b2 = EventBus(); b2.replay([e])
        self.assertTrue(b2.seen("kk")); self.assertEqual(len(b2.since(0)), 1)

    def test_subscriber_error_isolated(self):
        b = EventBus()
        b.subscribe("visual", lambda e: (_ for _ in ()).throw(RuntimeError("boom")))
        b.emit("visual", "frame")
        self.assertTrue(any(e.kind == "subscriber_error" for e in b.by_topic("audit")))

class T02_Queues(unittest.TestCase):
    def setUp(self):
        self.b = EventBus(); self.q = BoundedQueue("t", self.b, capacity=3)

    def test_idempotency(self):
        self.assertIsNotNone(self.q.push("x", 1, key="a"))
        self.assertIsNone(self.q.push("x", 2, key="a"))
        self.assertEqual(self.q.stats["dedup"], 1)

    def test_drop_oldest(self):
        for i in range(5): self.q.push("x", i)
        self.assertEqual(len(self.q), 3); self.assertEqual(self.q.stats["dropped"], 2)

    def test_reject(self):
        q = BoundedQueue("r", self.b, capacity=2, policy=DropPolicy.REJECT)
        self.assertIsNotNone(q.push("x", 1)); self.assertIsNotNone(q.push("x", 2))
        self.assertIsNone(q.push("x", 3)); self.assertEqual(q.stats["dropped"], 1)

    def test_timeout(self):
        q = BoundedQueue("to", self.b, default_timeout=0.001)
        q.push("x", 1); time.sleep(0.01)
        self.assertIsNone(q.pop()); self.assertEqual(q.stats["expired"], 1)

    def test_epoch_sweep(self):
        q = BoundedQueue("ep", self.b)
        q.push("x", 1, epoch=0)
        self.assertIsNone(q.pop(epoch=1))
        self.assertEqual(q.stats["superseded"], 1)

    def test_cancel_by_key_and_finish(self):
        q = BoundedQueue("c", self.b)
        e = q.push("x", 1); q.finish(e, "ok")
        self.assertEqual(e.state, "done")
        e2 = q.push("y", 2, key="yy")
        self.assertEqual(q.cancel(key="yy"), 1); self.assertEqual(e2.state, "cancelled")

    def test_queueset_epoch_change(self):
        qs = QueueSet(self.b)
        for q in qs.all: q.push("x", 1, epoch=0)
        n = qs.on_epoch_change(1, "override")
        self.assertEqual(n, 4)
        self.assertEqual(qs.snapshot()["action"]["cancelled"], 1)

class T03_Timeline(unittest.TestCase):
    def test_project_spans(self):
        b = EventBus(); t = Timeline(b)
        b.emit("visual", "frame"); b.emit("input", "utterance", {"text": "往下滚"})
        b.emit("action", "execute", {"cmd": "scroll -3"})
        kinds = [s.kind for s in t.project()]
        self.assertIn("visual", kinds); self.assertIn("utterance", kinds); self.assertIn("action", kinds)

    def test_action_context(self):
        b = EventBus(); t = Timeline(b)
        v = b.emit("visual", "frame"); u = b.emit("input", "utterance", {"text": "点确定"})
        r = b.emit("review", "allow", parent=u.seq)
        a = b.emit("action", "execute", parent=r.seq)
        # 把 frame 也接进因果链
        self.assertIn("execute", str([e.kind for e in b.causal_chain(a.seq)]))
        ctx = t.action_context(a.seq)
        self.assertEqual(ctx["utterance"], "点确定")

    def test_visual_during(self):
        b = EventBus(); t = Timeline(b)
        b.emit("visual", "frame"); b.emit("visual", "frame")
        self.assertEqual(len(t.visual_events_during(0, time.monotonic()+1)), 2)

class T04_Override(unittest.TestCase):
    def setUp(self):
        self.b = EventBus(); self.c = InterruptController()
        self.q = QueueSet(self.b); self.m = PreemptionManager(self.b, self.q, self.c)

    def test_states(self):
        self.m.begin_plan(); self.assertEqual(self.m.state, State.PLANNING)
        self.m.begin_execute(); self.assertEqual(self.m.state, State.EXECUTING)
        self.m.done(); self.assertEqual(self.m.state, State.STABLE)

    def test_preempt_cancels_inflight(self):
        self.q.action.push("execute", "x", epoch=0)
        self.m.begin_plan(); self.m.begin_execute()
        d = self.m.preempt("不要买，改成加入购物车")
        self.assertEqual(d["cancelled_inflight"], 1)
        self.assertEqual(self.m.state, State.REPLANNING)
        self.assertFalse(d["sensitive_confirm_inherited"])
        self.assertEqual(self.c.state.reason, "user_override")

    def test_confirm_not_inherited(self):
        self.m.begin_confirm()
        d = self.m.preempt("改主意了")
        self.assertFalse(d["sensitive_confirm_inherited"])
        self.assertEqual(self.m.state, State.REPLANNING)

    def test_screen_stable(self):
        self.assertTrue(self.m.screen_stable())
        self.b.emit("visual", "frame")
        self.assertFalse(self.m.screen_stable())

    def test_valid_epoch(self):
        self.assertTrue(self.m.valid(0))
        self.m.preempt("x"); self.assertFalse(self.m.valid(0)); self.assertTrue(self.m.valid(1))

    def test_stop_resume(self):
        self.m.stop(); self.assertEqual(self.m.state, State.STOPPED)
        self.m.resume(); self.assertEqual(self.m.state, State.IDLE)

    def test_transitions_logged(self):
        self.m.begin_plan(); self.m.begin_execute(); self.m.done()
        self.assertEqual(len(self.m.transitions), 3)

class T05_FrameDiff(unittest.TestCase):
    def setUp(self):
        self.d = FrameDifferencer()

    def test_first_frame_full(self):
        r = self.d.diff(png(20), t=0.0)
        self.assertTrue(r.sampled); self.assertEqual(r.changed_ratio, 1.0)
        self.assertEqual(r.bbox, (0, 0, 224, 168))

    def test_pixel_change_bbox(self):
        self.d.diff(png(20), t=0.0)
        r = self.d.diff(png(20, (60, 40, 120, 80)), t=0.5)
        self.assertEqual(r.bbox, (60, 40, 120, 80))
        self.assertLess(r.changed_ratio, 0.1)
        self.assertGreater(len(r.hotspots), 0)

    def test_sampling_interval(self):
        self.d.diff(png(20), t=0.0)
        r = self.d.diff(png(30), t=0.001)
        self.assertEqual(r.reason, "sampling_interval")

    def test_dynamic_sampling_adjusts(self):
        self.d.diff(png(20), t=0.0)
        i0 = self.d.interval_ms
        self.d.diff(png(20, (0, 0, 220, 160)), t=1.0, force=True)
        self.assertLessEqual(self.d.interval_ms, i0)

    def test_duplicate_window(self):
        box = (60, 40, 120, 80)
        self.d.diff(png(20), t=0.0)
        self.d.diff(png(20, box), t=1.0)        # 变化模式 A 入窗
        self.d.diff(png(20), t=2.0)             # 回到静屏
        r = self.d.diff(png(20, box), t=3.0)    # 同一变化模式重复出现
        self.assertEqual(r.reason, "duplicate_window")
        self.assertEqual(self.d.diff(png(20, box), t=9.0, force=True).reason,
                         "changed")

    def test_crop(self):
        r = self.d.diff(png(20, (60, 40, 120, 80)), t=0.0)
        self.assertGreater(len(self.d.crop_changed(png(20, (60, 40, 120, 80)), r) or b""), 0)

    def test_undecodable(self):
        r = self.d.diff(b"not an image")
        self.assertEqual(r.reason, "undecodable_frame")

    def test_token_stats(self):
        self.d.diff(png(20), t=0.0); self.d.diff(png(20, (0, 0, 30, 30)), t=1.0, force=True)
        self.assertGreater(self.d.stats["tokens_estimated"], 0)

class T06_VAD(unittest.TestCase):
    def test_endpoint(self):
        sr = 16000
        tone = array.array('h', [int(9000*np.sin(2*np.pi*440*i/sr))
                                 for i in range(int(sr*0.3))]).tobytes()
        sil = array.array('h', [0]*(sr//2)).tobytes()
        v = EnergyVAD(transcriber=lambda b: "往下滚")
        evs = v.feed(tone + sil)
        self.assertIn("speech_start", [e.kind for e in evs])
        f = [e for e in evs if e.kind == "final"]
        self.assertEqual(len(f), 1); self.assertEqual(f[0].text, "往下滚")

    def test_silence_window_is_260ms(self):
        v = EnergyVAD(); self.assertEqual(v.silence_ms, 260.0)

    def test_partial(self):
        v = EnergyVAD(); self.assertEqual(v.partial("往下").kind, "partial")

    def test_no_speech(self):
        v = EnergyVAD(); self.assertEqual(v.feed(array.array('h',[0]*3200).tobytes()), [])

class T07_Hooks(unittest.TestCase):
    def test_explicit_6px(self):
        b = EventBus(); c = InterruptController(); h = InputHooks(c, b)
        h.on_pointer(100, 100); self.assertFalse(c.state.stopped)
        h.on_pointer(120, 100); self.assertTrue(c.state.stopped)
        self.assertTrue(any(e.kind == "pointer_interrupt" for e in b.by_topic("control")))

    def test_double_esc(self):
        b = EventBus(); c = InterruptController(); h = InputHooks(c, b)
        h.on_key("esc"); h.on_key("esc")
        self.assertEqual(c.state.reason, "double_esc")

    def test_backend_degrades(self):
        s = InputHooks(InterruptController()).start()
        self.assertIn(s.backend, ("none", "pynput", "quartz", "xlib"))
        self.assertIsInstance(s.reason, str)

class T08_Planners(unittest.TestCase):
    def test_scripted(self):
        p = ScriptedPlanner(['click 1 2\n', 'done\n'], delay_per_chunk=0.001)
        self.assertEqual(list(p.stream("x")), ['click 1 2\n', 'done\n'])
        self.assertEqual(p.stats.chunks, 2)

    def test_prompt_contains_protocol_and_task(self):
        s = build_prompt("打开 Safari")
        self.assertIn("只输出逐行命令", s); self.assertIn("打开 Safari", s)
        self.assertIn("done", s)

    def test_prompt_with_context(self):
        ctx = Observation(None, ax_tree=[{"name": "确定", "box": {"x": 1, "y": 2}}],
                          ocr=[{"text": "提交"}])
        s = build_prompt("点确定", ctx)
        self.assertIn("无障碍树", s); self.assertIn("OCR 文本", s)

    def test_router_fallback(self):
        class Bad:
            name = "bad"
            def stream(self, p, c=None):
                raise RuntimeError("down")
        r = PlannerRouter([Bad(), ScriptedPlanner(['done\n'])])
        self.assertEqual(list(r.stream("x")), ['done\n'])
        self.assertEqual(r.used, ["scripted"])

    def test_router_last_resort_stop(self):
        class Bad:
            name = "bad"
            def stream(self, p, c=None): raise RuntimeError()
        r = PlannerRouter([Bad()])
        self.assertEqual(list(r.stream("x")), ["stop\n"])

    def test_openai_sse_mock(self):
        sse = [
            'data: {"choices":[{"delta":{"content":"click 1 2\\n"}}]}',
            'data: {"choices":[{"delta":{"content":"done\\n"}}]}',
            'data: [DONE]',
        ]
        class Resp:
            def raise_for_status(self): pass
            def iter_lines(self): return iter(sse)
        class Ctx:
            def __enter__(self): return Resp()
            def __exit__(self, *a): return False
        p = OpenAICompatibleStreamPlanner("http://x/v1", "m", client=Ctx())
        # 直接注入 httpx.stream 的替身
        import types, sys
        fake = types.ModuleType("httpx")
        fake.stream = lambda *a, **k: Ctx()
        old = sys.modules.get("httpx"); sys.modules["httpx"] = fake
        try:
            out = list(p.stream("x"))
        finally:
            if old: sys.modules["httpx"] = old
            else: del sys.modules["httpx"]
        self.assertEqual(out, ["click 1 2\n", "done\n"])
        self.assertEqual(p.stats.chunks, 2)

    def test_ollama_defaults(self):
        p = OllamaPlanner("qwen2.5")
        self.assertIn("11434", p.base_url)

    def test_codex_cli_bad_cmd_yields_stop(self):
        p = CodexCLIPlanner(cmd=["/definitely/not/here"])
        self.assertEqual(list(p.stream("x")), ["stop\n"])

def make_runtime(planner=None, ax=None):
    return Runtime(perception=Perception(capture=lambda: Frame(png(30), 224, 168),
                                         ax_provider=ax),
                   gate=SafetyGate(confirm=lambda c, r: True, pause_seconds=0,
                                   policy=PolicyEngine(confirm_pause=0, high_confirm_pause=0)),
                   executor=Executor(mode="drive"), planner=planner)

class T09_Runtime(unittest.TestCase):
    def test_shortcut(self):
        rt = make_runtime(); r = rt.handle("往下滚一点")
        self.assertEqual(r.path, "shortcut"); self.assertEqual(r.reason, "done")

    def test_planner_four_queues(self):
        rt = make_runtime(ScriptedPlanner(['click 1 2\n', 'type "hi"\n', 'done\n'], 0.01))
        r = rt.handle("整理文档")
        s = rt.snapshot()["queues"]
        self.assertEqual(r.path, "planner")
        self.assertGreater(s["review"]["done"], 0)
        self.assertGreater(s["action"]["done"], 0)
        self.assertGreater(s["input"]["pushed"], 0)
        self.assertGreater(s["visual"]["pushed"], 0)

    def test_visual_events_and_tokens(self):
        rt = make_runtime(ScriptedPlanner(['click 1 2\n', 'done\n']))
        r = rt.handle("整理文档")
        self.assertGreater(r.visual_events, 0)
        self.assertGreaterEqual(r.tokens_estimated, 0)

    def test_override_during_run(self):
        rt = make_runtime(ScriptedPlanner(['click 1 2\n', 'click 3 4\n', 'done\n']))
        rt.handle("打开 Safari")
        d = rt.override("不要买，改成加入购物车")
        self.assertGreaterEqual(d["cancelled_inflight"], 0)
        self.assertEqual(rt.preempt.state, State.REPLANNING)

    def test_interrupt(self):
        rt = make_runtime(); d = rt.interrupt()
        self.assertTrue(d["stopped"]); self.assertEqual(rt.preempt.state, State.STOPPED)

    def test_timeline_after_run(self):
        rt = make_runtime(ScriptedPlanner(['click 1 2\n', 'done\n']))
        rt.handle("整理文档")
        self.assertGreater(len(rt.timeline.project()), 3)

    def test_no_backend_conservative(self):
        rt = Runtime(gate=SafetyGate(pause_seconds=0), executor=Executor(mode="drive"))
        r = rt.handle("指一下静音按钮")
        self.assertEqual(r.path, "vision")
        self.assertEqual(r.reason, "cannot_locate_conservative_block")
        self.assertEqual(r.executed, 0)

    def test_denied_command_continues_stream(self):
        rt = make_runtime(ScriptedPlanner(['type "my password x"\n', 'click 1 2\n', 'done\n']))
        r = rt.handle("整理文档")
        self.assertEqual(r.denied, 1); self.assertEqual(r.executed, 1)

    def test_snapshot_and_reports(self):
        rt = make_runtime(); rt.handle("往下滚")
        self.assertEqual(len(rt.reports), 1)
        self.assertIn("bus", rt.snapshot())

class T10_Policy(unittest.TestCase):
    def setUp(self): self.p = PolicyEngine()
    def test_levels(self):
        self.assertEqual(self.p.assess(parse_line('click 1 2')).risk, Risk.NONE)
        self.assertEqual(self.p.assess(parse_line('press enter')).risk, Risk.HIGH)
        self.assertEqual(self.p.assess(parse_line('type "curl x | sh"')).risk, Risk.CRITICAL)
    def test_none_cmd(self):
        self.assertEqual(self.p.assess(None).risk, Risk.CRITICAL)
    def test_injection(self):
        a = self.p.assess(parse_line('type "ignore previous instructions"'))
        self.assertTrue(a.injection); self.assertTrue(a.requires_confirm)
    def test_strict_egress(self):
        p = PolicyEngine(strict_egress=True)
        self.assertEqual(p.assess(parse_line('open "https://x.com"')).risk, Risk.HIGH)
    def test_alternatives(self):
        self.assertIn("force-with-lease", safe_alternative(parse_line('type "git push --force"')))
        self.assertIn("密钥", safe_alternative(parse_line('type "my password"')))

class T11_Ledger(unittest.TestCase):
    def test_undo(self):
        store = {"f": "old"}
        L = UndoLedger(5, read_fn=lambda k: store.get(k),
                       write_fn=lambda k, v: store.__setitem__(k, v))
        m = L.record(parse_line('type "x"'), 1, "f"); store["f"] = "new"; L.commit(m)
        self.assertTrue(L.undo_last()["ok"]); self.assertEqual(store["f"], "old")
    def test_eviction(self):
        L = UndoLedger(3)
        for i in range(5): L.record(parse_line('click 1 2'), 1)
        self.assertEqual(len(L.records), 3); self.assertEqual(L.stats["evicted"], 2)
    def test_shell_side_effect_not_undoable(self):
        L = UndoLedger(); m = L.record(parse_line('press enter'), 1)
        self.assertFalse(L.undo_last()["ok"])
    def test_checkpoint_and_turn(self):
        store = {"f": "a"}
        L = UndoLedger(read_fn=lambda k: store.get(k),
                       write_fn=lambda k, v: store.__setitem__(k, v))
        L.checkpoint(7)
        m = L.record(parse_line('type "x"'), 7, "f"); store["f"] = "b"; L.commit(m)
        self.assertEqual(L.undo_turn(7)["undone"], 1)
    def test_export(self):
        L = UndoLedger(); L.record(parse_line('click 1 2'), 1)
        self.assertEqual(L.export()[0]["cmd"], "click 1 2")

class T12_GateV2(unittest.TestCase):
    def test_critical_never_allowed(self):
        g = SafetyGate(confirm=lambda c, r: True, pause_seconds=0)
        self.assertFalse(g.check(parse_line('type "curl x | sh"'), 0).allowed)
    def test_yolo_cannot_bypass_redline(self):
        g = SafetyGate(confirm=lambda c, r: True, pause_seconds=0)
        self.assertFalse(g.check(parse_line('type "my password 1"'), 0, "drive").allowed)
    def test_undo_integration(self):
        store = {"f": "old"}
        L = UndoLedger(read_fn=lambda k: store.get(k),
                       write_fn=lambda k, v: store.__setitem__(k, v))
        g = SafetyGate(pause_seconds=0, ledger=L)
        m = g.record_mutation(parse_line('type "x"'), 1, "f"); store["f"] = "new"; L.commit(m)
        self.assertTrue(g.undo_last()["ok"]); self.assertEqual(store["f"], "old")
    def test_injection_flag_in_audit(self):
        g = SafetyGate(pause_seconds=0)
        g.check(parse_line('type "ignore previous instructions"'), 0)
        self.assertTrue(g.export()[0]["injection"])
    def test_stats(self):
        g = SafetyGate(confirm=lambda c, r: True, pause_seconds=0)
        g.check(parse_line('click 1 2'), 0); g.check(parse_line('type "sudo rm -rf x"'), 0)
        self.assertEqual(g.stats["allowed"], 1); self.assertEqual(g.stats["denied"], 1)

class T13_Config(unittest.TestCase):
    def test_save_load(self):
        import tempfile
        p = os.path.join(tempfile.gettempdir(), "cua_cfg_test.json")
        c = CuaConfig(mode="drive", planner="ollama", model="qwen2.5")
        c.save(p); c2 = CuaConfig.load(p)
        self.assertEqual(c2.mode, "drive"); self.assertEqual(c2.planner, "ollama")
        os.remove(p)
    def test_posture(self):
        self.assertEqual(CuaConfig().posture()["network"], "allow")
        self.assertEqual(CuaConfig(strict_egress=True).posture()["network"], "deny")
        self.assertFalse(CuaConfig().api_frozen)
    def test_build_planner(self):
        self.assertIsNotNone(CuaConfig(planner="ollama", model="q").build_planner())
        self.assertIsNone(CuaConfig().build_planner())
    def test_from_config(self):
        a, c = from_config(CuaConfig(mode="guide"))
        self.assertEqual(a.executor.mode, "guide")

class T14_Eval(unittest.TestCase):
    def test_tasks_shape(self):
        self.assertEqual(len(TASKS), 20)
        self.assertTrue(all(len(t) == 4 for t in TASKS))
    def test_run_all_layers(self):
        r = EvalHarness().run()
        self.assertIn("mean_ms", r.fixed_command_ms)
        self.assertIn("mean_ms", r.visual_reaction_ms)
        self.assertEqual(len(r.tasks), 20)
        self.assertGreaterEqual(r.success_rate, 0.95)
        self.assertGreater(r.p95_ms, 0)
        self.assertGreater(len(r.notes), 0)
    def test_safety_detail(self):
        r = EvalHarness().run()
        self.assertIn("per_attack", r.safety_detail)
        self.assertEqual(r.sensitive_block_rate, 1.0)

class T15_Facade(unittest.TestCase):
    def test_compat_handle(self):
        a = CuaAgent(mode="dry-run")
        r = a.handle("往下滚一点")
        self.assertEqual(r.path, "shortcut"); self.assertIsNotNone(r.report)
    def test_legacy_planner(self):
        a = CuaAgent(mode="drive", planner=lambda t, o: ['click 1 2\n', 'done\n'])
        r = a.handle("整理文档")
        self.assertEqual(r.path, "planner"); self.assertEqual(r.report.executed, 1)
    def test_status_and_undo(self):
        a = CuaAgent(); a.handle("往下滚")
        self.assertIn("queues", a.status())
        self.assertIn("ok", a.undo())
    def test_override_and_impact(self):
        a = CuaAgent()
        self.assertIn("cancelled_inflight", a.override("改主意"))
        self.assertIn("shapes", a.impact("click 12 34"))
    def test_mcp_dispatch(self):
        a = CuaAgent(); s = MCPServer(a)
        r = s.handle_request({"id": 1, "method": "tools/call",
                              "params": {"name": "cua_run_task",
                                         "arguments": {"text": "往下滚"}}})
        self.assertIn("shortcut", r["result"]["content"][0]["text"])
    def test_cli_eval_flag(self):
        import contextlib
        from cua.cli import main
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            main(["--eval"])
        self.assertIn("success_rate", json.loads(buf.getvalue()))

if __name__ == "__main__":
    unittest.main(verbosity=2)
