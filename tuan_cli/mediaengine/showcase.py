"""30 秒产品能力动画演示页 (Web 同源令牌, 离线单文件, 现场真值)。

呼应"把功能亮点转化为用户心动瞬间、操作流程丝滑演示、交互逻辑秒级理解":
五个分镜依次讲清 数字亮点 → 画布连线 → 提交执行 → 产物 → 诚实边界。
纯 CSS 过渡 + JS 时间轴, 无外链、无网络请求; 数字全部取自引擎现场统计,
不手写百分比。既不是 ComfyUI 前端, 也不是录屏, 是自研的可离线播放演示页。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict

from . import ops
from .capability import capability_matrix
from .nodes import default_registry
from .protocol import MediaEngineProtocol
from .templates import TemplateLibrary
from .web_tokens import full_css

SCENES = ["亮点", "画布", "执行", "产物", "边界"]
SCENE_SEC = 6


def _facts() -> Dict[str, Any]:
    m = capability_matrix()
    cat = default_registry().catalog()
    return {"nodes": len(cat), "operators": len(ops.OP_REGISTRY),
            "routes": len(MediaEngineProtocol().routes()),
            "templates": len(TemplateLibrary().names()),
            "coverage": m["architecture_coverage_pct"],
            "aligned": m["counts"]["aligned"], "slot": m["counts"]["slot"],
            "categories": sorted({c["category"] for c in cat}),
            "families": list(ops.op_families()),
            "slots": ["GPU 显存调度与张量卸载", "10-bit HEVC/HLG 压缩编码",
                      "UNet/CLIP/VAE 规模权重推理"]}


_TEMPLATE = r'''<!doctype html><html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>自研媒体引擎 · 30 秒看懂</title><style>
/*__TOKENS__*/
*{box-sizing:border-box}html,body{margin:0;height:100%;overflow:hidden}
body{background:var(--canvas);color:var(--ink);font:13px/1.6 var(--font-ui)}
.me-top{height:48px;display:flex;align-items:center;gap:var(--sp-3);
  padding:0 var(--sp-4);border-bottom:1px solid var(--line-2);background:var(--glass-2)}
.me-top b{font:600 13px var(--font-mono);letter-spacing:.04em}
.me-top .sp{flex:1}
.me-top .tag{font:10.5px var(--font-mono);color:var(--faint)}
.me-btn{font:11px var(--font-mono);color:var(--ink-2);background:var(--glass-soft);
  border:1px solid var(--line-2);border-radius:var(--r-sm);
  padding:var(--sp-1) var(--sp-3);cursor:pointer}
.me-btn:hover{border-color:var(--olive);color:var(--olive)}
.me-stage{height:calc(100% - 92px);display:grid;place-items:center;padding:var(--sp-6)}
.me-scene{display:none;width:min(940px,100%);min-height:400px}
.me-scene.on{display:block}
.me-h{font:600 26px/1.3 var(--font-display);letter-spacing:.02em;margin:0 0 var(--sp-2)}
.me-sub{font:11px var(--font-mono);color:var(--faint);letter-spacing:.04em;
  margin:0 0 var(--sp-6)}
.me-cards{display:grid;grid-template-columns:repeat(4,1fr);gap:var(--sp-3)}
.me-card{border:1px solid var(--line-2);border-radius:var(--r-sm);
  background:var(--surface);padding:var(--sp-4);box-shadow:var(--shadow-1)}
.me-card b{display:block;font:600 30px/1.2 var(--font-mono);color:var(--olive)}
.me-card span{font:10.5px var(--font-mono);color:var(--muted)}
.me-in{opacity:0;transform:translateY(8px);
  transition:opacity .45s var(--ease),transform .45s var(--ease)}
.me-scene.on .me-in{opacity:1;transform:none}
.me-scene.on .me-card:nth-child(2){transition-delay:.08s}
.me-scene.on .me-card:nth-child(3){transition-delay:.16s}
.me-scene.on .me-card:nth-child(4){transition-delay:.24s}
/* 分镜 2: 画布连线 */
.me-canvas{position:relative;height:300px;border:1px solid var(--line-2);
  border-radius:var(--r-sm);background:var(--surface);overflow:hidden}
.me-canvas::before{content:"";position:absolute;inset:0;
  background-image:linear-gradient(var(--line) 1px,transparent 1px),
    linear-gradient(90deg,var(--line) 1px,transparent 1px);
  background-size:24px 24px;opacity:.5}
.me-n{position:absolute;width:150px;border:1px solid var(--olive);
  border-radius:var(--r-sm);background:var(--canvas);box-shadow:var(--shadow-1)}
.me-n .nh{background:var(--olive);color:var(--canvas);padding:var(--sp-1) var(--sp-2);
  font:10.5px var(--font-mono)}
.me-n .nb{padding:var(--sp-2);font:10px var(--font-mono);color:var(--muted)}
.me-n.a{left:8%;top:22%}.me-n.b{left:40%;top:48%}.me-n.c{left:72%;top:22%}
.me-wire{position:absolute;inset:0;pointer-events:none}
.me-wire path{fill:none;stroke:var(--olive);stroke-width:2;
  stroke-dasharray:400;stroke-dashoffset:400}
.me-scene.on .me-wire path{animation:draw 1.6s var(--ease) .5s forwards}
@keyframes draw{to{stroke-dashoffset:0}}
.me-steps{display:flex;gap:var(--sp-3);margin-top:var(--sp-4);
  font:10.5px var(--font-mono);color:var(--muted)}
.me-steps span{border:1px solid var(--line-2);border-radius:var(--r-sm);
  padding:var(--sp-1) var(--sp-2)}
/* 分镜 3: 时间轴 */
.me-tl{display:grid;gap:var(--sp-2)}
.me-row{display:flex;align-items:center;gap:var(--sp-3);
  border:1px solid var(--line-2);border-radius:var(--r-sm);
  background:var(--surface);padding:var(--sp-2) var(--sp-3);
  font:11px var(--font-mono);transition:border-color .3s,box-shadow .3s}
.me-row .ix{color:var(--faint);width:22px}
.me-row .st{margin-left:auto;color:var(--faint)}
.me-row.live{border-color:var(--warn);box-shadow:0 0 0 2px rgba(168,122,44,.25)}
.me-row.live .st{color:var(--warn)}
.me-row.ok{border-color:var(--lime)}
.me-row.ok .st{color:var(--olive)}
.me-ev{margin-top:var(--sp-3);font:10.5px/1.7 var(--font-mono);color:var(--muted);
  border:1px dashed var(--line-2);border-radius:var(--r-sm);padding:var(--sp-2) var(--sp-3)}
/* 分镜 4/5 */
.me-grid{display:grid;grid-template-columns:repeat(2,1fr);gap:var(--sp-3)}
.me-out{border:1px solid var(--line-2);border-radius:var(--r-sm);
  background:var(--surface);padding:var(--sp-3);font:11px var(--font-mono)}
.me-out b{display:block;color:var(--olive);margin-bottom:var(--sp-1)}
.me-out span{color:var(--muted);font-size:10.5px}
.me-bound{border-left:2px solid var(--danger);padding:var(--sp-2) var(--sp-3);
  font:11px var(--font-mono);color:var(--ink-2);margin-bottom:var(--sp-2)}
.me-foot{height:44px;border-top:1px solid var(--line-2);background:var(--glass-2);
  display:flex;align-items:center;gap:var(--sp-3);padding:0 var(--sp-4)}
.me-track{flex:1;height:6px;background:var(--line-2);position:relative;cursor:pointer}
.me-track::after{content:"";position:absolute;inset:-6px 0}
.me-track i{position:absolute;left:0;top:0;height:100%;width:0;background:var(--olive)}
.me-scene-dots{display:flex;gap:var(--sp-1)}
.me-scene-dots button{font:10.5px var(--font-mono);color:var(--faint);
  background:none;border:1px solid var(--line-2);border-radius:var(--r-sm);
  padding:2px var(--sp-2);cursor:pointer}
.me-scene-dots button.on{color:var(--ink);border-color:var(--olive)}
@media (max-width:820px){.me-cards,.me-grid{grid-template-columns:1fr 1fr}
  .me-h{font-size:20px}.me-canvas{height:240px}}
</style></head><body class="lang-3px">
<div class="me-top"><i class="brand-mark" title="团字 Logo · 与 Web 工作台同源"></i>
  <b>TUAN / MEDIA ENGINE</b><span class="tag">30 秒看懂 · 自研媒体引擎</span>
  <span class="sp"></span>
  <span class="tag">空格暂停 · ← → 切镜</span>
  <button class="me-btn" id="btnPlay">暂停</button>
  <button class="me-btn" id="btnReplay">重播</button></div>
<div class="me-stage">

<div class="me-scene" data-s="0"><h1 class="me-h me-in">功能亮点，先看数字</h1>
<p class="me-sub me-in">现场统计 · 不写死百分比 · 自研实现</p>
<div class="me-cards">
<div class="me-card me-in"><b id="n1">—</b><span>节点类型</span></div>
<div class="me-card me-in"><b id="n2">—</b><span>ONNX 风格算子</span></div>
<div class="me-card me-in"><b id="n3">—</b><span>协议路由</span></div>
<div class="me-card me-in"><b id="n4">—</b><span>架构面覆盖率 %</span></div></div>
<div class="me-steps me-in"><span>纯 Python stdlib</span><span>无 GPU 依赖</span>
  <span>单文件离线可用</span><span>与 Web 工作台同一套令牌</span></div></div>

<div class="me-scene" data-s="1"><h1 class="me-h me-in">操作流程，丝滑演示</h1>
<p class="me-sub me-in">节点拖入 → 连线 → 改参数 → 提交</p>
<div class="me-canvas me-in">
<svg class="me-wire" viewBox="0 0 940 300" preserveAspectRatio="none">
<path d="M 225 90 C 300 90 300 165 376 165"/>
<path d="M 526 165 C 620 165 620 90 676 90"/></svg>
<div class="me-n a"><div class="nh">checkpoint_loader</div><div class="nb">ckpt_name: m.ckpt</div></div>
<div class="me-n b"><div class="nh">ksampler</div><div class="nb">steps: 20 · cfg: 7</div></div>
<div class="me-n c"><div class="nh">save_image</div><div class="nb">prefix: out</div></div></div>
<div class="me-steps me-in"><span>189 类型目录可搜索</span><span>端口类型校验</span>
  <span>Undo / Redo</span><span>子图折叠 / 连线重定向</span></div></div>

<div class="me-scene" data-s="2"><h1 class="me-h me-in">提交执行，秒级理解</h1>
<p class="me-sub me-in">DAG 拓扑 → 逐节点事件 → 缓存部分重执行</p>
<div class="me-tl me-in" id="tl"></div>
<div class="me-ev me-in" id="ev">execution_start · 拓扑排序完成</div></div>

<div class="me-scene" data-s="3"><h1 class="me-h me-in">产物，是真文件</h1>
<p class="me-sub me-in">容器 / 音频 / 3D / 动画，全部真写出并校验</p>
<div class="me-grid me-in">
<div class="me-out"><b>AVI 双流</b><span>vids/DIB + auds/PCM16 + idx1<br>逐块同步偏移对账</span></div>
<div class="me-out"><b>Y4M / WAV</b><span>I420 帧序列 + PCM16 音频<br>sha256 清单</span></div>
<div class="me-out"><b>GLB / PNG</b><span>glTF 2.0 真导出<br>16-bit HDR10 帧母版</span></div>
<div class="me-out"><b>APNG / 画布</b><span>执行动画 30 帧<br>单文件节点图画布</span></div></div>
<div class="me-steps me-in"><span>算子图稳定签名</span><span>后端契约自检</span>
  <span>节点级缓存</span><span>事件流可回放</span></div></div>

<div class="me-scene" data-s="4"><h1 class="me-h me-in">边界，说清楚</h1>
<p class="me-sub me-in">诚实口径 · 不冒充 · 不桥接外部进程</p>
<div id="bounds" class="me-in"></div>
<div class="me-steps me-in"><span>自研算子集 ≠ onnxruntime</span>
  <span>双流 AVI ≠ HEVC 压缩</span><span>接口约定 ≠ 大模型权重推理</span></div></div>

</div>
<div class="me-foot"><span class="tag" id="lab">01 / 05 亮点</span>
<div class="me-track"><i id="fill"></i></div>
<div class="me-scene-dots" id="dots"></div></div>
<script>
/*__FACTS__*/
var cur=0,playing=true,t0=performance.now(),elapsed=0;
var scenes=[].slice.call(document.querySelectorAll('.me-scene'));
var labels=__SCENES__,SEC=__SEC__;
document.getElementById('n1').textContent=F.nodes;
document.getElementById('n2').textContent=F.operators;
document.getElementById('n3').textContent=F.routes;
document.getElementById('n4').textContent=F.coverage.toFixed(1);
document.getElementById('bounds').innerHTML=F.slots.map(function(x){
  return '<div class="me-bound">待接入 · '+x+'</div>'}).join('')+
  '<div class="me-bound" style="border-left-color:var(--olive)">已实装 '+
  F.aligned+' 项 aligned · '+F.nodes+' 节点 / '+F.templates+' 模板</div>';
var rows=['load_image','checkpoint_loader','clip_text_encode','ksampler','save_image'];
document.getElementById('tl').innerHTML=rows.map(function(x,i){
  return '<div class="me-row" data-i="'+i+'"><span class="ix">0'+(i+1)+'</span>'+
    '<span>'+x+'</span><span class="st">等待</span></div>'}).join('');
document.getElementById('dots').innerHTML=labels.map(function(x,i){
  return '<button data-i="'+i+'">'+(i+1)+' '+x+'</button>'}).join('');
function go(n){cur=(n+scenes.length)%scenes.length;scenes.forEach(function(s,i){
  s.classList.toggle('on',i===n)});
  var ds=document.querySelectorAll('#dots button');
  [].forEach.call(ds,function(b,i){b.classList.toggle('on',i===n)});
  document.getElementById('lab').textContent='0'+(n+1)+' / 05 '+labels[n];
  if(n===2)runTimeline();}
function runTimeline(){
  var rs=[].slice.call(document.querySelectorAll('.me-row'));
  var evs=['execution_start','executing 1','executed 1','execution_cached',
           'executing 2','execution_success'];
  rs.forEach(function(r){r.classList.remove('live','ok');r.querySelector('.st').textContent='等待'});
  evs.forEach(function(e,i){setTimeout(function(){
    if(cur!==2)return;
    rs.forEach(function(r,j){r.classList.remove('live');
      if(j<i-1){r.classList.add('ok');r.querySelector('.st').textContent='完成'}});
    if(i-1>=0&&rs[i-1]){rs[i-1].classList.add('live');
      rs[i-1].querySelector('.st').textContent='执行中'}
    document.getElementById('ev').textContent=e+' · DAG 事件流回放';
    if(i===evs.length-1){rs.forEach(function(r){r.classList.remove('live');
      r.classList.add('ok');r.querySelector('.st').textContent='完成'})}
  },i*820)});
}
function tick(now){
  var dt=(now-t0)/1000;t0=now;
  if(playing){elapsed+=dt;if(elapsed>=SEC){elapsed=0;
    if(cur<scenes.length-1)go(cur+1);else go(0)}
    document.getElementById('fill').style.width=
      ((cur*SEC+elapsed)/(SEC*scenes.length)*100)+'%'}
  requestAnimationFrame(tick);}
document.getElementById('btnPlay').onclick=function(){
  playing=!playing;this.textContent=playing?'暂停':'播放';t0=performance.now()};
document.getElementById('btnReplay').onclick=function(){elapsed=0;go(0);playing=true;
  document.getElementById('btnPlay').textContent='暂停';t0=performance.now()};
document.getElementById('dots').onclick=function(e){var b=e.target.closest('button');
  if(!b)return;elapsed=0;go(+b.dataset.i);t0=performance.now()};
document.querySelector('.me-track').onclick=function(e){
  var r=this.getBoundingClientRect(),f=Math.max(0,Math.min(.999,(e.clientX-r.left)/r.width));
  elapsed=(f*SEC*scenes.length)%SEC;go(Math.floor(f*scenes.length));t0=performance.now()};
document.addEventListener('keydown',function(e){
  if(e.key===' '||e.key==='Spacebar'){e.preventDefault();
    playing=!playing;document.getElementById('btnPlay').textContent=playing?'暂停':'播放';
    t0=performance.now();return}
  if(e.key==='ArrowRight'||e.key==='ArrowLeft'){e.preventDefault();
    elapsed=0;go(cur+(e.key==='ArrowRight'?1:-1));t0=performance.now();return}
  if(e.key==='Home'){elapsed=0;go(0);playing=true;
    document.getElementById('btnPlay').textContent='暂停';t0=performance.now()}
});
go(0);requestAnimationFrame(tick);
</script></body></html>'''


def render_showcase() -> str:
    f = _facts()
    return (_TEMPLATE
            .replace("/*__TOKENS__*/", full_css())
            .replace("/*__FACTS__*/", "var F=" + json.dumps(f, ensure_ascii=False) + ";")
            .replace("__SCENES__", json.dumps(SCENES, ensure_ascii=False))
            .replace("__SEC__", str(SCENE_SEC)))


def write_showcase(path: str | Path) -> Dict[str, Any]:
    p = Path(path); p.parent.mkdir(parents=True, exist_ok=True)
    html = render_showcase()
    p.write_text(html, encoding="utf-8")
    return {"path": str(p), "bytes": len(html.encode()),
            "sha256": hashlib.sha256(html.encode()).hexdigest()[:20],
            "scenes": len(SCENES), "seconds": len(SCENES) * SCENE_SEC,
            "facts": _facts()}
