# -*- coding: utf-8 -*-
"""Web 工作台 · DSH 布局编排与视图切换层 v5。

来源与许可
----------
``deepseek-ai/deepseek-harness`` tag ``dsh-v0.4.0-rc.2``(MIT,
Copyright (c) 2026 DeepSeek) 完整源码。v3 落几何与关键帧, v4 落滚动联动/
拖拽/时间轴; **v5 把"布局"从静态几何升级成可编排、有过渡的形态切换**,
全部来自本轮新精读的源码文件:

====================================================  ================================
``ui-sidebar/src/client/SidebarRoot.module.css``         ``wide-in`` / ``rail-in`` /
                                                        ``rail-fade-in``; 三态宽度慢过渡;
                                                        8/6/3/12px 四个排版常数; 两套 grid
``ui-session-panel/src/client/SessionPanel.module.css``  ``dsh-session-panel-enter/exit``
                                                        --panel-edge 8px / --panel-clear 40px
                                                        / --panel-min-width 300px
``ui-sidebar-right/.../shell/SidebarRight.module.css``   flashOdd / flashEven **交替奇偶帧**
                                                        (保证连续两次触发都能重播)
``ui-trajectory/src/client/TrajectoryTable.module.css``  三套 grid, clamp(180px,…480px)
``.../TrajectoryTimeline.module.css``                     44px minmax(0,1fr); left 180ms ease-out
``ui-chat/.../TurnProcessNodeView.module.css``           transform/color 100ms ease
``.../TurnTriggerNodeView.module.css``                    background-color/color 100ms ease
``ui-dockkit/.../dockkit.module.css``                     120ms ease-out 三属性 + opacity
====================================================  ================================

v5 交付一个**布局编排器**: sidebar wide/rail/hidden 三态、dock 三档、
会话面板进出、右栏交替闪烁、轨迹栅格与时间轴游标, 全部可在检视台里真实
切换并观察几何读数与过渡, 而不是只播单条动效。

硬约束: 不新增根定义、不改冻结令牌、不动 logo、不注册/调用任何 ``/api/``
端点、零外链、幂等、减少动态与能力缺失自动降级、CUA 面板仍是最后一个裸
script 块; 默认零成本, 诊断需显式开启。
"""
from __future__ import annotations

CHOREOGRAPHY_MARK = 'data-tm5="choreography"'

CHOREOGRAPHY_CSS = r'''
/* ==========================================================================
   Tuan Web 工作台 · DSH 布局编排层 v5 (派生令牌只挂 html)
   ========================================================================== */
html{
  /* ui-sidebar/SidebarRoot 四个排版常数 */
  --tm5-sidebar-inline-padding:8px;
  --tm5-sidebar-label-gap:6px;
  --tm5-sidebar-paint-inset:3px;
  --tm5-sidebar-row-padding:12px;
  --tm5-sidebar-wide:var(--sidebar-w);
  --tm5-sidebar-rail:56px;
  --tm5-sidebar-dur-slow:260ms;
  --tm5-ds-ease:cubic-bezier(0.4,0,0.2,1);
  /* ui-session-panel */
  --tm5-panel-edge:8px;
  --tm5-panel-clear:40px;
  --tm5-panel-min-width:300px;
  /* ui-trajectory */
  --tm5-trajectory-request:clamp(180px, calc(36cqw - 56px), 480px);
  --tm5-trajectory-timeline:44px;
  --tm5-trajectory-cursor:180ms;
  /* 微交互 */
  --tm5-node:100ms;
  --tm5-dockkit:120ms;
  --tm5-highlight:2400ms;
  --tm5-flash-from:inset 0 0 0 2px color-mix(in srgb,var(--olive) 40%,transparent);
  --tm5-flash-to:inset 0 0 0 0 transparent;
}

/* ==========================================================================
   §S1 SidebarRoot: wide / rail / hidden 三态 + 宽度慢过渡
   上游: transition: width var(--ds-transition-duration-slow) var(--ds-ease-in-out)
   ========================================================================== */
html[data-tm5-layout="1"] .sidebar{
  transition:width var(--tm5-sidebar-dur-slow) var(--tm5-ds-ease),
             transform var(--tm5-sidebar-dur-slow) var(--tm5-ds-ease),
             box-shadow var(--tm5-sidebar-dur-slow) var(--tm5-ds-ease);
}
html[data-tm5-layout="1"][data-tm5-sidebar="wide"] .sidebar{
  width:var(--tm5-sidebar-wide);
}
html[data-tm5-layout="1"][data-tm5-sidebar="rail"] .sidebar{
  width:var(--tm5-sidebar-rail);
  /* SidebarRoot: grid-template-columns: 4px minmax(0,1fr) calc(padding - 2px) */
  padding-left:4px;padding-right:calc(var(--tm5-sidebar-inline-padding) - 2px);
}
html[data-tm5-layout="1"][data-tm5-sidebar="rail"] .sidebar .sess,
html[data-tm5-layout="1"][data-tm5-sidebar="rail"] .sidebar .brand-name,
html[data-tm5-layout="1"][data-tm5-sidebar="rail"] .sidebar .brand-ver{
  overflow:hidden;white-space:nowrap;text-overflow:ellipsis;
}
html[data-tm5-layout="1"][data-tm5-sidebar="hidden"] .sidebar{width:0;overflow:hidden;border-right:0}

/* Three upstream entrance keyframes */
@keyframes tm5WideIn{from{opacity:0}}
@keyframes tm5RailIn{from{opacity:0;transform:translateX(49px)}}
@keyframes tm5RailFadeIn{from{opacity:0}}
html[data-tm5-motion="1"][data-tm5-sidebar="wide"] .sidebar.tm5-wide-in{
  animation:tm5WideIn var(--tm5-sidebar-dur-slow) var(--tm5-ds-ease) both}
html[data-tm5-motion="1"][data-tm5-sidebar="rail"] .sidebar.tm5-rail-in{
  animation:tm5RailIn var(--tm5-sidebar-dur-slow) var(--tm5-ds-ease) both}
html[data-tm5-motion="1"] .sidebar .tm5-rail-fade{
  animation:tm5RailFadeIn var(--tm5-dockkit) var(--tm5-ds-ease) both}

/* ==========================================================================
   §P1 SessionPanel: 8px 边缘进出
   ========================================================================== */
@keyframes tm5SessionPanelEnter{
  from{opacity:0;transform:translateX(var(--tm5-panel-edge))}
  to{opacity:1;transform:translateX(0)}
}
@keyframes tm5SessionPanelExit{
  from{opacity:1;transform:translateX(0)}
  to{opacity:0;transform:translateX(var(--tm5-panel-edge))}
}
.tm5-panel-enter{animation:tm5SessionPanelEnter var(--tm5-dockkit) ease-out both}
.tm5-panel-exit{animation:tm5SessionPanelExit var(--tm5-dockkit) ease-out both}
.tm5-panel{
  min-width:min(var(--tm5-panel-min-width),100%);
  padding-right:var(--tm5-panel-clear);
}

/* ==========================================================================
   §F1 SidebarRight: flashOdd / flashEven 交替奇偶帧
   上游用两个同名定义不同名关键帧, 保证连续触发时动画会重启而非被合并。
   ========================================================================== */
@keyframes tm5FlashOdd{
  from{box-shadow:var(--tm5-flash-from)}to{box-shadow:var(--tm5-flash-to)}
}
@keyframes tm5FlashEven{
  from{box-shadow:var(--tm5-flash-from)}to{box-shadow:var(--tm5-flash-to)}
}
.tm5-flash-odd{animation:tm5FlashOdd var(--tm5-highlight,2400ms) ease-out both}
.tm5-flash-even{animation:tm5FlashEven var(--tm5-highlight,2400ms) ease-out both}
html[data-tm5-layout="1"] .dock{
  transition:width var(--tm5-sidebar-dur-slow) var(--tm5-ds-ease),
             box-shadow var(--tm5-sidebar-dur-slow) var(--tm5-ds-ease),
             border-radius var(--tm5-sidebar-dur-slow) var(--tm5-ds-ease);
}
html[data-tm5-layout="1"][data-tm5-dock="docked"] .dock{width:var(--dock-w)}
html[data-tm5-layout="1"][data-tm5-dock="wide"] .dock{width:420px}
html[data-tm5-layout="1"][data-tm5-dock="float"] .dock{
  width:var(--dock-w);
  border-radius:var(--r-brand);
  box-shadow:var(--glass-hi),0 18px 48px -12px color-mix(in srgb,var(--ink) 28%,transparent);
}

/* ==========================================================================
   §T1 Trajectory: 三套栅格 + 180ms 时间轴游标
   ========================================================================== */
.tm5-traj-table{
  display:grid;
  grid-template-columns:var(--tm5-trajectory-request) minmax(0,1fr);
  container-type:inline-size;
}
.tm5-traj-meta{
  display:grid;grid-template-columns:94px minmax(0,1fr);
}
.tm5-traj-row{
  display:grid;grid-template-columns:12px 12px max-content minmax(0,1fr);
}
.tm5-traj-timeline{
  display:grid;grid-template-columns:var(--tm5-trajectory-timeline) minmax(0,1fr);
  position:relative;
}
.tm5-traj-cursor{
  position:absolute;top:0;bottom:0;width:2px;left:0;
  background:var(--olive);border-radius:2px;
  transition:left var(--tm5-trajectory-cursor) ease-out,
             transform var(--tm5-dockkit) var(--tm5-ds-ease),
             opacity var(--tm5-dockkit) var(--tm5-ds-ease);
}

/* ==========================================================================
   §N1 Turn 节点与 dockkit 微交互 (100ms / 120ms)
   ========================================================================== */
.tm5-node{
  transition:transform var(--tm5-node) ease,color var(--tm5-node) ease;
}
.tm5-node-trigger{
  transition:background-color var(--tm5-node) ease,color var(--tm5-node) ease;
}
.tm5-dockkit-ctl{
  transition:color var(--tm5-dockkit) ease-out,
             background-color var(--tm5-dockkit) ease-out,
             border-color var(--tm5-dockkit) ease-out;
}
.tm5-dockkit-opacity{transition:opacity var(--tm5-dockkit) ease-out}
@media (hover: hover){
  .tm5-node:hover{transform:translateY(-1px)}
  .tm5-node-trigger:hover{background-color:var(--accent-soft)}
}

/* ==========================================================================
   §C1 编排器控件(追加进 v3 检视台)
   ========================================================================== */
.tm5-choreo-group{
  margin-top:8px;padding-top:8px;box-shadow:inset 0 1px 0 var(--hair);
  font-size:11px;color:var(--faint);letter-spacing:.03em;
}
.tm5-seg{display:flex;gap:4px;padding:6px 0;align-items:center}
.tm5-seg > small{font:10px/1 var(--font-mono);color:var(--faint);width:52px;flex:none}
.tm5-seg button{
  flex:1;border:0;border-radius:var(--r-xs);padding:5px 4px;cursor:pointer;
  font-size:10px;background:var(--sunken);color:var(--ink-2);
  box-shadow:inset 0 0 0 1px var(--hair);
  transition:color var(--tm5-dockkit) ease-out,
             background-color var(--tm5-dockkit) ease-out,
             border-color var(--tm5-dockkit) ease-out;
}
.tm5-seg button.on{background:var(--accent-soft);color:var(--ink)}
.tm5-readout{
  font:10px/1.5 var(--font-mono);color:var(--faint);
  padding:4px 0 8px;white-space:pre-wrap;max-height:110px;overflow:auto;
}

/* ==========================================================================
   §D1 降级
   ========================================================================== */
html[data-tm5-motion="0"] *,html[data-tm5-motion="0"] *::before,html[data-tm5-motion="0"] *::after{
  animation-duration:0ms!important;animation-iteration-count:1!important;
  transition-duration:0ms!important}
@media (prefers-reduced-motion: reduce){
  .sidebar,.dock,.tm5-wide-in,.tm5-rail-in,.tm5-rail-fade,
  .tm5-panel-enter,.tm5-panel-exit,.tm5-flash-odd,.tm5-flash-even,
  .tm5-traj-cursor,.tm5-node,.tm5-node-trigger{animation:none!important;transition:none!important}
}
'''

CHOREOGRAPHY_JS = r'''
(function(){
  'use strict';
  var K = window.__TUAN_CHOREOGRAPHY__ = {
    version:'5.0.0', source:'dsh-v0.4.0-rc.2 (MIT)', applied:[], played:[]
  };
  var $ = function(s,r){return (r||document).querySelector(s)};
  var $$ = function(s,r){return Array.prototype.slice.call((r||document).querySelectorAll(s))};
  var root = document.documentElement, body = document.body;
  if(!body){K.disabled='no-body';return}
  var CAP = {raf:typeof requestAnimationFrame==='function',
             mo:typeof MutationObserver==='function',
             getAnims:typeof document.getAnimations==='function',
             mm:typeof window.matchMedia==='function'};
  var reduce = CAP.mm ? matchMedia('(prefers-reduced-motion: reduce)') : {matches:false};
  K.cap=CAP;
  if(!CAP.raf || !CAP.mm){K.disabled='capability';return}

  var KEY='tuan-workbench.choreography.v5';
  var CFG={layout:true, motion:true, auto:true, sidebar:'wide', dock:'docked'};
  try{
    var saved=JSON.parse(localStorage.getItem(KEY)||'null');
    if(saved && typeof saved==='object'){
      Object.keys(CFG).forEach(function(k){
        if(typeof saved[k]===typeof CFG[k]) CFG[k]=saved[k];
      });
    }
  }catch(e){}
  if(['wide','rail','hidden'].indexOf(CFG.sidebar)<0) CFG.sidebar='wide';
  if(['docked','wide','float'].indexOf(CFG.dock)<0) CFG.dock='docked';
  var live=function(){return CFG.motion && !reduce.matches};
  function apply(){
    root.setAttribute('data-tm5-layout',CFG.layout?'1':'0');
    root.setAttribute('data-tm5-motion',live()?'1':'0');
    root.setAttribute('data-tm5-sidebar',CFG.sidebar);
    root.setAttribute('data-tm5-dock',CFG.dock);
    K.cfg=CFG; K.reduced=reduce.matches;
  }
  apply();
  if(reduce.addEventListener) reduce.addEventListener('change',apply);
  function persist(){try{localStorage.setItem(KEY,JSON.stringify(CFG))}catch(e){}}
  K.configure=function(p){
    if(!p||typeof p!=='object') return K.cfg;
    Object.keys(CFG).forEach(function(k){if(typeof p[k]===typeof CFG[k]) CFG[k]=p[k]});
    if(['wide','rail','hidden'].indexOf(CFG.sidebar)<0) CFG.sidebar='wide';
    if(['docked','wide','float'].indexOf(CFG.dock)<0) CFG.dock='docked';
    apply(); persist(); refresh(); return K.cfg;
  };

  /* ======================================================================
     §S2 SidebarRoot 三态编排: 切换时按上游关键帧入场
     wide-in (opacity) / rail-in (opacity + translateX(49px)) / rail-fade-in
     ====================================================================== */
  function replay(el,cls,ms){
    if(!el) return false;
    el.classList.remove(cls); void el.offsetWidth; el.classList.add(cls);
    setTimeout(function(){el.classList.remove(cls)},ms||600);
    return true;
  }
  function setSidebar(state, animate){
    if(['wide','rail','hidden'].indexOf(state)<0) return false;
    var prev=CFG.sidebar;
    CFG.sidebar=state; apply(); persist();
    /* 编排态是唯一真源: 单向同步宿主的折叠 class, 避免两套布局真源打架 */
    if(CFG.layout) body.classList.toggle('nav-collapsed', state==='hidden');
    if(animate!==false && live() && prev!==state){
      var sb=$('.sidebar');
      if(state==='wide') replay(sb,'tm5-wide-in',300);
      if(state==='rail') replay(sb,'tm5-rail-in',300);
      $$('.sidebar .sess').slice(0,4).forEach(function(el,i){
        setTimeout(function(){replay(el,'tm5-rail-fade',180)},i*18);
      });
    }
    K.played.push({id:'sidebar:'+state,ok:true,at:Date.now()});
    if(K.played.length>80) K.played.shift();
    refresh(); return true;
  }
  function setDock(state){
    if(['docked','wide','float'].indexOf(state)<0) return false;
    CFG.dock=state; apply(); persist();
    var d=$('#dock'); if(d && live()) flash(d);
    K.played.push({id:'dock:'+state,ok:true,at:Date.now()});
    if(K.played.length>80) K.played.shift();
    refresh(); return true;
  }
  K.setSidebar=setSidebar; K.setDock=setDock;

  /* ======================================================================
     §F2 flashOdd / flashEven: 交替奇偶帧保证连续触发能重播
     ====================================================================== */
  var flashParity=0;
  function flash(el){
    if(!el || !live()) return false;
    var cls=flashParity%2===0?'tm5-flash-odd':'tm5-flash-even';
    flashParity++;
    el.classList.remove('tm5-flash-odd','tm5-flash-even');
    void el.offsetWidth; el.classList.add(cls);
    return true;
  }
  K.flash=flash;

  /* ======================================================================
     §P2 SessionPanel 进出: 8px 边缘
     ====================================================================== */
  function panelTransition(mode,el){
    var host=el||$('#dock'); if(!host) return false;
    if(!live()) return true;
    host.classList.remove('tm5-panel-enter','tm5-panel-exit');
    void host.offsetWidth;
    host.classList.add(mode==='exit'?'tm5-panel-exit':'tm5-panel-enter');
    setTimeout(function(){host.classList.remove('tm5-panel-exit')},300);
    return true;
  }
  K.panelTransition=panelTransition;

  /* ======================================================================
     §T2 Trajectory: 时间轴游标 180ms ease-out
     ====================================================================== */
  var cursor=null, cursorPct=0;
  function moveCursor(pct){
    cursorPct=Math.max(0,Math.min(100,pct||0));
    if(!cursor){
      var tl=$('.tm5-traj-timeline');
      if(tl){cursor=document.createElement('div');cursor.className='tm5-traj-cursor';tl.appendChild(cursor)}
    }
    if(cursor) cursor.style.left=cursorPct+'%';
    K.cursor=cursorPct;
    return cursorPct;
  }
  K.moveCursor=moveCursor;

  /* ======================================================================
     §G1 几何读数: 编排态真值
     ====================================================================== */
  function geometry(){
    var sb=$('.sidebar'), d=$('#dock'), center=$('.center');
    return {
      sidebar:CFG.sidebar,
      sidebarWidth:sb?Math.round(sb.getBoundingClientRect().width):0,
      dock:CFG.dock,
      dockWidth:d?Math.round(d.getBoundingClientRect().width):0,
      centerWidth:center?Math.round(center.getBoundingClientRect().width):0,
      appDisplay:(function(){var a=$('.app');return a?getComputedStyle(a).display:'—'})(),
      sidebarTransition:sb?getComputedStyle(sb).transitionDuration:'—',
      panelEdge:getComputedStyle(root).getPropertyValue('--tm5-panel-edge').trim(),
      cursorPct:cursorPct
    };
  }
  K.geometry=geometry;

  /* ======================================================================
     §A1 自动绑定: 宿主动作驱动编排态
     ====================================================================== */
  if(CFG.auto){
    /* 宿主折叠按钮 → sidebar 三态循环 (wide → rail → hidden → wide) */
    var nav=$('#navToggle');
    if(nav) nav.addEventListener('click',function(){
      if(!CFG.layout) return;
      var order=['wide','rail','hidden'];
      var i=order.indexOf(CFG.sidebar);
      setSidebar(order[(i+1)%order.length]);
    });
    /* 宿主 body.nav-collapsed 由 setSidebar 单向同步, 不再另设观察器 */
    /* 会话切换 → session-panel-enter */
    var sidebar=$('#sessions')||$('.sidebar');
    if(sidebar && CAP.mo){
      var sessObs=new MutationObserver(function(){
        panelTransition('enter');
      });
      sessObs.observe(sidebar,{attributes:true,subtree:true,attributeFilter:['class']});
    }
    /* 右栏页签 → flashOdd/flashEven 交替 */
    var tabs=$('#dockTabs');
    if(tabs) tabs.addEventListener('click',function(e){
      if(e.target.closest('.dtab')) flash($('#dock'));
    });
    /* 会话滚动 → 时间轴游标同步(复用 v4 的 scroll 语义, 不新增监听) */
    var convo=$('#convo');
    if(convo) convo.addEventListener('scroll',function(){
      if(!live()) return;
      var floor=Math.max(1,convo.scrollHeight-convo.clientHeight);
      moveCursor(Math.round(convo.scrollTop/floor*100));
    },{passive:true});
    K.applied.push('auto:sidebar','auto:panel','auto:flash','auto:cursor');
  }

  /* ======================================================================
     §C2 编排器 UI: 追加进 v3 检视台
     ====================================================================== */
  var lab=$('.tm3-lab-body');
  var readout=null;
  function refresh(){
    if(!readout) return;
    var g=geometry();
    readout.textContent='布局编排 · '+K.source+'\n'+
      'sidebar '+g.sidebar+' '+g.sidebarWidth+'px · dock '+g.dock+' '+g.dockWidth+'px\n'+
      'center '+g.centerWidth+'px · app '+g.appDisplay+'\n'+
      '宽度过渡 '+g.sidebarTransition+' · panel-edge '+g.panelEdge+'\n'+
      '轨迹游标 '+g.cursorPct+'%';
    $$('.tm5-seg button').forEach(function(b){
      var k=b.getAttribute('data-k'), v=b.getAttribute('data-v');
      b.classList.toggle('on',CFG[k]===v);
    });
  }
  K.refresh=refresh;
  if(lab){
    /* 布局编排是用户重点项, 整组置顶, 打开控制台第一屏即可切换形态 */
    var wrap=document.createElement('div');
    var g0=document.createElement('div');g0.className='tm5-choreo-group';
    g0.textContent='布局编排 · v5 (形态切换与过渡)';wrap.appendChild(g0);
    [['sidebar','Sidebar',['wide','rail','hidden']],
     ['dock','Dock',['docked','wide','float']]].forEach(function(pair){
      var row=document.createElement('div');row.className='tm5-seg';
      var s=document.createElement('small');s.textContent=pair[1];row.appendChild(s);
      pair[2].forEach(function(v){
        var b=document.createElement('button');b.type='button';b.textContent=v;
        b.setAttribute('data-k',pair[0]);b.setAttribute('data-v',v);
        b.addEventListener('click',function(){
          if(pair[0]==='sidebar') setSidebar(v); else setDock(v);
        });
        row.appendChild(b);
      });
      wrap.appendChild(row);
    });
    var act=document.createElement('div');act.className='tm5-seg';
    var as=document.createElement('small');as.textContent='动作';act.appendChild(as);
    [['面板进','enter'],['面板出','exit'],['右栏闪','flash'],['游标','cursor']].forEach(function(p){
      var b=document.createElement('button');b.type='button';b.textContent=p[0];
      b.addEventListener('click',function(){
        if(p[1]==='enter'||p[1]==='exit') panelTransition(p[1]);
        else if(p[1]==='flash') flash($('#dock'));
        else moveCursor((cursorPct+25)%101);
        refresh();
      });
      act.appendChild(b);
    });
    wrap.appendChild(act);
    readout=document.createElement('div');readout.className='tm5-readout';wrap.appendChild(readout);
    /* 轨迹栅格演示件: 让三套 grid 与时间轴游标有真实落点 */
    var demo=document.createElement('div');demo.className='tm5-traj-timeline';
    demo.style.cssText='height:18px;margin:2px 0 8px;box-shadow:inset 0 0 0 1px var(--hair);border-radius:var(--r-xs)';
    wrap.appendChild(demo);
    lab.insertBefore(wrap, lab.firstChild);
    refresh();
    K.applied.push('lab:choreographer');
  }

  /* ======================================================================
     §D2 常数与诊断(显式开启才留轨迹)
     ====================================================================== */
  K.constants={
    sidebarRoot:{inlinePadding:'8px',labelGap:'6px',paintInset:'3px',rowPadding:'12px',
                 railInTranslate:'49px',wideIn:'opacity 0',columns:'4px minmax(0,1fr) calc(8px - 2px)',
                 rows:'8px max-content 2px max-content'},
    sessionPanel:{edge:'8px',clear:'40px',minWidth:'300px'},
    sidebarRight:{flash:'flashOdd / flashEven'},
    trajectory:{request:'clamp(180px, calc(36cqw - 56px), 480px)',meta:'94px minmax(0,1fr)',
                row:'12px 12px max-content minmax(0,1fr)',timeline:'44px minmax(0,1fr)',
                cursor:'180ms ease-out'},
    turnNode:{transform:'100ms ease',color:'100ms ease',background:'100ms ease'},
    dockkit:{properties:'120ms ease-out',opacity:'120ms ease-out'}
  };
  K.diagnose=function(on){
    if(!on){K.trace=null;return K}
    K.trace={t:Date.now(),cfg:CFG,cap:CAP,reduced:reduce.matches,
             geometry:geometry(),applied:K.applied.slice(),played:K.played.slice(),
             constants:K.constants,flashParity:flashParity};
    return K;
  };
})();
'''


def apply_choreography(html: str) -> str:
    """把 v5 布局编排层挂到桌面页; 幂等, 锚点缺失时按最保守方式追加。"""
    if not html or CHOREOGRAPHY_MARK in html:
        return html
    style = '<style ' + CHOREOGRAPHY_MARK + '>\n' + CHOREOGRAPHY_CSS + '\n</style>'
    script = '<script ' + CHOREOGRAPHY_MARK + '>\n' + CHOREOGRAPHY_JS + '\n</script>'
    head = '</head>'
    html = html.replace(head, style + '\n' + head, 1) if head in html else style + html
    body = '</body>'
    html = html.replace(body, script + '\n' + body, 1) if body in html else html + script
    return html


__all__ = ["CHOREOGRAPHY_CSS", "CHOREOGRAPHY_JS", "CHOREOGRAPHY_MARK", "apply_choreography"]
