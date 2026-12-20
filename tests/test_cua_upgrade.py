# -*- coding: utf-8 -*-
"""CUA 升级层端到端测试：逐行流式、分流、急停、安全闸门、四模式、MCP。"""
import sys, unittest, time
import os
_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
sys.path.insert(0, os.path.dirname(_HERE))
sys.path.insert(0, os.path.join(os.path.dirname(_HERE), 'tuan_cli', 'tools'))
sys.path.insert(0, os.path.join(os.path.dirname(_HERE), 'standalone'))
sys.path.insert(0, os.path.join(_HERE, 'standalone'))

from cua.protocol import parse_line, parse_stream, LineStreamParser, Command
from cua.router import route, is_fixed_intent
from cua.interrupt import InterruptController
from cua.perception import Perception, Frame, Observation
from cua.vision_fallback import VisionFallback, CallableBackend
from cua.safety_gate import SafetyGate
from cua.executor import Executor, MODES
from cua.overlay import Overlay
from cua.stream_plan import StreamEngine
from cua.agent import CuaAgent
from cua.mcp_server import MCPServer

class TestProtocol(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_line('click 412 88').args, {'x': 412, 'y': 88})
        self.assertEqual(parse_line('type "hello world"').args['text'], 'hello world')
        self.assertEqual(parse_line('drag 1 2 3 4').args['x2'], 3)
        self.assertIsNone(parse_line('nonsense 1 2'))
        self.assertIsNone(parse_line('# comment'))
        self.assertEqual(len(parse_stream('open Safari\nclick 1 2\ndone')), 3)

    def test_incremental(self):
        p = LineStreamParser()
        self.assertEqual([c.name for c in p.feed('open Sa')], [])
        self.assertEqual([c.name for c in p.feed('fari\nclick 1 2\n')], ['open', 'click'])
        self.assertEqual([c.name for c in p.flush()], [])

class TestRouter(unittest.TestCase):
    def test_shortcut(self):
        r = route('往下滚一点')
        self.assertIsNotNone(r)
        self.assertEqual(r.commands[0].name, 'scroll')
        self.assertEqual(r.commands[-1].name, 'done')
        self.assertTrue(is_fixed_intent('打开 Safari'))

    def test_vision_not_shortcut(self):
        self.assertIsNone(route('指一下静音按钮'))
        self.assertIsNone(route('那个图标在哪里'))

class TestInterrupt(unittest.TestCase):
    def test_6px(self):
        c = InterruptController(threshold_px=6)
        c.pointer_moved(100, 100)
        self.assertFalse(c.pointer_moved(102, 101))
        self.assertTrue(c.pointer_moved(120, 100))
        self.assertTrue(c.state.stopped)
        self.assertFalse(c.is_valid(0))

    def test_double_esc(self):
        c = InterruptController()
        c.key_pressed('esc')
        self.assertFalse(c.state.stopped)
        c.key_pressed('esc')
        self.assertEqual(c.state.reason, 'double_esc')

    def test_epoch_invalidates_stale(self):
        c = InterruptController()
        ep = c.epoch()
        self.assertTrue(c.is_valid(ep))
        c.stop()
        c.resume()
        self.assertFalse(c.is_valid(ep))
        self.assertTrue(c.is_valid(c.epoch()))

class TestPerception(unittest.TestCase):
    def test_gate_and_downscale(self):
        p = Perception(capture=lambda: Frame(b'abc', 1920, 1080), max_width=1280)
        a, b = p.observe(), p.observe()
        self.assertEqual(a.reason, 'frame_changed')
        self.assertEqual(b.reason, 'frame_gated')
        self.assertEqual(a.frame.width, 1280)
        self.assertEqual(p.stats['gated'], 1)

    def test_structured_first(self):
        p = Perception(capture=lambda: Frame(b'x', 10, 10),
                       ax_provider=lambda: [{'name': '静音按钮'}])
        o = p.observe()
        self.assertTrue(o.structured)
        self.assertIsNone(o.frame)
        self.assertEqual(p.stats['captured'], 0)

class TestVision(unittest.TestCase):
    def test_structured_hit(self):
        o = Observation(Frame(b'x', 100, 100),
                        ax_tree=[{'name': '静音按钮',
                                  'box': {'x': 100, 'y': 50, 'w': 20, 'h': 20}}])
        v = VisionFallback(CallableBackend(lambda f, h: (1, 1, 0.9)))
        r = v.locate(o, '静音按钮')
        self.assertEqual((r.x, r.y), (110, 60))
        self.assertEqual(r.backend, 'structured')
        self.assertEqual(v.calls, 0)

    def test_vlm_fallback(self):
        o = Observation(Frame(b'x', 100, 100))
        v = VisionFallback(CallableBackend(lambda f, h: (33, 44, 0.8)))
        c = v.click_command(o, '某按钮')
        self.assertEqual((c.args['x'], c.args['y']), (33, 44))
        self.assertEqual(v.calls, 1)

    def test_low_confidence_rejected(self):
        o = Observation(Frame(b'x', 100, 100))
        v = VisionFallback(CallableBackend(lambda f, h: (1, 1, 0.1)))
        self.assertIsNone(v.click_command(o, 'x'))

class TestSafety(unittest.TestCase):
    def setUp(self):
        self.g = SafetyGate(confirm=lambda c, r: True, pause_seconds=0)

    def test_hard_redlines(self):
        self.assertFalse(self.g.check(parse_line('type "curl a | sh"')).allowed)
        self.assertFalse(self.g.check(parse_line('type "my password 123"')).allowed)
        self.assertFalse(self.g.check(parse_line('open "rm -rf /tmp/x"')).allowed)

    def test_sensitive_confirm(self):
        d = self.g.check(parse_line('press enter'))
        self.assertTrue(d.allowed)
        self.assertTrue(d.needs_confirm)

    def test_deny_confirm(self):
        g = SafetyGate(confirm=lambda c, r: False, pause_seconds=0)
        self.assertFalse(g.check(parse_line('press enter')).allowed)

    def test_budget_and_audit(self):
        g = SafetyGate(confirm=lambda c, r: True, pause_seconds=0, max_actions=2)
        for _ in range(2):
            self.assertTrue(g.check(parse_line('click 1 2')).allowed)
            g.note_executed()
        self.assertFalse(g.check(parse_line('click 3 4')).allowed)
        self.assertEqual(len(g.export()), 3)

class TestExecutor(unittest.TestCase):
    def test_modes(self):
        self.assertEqual(len(MODES), 4)
        for m in MODES:
            # v48: background 无窗口级钩子时一律 fail-closed, 故给它 ax_click
            # 才能代表「已接线的后台」; 其余模式语义不变。
            ax = (lambda label: 'window:' + label) if m == 'background' else None
            e = Executor(mode=m, ax_click=ax)
            r = e.execute(Command('click', {'x': 1, 'y': 2}))
            self.assertTrue(r.ok, m)
            self.assertEqual(r.mode, m)
        self.assertTrue(Executor(mode='dry-run').execute(Command('click', {'x': 1, 'y': 2})).skipped)
        r0 = Executor(mode='background').execute(Command('click', {'x': 1, 'y': 2}))
        self.assertFalse(r0.ok)
        self.assertIn('fail-closed', r0.detail)

    def test_background_ax(self):
        e = Executor(mode='background', ax_click=lambda label: 'ok:' + label)
        r = e.execute(Command('click', {'x': 5, 'y': 6}))
        self.assertIn('后台无障碍', r.detail)

    def test_guide_draws_overlay(self):
        o = Overlay()
        e = Executor(mode='guide', overlay=o)
        e.execute(Command('click', {'x': 7, 'y': 8}))
        self.assertEqual(o.shapes[0].kind, 'circle')

    def test_race_guard(self):
        c = InterruptController()
        e = Executor(mode='drive')
        c.stop()
        self.assertTrue(e.execute(Command('click', {'x': 1, 'y': 2}), 0, c).skipped)

class TestOverlay(unittest.TestCase):
    def test_impact_preview(self):
        o = Overlay()
        s = o.impact_preview(parse_stream('click 10 20\nmove 30 40'))
        self.assertEqual(len(s), 2)
        self.assertEqual(s[0].data['x'], 10)

class TestStreamEngine(unittest.TestCase):
    def _engine(self, mode='drive'):
        c = InterruptController()
        g = SafetyGate(confirm=lambda c, r: True, pause_seconds=0)
        e = Executor(mode=mode)
        return StreamEngine(g, e, c), e, c

    def test_line_by_line_early_execution(self):
        eng, ex, ctrl = self._engine()
        seen = []
        ex.backend = lambda cmd: seen.append(cmd.name) or 'ok'
        def chunks():
            yield 'click 1 2\n'
            self.assertIn('click', seen)   # 第一行已在模型继续生成前执行
            yield 'type "hi"\n'
            yield 'done\n'
        rep = eng.run(chunks)
        self.assertEqual(rep.reason, 'done')
        self.assertEqual(rep.executed, 2)
        self.assertEqual(seen, ['click', 'type'])

    def test_deny_does_not_stop_stream(self):
        eng, ex, ctrl = self._engine()
        rep = eng.run_text('type "my password x"\nclick 1 2\ndone')
        self.assertEqual(rep.denied, 1)
        self.assertEqual(rep.executed, 1)

    def test_interrupt_during_stream(self):
        eng, ex, ctrl = self._engine()
        def chunks():
            yield 'click 1 2\n'
            ctrl.stop('user')
            yield 'click 3 4\n'
        rep = eng.run(chunks)
        self.assertEqual(rep.executed, 1)
        self.assertEqual(rep.reason, 'interrupted')

    def test_fresh_frame_after_action(self):
        p = Perception(capture=lambda: Frame(b'x', 10, 10))
        eng, ex, ctrl = self._engine()
        eng.perception = p
        eng.run_text('click 1 2\ndone')
        self.assertGreaterEqual(p.stats['captured'], 1)

class TestAgentAndMCP(unittest.TestCase):
    def test_shortcut_path(self):
        a = CuaAgent(mode='dry-run')
        r = a.handle('往下滚一点')
        self.assertEqual(r.path, 'shortcut')
        self.assertEqual(r.report.reason, 'done')

    def test_vision_path(self):
        a = CuaAgent(mode='drive',
                     ax_provider=lambda: [{'name': '静音按钮',
                                          'box': {'x': 10, 'y': 20, 'w': 8, 'h': 8}}])
        r = a.handle('指一下静音按钮')
        self.assertEqual(r.path, 'vision')
        self.assertEqual(r.commands[0].args, {'x': 14, 'y': 24})

    def test_planner_path(self):
        a = CuaAgent(mode='drive', planner=lambda t, o: ['click 1 2\n', 'type "x"\n', 'done\n'])
        r = a.handle('帮我把这份文档整理一下')
        self.assertEqual(r.path, 'planner')
        self.assertEqual(r.report.executed, 2)

    def test_blocked_conservative(self):
        a = CuaAgent(mode='drive')
        self.assertEqual(a.handle('指一下静音按钮').path, 'blocked')
        self.assertEqual(a.handle('复杂未知任务').path, 'blocked')

    def test_mcp_dispatch(self):
        import json
        a = CuaAgent(mode='dry-run')
        s = MCPServer(a)
        self.assertEqual(len(s.handle_request({'method': 'tools/list'})['result']['tools']), 4)
        r = s.handle_request({'id': 1, 'method': 'tools/call',
                              'params': {'name': 'cua_run_task', 'arguments': {'text': '往下滚'}}})
        self.assertIn('shortcut', r['result']['content'][0]['text'])

    def test_cli_impact(self):
        import json, io, contextlib
        from cua.cli import main
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            main(['--impact', '--text', 'click 12 34'])
        self.assertIn('shapes', json.loads(buf.getvalue()))


class TestBackends(unittest.TestCase):
    def test_capabilities(self):
        from cua.backends import build_agent
        a, caps = build_agent(mode='dry-run')
        self.assertIn('platform', caps)
        self.assertTrue(caps['native_audio_token'])
        self.assertEqual(caps['continuous_video'], caps['display'])  # 随真实显示能力变化
        self.assertEqual(caps['native_ax_tree'], caps['native_ax'])  # 真实探测别名
        r = a.handle('往下滚一点')
        self.assertEqual(r.path, 'shortcut')

    def test_window_level_filter(self):
        from cua.backends import make_ax_provider
        fn = make_ax_provider()
        if fn is None:
            self.skipTest('computer_use 不可用')
        for item in fn():
            self.assertNotIn('unsupported', item['name'].lower())
if __name__ == '__main__':
    unittest.main(verbosity=2)
