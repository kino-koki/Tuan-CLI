# -*- coding: utf-8 -*-
"""Web 工作台迭代层: 样式 / 控件 / 空间 / 交互 / 动效的增量重设计。

设计约束（与 docs/preview/WEB_WORKBENCH_ITERATION.md 同源）:

* **只保留 Tuan 自身设计语言**: 和纸玻璃、3px 雕版方框、中国红、墨色四级、
  三套字体骨架。本模块**不新增 :root 定义**, 不改写两块冻结令牌, 只挂在
  ``html`` / ``html[data-scheme="dark"]`` 上派生 ``--tm-*`` 令牌。
* **不动能力与接线**: 不注册、不调用、不伪造任何 ``/api/*`` 端点;
  所有操作通过点击宿主既有控件复用到原有逻辑链 (CLI 接线保持原样)。
* **不动 logo**: ``--tuan-logo`` / ``--tuan-logo-raw`` 的 base64 一律不碰。
* **不引入外部契约**: 动效命名走 ``tm-*`` / ``data-tm-*``, 不引入 dsh 对齐期
  的 ``data-chat-motion`` / ``__DSH_*`` / ``@scope`` 等符号 (守护测试要求)。
* **零外链**: 样式与脚本内嵌, 断网 / ``file://`` 下可完整降级。

注入点见 ``frontend.py``: 先 ``apply_iteration`` 再 ``_inject_panel``,
使 CUA 面板仍是最后一个裸 ``<script>`` 块 (既有守护测试的 rfind 约定)。
"""
from __future__ import annotations

ITERATION_MARK = 'data-tm="iteration"'

# ---------------------------------------------------------------- 样式层
ITERATION_CSS = r'''
/* ==========================================================================
   Tuan Web 工作台 · 迭代层 §0  派生令牌
   只挂在 html 上, 不碰 :root 冻结块; 所有取值从宿主令牌派生, 不引入新色系。
   ========================================================================== */
html{
  --tm-scale:1;                       /* 动效强度: 0.5 - 1.5, 由设置层写入 */
  --tm-ease:cubic-bezier(.16,1,.3,1); /* 沿用宿主 --ease, 非线性有终点 */
  --tm-spring:cubic-bezier(.34,1.56,.64,1);
  --tm-130:calc(130ms * var(--tm-scale));   /* 颜色 / 位移 */
  --tm-150:calc(150ms * var(--tm-scale));   /* 幽灵退场 */
  --tm-200:calc(200ms * var(--tm-scale));   /* 浮层入场 / 输入框收缩 */
  --tm-220:calc(220ms * var(--tm-scale));   /* 行内横向归位 */
  --tm-230:calc(230ms * var(--tm-scale));   /* 阴影 / 缩放 */
  --tm-240:calc(240ms * var(--tm-scale));   /* 会话切换上浮 */
  --tm-260:calc(260ms * var(--tm-scale));   /* 折叠收起 / 浮层入场上限 */
  --tm-340:calc(340ms * var(--tm-scale));   /* 折叠打开 / 行生长 */
  --tm-380:calc(380ms * var(--tm-scale));   /* 发送幽灵 */
  /* 空间节奏: 从 3px 雕版方框出发的 4 的倍数阶梯 */
  --tm-gap-1:4px; --tm-gap-2:8px; --tm-gap-3:12px; --tm-gap-4:16px;
  --tm-gap-6:24px; --tm-gap-8:32px;
  --tm-rail:min(100% - 48px, 780px);  /* 对话列与 composer 共用一条阅读轨 */
  --tm-dock-min:288px; --tm-dock-max:560px;
  --tm-hair:0 0 0 1px var(--hair);
  --tm-ring:inset 0 0 0 1px var(--glass-line),
            0 0 0 1.5px color-mix(in srgb,var(--olive) 62%,transparent),
            0 0 12px color-mix(in srgb,var(--olive) 16%,transparent);
  --tm-ink-hi:color-mix(in srgb,var(--ink) 8%,transparent);
  --tm-lift:-1px;
}
html[data-scheme="dark"]{
  --tm-ink-hi:color-mix(in srgb,var(--surface) 10%,transparent);
  --tm-ring:inset 0 0 0 1px var(--glass-line),
            0 0 0 1.5px color-mix(in srgb,var(--moss) 62%,transparent),
            0 0 12px color-mix(in srgb,var(--moss) 18%,transparent);
}

/* ==========================================================================
   §1  空间布局再设计
   保留 flex 的 .app 骨架, 只把"列内节奏"重排: 一条阅读轨 + 可拖拽右栏。
   ========================================================================== */
.tm-stage .center{min-width:0}
.tm-stage .convo-inner{
  width:var(--tm-rail);
  margin-inline:auto;
  padding-block:var(--tm-gap-4) var(--tm-gap-6);
}
.tm-stage .composer-wrap{width:100%;display:flex;justify-content:center}
.tm-stage .composer{width:var(--tm-rail);max-width:var(--tm-rail)}
.tm-stage .convo{scroll-padding-block:var(--tm-gap-6)}
.tm-stage .msg{margin-block:var(--tm-gap-3)}
.tm-stage .agent-body p{transition:color var(--tm-130) var(--tm-ease)}
/* 顶栏: 控件分组用发丝边与间距分层, 不新增卡片面 */
.tm-stage .topbar{gap:var(--tm-gap-2)}
.tm-stage .mode-seg{gap:2px;padding:2px}
.tm-stage .mode-key{
  border-radius:var(--r-brand);
  transition:color var(--tm-130) var(--tm-ease),
             background-color var(--tm-130) var(--tm-ease),
             box-shadow var(--tm-230) var(--tm-ease),
             transform var(--tm-130) var(--tm-ease);
}
.tm-stage .mode-key.active{box-shadow:var(--shadow-1)}
/* 侧栏: 分组标题与行之间的呼吸, 以及固定/暂存的视觉分隔 */
.tm-stage .sb-scroll{padding-inline:var(--tm-gap-2)}
.tm-stage .sb-group{margin-bottom:var(--tm-gap-3)}
.tm-stage .sb-label{padding-inline:var(--tm-gap-2)}
.tm-stage .sess-wrap{margin-block:2px}
.tm-stage .sb-foot{padding-top:var(--tm-gap-2)}
/* 右栏: 拖拽柄只占 6px, 不改变 dock 的既有宽度契约 */
.tm-grip{
  position:absolute;left:-3px;top:0;bottom:0;width:6px;
  cursor:col-resize;z-index:6;touch-action:none;
  background:transparent;
}
.tm-grip::after{
  content:"";position:absolute;left:2px;top:50%;width:2px;height:34px;
  transform:translateY(-50%);border-radius:2px;
  background:var(--line-2);opacity:0;
  transition:opacity var(--tm-130) var(--tm-ease);
}
.tm-grip:hover::after,.tm-grip:focus-visible::after,body.tm-resizing .tm-grip::after{opacity:.9}
.tm-grip:focus-visible{outline:none;box-shadow:var(--tm-ring)}
body.tm-resizing{cursor:col-resize;user-select:none}
body.tm-resizing .tm-grip::after{background:var(--olive)}
.tm-stage .dock{position:relative}
.tm-stage .dock-head{letter-spacing:.01em}
.tm-stage .dtab{
  transition:color var(--tm-130) var(--tm-ease),
             background-color var(--tm-130) var(--tm-ease),
             transform var(--tm-130) var(--tm-ease);
}
.tm-stage .dtab.active{transform:translateY(var(--tm-lift))}
/* 3px 雕版方框: 新控件沿用 --r-brand, 不引入新圆角语言 */
.tm-seal{
  border-radius:var(--r-brand);
  box-shadow:var(--tm-hair),var(--shadow-1);
}

/* ==========================================================================
   §2  控件层: 所有小动作共用一套曲线
   零特异性 :where(), 只补过渡与按下回弹, 不覆盖宿主高优先级状态样式。
   ========================================================================== */
:where(button,.pill,.sb-row,.dtab,.mode-key,.c-icon,.mini,.tb-icon,.send,
       .pl-item,.pop-item,.starter,.chip-mini){
  transition:color var(--tm-130) var(--tm-ease),
             background-color var(--tm-130) var(--tm-ease),
             border-color var(--tm-130) var(--tm-ease),
             transform var(--tm-130) var(--tm-ease),
             box-shadow var(--tm-230) var(--tm-ease);
}
:where(button,.pill,.sb-row,.dtab,.mode-key,.c-icon,.mini,.tb-icon,.send):focus-visible{
  outline:none;box-shadow:var(--tm-ring);
}
:where(button,.pill,.sb-row,.dtab,.mode-key,.c-icon,.mini,.tb-icon,.send):active:not(:disabled){
  transform:scale(.985);
}
.tm-stage .sb-row:hover,.tm-stage .pl-item:hover,.tm-stage .pop-item:hover{
  transform:translateX(1px);
}
.tm-stage .tb-icon:hover,.tm-stage .c-icon:hover,.tm-stage .mini:hover{
  transform:translateY(var(--tm-lift));
}
.tm-stage .pill:hover{box-shadow:var(--shadow-1)}
/* 聚焦光边: 只在 composer 获得焦点时沿上缘扫一次, 用墨绿不用外色 */
.tm-composer-edge{position:relative;overflow:hidden}
.tm-composer-edge::after{
  content:"";position:absolute;inset:0 auto auto 0;height:1px;width:100%;
  background:linear-gradient(90deg,transparent,
             color-mix(in srgb,var(--olive) 78%,transparent),transparent);
  transform:translateX(-102%);opacity:0;pointer-events:none;
}
.tm-composer-edge.tm-edge-run::after{
  animation:tmEdge var(--tm-380) var(--tm-ease) 1 both;
}
@keyframes tmEdge{
  0%{transform:translateX(-102%);opacity:0}
  18%{opacity:.9}
  100%{transform:translateX(102%);opacity:0}
}
/* 玻璃祖先不做 opacity 动画: 会让 backdrop-filter 在动画期间失效 */

/* ==========================================================================
   §3  动效令牌对应的状态类 (由 JS 挂/摘, 全部只写 transform / height)
   ========================================================================== */
/* 行生长: 从 0 高度沿曲线长出, 首帧 0px; 只在活跃轮次播放 */
@keyframes tmGrow{
  from{height:0;overflow:hidden}
  to{height:var(--tm-h,auto);overflow:hidden}
}
.tm-grow{animation:tmGrow var(--tm-340) var(--tm-ease) both}
@keyframes tmSlideUser{from{transform:translateX(6px)}to{transform:translateX(0)}}
@keyframes tmSlideAgent{from{transform:translateX(-6px)}to{transform:translateX(0)}}
.tm-shift-user{animation:tmSlideUser var(--tm-220) var(--tm-ease) both}
.tm-shift-agent{animation:tmSlideAgent var(--tm-220) var(--tm-ease) both}
/* 折叠: 开 340 / 关 260, 内容淡出到 .3 而不是消失 */
.tm-collapse{overflow:hidden;transition:height var(--tm-340) var(--tm-ease),
             opacity var(--tm-260) var(--tm-ease)}
.tm-collapse.tm-closing{transition-duration:var(--tm-260);opacity:.3}
.tm-collapse.tm-instant{transition:none}
/* 浮层: 上浮 + 缩放入场, 不做淡入 */
@keyframes tmPopIn{
  from{transform:translateY(8px) scale(.985)}
  to{transform:translateY(0) scale(1)}
}
.tm-pop-in{animation:tmPopIn var(--tm-200) var(--tm-ease) both}
@keyframes tmGhost{from{transform:translateY(0) scale(1)}to{transform:translateY(6px) scale(.985)}}
.tm-ghost{animation:tmGhost var(--tm-150) var(--tm-ease) both;pointer-events:none}
/* 下拉逐行错峰 */
@keyframes tmStagger{from{transform:translateY(4px)}to{transform:translateY(0)}}
.tm-stagger>*{animation:tmStagger var(--tm-200) var(--tm-ease) both}
.tm-stagger>*:nth-child(2){animation-delay:calc(18ms * var(--tm-scale))}
.tm-stagger>*:nth-child(3){animation-delay:calc(36ms * var(--tm-scale))}
.tm-stagger>*:nth-child(4){animation-delay:calc(54ms * var(--tm-scale))}
.tm-stagger>*:nth-child(n+5){animation-delay:calc(72ms * var(--tm-scale))}
/* 等待第一个字: 呼吸占位行 */
@keyframes tmBreath{0%,100%{opacity:.34}50%{opacity:.72}}
.tm-breath{
  height:14px;width:38%;border-radius:var(--r-brand);
  background:var(--tm-ink-hi);margin:var(--tm-gap-2) 0;
  animation:tmBreath 1.9s ease-in-out infinite;
}
/* 会话切换: 整个对话区 240ms 上浮, 只 translate, 不整树淡入 */
@keyframes tmViewIn{from{transform:translateY(10px)}to{transform:translateY(0)}}
.tm-view-in{animation:tmViewIn var(--tm-240) var(--tm-ease) both}
/* 平滑跟随只改 flow 的视觉位移, 不改真实 scrollTop */
.tm-flow{will-change:transform}
/* 发送占位: 输入框收缩的每一像素都由它补回来 */
.tm-placeholder{transition:height var(--tm-200) var(--tm-ease)}
/* 模型标签换字: 2.5px 模糊位移 */
@keyframes tmModelOut{from{filter:blur(0);transform:translateY(0)}
  to{filter:blur(2.5px);transform:translateY(-2.5px)}}
@keyframes tmModelIn{from{filter:blur(2.5px);transform:translateY(2.5px)}
  to{filter:blur(0);transform:translateY(0)}}
.tm-model-out{animation:tmModelOut var(--tm-130) var(--tm-ease) both}
.tm-model-in{animation:tmModelIn var(--tm-200) var(--tm-ease) both}
/* 停止 / 暂停状态提示胶囊: 沿用中国红发丝口径 */
.tm-status-pill{
  display:inline-flex;align-items:center;gap:6px;
  padding:3px var(--tm-gap-2);border-radius:var(--r-full);
  font-size:11px;color:var(--danger);
  background:var(--danger-soft);
  border:1px solid color-mix(in srgb,var(--danger) 30%,transparent);
}

/* ==========================================================================
   §4  控件形态与层次收紧 (仍只用 Tuan 既有材质)
   3px 雕版角、发丝边、墨绿刻线、和纸玻璃上缘高光; 不改色系、不改字体骨架。
   ========================================================================== */
.tm-stage .sidebar,.tm-stage .dock{box-shadow:inset -1px 0 0 var(--hair)}
.tm-stage .topbar{box-shadow:inset 0 -1px 0 var(--hair)}
.tm-stage .mode-seg{
  border-radius:var(--r-brand);
  background:color-mix(in srgb,var(--surface) 72%,transparent);
  box-shadow:inset 0 0 0 1px var(--line),var(--shadow-1);
}
.tm-stage .mode-key.active{
  background:var(--accent-soft);color:var(--ink);
  box-shadow:inset 0 0 0 1px var(--glass-edge),var(--shadow-1);
}
.tm-stage .composer{
  border-radius:var(--r-brand);
  box-shadow:var(--glass-hi),var(--shadow-2);
}
.tm-stage .pill,.tm-stage .c-icon,.tm-stage .mini{
  border-radius:var(--r-brand);
  box-shadow:inset 0 0 0 1px var(--hair);
}
.tm-stage .send{
  border-radius:var(--r-brand);
  box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--send-ink) 18%,transparent),var(--shadow-1);
}
/* 会话行左侧指示条: 活跃项用墨绿, 不引入新强调色 */
.tm-stage .sess{position:relative}
.tm-stage .sess::before{
  content:"";position:absolute;left:0;top:20%;bottom:20%;width:2px;
  border-radius:2px;background:transparent;
  transition:background-color var(--tm-130) var(--tm-ease);
}
.tm-stage .sess:hover::before{background:var(--line-2)}
.tm-stage .sess.active::before{background:var(--olive)}
html[data-scheme="dark"] .tm-stage .sess.active::before{background:var(--moss)}
/* 右栏页签下缘刻线: 与 3px 雕版方框同一套几何 */
.tm-stage .dtab.active{box-shadow:inset 0 -2px 0 var(--olive)}
html[data-scheme="dark"] .tm-stage .dtab.active{box-shadow:inset 0 -2px 0 var(--moss)}
.tm-stage .sb-brand{padding-bottom:var(--tm-gap-2)}
.tm-stage .sb-label{color:var(--faint)}
/* 对话列与 composer 之间的留白节奏, 不新增卡片面 */
.tm-stage .composer-wrap{padding-bottom:var(--tm-gap-3)}

/* ==========================================================================
   §5  降级: 系统减少动态效果 / 能力缺失 / 用户关闭
   ========================================================================== */
html[data-tm-off="1"] *,html[data-tm-off="1"] *::before,html[data-tm-off="1"] *::after{
  animation-duration:0ms!important;animation-iteration-count:1!important;
  transition-duration:0ms!important;
}
@media (prefers-reduced-motion: reduce){
  .tm-grow,.tm-shift-user,.tm-shift-agent,.tm-pop-in,.tm-ghost,
  .tm-stagger>*,.tm-view-in,.tm-model-out,.tm-model-in,
  .tm-composer-edge.tm-edge-run::after{animation:none!important}
  .tm-collapse,.tm-placeholder,.tm-flow{transition:none!important}
  .tm-breath{animation:none;opacity:.5}
}
'''


# ---------------------------------------------------------------- 控制器层
ITERATION_JS = r'''
(function(){
  'use strict';
  var M = window.__TUAN_ITERATION__ = {version:'1.0.0', ctrl:[]};
  var $ = function(s,r){return (r||document).querySelector(s)};
  var $$ = function(s,r){return Array.prototype.slice.call((r||document).querySelectorAll(s))};
  var body = document.body, root = document.documentElement;
  if(!body){M.disabled='no-body';return}

  /* ---------------------------------------------------------------- §0 能力
     所有能力在挂监听之前先探测; 缺一项只降级对应动效, 不报错、不坏布局。 */
  var CAP = {
    waapi: typeof Element.prototype.animate === 'function',
    ro: typeof ResizeObserver === 'function',
    raf: typeof requestAnimationFrame === 'function',
    mo: typeof MutationObserver === 'function',
    mm: typeof window.matchMedia === 'function',
    glass: !!(window.CSS && CSS.supports && CSS.supports('backdrop-filter','blur(2px)'))
  };
  var reduce = CAP.mm ? window.matchMedia('(prefers-reduced-motion: reduce)') : {matches:false};
  M.cap = CAP;
  if(!CAP.waapi || !CAP.mo || !CAP.mm){M.disabled='capability';root.setAttribute('data-tm-off','1');return}
  body.classList.add('tm-stage');

  /* ---------------------------------------------------------------- §1 设置
     纯本地, 零请求; 动效强度 0.5-1.5, 系统减少动态效果优先。 */
  var KEY = 'tuan-workbench.iteration.v1';
  var CFG = {on:true, scale:1, chat:true, follow:true, collapse:true,
             overlay:true, edge:true, grip:true, viewport:'smooth'};
  try{
    var saved = JSON.parse(localStorage.getItem(KEY) || 'null');
    if(saved && typeof saved === 'object'){
      Object.keys(CFG).forEach(function(k){
        if(typeof saved[k] === typeof CFG[k]) CFG[k] = saved[k];
      });
    }
  }catch(e){}
  CFG.scale = Math.min(1.5, Math.max(.5, Number(CFG.scale) || 1));
  function applyCfg(){
    root.style.setProperty('--tm-scale', CFG.scale);
    root.setAttribute('data-tm-off', (!CFG.on || reduce.matches) ? '1' : '0');
    M.cfg = CFG;
  }
  applyCfg();
  if(reduce.addEventListener) reduce.addEventListener('change', applyCfg);
  M.configure = function(patch){
    if(!patch || typeof patch !== 'object') return M.cfg;
    Object.keys(CFG).forEach(function(k){if(typeof patch[k] === typeof CFG[k]) CFG[k] = patch[k]});
    CFG.scale = Math.min(1.5, Math.max(.5, Number(CFG.scale) || 1));
    applyCfg();
    try{localStorage.setItem(KEY, JSON.stringify(CFG))}catch(e){}
    return M.cfg;
  };
  var live = function(){return CFG.on && !reduce.matches};

  /* ---------------------------------------------------------------- §2 控件层
     统一曲线已在样式层用零特异性 :where() 给出; 这里只做焦点光边与
     "按下回弹"的事件驱动补强, 不覆盖宿主任何监听器。 */
  var composer = $('.composer');
  if(composer && CFG.edge){
    composer.classList.add('tm-composer-edge');
    var edgeRun = function(){
      if(!live()) return;
      composer.classList.remove('tm-edge-run');
      void composer.offsetWidth;
      composer.classList.add('tm-edge-run');
    };
    composer.addEventListener('focusin', edgeRun);
    composer.addEventListener('animationend', function(e){
      if(e.animationName === 'tmEdge') composer.classList.remove('tm-edge-run');
    });
  }
  M.ctrl.push('controls');

  /* ---------------------------------------------------------------- §3 行生长
     新内容不是"出现"而是"长出来": 从 0 高度沿曲线到自然高度, 首帧 0px,
     再叠 220ms 横向归位 (用户行右 6px / 其余左 6px)。不做淡入、不做纵向位移,
     避免玻璃祖先 opacity<1 时 backdrop-filter 失效与三条纵向轨迹打架。
     只在活跃轮次播放; 历史加载 / 上翻 / 切回旧会话不重播。 */
  var convoInner = $('#convoInner'), convo = $('#convo'), sendBtn = $('#send');
  var activeUntil = 0, lastRowCount = 0;
  function markActive(ms){ activeUntil = Date.now() + (ms || 8000); }
  function isActive(){
    if(Date.now() < activeUntil) return true;
    return !!(sendBtn && (sendBtn.classList.contains('stopping') ||
              body.classList.contains('live-agent') && body.classList.contains('streaming')));
  }
  function grow(row){
    if(!CFG.chat || !live() || !isActive() || !CAP.waapi) return false;
    if(row.dataset.tmGrown) return false;
    row.dataset.tmGrown = '1';
    var h = row.getBoundingClientRect().height;
    if(h < 1.5) return false;                 /* 高度差过小直接落位 */
    row.style.setProperty('--tm-h', h + 'px');
    row.classList.add('tm-grow');
    row.classList.add(row.classList.contains('msg-user') ? 'tm-shift-user' : 'tm-shift-agent');
    row.addEventListener('animationend', function(e){
      if(e.animationName === 'tmGrow'){
        row.classList.remove('tm-grow','tm-shift-user','tm-shift-agent');
        row.style.removeProperty('--tm-h');
        delete row.dataset.tmGrown;
      }
    });
    return true;
  }
  if(convoInner && CAP.mo){
    lastRowCount = $$('.msg', convoInner).length;
    var rowObs = new MutationObserver(function(recs){
      if(!live() || !CFG.chat) return;
      var fresh = [];
      recs.forEach(function(r){
        (r.addedNodes || []).forEach(function(n){
          if(n.nodeType !== 1) return;
          if(n.classList && n.classList.contains('msg')) fresh.push(n);
          else if(n.querySelectorAll) $$('.msg', n).forEach(function(x){fresh.push(x)});
        });
      });
      if(!fresh.length) return;
      if(!isActive()){ lastRowCount = $$('.msg', convoInner).length; return; }
      /* 活跃窗口内批量新增: 最多 15 条同批, 防止长会话首帧风暴 */
      fresh.slice(0,15).forEach(grow);
      dropBreath();
    });
    rowObs.observe(convoInner, {childList:true, subtree:true});
    M.ctrl.push('rows');
  }

  /* ---------------------------------------------------------------- §4 平滑跟随
     视觉层: 只改 .convo-inner 的 translate, 不改真实 scrollTop, 不读布局,
     同一帧多次滚动只写一次; 用户上滚 / 滚轮 / 触摸立刻中止, 回合结束还原。 */
  var flowT = 0, followRaf = 0, followOn = false;
  function followRelease(){
    followOn = false;
    if(followRaf && CAP.raf) cancelAnimationFrame(followRaf);
    followRaf = 0;
    if(convoInner){
      convoInner.classList.remove('tm-flow');
      convoInner.style.transform = '';
    }
    flowT = 0;
  }
  function followStep(){
    if(!followOn || !CFG.follow || !live()) return;
    /* 90ms 时间常数的一阶阻尼; 纯数学, 不测浏览器性能 */
    flowT *= .86;
    if(flowT < .2){ followRelease(); return }
    if(convoInner) convoInner.style.transform = 'translateY(' + (-Math.min(flowT, 360)).toFixed(1) + 'px)';
    if(CAP.raf) followRaf = requestAnimationFrame(followStep);
  }
  function followKick(delta){
    if(!CFG.follow || !live() || !CAP.raf || !convoInner) return;
    if(!isActive()) return;
    /* 只有读者原本贴底时才跟随 */
    if(convo){
      var d = convo.scrollHeight - convo.scrollTop - convo.clientHeight;
      if(d > 48) return;
    }
    flowT = Math.min(360, flowT + Math.max(1, delta || 16));
    if(!followOn){
      followOn = true;
      convoInner.classList.add('tm-flow');
      followRaf = requestAnimationFrame(followStep);
    }
  }
  function abortFollow(){ if(followOn) followRelease() }
  if(convo){
    ['wheel','touchstart','touchmove','keydown'].forEach(function(t){
      convo.addEventListener(t, abortFollow, {passive:true});
    });
  }
  M.ctrl.push('follow');

  /* ---------------------------------------------------------------- §5 折叠
     不接管宿主显示逻辑: 只在 aria-expanded / class 切换之后做一次高度补偿,
     打开 340ms、关闭 260ms, 关闭时内容淡到 .3; 取不到高度就跳过。 */
  function collapseCompensate(target, opening){
    if(!CFG.collapse || !live() || !CAP.waapi || !target) return;
    try{
      if(target.offsetParent === null && !opening) return;
      var h = target.getBoundingClientRect().height;
      if(h < 1.5){target.classList.add('tm-collapse','tm-instant');return}
      target.classList.remove('tm-instant');
      target.classList.add('tm-collapse');
      var dur = opening ? 340 : 260;
      target.animate(
        [{height: opening ? '0px' : h + 'px', opacity: opening ? .3 : 1},
         {height: opening ? h + 'px' : '0px', opacity: opening ? 1 : .3}],
        {duration: dur * CFG.scale, easing:'cubic-bezier(.16,1,.3,1)'}
      ).onfinish = function(){target.classList.remove('tm-collapse','tm-closing')};
    }catch(e){}
  }
  var expandObs = new MutationObserver(function(recs){
    if(!live() || !CFG.collapse) return;
    recs.forEach(function(r){
      var el = r.target;
      if(r.attributeName === 'class' && el.classList &&
         (el.classList.contains('stack-head') || el.classList.contains('tool-stack'))){
        var b = $('.stack-body', el.parentNode) || $('.stack-body', el);
        if(b) collapseCompensate(b, el.classList.contains('open'));
      }
      if(r.attributeName === 'aria-expanded'){
        var id = el.getAttribute('aria-controls');
        var t = id ? document.getElementById(id) : el.nextElementSibling;
        if(t && t.classList && (t.classList.contains('stack-body') || t.classList.contains('card-body')))
          collapseCompensate(t, el.getAttribute('aria-expanded') === 'true');
      }
    });
  });
  expandObs.observe(body, {subtree:true, attributes:true,
    attributeFilter:['class','aria-expanded']});
  M.ctrl.push('collapse');

  /* ---------------------------------------------------------------- §6 浮层
     入场上浮/缩放 200ms 且下拉逐行错峰; 退场用 150ms 幽灵克隆
     (inert + 不响应指针; 超 600 后代 / 含媒体 / 含玻璃输入框直接跳过)。
     宿主已有动画时让位, 同一浮层 500ms 内不重播。 */
  var OVERLAYS = ['#pop','#palette','#viewMenu','#modal','#slash','#hk'];
  var lastPop = Object.create(null);
  function popIn(el, key){
    if(!CFG.overlay || !live()) return;
    var now = Date.now();
    if(lastPop[key] && now - lastPop[key] < 500) return;
    lastPop[key] = now;
    if(el.getAnimations && el.getAnimations().length) return;   /* 宿主已有动画则让位 */
    el.classList.remove('tm-pop-in');
    void el.offsetWidth;
    el.classList.add('tm-pop-in');
    var list = $('.pop-item', el) ? el : el;
    if(list !== el) list.classList.add('tm-stagger');
    else if(el.id === 'pop' || el.id === 'slList') el.classList.add('tm-stagger');
    el.addEventListener('animationend', function(e){
      if(e.animationName === 'tmPopIn') el.classList.remove('tm-pop-in');
    });
  }
  function ghost(el){
    if(!CFG.overlay || !live() || !CAP.waapi) return;
    try{
      var r = el.getBoundingClientRect();
      if(r.width < 8 || r.height < 8) return;
      if(el.querySelectorAll('*').length > 600) return;
      if($('video,canvas,iframe,#inp', el)) return;
      var c = el.cloneNode(true);
      c.removeAttribute('id');
      c.classList.remove('tm-pop-in','tm-stagger');
      c.setAttribute('inert','');
      c.style.cssText = 'position:fixed!important;left:' + r.left + 'px!important;top:' + r.top +
        'px!important;width:' + r.width + 'px!important;height:' + r.height +
        'px!important;margin:0!important;z-index:9998!important;pointer-events:none!important;' +
        'display:block!important;visibility:visible!important;opacity:1!important';
      document.body.appendChild(c);
      c.classList.add('tm-ghost');
      var done = function(){ if(c.parentNode) c.parentNode.removeChild(c) };
      c.addEventListener('animationend', done);
      setTimeout(done, 400);
    }catch(e){}
  }
  var openState = Object.create(null);
  function overlaySync(){
    OVERLAYS.forEach(function(sel){
      var el = $(sel); if(!el) return;
      var open = el.classList.contains('open') || el.classList.contains('hk-open') ||
        body.classList.contains(sel.slice(1) + '-open') ||
        (sel === '#pop' && el.classList.contains('open')) ||
        (sel === '#palette' && body.classList.contains('palette-open')) ||
        (sel === '#viewMenu' && body.classList.contains('view-open')) ||
        (sel === '#modal' && body.classList.contains('modal-open')) ||
        (sel === '#hk' && body.classList.contains('hk-open')) ||
        (sel === '#slash' && el.classList.contains('open'));
      if(open && !openState[sel]){ openState[sel] = true; popIn(el, sel) }
      else if(!open && openState[sel]){ openState[sel] = false; ghost(el) }
    });
  }
  var overlayObs = new MutationObserver(overlaySync);
  overlayObs.observe(body, {attributes:true, attributeFilter:['class']});
  overlayObs.observe(document.documentElement, {attributes:true, attributeFilter:['class']});
  OVERLAYS.forEach(function(sel){
    var el = $(sel);
    if(el) overlayObs.observe(el, {attributes:true, attributeFilter:['class','style']});
  });
  overlaySync();
  M.ctrl.push('overlays');

  /* ---------------------------------------------------------------- §7 发送
     一次发送是一条时间线: 草稿沿曲线滑出卡片 → 光边扫一次 → 呼吸占位行
     等待第一个字 → 回答行由生长曲线揭示。输入框高度链仍归宿主 autoGrow,
     迭代层不改它, 不制造 20-40px 的整块跳动。 */
  var breath = null;
  function dropBreath(){ if(breath && breath.parentNode){breath.parentNode.removeChild(breath)} breath = null }
  function addBreath(){
    if(!CFG.chat || !live() || !convoInner || breath) return;
    breath = document.createElement('div');
    breath.className = 'tm-breath';
    breath.setAttribute('aria-hidden','true');
    convoInner.appendChild(breath);
    setTimeout(dropBreath, 12000);          /* 兜底, 不永久残留 */
  }
  function draftOut(){
    var inp = $('#inp');
    if(!inp || !inp.value || !CAP.waapi || !live()) return;
    try{
      var c = document.createElement('div');
      c.textContent = inp.value.slice(0, 240);
      c.style.cssText = 'position:fixed;pointer-events:none;z-index:9997;max-width:420px;' +
        'white-space:pre-wrap;overflow:hidden;font:13px/1.5 var(--font-ui);' +
        'color:var(--ink-2);opacity:.72;padding:6px 10px;border-radius:var(--r-brand);';
      var r = inp.getBoundingClientRect();
      c.style.left = r.left + 'px'; c.style.top = r.top + 'px'; c.style.width = r.width + 'px';
      document.body.appendChild(c);
      c.animate([{transform:'translateY(0)',opacity:.72},
                 {transform:'translateY(-14px)',opacity:0}],
        {duration:200 * CFG.scale, easing:'cubic-bezier(.16,1,.3,1)'
      }).onfinish = function(){if(c.parentNode) c.parentNode.removeChild(c)};
    }catch(e){}
  }
  if(sendBtn){
    sendBtn.addEventListener('click', function(){
      if(sendBtn.classList.contains('stopping')) return;
      markActive(12000); draftOut(); addBreath();
      followKick(16);
      if(CFG.viewport === 'smooth' && convo){
        /* 只做一次视觉滑行, 不强制 scrollTop */
        setTimeout(function(){followKick(24)}, 60);
      }
    });
    var sendObs = new MutationObserver(function(){
      if(sendBtn.classList.contains('stopping')) markActive(20000);
    });
    sendObs.observe(sendBtn, {attributes:true, attributeFilter:['class']});
  }
  var inpEl = $('#inp');
  if(inpEl) inpEl.addEventListener('keydown', function(e){
    if(e.key === 'Enter' && !e.shiftKey && !e.isComposing) markActive(12000);
  });
  M.ctrl.push('send');

  /* ---------------------------------------------------------------- §8 快捷键
     参照 Claude Desktop 的操作语义补缺: 会话并列循环 (Ctrl+Tab)、旁聊分支
     (mod+;)、视图密度三档 (mod+shift+D)、工作模式直达 (mod+1..4)、回到输入
     (mod+E)。宿主已占用的 mod+N/B/I/K/L/? 一律不重复, 且尊重 defaultPrevented。
     全部通过点击宿主既有控件生效, 不另起能力链。 */
  function sessList(){ return $$('.sess-wrap:not([data-stashed]) .sess') }
  function cycleSession(dir){
    var list = sessList(); if(list.length < 2) return false;
    var i = list.findIndex(function(x){return x.classList.contains('active')});
    var next = list[(i < 0 ? 0 : (i + dir + list.length) % list.length)];
    if(next){next.click();return true}
    return false;
  }
  function sideChat(){
    /* 旁聊: 沿用宿主「从此分叉」——新增一条会话, 原会话不动 */
    var cur = $('.sess.active'); if(!cur) return false;
    var wrap = cur.closest('.sess-wrap'); if(!wrap) return false;
    var more = $('.sess-more', wrap); if(!more) return false;
    more.click();
    var item = $$('.pop-item').filter(function(x){
      return /从此分叉|fork/i.test(x.textContent || '');
    })[0];
    if(item){item.click();return true}
    if(window.__SESS__ && window.__SESS__.menu) return !!window.__SESS__.fork;
    return false;
  }
  function cycleDensity(){
    var p = $('#densityPill');
    if(p){p.click();return true}
    return false;
  }
  function workMode(n){
    var keys = $$('.mode-key[data-wm]');
    if(keys[n-1]){keys[n-1].click();return true}
    return false;
  }
  document.addEventListener('keydown', function(e){
    if(e.defaultPrevented || !live()) return;
    var mod = e.metaKey || e.ctrlKey, k = (e.key || '').toLowerCase();
    if(e.key === 'Tab' && e.ctrlKey && !e.metaKey){        /* Ctrl+Tab 会话循环 */
      if(cycleSession(e.shiftKey ? -1 : 1)){e.preventDefault()} return;
    }
    if(!mod) return;
    if(k === ';' && !e.shiftKey){ if(sideChat()) e.preventDefault(); return }
    if(k === 'e' && !e.shiftKey){
      var i = $('#inp'); if(i){i.focus();e.preventDefault()} return;
    }
    if(k === 'd' && e.shiftKey){ if(cycleDensity()) e.preventDefault(); return }
    if(/^[1-4]$/.test(e.key) && !e.shiftKey){ if(workMode(Number(e.key))) e.preventDefault() }
  });
  M.ctrl.push('shortcuts');

  /* ---------------------------------------------------------------- §9 布局
     Claude Desktop 式可拖拽工作区: 右栏宽度 288-560px, 只写 CSS 变量,
     不改宿主 class 契约; 拖动结束 150ms 后落盘, 窄屏自动跳过。 */
  var dock = $('#dock');
  if(dock && CFG.grip){
    var grip = document.createElement('div');
    grip.className = 'tm-grip';
    grip.setAttribute('role','separator');
    grip.setAttribute('aria-label','调整工作区面板宽度');
    grip.setAttribute('aria-orientation','vertical');
    grip.tabIndex = 0;
    dock.appendChild(grip);
    var drag = null;
    var onMove = function(e){
      if(!drag) return;
      var x = (e.touches ? e.touches[0].clientX : e.clientX);
      var w = Math.min(560, Math.max(288, drag.w + (drag.x - x)));
      dock.style.width = w + 'px';
      e.preventDefault();
    };
    var onUp = function(){
      if(!drag) return;
      drag = null; body.classList.remove('tm-resizing');
      document.removeEventListener('pointermove', onMove);
      document.removeEventListener('pointerup', onUp);
      setTimeout(function(){
        try{localStorage.setItem('tuan-workbench.dock-width.v1', dock.style.width)}catch(e){}
      }, 150);
    };
    grip.addEventListener('pointerdown', function(e){
      if(window.innerWidth < 900) return;
      drag = {x:e.clientX, w:dock.getBoundingClientRect().width};
      body.classList.add('tm-resizing');
      document.addEventListener('pointermove', onMove);
      document.addEventListener('pointerup', onUp);
      e.preventDefault();
    });
    grip.addEventListener('keydown', function(e){
      if(e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
      var w = Math.min(560, Math.max(288, dock.getBoundingClientRect().width +
            (e.key === 'ArrowLeft' ? 16 : -16)));
      dock.style.width = w + 'px'; e.preventDefault();
    });
    try{
      var savedW = localStorage.getItem('tuan-workbench.dock-width.v1');
      if(savedW && /^\d+px$/.test(savedW)) dock.style.width = savedW;
    }catch(e){}
    M.ctrl.push('layout');
  }

  /* ---------------------------------------------------------------- §10 切换
     会话切换: 对话区 240ms 上浮 (只 translate, 不整树淡入); 切回正在输出的
     会话不重播历史入场动画 (由 §3 活跃窗口判定保证)。 */
  var lastSid = null;
  var switchObs = new MutationObserver(function(){
    if(!live() || !CFG.chat || !convoInner) return;
    var cur = $('.sess.active');
    var sid = cur ? (cur.dataset.sid || cur.textContent) : null;
    if(sid === lastSid) return;
    lastSid = sid;
    followRelease();
    convoInner.classList.remove('tm-view-in');
    void convoInner.offsetWidth;
    convoInner.classList.add('tm-view-in');
    convoInner.addEventListener('animationend', function(e){
      if(e.animationName === 'tmViewIn') convoInner.classList.remove('tm-view-in');
    });
  });
  if($('.sb-scroll')) switchObs.observe($('.sb-scroll'), {subtree:true, attributes:true,
      attributeFilter:['class']});
  M.ctrl.push('view');

  /* ---------------------------------------------------------------- §11 状态
     审批 / 提问 / 方案评审等待时给一枚状态胶囊, 沿用中国红发丝口径;
     只读 DOM 状态, 不发请求、不改后端状态。 */
  var statusPill = null;
  function syncStatus(){
    if(!CFG.on) return;
    var waiting = body.classList.contains('live-agent') &&
      !!$('#approvalCard') && $('#approvalCard').style.display !== 'none';
    if(waiting && !statusPill){
      statusPill = document.createElement('span');
      statusPill.className = 'tm-status-pill';
      statusPill.textContent = '已暂停 · 等待授权';
      var tb = $('.topbar');
      if(tb) tb.insertBefore(statusPill, $('.tb-spacer', tb));
    }else if(!waiting && statusPill){
      if(statusPill.parentNode) statusPill.parentNode.removeChild(statusPill);
      statusPill = null;
    }
  }
  setInterval(syncStatus, 1200);
  M.ctrl.push('status');

  /* ---------------------------------------------------------------- §12 诊断
     默认零成本: 不采样、不留环形缓冲、不写存储。仅当显式开启时暴露轨迹。 */
  M.diagnose = function(on){
    if(!on){M.trace = null;return M}
    M.trace = {t:Date.now(), ctrl:M.ctrl.slice(), cap:CAP, cfg:CFG, events:[]};
    return M;
  };
})();
'''


def apply_iteration(html: str) -> str:
    """把迭代层挂到桌面页: 样式进 </head> 前, 控制器进 </body> 前。

    幂等、绝不抛异常; 锚点缺失时按最保守方式追加。两份内容都带
    ``data-tm="iteration"`` 属性, 因此不会进入既有守护测试的
    ``<style>`` / ``<script>`` 裸标签切片与 rfind 约定。
    """
    if not html or ITERATION_MARK in html:
        return html
    style = '<style data-tm="iteration">\n' + ITERATION_CSS + '\n</style>'
    script = '<script data-tm="iteration">\n' + ITERATION_JS + '\n</script>'
    head = '</head>'
    if head in html:
        html = html.replace(head, style + '\n' + head, 1)
    else:
        html = style + html
    body = '</body>'
    if body in html:
        html = html.replace(body, script + '\n' + body, 1)
    else:
        html = html + script
    return html


__all__ = ["ITERATION_CSS", "ITERATION_JS", "ITERATION_MARK", "apply_iteration"]
