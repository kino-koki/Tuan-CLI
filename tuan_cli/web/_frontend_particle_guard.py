# -*- coding: utf-8 -*-
"""Web 工作台 · TUAN 原版粒子守护层 v6。

本轮不引入任何外部粒子实现。用户明确要的是 **Tuan 原版** 的呼吸粒子点阵,
即主脚本里那套 ``buildParticleTargets`` / ``startParticles`` / ``frame``
(采样 "TUAN" 字形 → 呼吸脉动 → 鼠标斥力/触屏尾迹 → 弹簧回位, 背后无任何
光晕或光斑)。这一套算法**逐字不动**, v6 只修它被迭代层拖坏的运行条件。

问题根因(浏览器实测 1600x1000)
------------------------------
v3 布局层有一条 ``html[data-tm3-layout="1"] #welcome{width:min(100%,360px)}``,
而 v3 的 script 追加在主 IIFE **之后**执行。于是:

1. ``startParticles()`` 先跑, 按当时 ``#welcome`` 的 756px 宽建
   ``#tuan-canvas`` 位图 756×268 与等比例粒子 targets;
2. v3 script 随后才设 ``data-tm3-layout="1"``, ``#welcome`` 被压到 360px,
   但 canvas 内联 ``width:756px`` 不重算(``resize()`` 只监听 window.resize);
3. ``frame()`` 每帧用 ``welcomeEl.clientWidth``(=360) 去
   ``ctx.clearRect(0,0,w,h)`` 清一块 756 宽的位图 —— **右侧 396px 永不清除**,
   粒子每帧叠加, 字形糊成一团黑色毛刺, 且问候语被挤到画布中间。

修复: v3 撤掉对 ``#welcome`` 的宽度约束(见 ``_frontend_layout_motion.py``),
v6 再加一层**尺寸一致性守护**, 保证今后任何迭代层改变欢迎屏尺寸时,
都会触发 ``resizeParticles()`` 重算位图与 targets, 不再出现半清屏。

守护层职责(全部只做观察与触发, 不接管粒子算法)
----------------------------------------------
- ``ResizeObserver`` 观察 ``#welcome``, 尺寸变化用 rAF 合并后派发
  ``window.resize`` —— 主 IIFE 已在该事件里调 ``resizeParticles()``;
- ``check()`` 对比容器 clientWidth/Height、canvas 位图、DPR 与 clearRect 口径;
- ``repair()`` 主动派发一次 resize 让原版算法自我重算;
- 控制台追加「TUAN 原版粒子」读数: 容器 / 位图 / DPR / 一致率 / 呼吸态;
- ``prefers-reduced-motion`` 与 ``body.no-particles`` 下不干预(原版静态字标生效)。

硬约束: 不新增根定义、不改冻结令牌、不动 logo、不动 ``buildParticleTargets``
等粒子算法、不注册/调用任何 ``/api/`` 端点、零外链、幂等、CUA 面板仍是
最后一个裸 script 块; 默认零成本(无轮询、无逐帧扫描), 诊断需显式开启。
"""
from __future__ import annotations

PARTICLE_GUARD_MARK = 'data-tm6="particle-guard"'

PARTICLE_GUARD_CSS = r'''
/* ==========================================================================
   Tuan 原版粒子守护层 v6
   只锁住"画布必须跟容器等宽"这一条不变量, 不改粒子字形/配色/时间轴。
   ========================================================================== */
html{
  --tm6-canvas-dpr-cap:2;
}
/* 与 v3 同等特异性的兜底: 任何后续布局层都不得再压 #welcome 的宽度。
   原版 #welcome 是 width:100% 的欢迎屏, #tuan-canvas 以 inset:0 铺满它。 */
html[data-tm6="particle-guard"] #welcome{width:100%}
html[data-tm6="particle-guard"] #tuan-canvas{
  position:absolute;inset:0;width:100%;height:100%;display:block;
  pointer-events:none;z-index:1;filter:contrast(1.12) saturate(1.06);
}
/* 控制台读数块(追加进 v3 检视台, 不新建浮层) */
.tm6-guard-group{
  margin-top:8px;padding-top:8px;box-shadow:inset 0 1px 0 var(--hair);
  font-size:11px;color:var(--faint);letter-spacing:.03em;
}
.tm6-guard-row{display:flex;align-items:center;gap:8px;padding:5px 0;
  border-top:1px solid var(--hair)}
.tm6-guard-row span{flex:1;font-size:11px;color:var(--ink-2)}
.tm6-guard-row small{font:10px/1 var(--font-mono);color:var(--faint)}
.tm6-guard-readout{
  font:10px/1.5 var(--font-mono);color:var(--faint);
  padding:4px 0 8px;white-space:pre-wrap;max-height:110px;overflow:auto;
}
.tm6-ok{color:var(--olive)!important}
.tm6-bad{color:var(--danger)!important}
'''

PARTICLE_GUARD_JS = r'''
(function(){
  'use strict';
  var G = window.__TUAN_PARTICLE_GUARD__ = {
    version:'6.0.0', target:'TUAN 原版 buildParticleTargets / startParticles',
    applied:[], checks:0, repairs:0
  };
  var $ = function(s,r){return (r||document).querySelector(s)};
  var $$ = function(s,r){return Array.prototype.slice.call((r||document).querySelectorAll(s))};
  var root=document.documentElement, body=document.body;
  if(!body){G.disabled='no-body';return}
  var CAP={ro:typeof ResizeObserver==='function',
           raf:typeof requestAnimationFrame==='function',
           mm:typeof window.matchMedia==='function'};
  var reduce=CAP.mm?matchMedia('(prefers-reduced-motion: reduce)'):{matches:false};
  G.cap=CAP;

  /* ======================================================================
     §C1 不变量检查: 容器 / 位图 / DPR / clearRect 口径必须一致
     原版 frame() 用 welcomeEl.clientWidth/Height 作 clearRect 的范围,
     所以「canvas 位图 = 容器 * DPR」是字形不被糊掉的唯一条件。
     ====================================================================== */
  function state(){
    var w=$('#welcome'), cv=$('#tuan-canvas');
    if(!w||!cv) return {present:false,reason:'缺 #welcome 或 #tuan-canvas'};
    var cw=w.clientWidth, ch=w.clientHeight;
    var bw=cv.width, bh=cv.height;
    var dpr=Math.min(Math.min(body.classList.contains('mobile-ready')?1.5:2,
                              window.devicePixelRatio||1),2);
    var ew=Math.round(cw*dpr), eh=Math.round(ch*dpr);
    var staticFallback=body.classList.contains('no-particles');
    var applicable=!staticFallback && !reduce.matches;
    return {
      present:true, applicable:applicable,
      container:[cw,ch], bitmap:[bw,bh], expected:[ew,eh], dpr:dpr,
      ratioOk:!applicable || (Math.abs(bw-ew)<=1 && Math.abs(bh-eh)<=1),
      clearRectCoversBitmap:!applicable ||
        (cw>=bw/Math.max(dpr,1)-1 && ch>=bh/Math.max(dpr,1)-1),
      staticFallback:staticFallback,
      reduced:reduce.matches,
      canvasZ:getComputedStyle(cv).zIndex,
      canvasFilter:getComputedStyle(cv).filter
    };
  }
  G.state=state;
  function check(){
    G.checks++;
    var s=state(); G.last=s;
    if(!s.present) return s;
    if(!s.ratioOk && CAP.raf && !s.staticFallback && !s.reduced) repair();
    refresh();
    return s;
  }
  G.check=check;
  /* 触发主 IIFE 已有的 window.resize → resizeParticles()，不接管粒子算法 */
  function repair(){
    G.repairs++;
    window.dispatchEvent(new Event('resize'));
    return G.repairs;
  }
  G.repair=repair;

  /* ======================================================================
     §R1 ResizeObserver: welcome 尺寸变化后让原版算法重算位图与 targets
     ====================================================================== */
  var pending=0;
  function schedule(){
    if(pending) return;
    pending=CAP.raf?requestAnimationFrame(function(){pending=0;check()})
                    :setTimeout(function(){pending=0;check()},16);
  }
  var w=$('#welcome');
  if(CAP.ro && w){
    var ro=new ResizeObserver(schedule);
    ro.observe(w);
    G.applied.push('ResizeObserver:#welcome');
  } else {
    window.addEventListener('resize',schedule);
    G.applied.push('fallback:window.resize');
  }
  /* 主题切换会重绘配色但不改尺寸; 仍做一次一致性核对, 零轮询 */
  document.addEventListener('visibilitychange',function(){
    if(!document.hidden) schedule();
  });
  if(reduce.addEventListener) reduce.addEventListener('change',schedule);
  G.applied.push('visibility+reduced-motion');

  /* ======================================================================
     §U1 控制台读数(追加进 v3 检视台)
     ====================================================================== */
  var lab=$('.tm3-lab-body'), readout=null;
  function refresh(){
    if(!readout) return;
    var s=G.last||state();
    readout.textContent='TUAN 原版粒子 · 守护 v6\n'+
      (s.present
        ? '容器 '+s.container.join('×')+' · 位图 '+s.bitmap.join('×')+'\n'+
          'DPR '+s.dpr+' → 期望 '+s.expected.join('×')+'\n'+
          '位图/容器一致 '+(s.ratioOk?'是':'否')+' · clearRect 覆盖 '+
          (s.applicable?(s.clearRectCoversBitmap?'是':'否'):'不适用')+'\n'+
          '画布适用 '+(s.applicable?'是':'否 · 静态字标降级')+' · 静态字标 '+(s.staticFallback?'开':'关')+
          ' · 减少动态 '+(s.reduced?'开':'关')+'\n'+
          '核对 '+G.checks+' 次 · 重算 '+G.repairs+' 次'
        : '不可用: '+s.reason);
    readout.classList.toggle('tm6-ok',!!(s.present&&s.ratioOk));
    readout.classList.toggle('tm6-bad',!!(s.present&&!s.ratioOk));
  }
  G.refresh=refresh;
  if(lab){
    var g=document.createElement('div');g.className='tm6-guard-group';
    g.textContent='TUAN 原版粒子 · 守护';lab.appendChild(g);
    var row=document.createElement('div');row.className='tm6-guard-row';
    var sp=document.createElement('span');sp.textContent='欢迎屏 / 画布一致性';
    var small=document.createElement('small');small.textContent='v18 原版';
    var b=document.createElement('button');b.className='tm3-lab-btn';b.type='button';b.textContent='重算';
    b.addEventListener('click',function(){repair();setTimeout(check,80);
      b.textContent='已重算';setTimeout(function(){b.textContent='重算'},900)});
    row.appendChild(sp);row.appendChild(small);row.appendChild(b);lab.appendChild(row);
    readout=document.createElement('div');readout.className='tm6-guard-readout';lab.appendChild(readout);
    G.applied.push('lab:particle-guard');
  }
  /* 首次核对延后一帧: 等所有迭代层的属性都已落到 html 上 */
  if(CAP.raf) requestAnimationFrame(function(){requestAnimationFrame(check)});
  else setTimeout(check,32);

  /* ======================================================================
     §D1 诊断(显式开启才留轨迹)
     ====================================================================== */
  G.diagnose=function(on){
    if(!on){G.trace=null;return G}
    G.trace={t:Date.now(),cap:CAP,reduced:reduce.matches,state:state(),
             applied:G.applied.slice(),checks:G.checks,repairs:G.repairs};
    return G;
  };
})();
'''


def apply_particle_guard(html: str) -> str:
    """把 v6 原版粒子守护层挂到桌面页; 幂等, 锚点缺失时按最保守方式追加。"""
    if not html or PARTICLE_GUARD_MARK in html:
        return html
    style = '<style ' + PARTICLE_GUARD_MARK + '>\n' + PARTICLE_GUARD_CSS + '\n</style>'
    script = '<script ' + PARTICLE_GUARD_MARK + '>\n' + PARTICLE_GUARD_JS + '\n</script>'
    head = '</head>'
    html = html.replace(head, style + '\n' + head, 1) if head in html else style + html
    # 让 html 带上守护标记, 兜底规则才有同等特异性
    html = html.replace('<html lang="zh-CN">', '<html lang="zh-CN" ' + PARTICLE_GUARD_MARK + '>', 1)
    body = '</body>'
    html = html.replace(body, script + '\n' + body, 1) if body in html else html + script
    return html


__all__ = ["PARTICLE_GUARD_CSS", "PARTICLE_GUARD_JS", "PARTICLE_GUARD_MARK", "apply_particle_guard"]
