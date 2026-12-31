# -*- coding: utf-8 -*-
"""Web 工作台迭代层 v2: DeepSeek Harness 0.4 能力的 Tuan 化转写。

来源与许可
----------
参考 ``deepseek-ai/deepseek-harness`` tag ``dsh-v0.4.0-rc.2``(MIT,
Copyright (c) 2026 DeepSeek) 的完整开源源码, 以及 npm
``@deepseek-ai/dsh@0.4.0-rc.2`` / ``0.4.1-alpha.1`` 的完整分发包。
本模块**不复制任何上游代码**, 只把其交互范式、状态机语义与标定常数
**转写**成 Tuan 自身设计语言的独立实现(和纸玻璃 / 3px 雕版 / 墨色四级
/ 中国红), 落点全部在浏览器表现层。许可文本见
``THIRD_PARTY_LICENSES/DeepSeek-Harness-LICENSE.txt``, 逐项映射见
``docs/preview/DSH_TRANSCRIPTION.md``。

转写清单(与上游文件的对应关系)
------------------------------
============================================  =====================================
上游                                          本模块落点
============================================  =====================================
``client/shortcuts`` 命令目录 / 双 Esc 停止     §1 快捷键注册表
``subsystems/session-search`` 字段与摘录        §2 会话内容检索增强
``client/ui-chat/use-scroll-follow``           §3 ScrollFollow 跟随意图
``client/ui-chat/flow-motion`` 帧时钟           §4 FlowMotion 折叠批次
``subsystems/sidebar-right`` reveal glow       §5 右栏停靠历史与一次发光
``client/ui-account-notifications/notice-transition`` §6 通知 FLIP
``client/ui-conversation/skeleton/InputBar``   §7 输入 pending/sending
``upgrade-guide/.../conversation-scroll-marks``§8 滚动标记与 composer 高度
``subsystems/conversation`` publication 三档   §9 发布节奏
============================================  =====================================

硬约束(与 v1 一致): 不新增 ``:root{``、不改冻结令牌、不碰 logo、
不注册/调用/伪造任何 ``/api/*`` 端点、不引入上游 ``data-*`` 契约符号、
零外链、能力缺失与系统减少动态时自动降级。
"""
from __future__ import annotations

ITERATION_V2_MARK = 'data-tm2="iteration"'

# ---------------------------------------------------------------- 样式层
ITERATION_V2_CSS = r'''
/* ==========================================================================
   Tuan Web 工作台 · 转写层 v2 §0 派生令牌
   只挂 html, 不新增根定义; 常数来自 DSH 0.4 开源实现, 曲线仍用 Tuan 的
   --ease / --r-brand / 墨绿与和纸玻璃表达。
   ========================================================================== */
html{
  --tm2-fade:70ms;        /* flow-motion FADE_OUT_MS */
  --tm2-close-delay:50ms; /* flow-motion CLOSE_DELAY_MS */
  --tm2-close:110ms;      /* flow-motion CLOSE_MS */
  --tm2-settle:80ms;      /* flow-motion SETTLE_SLACK_MS */
  --tm2-fold-ease:cubic-bezier(0.4,0,0.2,1); /* flow-motion EASING */
  --tm2-enter:cubic-bezier(0.2,0.8,0.2,1);  /* ChatView running-enters-slot */
  --tm2-140:calc(140ms * var(--tm-scale,1));
  --tm2-160:calc(160ms * var(--tm-scale,1));
  --tm2-120:calc(120ms * var(--tm-scale,1));
  --tm2-250:calc(250ms * var(--tm-scale,1));
  --tm2-150:calc(0.15s * var(--tm-scale,1));  /* AgentPresetSeat seat-icon-in */
  --tm2-400:calc(0.4s * var(--tm-scale,1));   /* AgentPresetSeat seat-char-in */
  --tm2-800:calc(800ms * var(--tm-scale,1));  /* InputBar input-pending */
  --tm2-2400:calc(2400ms * var(--tm-scale,1));/* InputBar input-sending */
  --tm2-composer-height:152px;
  --tm2-gap:8px;
}
html[data-scheme="dark"]{
  --tm2-excerpt:color-mix(in srgb,var(--moss) 42%,transparent);
  --tm2-glow:color-mix(in srgb,var(--moss) 26%,transparent);
}
html{
  --tm2-excerpt:color-mix(in srgb,var(--lime) 55%,transparent);
  --tm2-glow:color-mix(in srgb,var(--olive) 18%,transparent);
}

/* ==========================================================================
   §1 快捷键总览: 480×600 卡片语义转写成 Tuan 3px 雕版卡
   ========================================================================== */
.tm2-cmd-card{
  width:min(480px,calc(100% - 32px));max-height:min(600px,60vh);min-height:200px;
  flex:1 1 auto;
  display:flex;flex-direction:column;overflow:hidden;
  border-radius:var(--r-brand);
  box-shadow:var(--glass-hi),var(--shadow-2);
}
.tm2-cmd-head{padding:12px var(--tm2-gap);box-shadow:inset 0 -1px 0 var(--hair)}
.tm2-cmd-list{overflow:auto;padding:4px var(--tm2-gap) 12px;min-height:0}
.tm2-cmd-group{
  padding:10px 4px 4px;color:var(--faint);font-size:11px;
  letter-spacing:.04em;
}
.tm2-cmd-row{
  display:flex;align-items:center;gap:var(--tm2-gap);
  height:42px;padding:0 8px;border-radius:var(--r-xs);
  transition:background-color var(--tm2-120) var(--tm2-enter);
}
.tm2-cmd-row:hover,.tm2-cmd-row:focus-visible{background:var(--tm-ink-hi,rgba(0,0,0,.04))}
.tm2-cmd-name{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;
  font-size:12px;color:var(--ink-2)}
.tm2-cmd-key{
  font:11px/1 var(--font-mono);color:var(--muted);
  background:var(--sunken);border-radius:var(--r-xs);
  padding:5px 7px;box-shadow:inset 0 0 0 1px var(--hair);white-space:nowrap;
}
.tm2-cmd-fixed{color:var(--faint);font-size:11px}
.tm2-cmd-search{
  width:100%;padding:8px 10px;border-radius:var(--r-brand);
  background:var(--surface);color:var(--ink);
  box-shadow:inset 0 0 0 1px var(--line);font-size:12px;
}
.tm2-cmd-search:focus{outline:none;box-shadow:var(--tm-ring,inset 0 0 0 1px var(--olive))}
.tm2-cmd-foot{padding:8px 12px;box-shadow:inset 0 1px 0 var(--hair);
  font-size:11px;color:var(--faint);display:flex;justify-content:space-between}

/* ==========================================================================
   §2 会话内容检索: 字段 chips 与摘录命中高亮(纯本地, 零请求)
   ========================================================================== */
.tm2-fields{display:flex;flex-wrap:wrap;gap:4px;padding:6px 12px 2px}
.tm2-field{
  font-size:11px;padding:3px 8px;border-radius:var(--r-full);
  color:var(--muted);background:transparent;
  box-shadow:inset 0 0 0 1px var(--line);
  transition:color var(--tm2-120) var(--tm2-enter),
             background-color var(--tm2-120) var(--tm2-enter);
}
.tm2-field.on{color:var(--ink);background:var(--accent-soft)}
html[data-scheme="dark"] .tm2-field.on{color:var(--surface);background:var(--olive)}
.tm2-excerpt{
  padding:6px 12px 10px;font-size:11px;color:var(--muted);
  border-top:1px solid var(--hair);max-height:120px;overflow:auto;
}
.tm2-excerpt-row{padding:3px 0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.tm2-hit{
  background:var(--tm2-excerpt);color:var(--ink);
  border-radius:2px;padding:0 1px;
}

/* ==========================================================================
   §3-§4 折叠批次与跟随: 帧时钟用的临时态(读相/写相分离)
   ========================================================================== */
.tm2-folding{transition:none!important}
.tm2-fade-out{animation:tm2FadeOut var(--tm2-fade) var(--tm2-fold-ease) both}
@keyframes tm2FadeOut{from{opacity:1}to{opacity:0}}
.tm2-close{animation:tm2Close var(--tm2-close) var(--tm2-fold-ease) both}
@keyframes tm2Close{from{height:var(--tm2-h,auto)}to{height:0;min-height:0;overflow:hidden}}
@keyframes tm2RunningEntersSlot{  /* ChatView running-enters-slot, 140ms */
  from{transform:translateY(4px);opacity:.4}
  to{transform:translateY(0);opacity:1}
}
.tm2-running{animation:tm2RunningEntersSlot var(--tm2-140) var(--tm2-enter) both}
@keyframes tm2TurnPreviewEnter{from{transform:translateY(3px);opacity:0}to{transform:none;opacity:1}}
.tm2-turn-preview{animation:tm2TurnPreviewEnter var(--tm2-120) var(--tm2-enter) both}
@keyframes tm2TurnMarkBusy{0%,100%{opacity:.35}50%{opacity:.9}}
.tm2-turn-busy{animation:tm2TurnMarkBusy 1s ease-in-out infinite}

/* ==========================================================================
   §5 右栏: reveal 已打开 pane 只发光一次, 四步一历史项
   ========================================================================== */
@keyframes tm2RevealGlow{
  0%{box-shadow:inset 0 0 0 1px var(--glass-line)}
  35%{box-shadow:inset 0 0 0 1.5px var(--olive),0 0 18px -4px var(--tm2-glow)}
  100%{box-shadow:inset 0 0 0 1px var(--glass-line)}
}
html[data-scheme="dark"] .tm2-reveal-glow{animation-name:tm2RevealGlowDark}
@keyframes tm2RevealGlowDark{
  0%{box-shadow:inset 0 0 0 1px var(--glass-line)}
  35%{box-shadow:inset 0 0 0 1.5px var(--moss),0 0 18px -4px var(--tm2-glow)}
  100%{box-shadow:inset 0 0 0 1px var(--glass-line)}
}
.tm2-reveal-glow{animation:tm2RevealGlow var(--tm2-400) var(--tm2-enter) 1 both}
.tm2-dock-history{
  font:10px/1.4 var(--font-mono);color:var(--faint);
  padding:2px 12px 8px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;
}

/* ==========================================================================
   §7 输入 pending / sending: 呼吸占位与发送收尾
   ========================================================================== */
@keyframes tm2InputPending{0%,100%{opacity:.32}50%{opacity:.72}}
@keyframes tm2InputSending{
  0%{transform:translateX(-30%);opacity:0}
  40%{opacity:.7}
  100%{transform:translateX(130%);opacity:0}
}
.tm2-pending::before{
  content:"";position:absolute;left:12px;top:50%;width:42%;height:6px;
  transform:translateY(-50%);border-radius:var(--r-brand);
  background:var(--tm-ink-hi,rgba(0,0,0,.06));
  animation:tm2InputPending var(--tm2-800) ease-in-out infinite;pointer-events:none;
}
.tm2-sending::after{
  content:"";position:absolute;inset:0 auto auto 0;height:1px;width:34%;
  background:linear-gradient(90deg,transparent,var(--olive),transparent);
  animation:tm2InputSending var(--tm2-2400) var(--tm2-fold-ease) infinite;
  pointer-events:none;
}
@keyframes tm2SeatIconIn{from{transform:scale(.9);opacity:0}to{transform:scale(1);opacity:1}}
@keyframes tm2SeatCharIn{from{transform:translateY(2px);opacity:0}to{transform:none;opacity:1}}
.tm2-seat-icon{animation:tm2SeatIconIn var(--tm2-150) var(--tm2-enter) both}
.tm2-seat-char{animation:tm2SeatCharIn var(--tm2-400) var(--tm2-enter) both}

/* ==========================================================================
   §8 滚动标记: 标记只在 scrollport 自身, composer 高度单独传递
   ========================================================================== */
[data-tm2-overscroll="none"]{overscroll-behavior-y:none}
[data-tm2-scroll-anchor="none"]{overflow-anchor:none}

/* ==========================================================================
   §10 降级
   ========================================================================== */
html[data-tm2-off="1"] *,html[data-tm2-off="1"] *::before,html[data-tm2-off="1"] *::after{
  animation-duration:0ms!important;animation-iteration-count:1!important;
  transition-duration:0ms!important;
}
@media (prefers-reduced-motion: reduce){
  .tm2-fade-out,.tm2-close,.tm2-running,.tm2-turn-preview,.tm2-turn-busy,
  .tm2-reveal-glow,.tm2-pending::before,.tm2-sending::after,
  .tm2-seat-icon,.tm2-seat-char{animation:none!important}
}
'''

# ---------------------------------------------------------------- 控制器层
ITERATION_V2_JS = r'''
(function(){
  'use strict';
  var M2 = window.__TUAN_ITERATION_V2__ = {version:'2.0.0', ctrl:[], source:'dsh-v0.4.0-rc.2 (MIT)'};
  var $ = function(s,r){return (r||document).querySelector(s)};
  var $$ = function(s,r){return Array.prototype.slice.call((r||document).querySelectorAll(s))};
  var body = document.body, root = document.documentElement;
  if(!body){M2.disabled='no-body';return}

  /* 能力先探测, 缺项只降级对应控制器 */
  var CAP = {
    waapi: typeof Element.prototype.animate === 'function',
    ro: typeof ResizeObserver === 'function',
    raf: typeof requestAnimationFrame === 'function',
    mo: typeof MutationObserver === 'function',
    mm: typeof window.matchMedia === 'function'
  };
  var reduce = CAP.mm ? window.matchMedia('(prefers-reduced-motion: reduce)') : {matches:false};
  M2.cap = CAP;
  if(!CAP.mo || !CAP.mm){M2.disabled='capability';root.setAttribute('data-tm2-off','1');return}
  body.classList.add('tm2-stage');

  var KEY = 'tuan-workbench.iteration.v2';
  var CFG = {on:true, shortcuts:true, search:true, follow:true, fold:true,
             dock:true, flip:true, input:true, marks:true, publication:true};
  try{
    var saved = JSON.parse(localStorage.getItem(KEY) || 'null');
    if(saved && typeof saved === 'object') Object.keys(CFG).forEach(function(k){
      if(typeof saved[k] === typeof CFG[k]) CFG[k] = saved[k];
    });
  }catch(e){}
  function applyCfg(){
    root.setAttribute('data-tm2-off', (!CFG.on || reduce.matches) ? '1' : '0');
    M2.cfg = CFG;
  }
  applyCfg();
  if(reduce.addEventListener) reduce.addEventListener('change', applyCfg);
  M2.configure = function(patch){
    if(!patch || typeof patch !== 'object') return M2.cfg;
    Object.keys(CFG).forEach(function(k){if(typeof patch[k] === typeof CFG[k]) CFG[k] = patch[k]});
    applyCfg();
    try{localStorage.setItem(KEY, JSON.stringify(CFG))}catch(e){}
    return M2.cfg;
  };
  var live = function(){return CFG.on && !reduce.matches};
  var isMac = /Mac|iPhone|iPad/.test(navigator.platform || '');
  var MOD = isMac ? '⌘' : 'Ctrl+';

  /* ======================================================================
     §1 快捷键注册表 —— 转写 client/shortcuts 与 client/ui-shortcuts
     命令目录 / 平台默认 / 冲突仲裁 / origin-local 覆盖 / 双 Esc 停止序列。
     只登记宿主已有的动作(点击既有控件), 不新增能力、不抢宿主绑定。
     ====================================================================== */
  var CMDS = [
    {id:'session.new', label:'新建会话', group:'会话', key:'mod+n', action:function(){$('#newSession') && $('#newSession').click()}},
    {id:'nav.toggle', label:'展开/收起侧栏', group:'导航', key:'mod+b', action:function(){var n=$('#navToggle'); n&&n.click()}},
    {id:'dock.toggle', label:'右侧面板', group:'导航', key:'mod+i', action:function(){$('#dockToggle') && $('#dockToggle').click()}},
    {id:'palette.open', label:'搜索', group:'导航', key:'mod+k', action:function(){$('#openPalette') && $('#openPalette').click()}},
    {id:'theme.toggle', label:'切换深浅主题', group:'外观', key:'mod+shift+l', action:function(){$('#themeBtn') && $('#themeBtn').click()}},
    {id:'input.focus', label:'回到输入', group:'输入', key:'mod+e', action:function(){var i=$('#inp');i&&i.focus()}},
    {id:'density.cycle', label:'转录密度循环', group:'输入', key:'mod+shift+d', action:function(){$('#densityPill') && $('#densityPill').click()}},
    {id:'session.cycle', label:'会话循环', group:'会话', key:'ctrl+tab', action:function(){cycleSession(1)}},
    {id:'session.side', label:'旁聊分支', group:'会话', key:'mod+;', action:sideChat},
    {id:'workmode.1', label:'Chat 工作模式', group:'工作模式', key:'mod+1', action:function(){workMode(1)}},
    {id:'workmode.2', label:'Team 工作模式', group:'工作模式', key:'mod+2', action:function(){workMode(2)}},
    {id:'workmode.3', label:'Cowork 工作模式', group:'工作模式', key:'mod+3', action:function(){workMode(3)}},
    {id:'workmode.4', label:'Comfy 工作模式', group:'工作模式', key:'mod+4', action:function(){workMode(4)}}
  ];
  var FIXED = [
    {id:'stop.double-escape', label:'停止当前回复', group:'输入', key:'Esc Esc', fixed:true},
    {id:'input.composition', label:'输入法合成保护', group:'输入', key:'—', fixed:true},
    {id:'modal.escape', label:'顶层浮层 Esc 仲裁', group:'浮层', key:'Esc', fixed:true}
  ];
  var overrides = {};
  try{ overrides = JSON.parse(localStorage.getItem('tuan.keybindings.v1') || '{}') || {} }catch(e){}
  function effective(c){ return Object.prototype.hasOwnProperty.call(overrides,c.id) ? overrides[c.id] : c.key }
  function conflicts(){
    var seen = {}, out = [];
    CMDS.concat(FIXED).forEach(function(c){
      var k = effective(c); if(!k || k==='—') return;
      if(seen[k]) out.push([seen[k], c.id, k]); else seen[k] = c.id;
    });
    return out;
  }
  function keyLabel(k){
    return k ? k.replace(/^mod\+/, MOD).replace('ctrl+tab', isMac ? '⌃Tab' : 'Ctrl+Tab')
             .replace('mod+shift+l', MOD + '⇧L').replace('mod+shift+d', MOD + '⇧D') : '';
  }
  M2.commands = CMDS.concat(FIXED).map(function(c){
    return {id:c.id, label:c.label, group:c.group, key:effective(c), display:keyLabel(effective(c)), fixed:!!c.fixed};
  });
  M2.conflicts = conflicts;
  M2.bind = function(id, key){
    var c = CMDS.filter(function(x){return x.id===id})[0]; if(!c) return false;
    var trial = {}; Object.keys(overrides).forEach(function(k){trial[k]=overrides[k]});
    trial[id] = key;
    var old = overrides; overrides = trial;
    if(conflicts().length){ overrides = old; return false }
    try{localStorage.setItem('tuan.keybindings.v1', JSON.stringify(overrides))}catch(e){}
    return true;
  };
  function catalog(){ return M2.commands }

  /* 双 Esc 停止序列: stopSequenceMs 默认 500 (shortcuts 服务的 Host 设置) */
  var STOP_SEQUENCE_MS = 500, lastEsc = 0;
  function stopSequence(){
    var now = Date.now();
    if(now - lastEsc <= STOP_SEQUENCE_MS){
      lastEsc = 0;
      var s = $('#send');
      if(s && s.classList.contains('stopping')){ s.click(); return true }
      if(window.__TUAN_ITERATION__ && window.__TUAN_ITERATION__.cap) { /* v1 停止态由宿主接管 */ }
      return false;
    }
    lastEsc = now; return false;
  }

  /* 快捷键总览: 复用宿主 #hk 卡片, 只往里追加只读命令目录分组 */
  function buildShortcutCard(){
    var hk = $('#hk'); if(!hk || $('.tm2-cmd-card',hk)) return null;
    var card = $('.hk-card',hk) || hk;
    var box = document.createElement('div');
    box.className = 'tm2-cmd-card';
    var head = document.createElement('div'); head.className = 'tm2-cmd-head';
    var search = document.createElement('input');
    search.className = 'tm2-cmd-search'; search.type = 'text';
    search.placeholder = '按名称、别名或按键查找';
    search.setAttribute('aria-label','查找快捷键');
    head.appendChild(search);
    var list = document.createElement('div'); list.className = 'tm2-cmd-list';
    var foot = document.createElement('div'); foot.className = 'tm2-cmd-foot';
    var conflictList = conflicts();
    foot.innerHTML = '<span>已改动 0 项 · 仅展示已登记命令</span><span>冲突 ' + conflictList.length + '</span>';
    box.appendChild(head); box.appendChild(list); box.appendChild(foot);
    card.appendChild(box);
    function render(q){
      var ql = (q||'').toLowerCase().trim();
      list.textContent = '';
      var last = '';
      catalog().filter(function(c){
        if(!ql) return true;
        var hay = (c.label + ' ' + c.id + ' ' + c.display).toLowerCase();
        /* 有序子序列匹配, 与上游 search 一致 */
        var i = 0; for(var j=0;j<hay.length && i<ql.length;j++) if(hay[j]===ql[i]) i++;
        return i === ql.length;
      }).forEach(function(c){
        if(c.group !== last){
          last = c.group;
          var g = document.createElement('div'); g.className = 'tm2-cmd-group'; g.textContent = c.group;
          list.appendChild(g);
        }
        var row = document.createElement('div'); row.className = 'tm2-cmd-row'; row.tabIndex = 0;
        var n = document.createElement('span'); n.className = 'tm2-cmd-name'; n.textContent = c.label;
        row.appendChild(n);
        var k = document.createElement('span');
        k.className = c.fixed ? 'tm2-cmd-fixed' : 'tm2-cmd-key';
        k.textContent = c.fixed ? c.display || '只读' : (c.display || '未绑定');
        row.appendChild(k); list.appendChild(row);
      });
    }
    search.addEventListener('input',function(){render(search.value)});
    render('');
    return box;
  }

  function sessList(){ return $$('.sess-wrap:not([data-stashed]) .sess') }
  function cycleSession(dir){
    var list = sessList(); if(list.length < 2) return false;
    var i = list.findIndex(function(x){return x.classList.contains('active')});
    var n = list[(i < 0 ? 0 : (i + dir + list.length) % list.length)];
    if(n){n.click();return true} return false;
  }
  function sideChat(){
    var cur = $('.sess.active'); if(!cur) return false;
    var w = cur.closest('.sess-wrap'); if(!w) return false;
    var more = $('.sess-more', w); if(!more) return false;
    more.click();
    var it = $$('.pop-item').filter(function(x){return /从此分叉|fork/i.test(x.textContent||'')})[0];
    if(it){it.click();return true}
    if(window.__SESS__ && window.__SESS__.fork) return !!window.__SESS__.fork;
    return false;
  }
  function workMode(n){ var k = $$('.mode-key[data-wm]'); if(k[n-1]){k[n-1].click();return true} return false }

  if(CFG.shortcuts){
    /* mod+/ 打开总览(宿主已占用 mod+/ 打开斜杠命令, 这里只在帮助层内切换) */
    document.addEventListener('keydown', function(e){
      if(!live() || !CFG.shortcuts || e.defaultPrevented) return;
      if(e.key === 'Escape'){
        if(stopSequence()) e.preventDefault();
        return;
      }
      var mod = e.metaKey || e.ctrlKey, k = (e.key||'').toLowerCase();
      if(e.key === 'Tab' && e.ctrlKey && !e.metaKey){ if(cycleSession(e.shiftKey?-1:1)) e.preventDefault(); return }
      if(!mod) return;
      if(k === '/' && !e.shiftKey && body.classList.contains('hk-open')){
        buildShortcutCard(); e.preventDefault(); return;
      }
      var want = (mod ? 'mod+' : '') + (e.shiftKey ? 'shift+' : '') + (k === ';' ? ';' : k);
      var hit = CMDS.filter(function(c){return effective(c) === want})[0];
      if(hit && !conflicts().some(function(p){return p[1]===hit.id})){ hit.action(); e.preventDefault(); }
    });
    var hkObs = new MutationObserver(function(){
      if(body.classList.contains('hk-open')) buildShortcutCard();
    });
    hkObs.observe(body,{attributes:true,attributeFilter:['class']});
    M2.ctrl.push('shortcuts');
  }

  /* ======================================================================
     §2 会话内容检索 —— 转写 subsystems/session-search
     字段选择(标题 / 提问 / 回复 / 思考 / 工具调用 / 工具结果)、
     大小写折叠的子串匹配、命中摘录。纯本地 DOM 数据, 不发任何请求。
     ====================================================================== */
  var FIELDS = [
    {id:'title', label:'标题'}, {id:'prompt', label:'提问'}, {id:'response', label:'回复'},
    {id:'thinking', label:'思考'}, {id:'tool', label:'工具调用'}, {id:'result', label:'工具结果'}
  ];
  var fieldOn = {title:true,prompt:true,response:true,thinking:true,tool:true,result:true};
  function localCorpus(){
    var out = [];
    $$('.sess-wrap:not([data-stashed]) .sess').forEach(function(s){
      out.push({field:'title', text:s.textContent || '', from:s.getAttribute('data-title') || '会话'});
    });
    $$('.msg-user').forEach(function(m){out.push({field:'prompt', text:m.textContent||'', from:'提问'})});
    $$('.msg-agent .agent-body').forEach(function(m){out.push({field:'response', text:m.textContent||'', from:'回复'})});
    $$('.thinking,.reason').forEach(function(m){out.push({field:'thinking', text:m.textContent||'', from:'思考'})});
    $$('.tool-line,.tool-stack').forEach(function(m){out.push({field:'tool', text:m.textContent||'', from:'工具调用'})});
    $$('.stack-body,.tool-result').forEach(function(m){out.push({field:'result', text:m.textContent||'', from:'工具结果'})});
    return out;
  }
  function excerpt(text, q){
    var i = text.toLowerCase().indexOf(q.toLowerCase()); if(i < 0) return null;
    var a = Math.max(0, i - 24), b = Math.min(text.length, i + q.length + 36);
    var pre = text.slice(a,i), hit = text.slice(i,i+q.length), post = text.slice(i+q.length,b);
    return {pre:(a?'…':'')+pre, hit:hit, post:post+(b<text.length?'…':'')};
  }
  function initSearch(){
    var pal = $('#palette'); if(!pal) return;
    var box = document.createElement('div'); box.className = 'tm2-fields';
    FIELDS.forEach(function(f){
      var b = document.createElement('button');
      b.className = 'tm2-field on'; b.type = 'button'; b.textContent = f.label;
      b.setAttribute('aria-pressed','true');
      b.addEventListener('click',function(){
        fieldOn[f.id] = !fieldOn[f.id];
        b.classList.toggle('on', fieldOn[f.id]);
        b.setAttribute('aria-pressed', String(fieldOn[f.id]));
        run();
      });
      box.appendChild(b);
    });
    var ex = document.createElement('div'); ex.className = 'tm2-excerpt';
    ex.setAttribute('aria-live','polite');
    pal.appendChild(box); pal.appendChild(ex);
    var inp = $('#plInput');
    function run(){
      ex.textContent = '';
      if(!inp || !live() || !CFG.search) return;
      var q = (inp.value||'').trim(); if(q.length < 1) return;
      var hits = localCorpus().filter(function(r){return fieldOn[r.field]}).map(function(r){
        var e = excerpt(r.text, q); return e ? {e:e, from:r.from} : null;
      }).filter(Boolean).slice(0,6);
      hits.forEach(function(h){
        var row = document.createElement('div'); row.className = 'tm2-excerpt-row';
        var tag = document.createElement('span'); tag.textContent = h.from + ' · ';
        row.appendChild(tag);
        row.appendChild(document.createTextNode(h.e.pre));
        var m = document.createElement('span'); m.className = 'tm2-hit'; m.textContent = h.e.hit;
        row.appendChild(m); row.appendChild(document.createTextNode(h.e.post));
        ex.appendChild(row);
      });
    }
    if(inp) inp.addEventListener('input', run);
    M2.search = {fields:FIELDS, run:run};
    M2.ctrl.push('search');
  }
  if(CFG.search) initSearch();

  /* ======================================================================
     §3 ScrollFollow —— 转写 client/ui-chat/use-scroll-follow.ts
     跟随意图独立于原生动画进度; sample / settle / jump / toBottom;
     scrollend 收敛; 减少动态用 instant; 原生动画不算读者移动。
     ====================================================================== */
  function metrics(el){
    var h = el.clientHeight;
    return {top:el.scrollTop, height:h, floor:Math.max(0, el.scrollHeight - h)};
  }
  function ScrollFollow(threshold){
    this.following = true; this.threshold = threshold || 48;
    this.target = null; this.sampledTop = undefined;
  }
  ScrollFollow.prototype.nearBottom = function(m){ return Math.abs(m.floor - m.top) <= this.threshold };
  ScrollFollow.prototype.animating = function(){ return this.target !== null };
  ScrollFollow.prototype.sample = function(m, movedByReader){
    if(movedByReader === undefined) movedByReader = this.sampledTop === undefined ||
      Math.abs(m.top - this.sampledTop) > 0.5;
    this.sampledTop = m.top;
    if(!this.animating() && movedByReader) this.following = this.nearBottom(m);
    return this.following;
  };
  ScrollFollow.prototype.settle = function(m){
    var t = this.target; this.target = null;
    return this.sample(m, t === null ? undefined :
      Math.abs(m.top - Math.min(t, m.floor)) > this.threshold);
  };
  ScrollFollow.prototype.jump = function(el, m, top){
    var animated = this.animating(); this.target = null;
    var t = Math.max(0, Math.min(m.floor, top));
    if(animated && el.scrollTo) el.scrollTo({top:t, behavior:'instant'});
    else if(t !== m.top) el.scrollTop = t;
    var landed = {top:el.scrollTop, height:m.height, floor:m.floor};
    this.sampledTop = landed.top; this.following = this.nearBottom(landed);
    return landed;
  };
  ScrollFollow.prototype.toBottom = function(el, m, behavior){
    this.following = true;
    if(m.top === m.floor) return this.jump(el, m, m.floor);
    if(behavior === 'instant' && this.animating()){
      if(this.target !== m.floor){ this.target = m.floor; el.scrollTo && el.scrollTo({top:m.floor,behavior:'smooth'}) }
      return m;
    }
    if(behavior === 'instant' || (!this.animating() && this.nearBottom(m)) || reduce.matches)
      return this.jump(el, m, m.floor);
    if(this.target === null){ this.target = m.floor; el.scrollTo && el.scrollTo({top:m.floor,behavior:'smooth'}) }
    return m;
  };
  var convo = $('#convo'), follow = convo ? new ScrollFollow(48) : null;
  M2.follow = follow;
  if(convo && CFG.follow){
    convo.addEventListener('scroll',function(){ follow.sample(metrics(convo)) },{passive:true});
    if('onscrollend' in convo) convo.addEventListener('scrollend',function(){ follow.settle(metrics(convo)) });
    M2.ctrl.push('follow');
  }

  /* ======================================================================
     §4 FlowMotion —— 转写 client/ui-chat/chat/flow-motion.ts
     单个帧时钟协调一批折叠: 70ms 淡出 → 50ms 后 110ms 收起 → 80ms 收敛,
     同一 EASING; 读相(量高度)与写相(改高度)分离; 临时样式必清。
     ====================================================================== */
  var foldBatch = {active:false, boxes:[], raf:0, start:0};
  function foldRows(rows){
    if(!CFG.fold || !live() || !CAP.waapi || !CAP.raf || !rows.length) return false;
    /* 读相: 一次量完, 不再写中读 */
    var read = rows.map(function(el){
      return {el:el, h:el.getBoundingClientRect().height,
              mt:parseFloat(getComputedStyle(el).marginTop)||0};
    }).filter(function(b){return b.h >= 1.5});
    if(!read.length) return false;
    foldBatch.boxes = read; foldBatch.active = true; foldBatch.start = performance.now();
    read.forEach(function(b){b.el.classList.add('tm2-folding','tm2-fade-out')});
    function frame(now){
      if(!foldBatch.active) return;
      var t = now - foldBatch.start;
      /* 写相: 共用进度, 每帧只写一次 */
      read.forEach(function(b){
        if(t >= 50 && !b.closing){
          b.closing = true;
          b.el.classList.remove('tm2-fade-out');
          b.el.style.setProperty('--tm2-h', b.h + 'px');
          b.el.classList.add('tm2-close');
        }
      });
      if(t < 50 + 110 + 80){ foldBatch.raf = requestAnimationFrame(frame); return }
      read.forEach(function(b){
        b.el.classList.remove('tm2-folding','tm2-fade-out','tm2-close');
        b.el.style.removeProperty('--tm2-h');
      });
      foldBatch.active = false; foldBatch.boxes = [];
    }
    foldBatch.raf = requestAnimationFrame(frame);
    return true;
  }
  M2.foldRows = foldRows;
  if(CFG.fold) M2.ctrl.push('fold');

  /* ======================================================================
     §5 右栏停靠 —— 转写 subsystems/sidebar-right
     四步(claim → focus → seat → expand)记为一条历史; 同一 (kind,address)
     已打开时只让所在 pane 发光一次; 面板与页签可全屏 / 折叠状态读取。
     ====================================================================== */
  var dock = $('#dock'), dockHistory = [], glowStamp = 0;
  function dockIdentity(el){
    var kind = el.getAttribute('data-panel') || el.getAttribute('data-tm2-kind') || 'pane';
    var address = el.getAttribute('data-tm2-address') || ('tm2://' + kind);
    return {kind:kind, address:address, key:kind + '|' + address};
  }
  function dockOpen(el){
    if(!CFG.dock || !dock || !el) return null;
    var id = dockIdentity(el);
    var existing = $$('[data-tm2-key]', dock).filter(function(x){return x.getAttribute('data-tm2-key') === id.key})[0];
    var steps = ['claim'];
    if(existing){
      steps.push('focus');
      /* reveal 已在屏上: 只发光一次, 且 500ms 内不重播 */
      var now = Date.now();
      if(now - glowStamp > 500){
        glowStamp = now;
        var pane = existing.closest('.card-body,.dock-tabs,.dock') || dock;
        pane.classList.remove('tm2-reveal-glow'); void pane.offsetWidth;
        pane.classList.add('tm2-reveal-glow');
      }
    } else {
      steps.push('seat');
      el.setAttribute('data-tm2-key', id.key);
      if(body.classList.contains('dock-closed')) steps.push('expand');
    }
    dockHistory.push({at:Date.now(), key:id.key, steps:steps});
    if(dockHistory.length > 50) dockHistory.shift();
    var foot = $('.tm2-dock-history', dock);
    if(foot) foot.textContent = '停靠 · ' + id.kind + ' · ' + steps.join(' → ');
    return {id:id, steps:steps, history:dockHistory.length};
  }
  if(dock && CFG.dock){
    var tabs = $('#dockTabs');
    var foot = document.createElement('div'); foot.className = 'tm2-dock-history';
    dock.appendChild(foot);
    if(tabs) tabs.addEventListener('click',function(e){
      var t = e.target.closest('.dtab'); if(t) dockOpen(t);
    });
    M2.dock = {open:dockOpen, get history(){return dockHistory.slice()}, identity:dockIdentity};
    M2.ctrl.push('dock');
  }

  /* ======================================================================
     §6 通知 FLIP —— 转写 notice-transition.ts
     关闭一张卡时, 先量存活兄弟的当前矩形, 提交关闭, 再从新矩形反向
     位移动画 250ms ease-out; 无 WAAPI 或过渡为 0s 时直接提交。
     ====================================================================== */
  function flipDismiss(card, commit){
    if(!CFG.flip || !CAP.waapi || !card || !card.parentElement){ commit(); return }
    var stack = card.parentElement;
    var before = $$(':scope > *', stack).filter(function(x){return x !== card}).map(function(el){
      return {el:el, rect:el.getBoundingClientRect()};
    });
    before.forEach(function(b){ (b.el.getAnimations ? b.el.getAnimations() : []).forEach(function(a){a.cancel()}) });
    commit();
    before.forEach(function(b){
      if(!b.el.isConnected) return;
      var next = b.el.getBoundingClientRect();
      if(!next.width || !next.height || !b.rect.width || !b.rect.height) return;
      b.el.animate([
        {transform:'translate(' + (b.rect.x + b.rect.width/2 - next.x - next.width/2) + 'px,' +
          (b.rect.y - next.y) + 'px) scale(' + (b.rect.width/next.width) + ',' + (b.rect.height/next.height) + ')'},
        {transform:'none'}
      ], {duration:250, easing:'ease-out'});
    });
  }
  M2.flipDismiss = flipDismiss;
  if(CFG.flip) M2.ctrl.push('flip');

  /* ======================================================================
     §7 输入 pending / sending —— 转写 InputBar 与 AgentPresetSeat
     等待态 800ms 呼吸、发送态 2400ms 扫光、图标 0.15s / 文字 0.4s 入场。
     ====================================================================== */
  var inp = $('#inp'), sendBtn = $('#send'), cbox = $('.cbox');
  if(inp && CFG.input && CAP.mo){
    var syncInput = function(){
      if(!live()) return;
      var pending = !inp.value && !!sendBtn && sendBtn.classList.contains('stopping');
      var sending = !!sendBtn && (sendBtn.classList.contains('stopping') ||
        body.classList.contains('streaming'));
      if(cbox){
        cbox.classList.toggle('tm2-pending', pending);
        cbox.classList.toggle('tm2-sending', sending);
      }
    };
    inp.addEventListener('input', syncInput);
    var sendObs = new MutationObserver(syncInput);
    if(sendBtn) sendObs.observe(sendBtn,{attributes:true,attributeFilter:['class']});
    $$('.mode-key').slice(0,4).forEach(function(k,i){
      k.classList.add('tm2-seat-icon'); k.style.animationDelay = (i*18) + 'ms';
    });
    M2.ctrl.push('input');
  }

  /* ======================================================================
     §8 滚动标记 —— 转写 upgrade-guide/.../conversation-scroll-marks
     标记只落在 scrollport 自身, View 内部不再设置; composer 高度单独传递。
     ====================================================================== */
  if(convo && CFG.marks){
    convo.setAttribute('data-tm2-overscroll','none');
    convo.setAttribute('data-tm2-scroll-anchor','none');
    var composer = $('.composer');
    function syncHeight(){
      if(composer) root.style.setProperty('--tm2-composer-height',
        Math.round(composer.getBoundingClientRect().height) + 'px');
    }
    if(CAP.ro && composer){ var ro = new ResizeObserver(syncHeight); ro.observe(composer) }
    else window.addEventListener('resize', syncHeight);
    syncHeight();
    M2.ctrl.push('marks');
  }

  /* ======================================================================
     §9 发布节奏 —— 转写 subsystems/conversation.md
     publication 三档: immediate(结构/终态) / animation-frame(高频可见 delta)
     / none(只为后续发布积累); 每帧最多发布一次。
     ====================================================================== */
  var pendingFrames = [], pubRaf = 0;
  function publish(kind, fn){
    if(!CFG.publication || !live()){ fn(); return }
    if(kind === 'none') return;
    if(kind === 'immediate'){ fn(); return }
    pendingFrames.push(fn);
    if(pubRaf) return;
    pubRaf = requestAnimationFrame(function(){
      pubRaf = 0;
      var batch = pendingFrames; pendingFrames = [];
      batch.forEach(function(f){ try{f()}catch(e){} });
    });
  }
  M2.publish = publish;
  if(CFG.publication) M2.ctrl.push('publication');

  /* ======================================================================
     §10 诊断: 默认零成本, 显式开启才暴露轨迹与来源常数
     ====================================================================== */
  M2.constants = {
    flowMotion:{fadeOutMs:70, closeDelayMs:50, closeMs:110, settleSlackMs:80,
                easing:'cubic-bezier(0.4, 0, 0.2, 1)'},
    chatView:{enterMs:140, revealMs:160, enterEasing:'cubic-bezier(0.2, 0.8, 0.2, 1)'},
    turnNavigator:{previewMs:120, busyMs:1000},
    inputBar:{pendingMs:800, sendingMs:2400},
    agentPresetSeat:{iconMs:150, charMs:400},
    noticeFlip:{durationMs:250, easing:'ease-out'},
    shortcuts:{stopSequenceMs:STOP_SEQUENCE_MS},
    scrollFollow:{threshold:48}
  };
  M2.diagnose = function(on){
    if(!on){ M2.trace = null; return M2 }
    M2.trace = {t:Date.now(), ctrl:M2.ctrl.slice(), cap:CAP, cfg:CFG,
                constants:M2.constants, conflicts:conflicts(), dockHistory:dockHistory.slice()};
    return M2;
  };
})();
'''


def apply_iteration_v2(html: str) -> str:
    """把 v2 转写层挂到桌面页; 幂等, 锚点缺失时按最保守方式追加。"""
    if not html or ITERATION_V2_MARK in html:
        return html
    style = '<style ' + ITERATION_V2_MARK + '>\n' + ITERATION_V2_CSS + '\n</style>'
    script = '<script ' + ITERATION_V2_MARK + '>\n' + ITERATION_V2_JS + '\n</script>'
    head = '</head>'
    html = html.replace(head, style + '\n' + head, 1) if head in html else style + html
    body = '</body>'
    html = html.replace(body, script + '\n' + body, 1) if body in html else html + script
    return html


__all__ = ["ITERATION_V2_CSS", "ITERATION_V2_JS", "ITERATION_V2_MARK", "apply_iteration_v2"]
