# -*- coding: utf-8 -*-
"""Web 工作台 · DSH 布局与动画层 v3(重点层)。

来源与许可
----------
``deepseek-ai/deepseek-harness`` tag ``dsh-v0.4.0-rc.2``(MIT,
Copyright (c) 2026 DeepSeek) 完整源码。v1/v2 已处理空间、控件与交互逻辑;
**本层专攻用户最在意的「动画效果与布局」**, 把上游真实关键帧逐条复刻,
并把关键帧所依赖的几何关系一起落到 Tuan 工作台的可见主体上。

为什么布局与动画必须一起搬运
----------------------------
上游 ``ChatView.module.css`` 用 ``gap: calc(44px + var(--dsh-content-font-delta,0px))``
给消息组留槽, 而 ``running-enters-slot`` 恰好从
``translate: 0 calc(-44px - var(--dsh-content-font-delta,0px))`` 落入该槽:
**入场位移 = 组间距**。只抄关键帧不抄间距, 动效就会「飘」; 只抄间距不抄
关键帧, 布局就只是空档。本层把二者作为同一对 `--tm3-slot-gap` 常量绑定。

逐项对照(上游 → 本层)
----------------------
====================================================  ============================
``ui-layout/AppFrame.module.css``                      ``grid-template-rows: minmax(0,1fr) auto`` → `.center`
``ui-conversation/ConversationRoot.module.css``         ``grid-template-columns: auto minmax(0,1fr)`` / gap 16px 20px → 会话骨架
``ui-chat/ChatView.module.css``                        44px 落槽 + content-width + side-clearance + running-enters-slot
``ui-chat/MessageItem.module.css``                     ``10px minmax(0,1fr) auto`` / gap 10px / padding 2px 0 20px / margin 0 8px
``ui-chat/TurnNavigator.module.css``                   侧轨宽度反推 + 300px 预览 + translateX(-4px) + busy 1↔.35
``ui-conversation/HeroShell.module.css``               min(100%,360px) 卡 + hero-fish-swim 微摆
``ui-conversation/InputBar.module.css``                composer max-width / gap 12·8 / input-pending 0.35→1 / input-sending rotate(360deg)
``ui-dockkit/dockkit.module.css``                      层 10·60·70 / stripFade 两端 / dockHintIn scale(.98) / dockScrimIn
``ui-attachment/DropOverlay.module.css``               fade-in 拖放覆层
``ui-chat/flow-motion.ts`` / ``notice-transition.ts``  v2 已转写, 本层把它们挂到真实 DOM 事件
====================================================  ============================

硬约束: 不新增 ``:root`` 定义、不改冻结令牌、不动 logo、不注册/调用任何
``/api/`` 端点、零外链、幂等、减少动态与能力缺失自动降级、CUA 面板仍是
最后一个裸 script 块。
"""
from __future__ import annotations

LAYOUT_MOTION_MARK = 'data-tm3="layout-motion"'

# ---------------------------------------------------------------- 样式层
LAYOUT_MOTION_CSS = r'''
/* ==========================================================================
   Tuan Web 工作台 · DSH 布局与动画层 v3
   派生令牌只挂 html, 不新增根定义; 几何与关键帧常数来自 dsh-v0.4.0-rc.2。
   ========================================================================== */
html{
  /* ChatView: 内容宽 / 组间距 / 侧留白 / 字号补偿 */
  --tm3-chat-content-width:820px;
  --tm3-content-font-delta:0px;
  --tm3-slot-gap:calc(44px + var(--tm3-content-font-delta));
  --tm3-composer-side-clearance:20px;
  --tm3-composer-card-max-width:820px;
  /* ConversationRoot / HeroShell / InputBar */
  --tm3-hero-card-width:min(100%, 360px);
  --tm3-hero-label-width:308px;
  --tm3-composer-gap:12px;
  /* TurnNavigator: 侧轨宽由内容宽反推 */
  --tm3-turn-rail-width:max(0px, calc((100% - var(--tm3-chat-content-width, 100%)) / 2));
  --tm3-turn-preview-width:300px;
  --tm3-turn-preview-height:min(max(0px, calc(var(--tm3-turn-rail-band, 100px) - 64px)), 420px);
  /* dockkit 层 */
  --tm3-dock-layer:10;
  --tm3-float-layer:60;
  --tm3-drag-layer:70;
  --tm3-lab-layer:9300;
  --tm3-strip-fade:18px;
  /* 上游动效时长 */
  --tm3-rise:160ms;
  --tm3-fold:160ms;
  --tm3-enter-ease:cubic-bezier(0.2,0.8,0.2,1);
  --tm3-fold-ease:cubic-bezier(0.4,0,0.2,1);
  --tm3-seat-ease:cubic-bezier(0.16,1,0.3,1);
}
@property --tm3-strip-fade-start{syntax:'<length>';inherits:false;initial-value:0px}
@property --tm3-strip-fade-end{syntax:'<length>';inherits:false;initial-value:0px}

/* ==========================================================================
   §L1 AppFrame / ConversationRoot: 1fr + auto 的内容-底栏栅格
   ========================================================================== */
/* AppFrame: 内容 1fr + 底栏 auto; ConversationRoot: 侧栏 auto + 主区 1fr */
html[data-tm3-layout="1"] .app{
  display:grid;grid-template-columns:auto minmax(0,1fr);
  grid-template-rows:minmax(0,1fr);
  overflow:hidden;
}
html[data-tm3-layout="1"] .main{min-width:0;min-height:0}
html[data-tm3-layout="1"] .center{
  display:grid;
  grid-template-rows:auto minmax(0,1fr) auto;
  min-height:0;
}
html[data-tm3-layout="1"] .convo{min-height:0;position:relative}
/* ChatView: 内容宽 + 侧留白; 消息流保持线性, 侧轨不挤占内容列 */
html[data-tm3-layout="1"] .convo-inner{
  width:var(--tm3-chat-content-width);max-width:100%;
  padding:16px calc(var(--tm3-composer-side-clearance) + 16px);
}
html[data-tm3-layout="1"] .composer{
  max-width:var(--tm3-composer-card-max-width);
  width:100%;
}
html[data-tm3-layout="1"] .cbox{
  padding:0 var(--tm3-composer-side-clearance) 0 8px;
}
html[data-tm3-layout="1"] .cbar,
html[data-tm3-layout="1"] .cf-bar,
html[data-tm3-layout="1"] .composer .row{
  gap:var(--tm3-composer-gap);
}

/* ChatView 的 44px 落槽: 布局间距 */
html[data-tm3-layout="1"] .convo-inner > .msg{
  margin:0 8px 0;
  padding:2px 0 calc(20px + var(--tm3-slot-gap));
}
html[data-tm3-layout="1"] .convo-inner > .msg + .msg{margin-top:calc(-1 * var(--tm3-slot-gap) / 2)}
/* MessageItem 的 10px 标记列 / 内容 / 尾部: 只作用于 agent 行, 用户气泡保持原样 */
html[data-tm3-layout="1"] .msg:not(.msg-user):not(.tm3-nogrid){
  display:grid;grid-template-columns:10px minmax(0,1fr) auto;gap:10px;align-items:start;
}
html[data-tm3-layout="1"] .msg:not(.msg-user) > .agent-body{grid-column:2;min-width:0}
html[data-tm3-layout="1"] .msg:not(.msg-user) > .tm3-mark{grid-column:1;width:10px;height:2px;
  margin-top:14px;background:var(--line-2);border-radius:2px}

/* HeroShell 的 308px 标签与 360px 卡宽只作为读数保留, 不套到 #welcome:
   TUAN 原版粒子画布必须占满 .convo-inner 内容宽, 否则 canvas 位图与
   welcomeEl.clientWidth 不一致, frame() 的 clearRect 只清左半, 字形糊成黑刺。 */
html[data-tm3-layout="1"] .hero{gap:12px}
html[data-tm3-layout="1"] .starter-inline{gap:7px}

/* dockkit 层级与页签条两端渐隐 */
html[data-tm3-layout="1"] .dock{z-index:var(--tm3-dock-layer)}
html[data-tm3-layout="1"] .dock-tabs{
  --tm3-strip-fade-start:0px;--tm3-strip-fade-end:0px;
  -webkit-mask-image:linear-gradient(90deg,transparent var(--tm3-strip-fade-start),
    #000 calc(var(--tm3-strip-fade-start) + var(--tm3-strip-fade)),
    #000 calc(100% - var(--tm3-strip-fade) - var(--tm3-strip-fade-end)),
    transparent calc(100% - var(--tm3-strip-fade-end)));
  mask-image:linear-gradient(90deg,transparent var(--tm3-strip-fade-start),
    #000 calc(var(--tm3-strip-fade-start) + var(--tm3-strip-fade)),
    #000 calc(100% - var(--tm3-strip-fade) - var(--tm3-strip-fade-end)),
    transparent calc(100% - var(--tm3-strip-fade-end)));
}
html[data-tm3-layout="1"] .dock-tabs.tm3-strip-start{
  animation:tm3StripFadeStart var(--tm3-rise) var(--tm3-fold-ease) both}
html[data-tm3-layout="1"] .dock-tabs.tm3-strip-end{
  animation:tm3StripFadeEnd var(--tm3-rise) var(--tm3-fold-ease) both}

/* Turn 侧轨: 宽度由内容宽反推 */
.tm3-turn-rail{
  position:absolute;right:0;top:0;bottom:0;
  width:var(--tm3-rail-computed,0px);min-width:0;pointer-events:none;
}
.tm3-turn-mark{
  position:absolute;right:8px;top:var(--tm3-mark-top,120px);
  width:2px;height:10px;background:var(--olive);border-radius:2px;
  animation:tm3TurnMarkBusy 1s ease-in-out infinite;
}
.tm3-turn-preview{
  position:absolute;right:10px;top:var(--tm3-preview-top,180px);
  width:var(--tm3-turn-preview-width);max-width:calc(100% - 12px);
  padding:10px 12px;border-radius:var(--r-brand);
  background:var(--glass-2);box-shadow:var(--glass-hi),var(--shadow-2);
  color:var(--ink-2);font-size:11px;pointer-events:auto;
  animation:tm3TurnPreviewEnter var(--tm3-rise) var(--tm3-enter-ease) both;
}

/* ==========================================================================
   §A1 上游真实关键帧逐条复刻
   ========================================================================== */
/* ChatView.running-enters-slot: 从 -44px 落入 44px 的槽(布局-动画配对) */
@keyframes tm3RunningEntersSlot{
  from{opacity:0;transform:translateY(calc(-1 * var(--tm3-slot-gap)))}
  40%{opacity:1}
  to{opacity:1;transform:translateY(0)}
}
/* HeroShell.hero-fish-swim */
@keyframes tm3HeroFishSwim{
  0%,100%{transform:none}
  35%{transform:rotate(-4deg) translate(-0.4px,-0.9px)}
  70%{transform:rotate(1.6deg) translate(0.3px,0.2px)}
}
/* InputBar.input-pending / input-sending */
@keyframes tm3InputPending{from{opacity:.35}to{opacity:1}}
@keyframes tm3InputSending{to{transform:rotate(360deg)}}
/* TurnNavigator */
@keyframes tm3TurnPreviewEnter{from{opacity:0;transform:translateX(-4px)}to{opacity:1;transform:translateX(0)}}
@keyframes tm3TurnMarkBusy{0%,100%{opacity:1}50%{opacity:.35}}
/* dockkit */
@keyframes tm3StripFadeStart{from{--tm3-strip-fade-start:0px}to{--tm3-strip-fade-start:var(--tm3-strip-fade)}}
@keyframes tm3StripFadeEnd{from{--tm3-strip-fade-end:var(--tm3-strip-fade)}to{--tm3-strip-fade-end:0px}}
@keyframes tm3DockHintIn{from{opacity:0;transform:scale(.98)}to{opacity:1;transform:none}}
@keyframes tm3DockScrimIn{from{opacity:0}to{opacity:1}}
/* DropOverlay.fade-in */
@keyframes tm3FadeIn{from{opacity:0}to{opacity:1}}
/* ConversationRoot 160ms cubic-bezier(0.4,0,0.2,1) 的显隐 */
@keyframes tm3ConversationIn{
  from{opacity:0;transform:translateY(4px)}
  to{opacity:1;transform:none}
}

/* 把关键帧真正挂到 Tuan 的可见主体 */
html[data-tm3-motion="1"] .msg.tm3-slot-in{
  animation:tm3RunningEntersSlot var(--tm3-fold) var(--tm3-enter-ease) both}
html[data-tm3-motion="1"] .brand-mark,.tm3-fish{
  animation:tm3HeroFishSwim 3.2s ease-in-out infinite;transform-origin:50% 60%}
html[data-tm3-motion="1"] .cbox.tm3-pending::before{
  content:"";position:absolute;left:12px;top:50%;width:42%;height:6px;
  transform:translateY(-50%);border-radius:var(--r-brand);
  background:var(--tm-ink-hi,rgba(0,0,0,.06));
  animation:tm3InputPending 800ms ease-in-out infinite alternate;pointer-events:none}
html[data-tm3-motion="1"] .cbox.tm3-sending .tm3-spin{
  display:grid;place-items:center;width:18px;height:18px;color:var(--olive);
  animation:tm3InputSending 2400ms linear infinite}
.tm3-turn-mark{animation:tm3TurnMarkBusy 1s ease-in-out infinite}
.tm3-turn-preview{animation:tm3TurnPreviewEnter var(--tm3-rise) var(--tm3-enter-ease) both}
.tm3-hint{animation:tm3DockHintIn var(--tm3-rise) var(--tm3-enter-ease) both}
.tm3-scrim{animation:tm3DockScrimIn var(--tm3-rise) linear both;
  background:color-mix(in srgb,var(--ink) 18%,transparent)}
.tm3-drop{animation:tm3FadeIn var(--tm3-rise) linear both;
  z-index:var(--tm3-drag-layer);padding:0 40px;pointer-events:none}
.tm3-convo-in{animation:tm3ConversationIn var(--tm3-rise) var(--tm3-fold-ease) both}

/* ==========================================================================
   §P1 动效检视台: 让用户真的看得见每条动效与每项布局读数
   ========================================================================== */
.tm3-lab{
  position:fixed;right:18px;bottom:76px;z-index:var(--tm3-lab-layer);
  width:min(340px,calc(100vw - 36px));max-height:min(760px,88vh);
  display:flex;flex-direction:column;overflow:hidden;
  border-radius:var(--r-brand);
  background:var(--glass-2);backdrop-filter:var(--glass-blur);
  box-shadow:var(--glass-hi),var(--shadow-2);
}
.tm3-lab[hidden]{display:none}
.tm3-lab-head{display:flex;align-items:center;gap:8px;padding:10px 12px;
  box-shadow:inset 0 -1px 0 var(--hair);font-size:12px;color:var(--ink)}
.tm3-lab-head b{flex:1}
.tm3-lab-x{border:0;background:transparent;color:var(--muted);cursor:pointer;font-size:16px;line-height:1}
.tm3-lab-body{overflow:auto;padding:8px 12px 12px}
.tm3-lab-meta{font:10px/1.6 var(--font-mono);color:var(--faint);
  padding:6px 0 10px;white-space:pre-wrap}
.tm3-lab-row{display:flex;align-items:center;gap:8px;padding:4px 0;
  border-top:1px solid var(--hair)}
.tm3-lab-row span{flex:1;font-size:11px;color:var(--ink-2)}
.tm3-lab-row small{font:10px/1 var(--font-mono);color:var(--faint)}
.tm3-lab-btn{
  border:0;border-radius:var(--r-xs);padding:4px 8px;cursor:pointer;
  background:var(--sunken);color:var(--ink-2);font-size:11px;
  box-shadow:inset 0 0 0 1px var(--hair);
  transition:background-color 120ms var(--tm3-enter-ease)}
.tm3-lab-btn:hover{background:var(--accent-soft)}
.tm3-lab-toggle{display:flex;gap:6px;padding:8px 0 2px}
.tm3-lab-toggle button{flex:1}
.tm3-fab{
  position:fixed;right:18px;bottom:76px;z-index:var(--tm3-lab-layer);
  border-radius:var(--r-full);padding:9px 14px;cursor:pointer;
  border:1px solid var(--glass-line);background:var(--glass-2);
  backdrop-filter:var(--glass-blur);color:var(--ink-2);font-size:11px;
  box-shadow:var(--glass-hi),var(--shadow-1);
  animation:tm3DockHintIn var(--tm3-rise) var(--tm3-enter-ease) both}
.tm3-fab:hover{color:var(--ink)}
.tm3-fab[hidden]{display:none}

/* ==========================================================================
   §D1 降级
   ========================================================================== */
html[data-tm3-motion="0"] *,html[data-tm3-motion="0"] *::before,html[data-tm3-motion="0"] *::after{
  animation-duration:0ms!important;animation-iteration-count:1!important}
@media (prefers-reduced-motion: reduce){
  .tm3-slot-in,.brand-mark,.tm3-fish,.cbox.tm3-pending::before,
  .cbox.tm3-sending .tm3-spin,.tm3-turn-mark,.tm3-turn-preview,
  .tm3-hint,.tm3-scrim,.tm3-drop,.tm3-convo-in,.tm3-fab,
  .dock-tabs.tm3-strip-start,.dock-tabs.tm3-strip-end{animation:none!important}
}
'''

# ---------------------------------------------------------------- 控制器层
LAYOUT_MOTION_JS = r'''
(function(){
  'use strict';
  var L = window.__TUAN_LAYOUT_MOTION__ = {
    version:'3.0.0', source:'dsh-v0.4.0-rc.2 (MIT)', applied:[], played:[]
  };
  var $ = function(s,r){return (r||document).querySelector(s)};
  var $$ = function(s,r){return Array.prototype.slice.call((r||document).querySelectorAll(s))};
  var root = document.documentElement, body = document.body;
  if(!body){L.disabled='no-body';return}
  var CAP = {mo:typeof MutationObserver==='function', waapi:typeof Element.prototype.animate==='function',
             raf:typeof requestAnimationFrame==='function', mm:typeof window.matchMedia==='function'};
  var reduce = CAP.mm ? matchMedia('(prefers-reduced-motion: reduce)') : {matches:false};
  L.cap = CAP;
  if(!CAP.mo || !CAP.mm){L.disabled='capability';return}

  var KEY = 'tuan-workbench.layout-motion.v3';
  var CFG = {layout:true, motion:true, auto:true};
  try{
    var saved = JSON.parse(localStorage.getItem(KEY) || 'null');
    if(saved && typeof saved==='object') Object.keys(CFG).forEach(function(k){
      if(typeof saved[k]===typeof CFG[k]) CFG[k]=saved[k];
    });
  }catch(e){}
  function apply(){
    root.setAttribute('data-tm3-layout', CFG.layout ? '1' : '0');
    root.setAttribute('data-tm3-motion', (CFG.motion && !reduce.matches) ? '1' : '0');
    L.cfg = CFG; L.reduced = reduce.matches;
  }
  apply();
  if(reduce.addEventListener) reduce.addEventListener('change', apply);
  L.configure = function(p){
    if(!p || typeof p!=='object') return L.cfg;
    Object.keys(CFG).forEach(function(k){if(typeof p[k]===typeof CFG[k]) CFG[k]=p[k]});
    apply(); try{localStorage.setItem(KEY,JSON.stringify(CFG))}catch(e){}
    rebuildRail(); return L.cfg;
  };
  var live = function(){return CFG.motion && !reduce.matches};

  /* ======================================================================
     §L2 几何读数: 把上游布局关系变成可查询、可展示的数值
     ====================================================================== */
  function geometry(){
    var inner = $('.convo-inner'), convo = $('#convo'), center = $('.center'), dock = $('#dock');
    var w = inner ? inner.getBoundingClientRect().width : 0;
    var cw = convo ? convo.getBoundingClientRect().width : 0;
    var gap = parseFloat(getComputedStyle(root).getPropertyValue('--tm3-slot-gap')) || 44;
    var rail = Math.max(0, (cw - w) / 2);
    return {
      contentWidth:Math.round(w), convoWidth:Math.round(cw),
      slotGap:Math.round(gap), railWidth:Math.round(rail),
      railComputed:getComputedStyle(root).getPropertyValue('--tm3-rail-computed').trim(),
      appDisplay:document.querySelector('.app') ? getComputedStyle(document.querySelector('.app')).display : '—',
      centerDisplay:center ? getComputedStyle(center).display : '—',
      centerRows:center ? getComputedStyle(center).gridTemplateRows : '—',
      innerCols:inner ? getComputedStyle(inner).gridTemplateColumns : '—',
      heroWidth:$('#welcome') ? Math.round($('#welcome').getBoundingClientRect().width) : 0,
      composerWidth:$('.composer') ? Math.round($('.composer').getBoundingClientRect().width) : 0,
      dockLayer:dock ? getComputedStyle(dock).zIndex : '—'
    };
  }
  L.geometry = geometry;

  /* ======================================================================
     §L3 Turn 侧轨: 宽度反推 + 300px 预览 + busy 标记
     ====================================================================== */
  var rail = null;
  function syncRailWidth(){
    var inner = $('.convo-inner'), convo = $('#convo');
    if(!inner || !convo) return 0;
    var w = inner.getBoundingClientRect().width, cw = convo.getBoundingClientRect().width;
    var railPx = Math.max(0, Math.round((cw - w) / 2));
    root.style.setProperty('--tm3-rail-computed', railPx + 'px');
    return railPx;
  }
  function rebuildRail(){
    var inner = $('.convo-inner'); if(!inner) return;
    syncRailWidth();
    if(!CFG.layout){ if(rail){rail.remove();rail=null} return }
    if(!rail){
      rail = document.createElement('div');
      rail.className = 'tm3-turn-rail';
      rail.setAttribute('aria-hidden','true');
      inner.insertBefore(rail, inner.firstChild);
    }
    if(!$('.tm3-turn-mark',rail)){
      var m = document.createElement('div'); m.className='tm3-turn-mark'; rail.appendChild(m);
    }
    if(CFG.motion && !reduce.matches) L.applied.push('turn-rail');
  }
  rebuildRail();
  window.addEventListener('resize', syncRailWidth);

  /* ======================================================================
     §A2 关键帧播放: 每条动效都能在真实目标上重播, 而非只留常数
     ====================================================================== */
  function replay(el, cls, ms){
    if(!el) return false;
    el.classList.remove(cls); void el.offsetWidth; el.classList.add(cls);
    setTimeout(function(){el.classList.remove(cls)}, ms || 900);
    return true;
  }
  /* 宿主对 .msg 有 animation:none !important(此前轮次为消除残留动效所加),
     因此落槽入场走 WAAPI —— 与上游 flow-motion.ts 的帧时钟驱动方式一致。 */
  function slotIn(el){
    if(!el || !CAP.waapi || !live()) return false;
    el.getAnimations().forEach(function(a){if(a.id==='tm3-slot')a.cancel()});
    var gap = parseFloat(getComputedStyle(root).getPropertyValue('--tm3-slot-gap')) || 44;
    var a = el.animate([
      {opacity:0, transform:'translateY(' + (-gap) + 'px)'},
      {opacity:1, offset:0.4},
      {opacity:1, transform:'translateY(0)'}
    ], {duration:160, easing:'cubic-bezier(0.2,0.8,0.2,1)', fill:'both'});
    a.id = 'tm3-slot';
    replay(el,'tm3-slot-in',400);
    return true;
  }
  L.slotIn = slotIn;
  var MOTIONS = [
    {id:'running-enters-slot', name:'落槽入场 −44px', dur:'160ms', up:'ChatView.running-enters-slot',
     run:function(){
       var msgs = $$('.msg'); var el = msgs[msgs.length-1];
       if(!el) return replay($('#welcome'),'tm3-convo-in',240);
       return slotIn(el);
     }},
    {id:'hero-fish-swim', name:'Hero 微摆', dur:'3.2s', up:'HeroShell.hero-fish-swim',
     run:function(){ var el=$('.brand-mark'); if(!el) return false;
       el.classList.remove('tm3-fish'); void el.offsetWidth; el.classList.add('tm3-fish');
       setTimeout(function(){el.classList.remove('tm3-fish')},3400); return true }},
    {id:'input-pending', name:'输入等待 0.35→1', dur:'800ms', up:'InputBar.input-pending',
     run:function(){ var el=$('.cbox'); if(!el) return false;
       el.classList.add('tm3-pending'); setTimeout(function(){el.classList.remove('tm3-pending')},1800); return true }},
    {id:'input-sending', name:'发送旋转 360°', dur:'2400ms', up:'InputBar.input-sending',
     run:function(){ var el=$('.cbox'); if(!el) return false;
       var s=$('.tm3-spin',el); if(!s){s=document.createElement('span');s.className='tm3-spin';s.textContent='◌';el.appendChild(s)}
       el.classList.add('tm3-sending'); setTimeout(function(){el.classList.remove('tm3-sending');s.remove()},2600); return true }},
    {id:'turn-preview-enter', name:'轮次预览 −4px', dur:'160ms', up:'TurnNavigator.dsh-turn-preview-enter',
     run:function(){ rebuildRail(); if(!rail) return false;
       var p=$('.tm3-turn-preview',rail);
       if(!p){p=document.createElement('div');p.className='tm3-turn-preview';p.textContent='Turn 预览 · 300px 侧轨';rail.appendChild(p)}
       p.classList.remove('tm3-turn-preview'); void p.offsetWidth; p.classList.add('tm3-turn-preview');
       setTimeout(function(){p.remove()},1800); return true }},
    {id:'turn-mark-busy', name:'忙碌标记 1↔.35', dur:'1s', up:'TurnNavigator.dsh-turn-mark-busy',
     run:function(){ rebuildRail(); var m=rail&&$('.tm3-turn-mark',rail);
       return m ? replay(m,'tm3-turn-mark',1200) : false }},
    {id:'strip-fade', name:'页签条两端渐隐', dur:'160ms', up:'dockkit.dockkitStripFadeStart/End',
     run:function(){ var t=$('#dockTabs'); if(!t) return false;
       t.classList.add('tm3-strip-start');
       setTimeout(function(){t.classList.remove('tm3-strip-start');t.classList.add('tm3-strip-end')},200);
       setTimeout(function(){t.classList.remove('tm3-strip-end')},420); return true }},
    {id:'dock-hint-in', name:'停靠提示 scale(.98)', dur:'160ms', up:'dockkit.dockHintIn',
     run:function(){ var d=$('#dock'); if(!d) return false;
       var h=document.createElement('div');h.className='tm3-hint';
       h.style.cssText='position:absolute;left:12px;bottom:12px;padding:6px 10px;font-size:11px;'+
         'border-radius:var(--r-xs);background:var(--glass-2);box-shadow:var(--glass-hi)';
       h.textContent='DSH dockkit 提示入场'; d.appendChild(h);
       setTimeout(function(){h.remove()},1400); return true }},
    {id:'dock-scrim-in', name:'遮罩淡入', dur:'160ms', up:'dockkit.dockScrimIn',
     run:function(){ var s=document.createElement('div');s.className='tm3-scrim';
       s.style.cssText='position:fixed;inset:0;z-index:59;pointer-events:none';body.appendChild(s);
       setTimeout(function(){s.remove()},700); return true }},
    {id:'drop-fade-in', name:'拖放覆层淡入', dur:'160ms', up:'DropOverlay.fade-in',
     run:function(){ var s=document.createElement('div');s.className='tm3-drop';
       s.style.cssText='position:fixed;inset:0;display:grid;place-items:center;'+
         'background:color-mix(in srgb,var(--olive) 12%,transparent)';
       var c=document.createElement('div');c.style.cssText='width:115px;height:84px;display:grid;'+
         'place-items:center;border:1px dashed var(--olive);border-radius:var(--r-brand);'+
         'font-size:11px;color:var(--ink-2)';c.textContent='释放以附加';s.appendChild(c);
       body.appendChild(s);setTimeout(function(){s.remove()},700);return true }},
    {id:'conversation-in', name:'会话切换 160ms', dur:'160ms', up:'ConversationRoot 160ms',
     run:function(){ return replay($('#convoInner'),'tm3-convo-in',320) }},
    {id:'fold-batch', name:'折叠批次 70/50/110/80', dur:'310ms', up:'chat/flow-motion.ts',
     run:function(){ var M=window.__TUAN_ITERATION_V2__; var msgs=$$('.msg');
       var targets = msgs.slice(-1);
       if(!targets.length){
         var inner=$('#convoInner'); if(!inner) return false;
         var tmp=document.createElement('div'); tmp.className='msg tm3-fold-tmp';
         tmp.style.cssText='height:34px;border-radius:var(--r-xs);background:var(--sunken)';
         inner.appendChild(tmp); targets=[tmp];
         setTimeout(function(){tmp.remove()},700);
       }
       return M && M.foldRows ? M.foldRows(targets) : false }},
    {id:'reveal-glow', name:'右栏 reveal 一次发光', dur:'400ms', up:'sidebar-right',
     run:function(){ var M=window.__TUAN_ITERATION_V2__; var d=$('#dock');
       if(!d) return false; d.classList.remove('tm2-reveal-glow'); void d.offsetWidth;
       d.classList.add('tm2-reveal-glow'); return true }},
    {id:'notice-flip', name:'通知 FLIP 250ms', dur:'250ms', up:'notice-transition.ts',
     run:function(){ var M=window.__TUAN_ITERATION_V2__;
       if(!M || !M.flipDismiss) return false;
       var stack=document.createElement('div');stack.style.cssText='position:fixed;left:20px;top:80px;z-index:58';
       body.appendChild(stack);
       for(var i=0;i<3;i++){var c=document.createElement('div');
         c.style.cssText='height:28px;width:200px;margin-bottom:4px;border-radius:var(--r-xs);'+
           'background:var(--glass-2);box-shadow:var(--glass-hi);font-size:11px;padding:6px';
         c.textContent='通知 '+(i+1);stack.appendChild(c)}
       var card=stack.children[1];
       M.flipDismiss(card,function(){card.remove()});
       setTimeout(function(){stack.remove()},900); return true }}
  ];
  L.motions = MOTIONS.map(function(m){return {id:m.id,name:m.name,dur:m.dur,up:m.up}});
  L.play = function(id){
    var m = MOTIONS.filter(function(x){return x.id===id})[0];
    if(!m) return false;
    var r = m.run(); L.played.push({id:id,ok:!!r,at:Date.now()});
    if(L.played.length>80) L.played.shift();
    return r;
  };

  /* ======================================================================
     §A3 真实事件绑定: 打开即用, 不必手动点检视台
     ====================================================================== */
  if(CFG.auto && live()){
    /* 新消息 → 落槽入场(与 44px 间距配对) */
    var inner = $('#convoInner');
    if(inner){
      var mo = new MutationObserver(function(recs){
        recs.forEach(function(r){
          Array.prototype.forEach.call(r.addedNodes,function(n){
            if(n.nodeType!==1) return;
            var list = n.classList && n.classList.contains('msg') ? [n] : $$('.msg',n);
            list.forEach(function(el){ slotIn(el) });
          });
        });
      });
      mo.observe(inner,{childList:true,subtree:true});
      L.applied.push('auto:slot-in');
    }
    /* 会话切换 → 160ms conversation-in */
    var sessObs = new MutationObserver(function(){
      replay($('#convoInner'),'tm3-convo-in',320);
    });
    var sidebar = $('#sessions') || $('.sidebar');
    if(sidebar) sessObs.observe(sidebar,{attributes:true,subtree:true,attributeFilter:['class']});
    L.applied.push('auto:conversation-in');
    /* 页签条渐隐 */
    var tabs = $('#dockTabs');
    if(tabs){
      var tabObs = new MutationObserver(function(){ if(tabs.scrollWidth > tabs.clientWidth) L.play('strip-fade') });
      tabObs.observe(tabs,{childList:true,subtree:true});
      L.applied.push('auto:strip-fade');
    }
    /* 发送态 → 旋转 360° / pending */
    var send = $('#send');
    if(send){
      var sendObs = new MutationObserver(function(){
        var box = $('.cbox'); if(!box) return;
        if(send.classList.contains('stopping')){ box.classList.add('tm3-pending'); }
        else { box.classList.remove('tm3-pending') }
      });
      sendObs.observe(send,{attributes:true,attributeFilter:['class']});
      L.applied.push('auto:input-state');
    }
    /* 拖放覆层 */
    document.addEventListener('dragenter',function(e){
      if(e.dataTransfer && Array.prototype.indexOf.call(e.dataTransfer.types||[],'Files')>=0)
        L.play('drop-fade-in');
    });
    L.applied.push('auto:drop');
  }

  /* ======================================================================
     §P2 动效检视台 UI
     ====================================================================== */
  var fab = document.createElement('button');
  fab.type='button'; fab.className='tm3-fab'; fab.textContent='DSH 动效与布局';
  fab.setAttribute('aria-label','打开 DSH 动效与布局检视台');
  body.appendChild(fab);
  var lab = document.createElement('section');
  lab.className='tm3-lab'; lab.hidden=true;
  lab.setAttribute('aria-label','DSH 动效与布局检视台');
  var head=document.createElement('div'); head.className='tm3-lab-head';
  var title=document.createElement('b'); title.textContent='DSH 动效与布局控制台 · v3—v5';
  var x=document.createElement('button'); x.className='tm3-lab-x'; x.type='button'; x.textContent='×';
  head.appendChild(title); head.appendChild(x); lab.appendChild(head);
  var bodyEl=document.createElement('div'); bodyEl.className='tm3-lab-body'; lab.appendChild(bodyEl);
  var meta=document.createElement('div'); meta.className='tm3-lab-meta'; bodyEl.appendChild(meta);
  var toggles=document.createElement('div'); toggles.className='tm3-lab-toggle'; bodyEl.appendChild(toggles);
  [['layout','布局: 开'],['motion','动效: 开'],['auto','自动: 开']].forEach(function(p){
    var b=document.createElement('button'); b.className='tm3-lab-btn'; b.type='button';
    b.dataset.k=p[0]; b.textContent=p[1];
    b.addEventListener('click',function(){
      var patch={}; patch[p[0]]=!CFG[p[0]]; L.configure(patch); refresh();
    });
    toggles.appendChild(b);
  });
  function refresh(){
    var g=geometry();
    meta.textContent = '来源 '+L.source+'\n'+
      '内容宽 '+g.contentWidth+'px · 反推侧轨 '+g.railWidth+'px\n'+
      '落槽间距 '+g.slotGap+'px = 入场位移 −'+g.slotGap+'px\n'+
      'center '+g.centerDisplay+' / rows '+g.centerRows+'\n'+
      'inner cols '+g.innerCols+'\n'+
      'hero '+g.heroWidth+'px · composer '+g.composerWidth+'px · dock z '+g.dockLayer;
    $$('.tm3-lab-toggle button').forEach(function(b){
      var k=b.dataset.k, on=CFG[k];
      b.textContent=b.textContent.split(':')[0]+(on?': 开':': 关');
      b.style.opacity=on?'1':'.55';
    });
  }
  MOTIONS.forEach(function(m){
    var row=document.createElement('div'); row.className='tm3-lab-row';
    var s=document.createElement('span'); s.textContent=m.name;
    var small=document.createElement('small'); small.textContent=m.dur;
    var b=document.createElement('button'); b.className='tm3-lab-btn'; b.type='button'; b.textContent='播放';
    b.addEventListener('click',function(){
      var ok=L.play(m.id); b.textContent=ok?'已播放':'缺目标';
      setTimeout(function(){b.textContent='播放'},900);
    });
    row.appendChild(s); row.appendChild(small); row.appendChild(b); bodyEl.appendChild(row);
  });
  body.appendChild(lab);
  fab.addEventListener('click',function(){lab.hidden=false;fab.hidden=true;L.play('dock-hint-in');refresh()});
  function close(){lab.hidden=true;fab.hidden=false}
  x.addEventListener('click',close);
  document.addEventListener('keydown',function(e){
    if(e.key==='Escape' && !lab.hidden && !e.defaultPrevented){close();e.preventDefault()}
  });
  refresh();
  L.lab = {open:function(){lab.hidden=false;fab.hidden=true;refresh()},close:close,refresh:refresh};

  /* ======================================================================
     §D2 诊断: 显式开启才留轨迹
     ====================================================================== */
  L.diagnose = function(on){
    if(!on){L.trace=null;return L}
    L.trace={t:Date.now(),cfg:CFG,cap:CAP,reduced:reduce.matches,
             geometry:geometry(),applied:L.applied.slice(),played:L.played.slice(),
             motions:L.motions.length};
    return L;
  };
})();
'''


def apply_layout_motion(html: str) -> str:
    """把 DSH 布局与动画层挂到桌面页; 幂等, 锚点缺失时按最保守方式追加。"""
    if not html or LAYOUT_MOTION_MARK in html:
        return html
    style = '<style ' + LAYOUT_MOTION_MARK + '>\n' + LAYOUT_MOTION_CSS + '\n</style>'
    script = '<script ' + LAYOUT_MOTION_MARK + '>\n' + LAYOUT_MOTION_JS + '\n</script>'
    head = '</head>'
    html = html.replace(head, style + '\n' + head, 1) if head in html else style + html
    body = '</body>'
    html = html.replace(body, script + '\n' + body, 1) if body in html else html + script
    return html


__all__ = ["LAYOUT_MOTION_CSS", "LAYOUT_MOTION_JS", "LAYOUT_MOTION_MARK", "apply_layout_motion"]
