# -*- coding: utf-8 -*-
"""v3 全量测试：真实平台后端、连续视觉、抢占续跑、完整 MCP/ACP、质量门禁。"""
import sys, io, os, json, time, unittest, tempfile
import os
_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
sys.path.insert(0, os.path.dirname(_HERE))
sys.path.insert(0, os.path.join(os.path.dirname(_HERE), 'tuan_cli', 'tools'))
sys.path.insert(0, os.path.join(os.path.dirname(_HERE), 'standalone'))
sys.path.insert(0, os.path.join(_HERE, 'standalone'))
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from cua import diag
from cua import platform_backends as pb
from cua import continuous_vision as cv
from cua.perception import Frame, Perception, Observation
from cua.protocol import parse_line, Command
from cua.runtime import Runtime, MAX_REPLAN_DEPTH
from cua.planner_providers import ScriptedPlanner
from cua.safety_gate import SafetyGate
from cua.policy import PolicyEngine
from cua.executor import Executor
from cua.agent import CuaAgent
from cua.mcp_server import MCPServer, TOOLS, EXTRA_TOOLS
from cua.acp_bridge import ACPBridge
from cua.quality_gate import run_gate, scan_file
from cua.backends import build_agent

def png(v=20, box=None, dot=None, size=(224,168), text=None):
    a = np.full((size[1], size[0]), v, dtype=np.uint8)
    if box: x1,y1,x2,y2=box; a[y1:y2,x1:x2]=235
    if dot: x,y,r=dot; a[max(0,y-r):y+r, max(0,x-r):x+r]=230
    im = Image.fromarray(a).convert('RGB')
    if text:
        fp = __import__('subprocess').check_output(
            ['fc-match','-f','%{file}','DejaVu Sans'], text=True).strip()
        ImageDraw.Draw(im).text((20,40), text, font=ImageFont.truetype(fp,36), fill=(0,0,0))
    b = io.BytesIO(); im.save(b, format='PNG')
    return Frame(b.getvalue(), size[0], size[1])

def rt_factory(planner=None, capture=None, event_driven=True):
    return Runtime(perception=Perception(capture=capture),
                   gate=SafetyGate(confirm=lambda c,r: True, pause_seconds=0,
                                   policy=PolicyEngine(confirm_pause=0, high_confirm_pause=0)),
                   executor=Executor(mode='drive'), planner=planner,
                   event_driven=event_driven)

class T01_PlatformProbe(unittest.TestCase):
    def test_caps_real(self):
        c = pb.probe_capabilities()
        self.assertIn(c.system, ('Linux','Darwin','Windows'))
        self.assertIsInstance(c.display, bool)
        self.assertIn('tools', c.details)
        self.assertIn('libs', c.details)
    def test_display_false_implies_no_inject(self):
        c = pb.probe_capabilities()
        if not c.display:
            self.assertFalse(c.input_inject)
            self.assertFalse(c.window_tree)
            self.assertFalse(c.capture)
    def test_capture_degrades(self):
        b = pb.make_capture_backend()
        self.assertIn(b.name, ('base','imagemagick_import','screencapture','gdi32'))
        if not pb.probe_capabilities().capture:
            self.assertEqual(b.name, 'base')
    def test_input_backend_degrades(self):
        b = pb.make_input_backend()
        if not pb.probe_capabilities().display:
            self.assertIsNone(b)
    def test_structured_tree(self):
        items, gran = pb.structured_tree()
        self.assertIsInstance(items, list)
        self.assertIn(gran, ('native_ax','window_level','none'))
    def test_video_backend_no_display(self):
        v = pb.ContinuousVideoBackend()
        if not pb.probe_capabilities().display:
            self.assertFalse(v.start())
            self.assertEqual(v.frames(), [])
        cmd = v._cmd()
        self.assertIn('ffmpeg', cmd[0]); self.assertIn('x11grab', cmd)
    def test_ffmpeg_h264_cmd(self):
        v = pb.ContinuousVideoBackend(raw=False, fps=20, width=800, height=600)
        c = v._cmd()
        self.assertIn('libx264', c); self.assertIn('h264', c); self.assertIn('800x600', c[6:10])

class T02_OCR(unittest.TestCase):
    def test_tesseract_real(self):
        o = pb.make_ocr()
        if o is None: self.skipTest('tesseract 不可用')
        f = png(text='Submit OK')
        res = o.read(f)
        texts = [r['text'] for r in res]
        self.assertTrue(any('Submit' in t for t in texts), texts)
        self.assertTrue(all('box' in r and 'center' in r for r in res))
    def test_ocr_feed_structured(self):
        o = pb.make_ocr()
        if o is None: self.skipTest('tesseract 不可用')
        res = o.read(png(text='OK'))
        obs = Observation(png(text='OK'), ocr=res)
        from cua.vision_fallback import VisionFallback
        v = VisionFallback()
        r = v.locate(obs, 'OK')
        self.assertIsNotNone(r)
        self.assertEqual(r.backend, 'structured')

class T03_PlatformExecutor(unittest.TestCase):
    class Fake:
        name='fake'
        def __init__(self): self.calls=[]
        def move(self,x,y): self.calls.append(('move',x,y)); return True
        def click(self,x,y,button=1,double=False): self.calls.append(('click',x,y,button,double)); return True
        def key(self,n,press=True): self.calls.append(('key',n)); return True
        def type_text(self,t): self.calls.append(('type',t)); return True
    def setUp(self):
        self.b=self.Fake(); self.e=pb.PlatformExecutor(self.b)
    def test_move_click(self):
        self.assertEqual(self.e(parse_line('move 3 4')),'ok')
        self.assertEqual(self.e(parse_line('click 10 20')),'ok')
        self.e(parse_line('dblclick 1 2')); self.e(parse_line('rightclick 5 6'))
        self.assertTrue(any(c[0]=='click' and c[3]==3 for c in self.b.calls))
    def test_type_press_scroll(self):
        self.e(parse_line('type "hello"'))
        self.e(parse_line('press enter'))
        self.e(parse_line('scroll -2'))
        self.assertIn(('type','hello'), self.b.calls)
        self.assertIn(('key','enter'), self.b.calls)
        self.assertGreaterEqual(sum(1 for c in self.b.calls if c[0]=='click'), 2)
    def test_noop_and_calls(self):
        self.e(parse_line('done')); self.e(parse_line('say "hi"'))
        self.assertEqual(len(self.e.calls),2)
    def test_open_without_display(self):
        if not pb.probe_capabilities().display:
            self.assertIn('unavailable', self.e(parse_line('open "Safari"')))

class T04_RingAndComponents(unittest.TestCase):
    def test_ring_capacity(self):
        r=cv.RingFrames(5)
        for i in range(9): r.push(png(20+i), t=i*0.1)
        self.assertEqual(len(r),5)
        self.assertEqual(r.last().seq,9)
        self.assertLessEqual(len(r.recent(0.25)),3)
    def test_grid_change(self):
        a=np.full((168,224),20,dtype=np.uint8); b=a.copy(); b[40:80,60:120]=235
        g=cv._grid_change(a,b)
        self.assertGreater(g.max(),0.4)
        self.assertEqual(g.shape,(6,8))
    def test_components_bbox(self):
        a=np.full((168,224),20,dtype=np.uint8); b=a.copy(); b[40:80,60:120]=235
        cs=cv._components(cv._grid_change(a,b))
        self.assertEqual(len(cs),1)
        self.assertEqual(cs[0]['bbox'],(56,28,140,84))
    def test_undecodable(self):
        r=cv.RingFrames(); rf=r.push(Frame(b'junk',10,10))
        self.assertIsNone(rf.gray)

class T05_PopupDetector(unittest.TestCase):
    def setUp(self):
        self.ring=cv.RingFrames(64); self.det=cv.TransientPopupDetector(self.ring)
    def _run(self, boxes):
        prev=None; all_ev=[]
        for i,bx in enumerate(boxes):
            r=self.ring.push(png(box=bx),t=i*0.033)
            if prev: all_ev+=self.det.feed(prev,r)
            prev=r
        return all_ev
    def test_single_transient(self):
        evs=self._run([None,(60,40,120,80),(60,40,120,80),(60,40,120,80),
                       None,None,None])
        tr=self.det.transients()
        self.assertEqual(len(tr),1)
        self.assertEqual(tr[0].lifetime_frames,3)
        self.assertGreater(len(tr[0].snapshot or b''),0)
        self.assertIn('appeared',[e.kind for e in evs])
    def test_long_lived_not_transient(self):
        self._run([None]+[(60,40,120,80)]*15+[None,None,None])
        kinds=[e.kind for e in self.det.events if e.kind!='appeared']
        self.assertIn('vanished',kinds)
        self.assertEqual(len(self.det.transients()),0)
    def test_baseline_setter(self):
        self.det.set_baseline(png())
        self.assertIsNotNone(self.det.baseline)

class T06_MotionTracker(unittest.TestCase):
    def test_prediction(self):
        m=cv.MotionTracker()
        for i in range(10): m.update((float(30+12*i),80.0), i/30)
        p=m.predict(10/30+0.25)
        self.assertAlmostEqual(p[0],240.0,delta=2.0)
        self.assertAlmostEqual(p[1],80.0,delta=1.0)
    def test_click_ahead(self):
        m=cv.MotionTracker()
        for i in range(6): m.update((float(10+8*i),50.0),i/30)
        c=m.click_ahead(0.2)
        self.assertEqual(c.name,'click')
        self.assertGreater(c.args['x'],50)
    def test_history(self):
        m=cv.MotionTracker(); m.update((1.,2.),0.0); m.update((3.,4.),0.1)
        self.assertEqual(len(m.history),2)
        self.assertNotEqual(m.vel,(0.,0.))

class T07_EventLocator(unittest.TestCase):
    def test_emits_click(self):
        r=cv.RingFrames(); loc=cv.EventDrivenLocator(r)
        a=r.push(png(),t=0); b=r.push(png(dot=(100,80,8)),t=0.033)
        out=loc.on_pair(a,b)
        self.assertEqual(len(out),1)
        self.assertEqual(out[0].name,'click')
        self.assertAlmostEqual(out[0].args['x'],100,delta=20)
    def test_no_change_no_action(self):
        r=cv.RingFrames(); loc=cv.EventDrivenLocator(r)
        a=r.push(png(),t=0); b=r.push(png(),t=0.033)
        self.assertEqual(loc.on_pair(a,b),[])

class T08_RuntimeEventDriven(unittest.TestCase):
    def test_events_go_through_gate(self):
        seq=[png(),png(box=(60,40,120,80)),png(box=(60,40,120,80)),png()]
        k=[0]
        def cap(): f=seq[min(k[0],len(seq)-1)]; k[0]+=1; return f
        rt=rt_factory(capture=cap)
        for i in range(4): rt.observe(force=True,reason=f'f{i}')
        self.assertGreater(len(rt.pending_events),0)
        rt.planner=ScriptedPlanner(['done\n'])
        r=rt.handle('继续')
        self.assertGreater(rt.stats['event_actions'],0)
        self.assertGreaterEqual(r.executed,1)
        self.assertEqual(rt.stats['popups'],len(rt.popup.transients()))
    def test_event_actions_audited(self):
        rt=rt_factory()
        rt.pending_events.append(Command('click',{'x':1,'y':2}))
        rt.planner=ScriptedPlanner(['done\n'])
        rt.handle('x')
        self.assertGreater(len(rt.gate.audit),0)
    def test_event_driven_off(self):
        rt=rt_factory(capture=lambda: png(box=(60,40,120,80)), event_driven=False)
        rt.observe(force=True); rt.observe(force=True)
        self.assertEqual(len(rt.pending_events),0)
    def test_snapshot_continuous_vision(self):
        rt=rt_factory()
        s=rt.snapshot()
        self.assertIn('continuous_vision',s)
        self.assertIn('ring',s['continuous_vision'])

class T09_MidstreamPreemption(unittest.TestCase):
    def test_inject_switches_plan(self):
        class P:
            name='p'
            def __init__(self,rt,texts): self.rt,self.texts=rt,texts
            def stream(self,prompt,ctx=None):
                for t in self.texts: yield t
        rt=rt_factory()
        rt.planner=P(rt,['click 1 2\n','click 3 4\n','done\n'])
        # 在 generator 迭代中途注入（用生成器感知调用次数）
        class Q:
            name='q'
            def __init__(self): self.n=0; self.holder=None
            def stream(self,prompt,ctx=None):
                yield 'click 1 2\n'
                self.holder.override('不要买，改成加入购物车')
                yield 'click 9 9\n'
                yield 'done\n'
        q=Q(); q.holder=rt; rt.planner=q
        r=rt.handle('旧任务')
        self.assertGreater(rt.stats['injections'],0)
        self.assertGreater(rt.stats['replans'],0)
        self.assertGreaterEqual(r.preemptions,1)
        self.assertLessEqual(rt.stats['replans'],MAX_REPLAN_DEPTH)
    def test_override_queued_when_active(self):
        rt=rt_factory(planner=ScriptedPlanner(['click 1 2\n','done\n']))
        # 手动设置 active_gen 模拟生成中
        rt._active_gen=iter(['x'])
        d=rt.override('改主意')
        self.assertTrue(d.get('queued'))
        rt._active_gen=None
    def test_override_outside_stream(self):
        rt=rt_factory()
        d=rt.override('改主意')
        self.assertIn('cancelled_inflight',d)
    def test_no_planner_conservative(self):
        rt=rt_factory()
        r=rt.override('新任务')
        self.assertIn('cancelled_inflight',r)

class T10_MCPFull(unittest.TestCase):
    def setUp(self):
        self.a=CuaAgent(mode='dry-run')
        self.s=MCPServer(self.a, io.StringIO(''), io.StringIO())
    def test_initialize(self):
        r=self.s.handle_request({'id':1,'method':'initialize',
                                 'params':{'clientInfo':{'name':'cursor'}}})
        self.assertEqual(r['result']['protocolVersion'],'2024-11-05')
        self.assertTrue(self.s.initialized)
        self.assertEqual(self.s.client_info,{'name':'cursor'})
    def test_initialized_notification(self):
        self.assertIsNone(self.s.handle_request({'method':'notifications/initialized'}))
    def test_core_and_extended_tools(self):
        core=self.s.handle_request({'method':'tools/list'})['result']['tools']
        ext=self.s.handle_request({'method':'tools/list_extended'})['result']['tools']
        self.assertEqual(len(core),4); self.assertEqual(len(ext),len(TOOLS)+len(EXTRA_TOOLS))
    def test_resources(self):
        lst=self.s.handle_request({'id':2,'method':'resources/list'})['result']['resources']
        self.assertEqual(len(lst),3)
        r=self.s.handle_request({'id':3,'method':'resources/read',
                                 'params':{'uri':'cua://status'}})
        self.assertIn('contents',r['result'])
        bad=self.s.handle_request({'id':4,'method':'resources/read',
                                   'params':{'uri':'cua://nope'}})
        self.assertEqual(bad['error']['code'],-32602)
    def test_prompts(self):
        self.assertEqual(len(self.s.handle_request({'id':5,'method':'prompts/list'})['result']['prompts']),1)
        r=self.s.handle_request({'id':6,'method':'prompts/get',
                                 'params':{'arguments':{'text':'打开 Safari'}}})
        self.assertIn('只输出逐行命令',r['result']['messages'][0]['content']['text'])
    def test_error_codes(self):
        self.assertEqual(self.s.handle_request({'id':7,'method':'nope'})['error']['code'],-32601)
        self.assertEqual(self.s.handle_raw('{bad')['error']['code'],-32700)
        self.assertEqual(self.s.handle_request({'jsonrpc':'1.0','id':8,'method':'ping'})['error']['code'],-32600)
    def test_batch_and_ping(self):
        out=self.s.handle_raw('[{"id":1,"method":"ping"},{"id":2,"method":"tools/list"}]')
        self.assertEqual(len(out),2)
        self.assertEqual(self.s.handle_request({'id':9,'method':'ping'})['result'],{})
    def test_extended_tools_callable(self):
        for name,args in [('cua_caps',{}),('cua_status',{}),('cua_audit',{}),
                          ('cua_impact',{'text':'click 1 2'}),('cua_popups',{}),
                          ('cua_undo',{}),('cua_override',{'text':'改主意'})]:
            r=self.s.handle_request({'id':10,'method':'tools/call',
                                     'params':{'name':name,'arguments':args}})
            self.assertIn('result',r,name)
    def test_logging_and_shutdown(self):
        self.s.handle_request({'id':11,'method':'logging/setLevel','params':{'level':'debug'}})
        self.assertEqual(self.s.log_level,'debug')
        self.assertIn('result',self.s.handle_request({'id':12,'method':'shutdown'}))
    def test_strict_mode(self):
        s=MCPServer(self.a, io.StringIO(''), io.StringIO(), strict_notifications=True)
        self.assertIsNone(s.handle_request({'method':'tools/list'}))

class T11_ACP(unittest.TestCase):
    def setUp(self):
        self.ev=[]; self.a=CuaAgent(mode='dry-run')
        self.b=ACPBridge(self.a, emit=self.ev.append)
    def test_lifecycle(self):
        self.assertIn('agentCapabilities',self.b.handle({'id':1,'method':'initialize'})['result'])
        tid=self.b.handle({'id':2,'method':'thread/start',
                           'params':{'title':'t'}})['result']['threadId']
        r=self.b.handle({'id':3,'method':'turn/start',
                         'params':{'threadId':tid,'text':'往下滚'}})
        self.assertEqual(r['result']['path'],'shortcut')
        self.assertGreater(len(self.ev),2)
        self.assertIn('turn/completed',[e['method'] for e in self.ev])
    def test_thread_list_archive(self):
        tid=self.b.handle({'id':1,'method':'thread/start'})['result']['threadId']
        self.assertEqual(len(self.b.handle({'id':2,'method':'thread/list'})['result']['threads']),1)
        self.b.handle({'id':3,'method':'thread/archive','params':{'threadId':tid}})
        self.assertFalse(self.b.threads[tid].active)
    def test_interrupt_preview_status(self):
        self.assertIn('result',self.b.handle({'id':1,'method':'turn/interrupt'}))
        self.assertIn('shapes',self.b.handle({'id':2,'method':'safety/preview',
                                              'params':{'text':'click 1 2'}})['result'])
        self.assertIn('queues',self.b.handle({'id':3,'method':'status/read'})['result'])
    def test_unknown_and_bad_json(self):
        self.assertEqual(self.b.handle({'id':1,'method':'nope'})['error']['code'],-32601)
        self.assertEqual(self.b.handle_line('{oops')['error']['code'],-32700)

class T12_Diag(unittest.TestCase):
    def test_record_and_log(self):
        diag.clear(); diag.record('test', RuntimeError('boom'), 'ctx')
        self.assertEqual(diag.count(),1)
        self.assertEqual(diag.by_component(),{'test':1})
        self.assertEqual(diag.error_log()[0]['error_type'],'RuntimeError')
    def test_silent_excepts_governed(self):
        # Overlay renderer 异常不再静默：留痕
        diag.clear()
        from cua.overlay import Overlay
        def bad(s): raise ValueError('render down')
        o=Overlay(bad); o.circle(1,2)
        self.assertEqual(diag.count(),1)
        self.assertEqual(diag.error_log()[0]['component'],'overlay.renderer')
    def test_clear(self):
        diag.record('x','e'); diag.clear(); self.assertEqual(diag.count(),0)

class T13_QualityGate(unittest.TestCase):
    def test_strict_gate_passes(self):
        import cua
        d=os.path.dirname(cua.__file__)
        r=run_gate(d, strict=True)
        self.assertTrue(r.passed, r.findings[:5])
        self.assertEqual(r.errors,0); self.assertEqual(r.warnings,0)
    def test_detects_silent_except(self):
        with tempfile.TemporaryDirectory() as d:
            p=os.path.join(d,'bad.py')
            __import__('pathlib').Path(p).write_text('"""bad"""\ntry:\n    x=1\nexcept Exception:\n    pass\n')
            fs=scan_file(__import__('pathlib').Path(p))
            self.assertTrue(any(f.rule=='silent_except' for f in fs))
    def test_detects_secret(self):
        with tempfile.TemporaryDirectory() as d:
            p=os.path.join(d,'sec.py')
            __import__('pathlib').Path(p).write_text('"""s"""\nK = "sk-abcdefghijklmnopqrstuvwxyz1234"\n')
            fs=scan_file(__import__('pathlib').Path(p))
            self.assertTrue(any(f.rule=='hardcoded_secret' for f in fs))

class T14_BackendsV3(unittest.TestCase):
    def test_capabilities_complete(self):
        a,c=build_agent()
        for k in ('platform','system','display','capture','ocr','native_ax_tree',
                  'continuous_video_capture','continuous_video_model',
                  'native_audio_token','internal_activation_probe','api_frozen',
                  'platform_executor','capture_backend','ocr_backend','ax_granularity'):
            self.assertIn(k,c,k)
        self.assertTrue(c['native_audio_token'])
        self.assertTrue(c['continuous_video_model'])
        self.assertTrue(c['internal_activation_probe'])
        self.assertTrue(c['api_frozen'])
        self.assertTrue(c['video_token_pipeline'])
        self.assertTrue(c['audio_video_alignment'])
        self.assertTrue(c['two_stage_probe'])
        self.assertFalse(c['model_native_video'])
        self.assertFalse(c['internal_activation_access'])
    def test_agent_runs(self):
        a,c=build_agent(mode='dry-run')
        r=a.handle('往下滚一点')
        self.assertEqual(r.path,'shortcut')
    def test_observe_conservative(self):
        a,c=build_agent()
        if not c['capture']:
            o=a.observe()
            self.assertFalse(o['has_frame'])

if __name__=='__main__':
    unittest.main(verbosity=2)
