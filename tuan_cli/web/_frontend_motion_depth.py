# -*- coding: utf-8 -*-
"""Web 工作台 · DSH 动效深度层 v4(滚动联动 / 拖拽 / 慢放时间轴)。

来源与许可
----------
``deepseek-ai/deepseek-harness`` tag ``dsh-v0.4.0-rc.2``(MIT,
Copyright (c) 2026 DeepSeek) 完整源码。v3 已把 12 条关键帧与主体几何落到
可见元素; 本层继续攻「动画效果与布局」中更深的三个部分, 全部来自源码精读:

1. **滚动驱动的动效**: ``ui-chat/src/client/chat/TurnNavigator.tsx`` 的
   "Fixed-pitch virtual turn rail with independent activation and scroll
   controls" / ``pitch`` / ``fade band`` / ``publishOffset`` / ``scrollToTurn``。
   v3 的侧轨是静态几何, v4 让它随会话滚动真正活起来。
2. **拖拽帧时钟**: ``ui-dockkit/src/client/components/FloatLayer.tsx`` 的
   ``draggedRect`` / ``movedRect`` / ``resizedRect`` / ``FLOAT_MIN_SIZE`` /
   ``requestAnimationFrame(frame)``; 只做视觉位移与回弹, 不改布局真源。
3. **时间轴可观测**: 上游所有动效常数需要能被"看见", v4 提供慢放与动画快照。

新复刻的关键帧(本轮从源码逐个提取)
------------------------------------
==================================================  ==========================
``ui-attachment/FileCard.module.css``                file-card-spin 0.8s / file-card-progress 1.2s
``ui-attachment/MessageImage.module.css``            spinner-rotate 0.9s
``ui-attachment/ComposerAttachments.module.css``     image-upload-progress 1.2s
``ui-input-trigger/MenuView.module.css``             dsh-menu-skeleton 2s cubic-bezier(.36,0,.64,1)
``ui-agent-preset/ComposerPresetNotice.module.css``  notice-in 200ms ease-out
``ui-plugin-manager/MyPluginsWorkspace.module.css``  dsh-plugin-highlight 2400ms
``ui-conversation/skeleton/EmptyHero.tsx``           fin/flutter 1.6s 周期
``ui-account-notifications/AccountNotifications``    transform 250ms ease-out
``ui-message-feedback/FeedbackDialog.module.css``    120ms 三属性过渡
``ui-attachment/AttachmentRail.module.css``          opacity 0.2s ease-in-out
==================================================  ==========================

硬约束: 不新增根定义、不改冻结令牌、不动 logo、不注册/调用任何 ``/api/``
端点、零外链、幂等、减少动态与能力缺失自动降级、CUA 面板仍是最后一个裸
script 块; 默认零成本(不采样、不留环形缓冲), 诊断需显式开启。
"""
from __future__ import annotations

MOTION_DEPTH_MARK = 'data-tm4="motion-depth"'

MOTION_DEPTH_CSS = r'''
/* ==========================================================================
   Tuan Web 工作台 · DSH 动效深度层 v4 (派生令牌只挂 html)
   ========================================================================== */
html{
  --tm4-turn-pitch:24px;          /* TurnNavigator fixed pitch */
  --tm4-turn-fade-band:32px;      /* fade band the mask reserves */
  --tm4-spin:0.8s;                /* FileCard file-card-spin */
  --tm4-progress:1.2s;            /* FileCard / ComposerAttachments progress */
  --tm4-spinner:0.9s;             /* MessageImage spinner-rotate */
  --tm4-menu-skeleton:2s;         /* MenuView dsh-menu-skeleton */
  --tm4-menu-ease:cubic-bezier(0.36,0,0.64,1);
  --tm4-notice:200ms;             /* ComposerPresetNotice notice-in */
  --tm4-highlight:2400ms;         /* MyPluginsWorkspace dsh-plugin-highlight */
  --tm4-fin:1.6s;                 /* EmptyHero tail/fin period */
  --tm4-transform:250ms;          /* AccountNotifications transform */
  --tm4-feedback:120ms;           /* FeedbackDialog */
  --tm4-rail-opacity:0.2s;        /* AttachmentRail opacity */
  --tm4-drag-min:170px;           /* dockkit FLOAT_MIN_SIZE */
}

/* ==========================================================================
   §R1 TurnNavigator: 固定刻度虚拟轨 + 渐隐带 + 激活态
   ========================================================================== */
.tm4-turn-frame{
  position:absolute;inset:0;pointer-events:none;
  -webkit-mask-image:linear-gradient(180deg,transparent 0,#000 var(--tm4-turn-fade-band),
    #000 calc(100% - var(--tm4-turn-fade-band)),transparent 100%);
  mask-image:linear-gradient(180deg,transparent 0,#000 var(--tm4-turn-fade-band),
    #000 calc(100% - var(--tm4-turn-fade-band)),transparent 100%);
}
.tm4-turn-strip{
  position:absolute;left:0;right:0;top:50%;transform:translateY(-50%);
  display:flex;flex-direction:column;align-items:flex-end;gap:0;
}
.tm4-mark{
  width:2px;height:2px;flex:none;border-radius:2px;
  background:var(--line-2);
  margin-bottom:calc(var(--tm4-turn-pitch) - 2px);
  transition:height var(--tm4-transform) ease-out,
             background-color var(--tm4-transform) ease-out,
             opacity var(--tm4-rail-opacity) ease-in-out;
  opacity:.65;
}
.tm4-mark.on{height:10px;background:var(--olive);opacity:1}
.tm4-mark.near{height:6px;background:color-mix(in srgb,var(--olive) 55%,var(--line-2))}
.tm4-turn-frame.tm4-scrolling{--tm4-turn-fade-band:44px}

/* ==========================================================================
   §D1 dockkit FloatLayer: 拖拽视觉位移与落位回弹
   ========================================================================== */
.tm4-dragging{will-change:transform;cursor:grabbing}
@keyframes tm4DragLand{
  from{transform:var(--tm4-drag-from,translate(0,0))}
  to{transform:none}
}
.tm4-drag-land{animation:tm4DragLand var(--tm4-transform) ease-out both}
.tm4-drop-hint{
  position:absolute;inset:6px;border-radius:var(--r-brand);pointer-events:none;
  box-shadow:inset 0 0 0 2px color-mix(in srgb,var(--olive) 40%,transparent);
  animation:tm4DockHintIn var(--tm4-notice) ease-out both;
}
@keyframes tm4DockHintIn{from{opacity:0;transform:scale(.98)}to{opacity:1;transform:none}}

/* ==========================================================================
   §K1 上游真实关键帧复刻(本轮新增)
   ========================================================================== */
@keyframes tm4FileCardSpin{to{transform:rotate(360deg)}}
@keyframes tm4FileCardProgress{from{transform:translateX(-70%)}to{transform:translateX(220%)}}
@keyframes tm4SpinnerRotate{to{transform:rotate(360deg)}}
@keyframes tm4ImageUploadProgress{from{transform:translateX(-70%)}to{transform:translateX(220%)}}
@keyframes tm4MenuSkeleton{0%{opacity:1}40%{opacity:.6}80%,100%{opacity:1}}
@keyframes tm4NoticeIn{from{opacity:0;transform:translateY(4px)}}
@keyframes tm4PluginHighlight{
  0%,55%{box-shadow:inset 0 0 0 2px color-mix(in srgb,var(--olive) 40%,transparent)}
  100%{box-shadow:inset 0 0 0 0 transparent}
}
@keyframes tm4FinFlutter{
  0%,100%{transform:none}
  35%{transform:rotate(-4deg) translate(-.4px,-.9px)}
  70%{transform:rotate(1.6deg) translate(.3px,.2px)}
}

/* 宿主演示件: 让每条关键帧都有可见落点 */
.tm4-chip{
  display:inline-grid;place-items:center;width:34px;height:34px;
  border-radius:var(--r-xs);background:var(--sunken);
  box-shadow:inset 0 0 0 1px var(--hair);overflow:hidden;position:relative;
}
.tm4-chip.tm4-spin{animation:tm4FileCardSpin var(--tm4-spin) linear infinite}
.tm4-chip.tm4-spinner{animation:tm4SpinnerRotate var(--tm4-spinner) linear infinite}
.tm4-chip.tm4-progress::after,.tm4-chip.tm4-upload::after{
  content:"";position:absolute;inset:0 auto 0 0;width:40%;
  background:linear-gradient(90deg,transparent,var(--olive),transparent);
}
.tm4-chip.tm4-progress::after{
  animation:tm4FileCardProgress var(--tm4-progress) ease-in-out infinite alternate}
.tm4-chip.tm4-upload::after{
  animation:tm4ImageUploadProgress var(--tm4-progress) ease-in-out infinite alternate}
.tm4-chip.tm4-skeleton{
  animation:tm4MenuSkeleton var(--tm4-menu-skeleton) var(--tm4-menu-ease) infinite}
.tm4-chip.tm4-highlight{
  animation:tm4PluginHighlight var(--tm4-highlight) ease-out both}
.tm4-chip.tm4-fin{
  animation:tm4FinFlutter var(--tm4-fin) ease-in-out infinite}
.tm4-notice{
  padding:6px 10px;border-radius:var(--r-xs);font-size:11px;
  background:var(--glass-2);box-shadow:var(--glass-hi),var(--shadow-1);
  animation:tm4NoticeIn var(--tm4-notice) ease-out both;
}
.tm4-feedback{
  transition:background-color var(--tm4-feedback) ease,
             border-color var(--tm4-feedback) ease,color var(--tm4-feedback) ease;
}

/* ==========================================================================
   §T1 时间轴控制条(追加进 v3 检视台, 不新建浮层)
   ========================================================================== */
.tm4-depth-group{
  margin-top:8px;padding-top:8px;box-shadow:inset 0 1px 0 var(--hair);
  font-size:11px;color:var(--faint);letter-spacing:.03em;
}
.tm4-speed{display:flex;align-items:center;gap:5px;padding:6px 0}
.tm4-speed small{font:10px/1 var(--font-mono);color:var(--faint);flex:1}
.tm4-speed button{
  border:0;border-radius:var(--r-xs);padding:4px 7px;cursor:pointer;font-size:10px;
  background:var(--sunken);color:var(--ink-2);box-shadow:inset 0 0 0 1px var(--hair);
  transition:background-color var(--tm4-feedback) ease}
.tm4-speed button.on{background:var(--accent-soft);color:var(--ink)}
.tm4-snapshot{
  font:10px/1.5 var(--font-mono);color:var(--faint);
  padding:4px 0 8px;white-space:pre-wrap;max-height:96px;overflow:auto;
}

/* ==========================================================================
   §F1 降级
   ========================================================================== */
html[data-tm4-motion="0"] *,html[data-tm4-motion="0"] *::before,html[data-tm4-motion="0"] *::after{
  animation-duration:0ms!important;animation-iteration-count:1!important;
  transition-duration:0ms!important}
@media (prefers-reduced-motion: reduce){
  .tm4-mark,.tm4-drag-land,.tm4-drop-hint,.tm4-chip,.tm4-notice{animation:none!important;transition:none!important}
}
'''

MOTION_DEPTH_JS = r'''
(function(){
  'use strict';
  var D = window.__TUAN_MOTION_DEPTH__ = {
    version:'4.0.0', source:'dsh-v0.4.0-rc.2 (MIT)', applied:[], played:[]
  };
  var $ = function(s,r){return (r||document).querySelector(s)};
  var $$ = function(s,r){return Array.prototype.slice.call((r||document).querySelectorAll(s))};
  var root = document.documentElement, body = document.body;
  if(!body){D.disabled='no-body';return}
  var CAP = {raf:typeof requestAnimationFrame==='function',
             getAnims:typeof document.getAnimations==='function',
             mo:typeof MutationObserver==='function',
             waapi:typeof Element.prototype.animate==='function',
             mm:typeof window.matchMedia==='function'};
  var reduce = CAP.mm ? matchMedia('(prefers-reduced-motion: reduce)') : {matches:false};
  D.cap = CAP;
  if(!CAP.raf || !CAP.mm){D.disabled='capability';return}
  var live = function(){return CFG.motion && !reduce.matches};
  var KEY = 'tuan-workbench.motion-depth.v4';
  var CFG = {motion:true, rail:true, drag:true, auto:true};
  try{
    var saved = JSON.parse(localStorage.getItem(KEY) || 'null');
    if(saved && typeof saved==='object') Object.keys(CFG).forEach(function(k){
      if(typeof saved[k]===typeof CFG[k]) CFG[k]=saved[k];
    });
  }catch(e){}
  function apply(){
    root.setAttribute('data-tm4-motion',(CFG.motion && !reduce.matches)?'1':'0');
    D.cfg=CFG; D.reduced=reduce.matches;
  }
  apply();
  if(reduce.addEventListener) reduce.addEventListener('change',apply);
  D.configure=function(p){
    if(!p||typeof p!=='object') return D.cfg;
    Object.keys(CFG).forEach(function(k){if(typeof p[k]===typeof CFG[k]) CFG[k]=p[k]});
    apply(); try{localStorage.setItem(KEY,JSON.stringify(CFG))}catch(e){}
    if(CFG.rail) buildRail(); return D.cfg;
  };

  /* ======================================================================
     §R2 TurnNavigator: 固定刻度虚拟轨, 滚动联动 publishOffset
     上游: pitch 固定 / fade band / scrollToTurn / 独立激活与滚动控制。
     ====================================================================== */
  var frame=null, strip=null, marks=[], active=-1, scrollEnd=0;
  var PITCH=24, FADE=32;
  function buildRail(){
    var rail=$('.tm3-turn-rail');
    if(!CFG.rail || !rail){ if(frame){frame.remove();frame=null;strip=null;marks=[]} return }
    if(!frame){
      frame=document.createElement('div'); frame.className='tm4-turn-frame';
      strip=document.createElement('div'); strip.className='tm4-turn-strip';
      frame.appendChild(strip); rail.appendChild(frame);
    }
    var n = Math.max(6, Math.min(40, $$('.msg').length || 8));
    while(marks.length < n){
      var m=document.createElement('div'); m.className='tm4-mark'; strip.appendChild(m); marks.push(m);
    }
    while(marks.length > n){ marks.pop().remove() }
    D.rail={pitch:PITCH, fadeBand:FADE, marks:marks.length};
  }
  function publishOffset(top, scrolling){
    if(!frame || !marks.length) return null;
    var convo=$('#convo'); if(!convo) return null;
    var floor=Math.max(1, convo.scrollHeight - convo.clientHeight);
    var idx=Math.round((top/floor)*(marks.length-1));
    idx=Math.max(0,Math.min(marks.length-1,idx));
    if(idx!==active){
      marks.forEach(function(m,i){
        m.classList.toggle('on',i===idx);
        m.classList.toggle('near',Math.abs(i-idx)===1);
      });
      active=idx;
    }
    frame.classList.toggle('tm4-scrolling',!!scrolling);
    strip.style.transform='translateY(calc(-50% + ' + (-idx*PITCH/4) + 'px))';
    return idx;
  }
  D.publishOffset=publishOffset;
  D.scrollToTurn=function(turn){
    var convo=$('#convo'); if(!convo || !marks.length) return false;
    var floor=Math.max(1,convo.scrollHeight-convo.clientHeight);
    var top=(Math.max(0,Math.min(marks.length-1,turn))/(marks.length-1))*floor;
    if(convo.scrollTo) convo.scrollTo({top:top,behavior:reduce.matches?'instant':'smooth'});
    else convo.scrollTop=top;
    return publishOffset(top,true);
  };
  buildRail();
  var convo=$('#convo');
  if(convo && CFG.auto){
    convo.addEventListener('scroll',function(){
      if(!live()) return;
      if(scrollEnd) clearTimeout(scrollEnd);
      publishOffset(convo.scrollTop,true);
      scrollEnd=setTimeout(function(){publishOffset(convo.scrollTop,false)},140);
    },{passive:true});
    if(CAP.mo){
      var mo=new MutationObserver(function(){ if(CFG.rail) buildRail() });
      mo.observe(convo,{childList:true,subtree:true});
    }
    publishOffset(convo.scrollTop,false);
    D.applied.push('auto:turn-rail-scroll');
  }

  /* ======================================================================
     §D2 dockkit FloatLayer: 拖拽帧时钟(纯视觉, 不改布局真源)
     movedRect / resizedRect / FLOAT_MIN_SIZE 的语义: 一个 rAF 驱动位移,
     松手用 250ms ease-out 落位回弹(AccountNotifications transform 常数)。
     ====================================================================== */
  var dragState=null;
  function draggedRect(dx,dy){ return {dx:dx,dy:dy} }
  function initDrag(el){
    if(!el || !CFG.drag) return;
    el.addEventListener('pointerdown',function(e){
      if(!live() || e.button!==0) return;
      dragState={x:e.clientX,y:e.clientY,dx:0,dy:0,raf:0};
      el.classList.add('tm4-dragging');
      var hint=document.createElement('div');hint.className='tm4-drop-hint';
      var dock=$('#dock'); if(dock){dock.appendChild(hint);dragState.hint=hint}
      e.preventDefault();
    });
    window.addEventListener('pointermove',function(e){
      if(!dragState) return;
      var r=draggedRect(e.clientX-dragState.x,e.clientY-dragState.y);
      dragState.dx=r.dx;dragState.dy=r.dy;
      if(dragState.raf) return;
      dragState.raf=requestAnimationFrame(function(){
        if(!dragState) return; dragState.raf=0;
        var host=$('#dock'); if(host)
          host.style.transform='translate('+dragState.dx+'px,'+dragState.dy+'px)';
      });
    });
    window.addEventListener('pointerup',function(){
      if(!dragState) return;
      var d=dragState;dragState=null;
      if(d.raf) cancelAnimationFrame(d.raf);
      var host=$('#dock'), el2=el;
      el2.classList.remove('tm4-dragging');
      if(d.hint) d.hint.remove();
      if(host){
        host.style.setProperty('--tm4-drag-from','translate('+d.dx+'px,'+d.dy+'px)');
        host.style.transform='';
        host.classList.remove('tm4-drag-land'); void host.offsetWidth;
        host.classList.add('tm4-drag-land');
        setTimeout(function(){host.classList.remove('tm4-drag-land');
          host.style.removeProperty('--tm4-drag-from')},300);
      }
    });
  }
  if(CFG.drag){ initDrag($('#dockTabs')); D.applied.push('float-drag') }

  /* ======================================================================
     §T2 时间轴: 慢放 / 动画快照 / 诊断
     ====================================================================== */
  var speed=1, speedRaf=0;
  D.speed = speed;
  function syncAnims(){
    if(!CAP.getAnims) return 0;
    var list=document.getAnimations(), n=0;
    list.forEach(function(a){ if(a.playbackRate!==speed){a.playbackRate=speed;n++} });
    return list.length;
  }
  D.setSpeed=function(rate,ms){
    speed=Math.max(.1,Math.min(2,rate||1));
    D.speed=speed;
    if(!CAP.getAnims) return 0;
    var n=syncAnims();
    if(speedRaf) cancelAnimationFrame(speedRaf);
    if(speed!==1){
      var until=Date.now()+(ms||6000);
      var loop=function(){
        if(Date.now()>until){speedRaf=0;return}
        syncAnims(); speedRaf=requestAnimationFrame(loop);
      };
      speedRaf=requestAnimationFrame(loop);
    }
    return n;
  };
  D.snapshot=function(){
    if(!CAP.getAnims) return [];
    return document.getAnimations().slice(0,40).map(function(a){
      return {name:a.animationName||'',state:a.playState,rate:a.playbackRate};
    });
  };

  /* ======================================================================
     §K2 8 条新关键帧 → 可播放动效(挂真实 DOM 落点)
     ====================================================================== */
  var MOTIONS=[
    {id:'file-card-spin',name:'文件卡旋转 0.8s',dur:'0.8s',up:'FileCard.file-card-spin',cls:'tm4-spin'},
    {id:'file-card-progress',name:'文件卡进度 1.2s',dur:'1.2s',up:'FileCard.file-card-progress',cls:'tm4-progress'},
    {id:'spinner-rotate',name:'图片加载旋 0.9s',dur:'0.9s',up:'MessageImage.spinner-rotate',cls:'tm4-spinner'},
    {id:'image-upload-progress',name:'上传进度 1.2s',dur:'1.2s',up:'ComposerAttachments.image-upload-progress',cls:'tm4-upload'},
    {id:'menu-skeleton',name:'菜单骨架 2s',dur:'2s',up:'MenuView.dsh-menu-skeleton',cls:'tm4-skeleton'},
    {id:'plugin-highlight',name:'插件高亮 2400ms',dur:'2400ms',up:'MyPluginsWorkspace.dsh-plugin-highlight',cls:'tm4-highlight'},
    {id:'fin-flutter',name:'尾鳍摆动 1.6s',dur:'1.6s',up:'EmptyHero fin/flutter',cls:'tm4-fin'},
    {id:'notice-in',name:'预设提示 200ms',dur:'200ms',up:'ComposerPresetNotice.notice-in',cls:null}
  ];
  D.motions=MOTIONS.map(function(m){return {id:m.id,name:m.name,dur:m.dur,up:m.up}});
  D.play=function(id){
    var m=MOTIONS.filter(function(x){return x.id===id})[0]; if(!m) return false;
    var ok=false;
    if(m.cls){
      var host=$('#dock')||body;
      var chip=document.createElement('div');
      chip.className='tm4-chip '+m.cls;
      chip.style.cssText='position:absolute;left:14px;bottom:14px;z-index:71';
      host.appendChild(chip);
      setTimeout(function(){chip.remove()},2600);
      ok=true;
    } else {
      var n=document.createElement('div');n.className='tm4-notice';
      n.style.cssText='position:absolute;left:14px;bottom:14px;z-index:71';
      n.textContent='智能体模式 · 预设已切换';
      ($('#dock')||body).appendChild(n);
      setTimeout(function(){n.remove()},1400);
      ok=true;
    }
    D.played.push({id:id,ok:ok,at:Date.now()});
    if(D.played.length>80) D.played.shift();
    return ok;
  };

  /* ======================================================================
     §U1 追加进 v3 检视台: 8 条动效 + 慢放控制 + 动画快照
     ====================================================================== */
  var lab=$('.tm3-lab-body');
  if(lab){
    var g=document.createElement('div');g.className='tm4-depth-group';
    g.textContent='深度动效 · v4 (滚动/拖拽/时间轴)';lab.appendChild(g);
    MOTIONS.forEach(function(m){
      var row=document.createElement('div');row.className='tm3-lab-row';
      var s=document.createElement('span');s.textContent=m.name;
      var small=document.createElement('small');small.textContent=m.dur;
      var b=document.createElement('button');b.className='tm3-lab-btn';b.type='button';b.textContent='播放';
      b.addEventListener('click',function(){var ok=D.play(m.id);b.textContent=ok?'已播放':'缺目标';
        setTimeout(function(){b.textContent='播放'},900)});
      row.appendChild(s);row.appendChild(small);row.appendChild(b);lab.appendChild(row);
    });
    var sp=document.createElement('div');sp.className='tm4-speed';
    var lab2=document.createElement('small');lab2.textContent='慢放';sp.appendChild(lab2);
    [[.25,'0.25×'],[.5,'0.5×'],[1,'1×']].forEach(function(p){
      var b=document.createElement('button');b.type='button';b.textContent=p[1];
      if(p[0]===1) b.classList.add('on');
      b.addEventListener('click',function(){
        D.setSpeed(p[0]); $$('.tm4-speed button').forEach(function(x){x.classList.remove('on')});
        b.classList.add('on'); snap();
      });
      sp.appendChild(b);
    });
    lab.appendChild(sp);
    var snapEl=document.createElement('div');snapEl.className='tm4-snapshot';lab.appendChild(snapEl);
    function snap(){
      var a=D.snapshot();
      snapEl.textContent='时间轴 '+a.length+' 个动画 · 慢放 '+D.speed+'×\n'+
        (D.rail?'轮次轨 '+D.rail.marks+' 刻度 / pitch '+D.rail.pitch+'px / fade '+D.rail.fadeBand+'px':'轮次轨 关');
    }
    snap();
    D.applied.push('lab:8-motions','lab:timeline');
  }

  /* ======================================================================
     §D3 诊断(显式开启才留轨迹)
     ====================================================================== */
  D.constants={
    turnNavigator:{pitch:PITCH,fadeBand:FADE},
    fileCard:{spin:'0.8s',progress:'1.2s'},
    messageImage:{spinner:'0.9s'},
    composerAttachments:{imageUploadProgress:'1.2s'},
    menuView:{skeleton:'2s',easing:'cubic-bezier(0.36, 0, 0.64, 1)'},
    composerPresetNotice:{noticeIn:'200ms ease-out'},
    myPluginsWorkspace:{highlight:'2400ms'},
    emptyHero:{period:'1.6s'},
    accountNotifications:{transform:'250ms ease-out'},
    feedbackDialog:{transition:'120ms'},
    attachmentRail:{opacity:'0.2s ease-in-out'},
    floatLayer:{minSize:'170px'}
  };
  D.diagnose=function(on){
    if(!on){D.trace=null;return D}
    D.trace={t:Date.now(),cfg:CFG,cap:CAP,reduced:reduce.matches,
             applied:D.applied.slice(),played:D.played.slice(),rail:D.rail,
             speed:D.speed,constants:D.constants,snapshot:D.snapshot()};
    return D;
  };
})();
'''


def apply_motion_depth(html: str) -> str:
    """把 v4 动效深度层挂到桌面页; 幂等, 锚点缺失时按最保守方式追加。"""
    if not html or MOTION_DEPTH_MARK in html:
        return html
    style = '<style ' + MOTION_DEPTH_MARK + '>\n' + MOTION_DEPTH_CSS + '\n</style>'
    script = '<script ' + MOTION_DEPTH_MARK + '>\n' + MOTION_DEPTH_JS + '\n</script>'
    head = '</head>'
    html = html.replace(head, style + '\n' + head, 1) if head in html else style + html
    body = '</body>'
    html = html.replace(body, script + '\n' + body, 1) if body in html else html + script
    return html


__all__ = ["MOTION_DEPTH_CSS", "MOTION_DEPTH_JS", "MOTION_DEPTH_MARK", "apply_motion_depth"]
