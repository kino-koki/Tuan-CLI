# -*- coding: utf-8 -*-
"""v2 基准：总线吞吐、四队列并发、帧差、抢占延迟、端到端对照。"""
import sys, io, json, time, statistics, threading
sys.path.insert(0,'/data/workspace')
import numpy as np
from PIL import Image
from cua.bus import EventBus
from cua.queues import QueueSet
from cua.frame_diff import FrameDifferencer
from cua.runtime import Runtime
from cua.planner_providers import ScriptedPlanner
from cua.perception import Perception, Frame
from cua.safety_gate import SafetyGate
from cua.policy import PolicyEngine
from cua.executor import Executor
from cua.override import PreemptionManager
from cua.interrupt import InterruptController

def png(v=20, box=None):
    a=np.full((168,224),v,dtype=np.uint8)
    if box: x1,y1,x2,y2=box; a[y1:y2,x1:x2]=220
    b=io.BytesIO(); Image.fromarray(a).convert('RGB').save(b,format='PNG'); return b.getvalue()

def b_bus(n=10000):
    b=EventBus(); t0=time.perf_counter()
    for i in range(n): b.emit("visual","frame",{"i":i})
    ms=(time.perf_counter()-t0)*1000
    return {"n":n,"ms":round(ms,1),"events_per_sec":round(n/(ms/1000))}

def b_queues(n=4000, workers=4):
    b=EventBus(); qs=QueueSet(b,capacity=512); errs=[]
    def w(k):
        try:
            for i in range(n//workers):
                e=qs.action.push("execute",i,epoch=0,key=f"{k}:{i}")
                if e: qs.action.finish(e,ok=True)
        except Exception as ex: errs.append(str(ex))
    t0=time.perf_counter(); ts=[threading.Thread(target=w,args=(k,)) for k in range(workers)]
    [t.start() for t in ts]; [t.join() for t in ts]; ms=(time.perf_counter()-t0)*1000
    st=qs.action.stats
    return {"n":n,"workers":workers,"ms":round(ms,1),
            "capacity":qs.action.capacity,"pushed":st["pushed"],"done":st["done"],
            "rejected_by_backpressure":st["dropped"],
            "ops_per_sec":round(st["pushed"]/(ms/1000)),
            "note":"REJECT 策略下 done 受 capacity 限制，pushed/completed 分开计",
            "errors":errs[:3]}

def b_diff(n=1000):
    d=FrameDifferencer(); frames=[png(20 if i%2==0 else 30, (60,40,120,80) if i%3==0 else None)
                                  for i in range(20)]
    t0=time.perf_counter()
    for i in range(n): d.diff(frames[i%20], t=i*0.1, force=True)
    ms=(time.perf_counter()-t0)*1000
    return {"n":n,"ms":round(ms,1),"frames_per_sec":round(n/(ms/1000)),
            "sampled":d.stats["sampled"],"tokens":d.stats["tokens_estimated"]}

def b_preempt(n=1000):
    b=EventBus(); c=InterruptController(); qs=QueueSet(b)
    m=PreemptionManager(b,qs,c); xs=[]
    for i in range(n):
        qs.action.push("execute",i,epoch=c.epoch())
        t0=time.perf_counter(); m.preempt(f"改主意{i}"); xs.append((time.perf_counter()-t0)*1000)
    return {"n":n,"mean_ms":round(statistics.mean(xs),3),
            "p95_ms":round(sorted(xs)[int(n*.95)],3),
            "total_cancelled":qs.action.stats["cancelled"]}

def b_e2e(n=100):
    def make():
        return Runtime(perception=Perception(capture=lambda: Frame(png(30),224,168)),
                       gate=SafetyGate(confirm=lambda c,r: True,pause_seconds=0,
                                       policy=PolicyEngine(confirm_pause=0,high_confirm_pause=0)),
                       executor=Executor(mode="drive"))
    xs=[]; execs=0
    for i in range(n):
        rt=make(); rt.planner=ScriptedPlanner(['click 1 2\n','type "x"\n','done\n'])
        t0=time.perf_counter(); r=rt.handle("整理文档"); xs.append((time.perf_counter()-t0)*1000)
        execs+=r.executed
    return {"n":n,"mean_ms":round(statistics.mean(xs),2),
            "p95_ms":round(sorted(xs)[int(n*.95)],2),"actions":execs}

def b_serial_vs_stream():
    step=0.18
    def chunks():
        for l in ['click 1 2\n','type "hi"\n','press tab\n','click 3 4\n','done\n']:
            time.sleep(step); yield l
    rt=b_e2e_make(); rt.planner=ScriptedPlanner(chunks(), lazy=True)
    t0=time.perf_counter(); r=rt.handle("整理文档")
    stream=(time.perf_counter()-t0)*1000
    t0=time.perf_counter()
    for _ in range(5): time.sleep(step)
    serial=(time.perf_counter()-t0)*1000
    return {"stream_first_action_ms":round(r.first_action_ms,1),
            "serial_first_action_ms":round(serial,1),
            "first_action_speedup":round(serial/max(r.first_action_ms,0.001),2),
            "stream_total_ms":round(stream,1),"executed":r.executed}

def b_e2e_make():
    return Runtime(perception=Perception(capture=lambda: Frame(png(30),224,168)),
                   gate=SafetyGate(confirm=lambda c,r: True,pause_seconds=0,
                                   policy=PolicyEngine(confirm_pause=0,high_confirm_pause=0)),
                   executor=Executor(mode="drive"))

if __name__=='__main__':
    out={"bus":b_bus(),"queues_concurrent":b_queues(),"frame_diff":b_diff(),
         "preemption":b_preempt(),"e2e_runtime":b_e2e(),
         "serial_vs_stream":b_serial_vs_stream()}
    print(json.dumps(out,ensure_ascii=False,indent=2))
    json.dump(out,open('/data/workspace/cua_benchmark.json','w'),ensure_ascii=False,indent=2)
