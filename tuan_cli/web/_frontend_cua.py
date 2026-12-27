# -*- coding: utf-8 -*-
"""Web 工作台「可视操作 / 后台 CUA」面板片段。

以字符串形式提供, 由 frontend.py 在 </body> 前注入到桌面/手机两个页面,
**不改动既有巨型设计稿字符串**。沿用页面既有设计令牌 (暖纸/橄榄墨/玻璃面),
令牌缺失时给 fallback, 保证独立注入也可用。

功能: 画面缩略 + 编号观测 + 任务下发 + 模式切换 + 急停 + 动作轨迹,
全部走同源 /api/cua/* (cookie 鉴权自动携带), 零外链、断网可用。
"""

CUA_PANEL_HTML = r"""
<style>
#tuanCuaFab{position:fixed;right:20px;bottom:22px;z-index:9200;display:flex;align-items:center;
  gap:8px;height:40px;padding:0 16px;border-radius:999px;
  background:var(--glass-2,rgba(250,246,234,.86));color:var(--ink,#23241B);
  border:1px solid var(--glass-line,rgba(255,252,244,.84));
  box-shadow:var(--glass-hi,none),var(--shadow-2,0 8px 24px rgba(0,0,0,.16));
  backdrop-filter:var(--glass-blur,blur(18px));-webkit-backdrop-filter:blur(18px);
  font-size:12.5px;font-weight:600;cursor:pointer;transition:transform .2s,background .2s}
#tuanCuaFab:hover{transform:translateY(-2px);background:var(--accent-soft,#E6E8D5)}
#tuanCuaDot{width:8px;height:8px;border-radius:50%;background:var(--olive,#5F6B43);
  box-shadow:0 0 0 3px var(--accent-soft,#E6E8D5)}
#tuanCuaDot.paused{background:var(--warn,#A87A2C)}
#tuanCuaDot.stopped{background:var(--danger,#A8513F)}
#tuanCuaDot.off{background:var(--line-2,#CFC6AE)}
#tuanCuaFabText{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:220px}
#tuanCuaFabStop{display:none;align-items:center;gap:5px;margin-left:2px;padding:2px 8px;
  border-radius:999px;border:1px solid var(--danger,#A8513F);
  color:var(--danger,#A8513F);font:10.5px var(--font-mono,monospace);cursor:pointer}
#tuanCuaFab.busy #tuanCuaFabStop{display:inline-flex}
#tuanCuaFabStop:hover{background:var(--danger-soft,#F6E9E1)}
#tuanCuaPanel{position:fixed;top:0;right:0;bottom:0;width:min(380px,92vw);z-index:9300;
  display:flex;flex-direction:column;transform:translateX(102%);
  transition:transform .28s cubic-bezier(.16,1,.3,1);
  background:var(--glass-2,rgba(250,246,234,.94));color:var(--ink,#23241B);
  border-left:1px solid var(--glass-line,rgba(255,252,244,.84));
  box-shadow:var(--glass-shadow,-12px 0 40px rgba(0,0,0,.18));
  backdrop-filter:var(--glass-blur,blur(22px));-webkit-backdrop-filter:blur(22px)}
#tuanCuaPanel.open{transform:translateX(0)}
.tc-head{display:flex;align-items:center;gap:10px;padding:16px 16px 12px;
  border-bottom:1px solid var(--line,rgba(48,44,30,.1))}
.tc-title{font-size:13.5px;font-weight:700;letter-spacing:.01em}
.tc-sub{font-size:10.5px;color:var(--faint,#6E6955);margin-top:2px}
.tc-x{margin-left:auto;width:28px;height:28px;border-radius:8px;display:grid;place-items:center;
  color:var(--muted,#5E5A48);cursor:pointer}
.tc-x:hover{background:var(--sunken,#E9E3D3)}
.tc-body{flex:1;min-height:0;overflow-y:auto;padding:14px 16px 18px;
  scrollbar-width:thin;scrollbar-color:var(--line-2,#CFC6AE) transparent}
.tc-sec{margin-bottom:18px}
.tc-label{display:flex;align-items:center;gap:8px;font-size:10.5px;font-weight:700;
  letter-spacing:.06em;color:var(--faint,#6E6955);margin-bottom:8px;text-transform:uppercase}
.tc-badge{display:inline-flex;align-items:center;gap:5px;padding:3px 9px;border-radius:999px;
  font:10.5px var(--font-mono,monospace);background:var(--accent-soft,#E6E8D5);color:var(--olive,#5F6B43)}
.tc-badge.warn{background:var(--danger-soft,#F6E9E1);color:var(--danger,#A8513F)}
.tc-frame{width:100%;border-radius:12px;border:1px solid var(--line,rgba(48,44,30,.1));
  background:var(--sunken,#E9E3D3);display:block;min-height:120px;object-fit:contain}
.tc-empty{padding:18px;text-align:center;font-size:11.5px;color:var(--faint,#6E6955);
  border:1px dashed var(--line-2,#CFC6AE);border-radius:12px}
.tc-items{display:grid;gap:4px;max-height:190px;overflow-y:auto}
.tc-item{display:flex;align-items:center;gap:8px;padding:7px 9px;border-radius:8px;
  background:var(--glass-soft,rgba(250,246,234,.5));border:1px solid var(--glass-line,rgba(255,252,244,.84));
  font-size:11.5px;cursor:pointer;text-align:left}
.tc-item:hover{border-color:var(--accent,#5F6B43);background:var(--accent-soft,#E6E8D5)}
.tc-n{font:10.5px var(--font-mono,monospace);color:var(--olive,#5F6B43);
  min-width:24px;font-weight:700}
.tc-name{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.tc-xy{font:10px var(--font-mono,monospace);color:var(--faint,#6E6955)}
.tc-row{display:flex;gap:8px;align-items:center;margin-bottom:8px;flex-wrap:wrap}
.tc-in{flex:1;min-width:180px;border:1px solid var(--line,rgba(48,44,30,.12));
  border-radius:10px;padding:9px 11px;background:var(--surface,#FBF8F0);
  font-size:12.5px;outline:none}
.tc-in:focus{border-color:var(--accent,#5F6B43)}
.tc-btn{border:1px solid var(--glass-line,rgba(255,252,244,.84));border-radius:10px;
  padding:8px 13px;font-size:11.5px;font-weight:600;cursor:pointer;
  background:var(--glass-soft,rgba(250,246,234,.5));color:var(--ink-2,#4E4C3B)}
.tc-btn:hover{border-color:var(--accent,#5F6B43)}
.tc-btn.primary{background:var(--olive,#5F6B43);color:#FCFCFA;border-color:transparent}
.tc-btn.danger{background:var(--danger-soft,#F6E9E1);color:var(--danger,#A8513F)}
.tc-btn:disabled{opacity:.5;cursor:not-allowed}
.tc-select{border:1px solid var(--line,rgba(48,44,30,.12));border-radius:10px;
  padding:7px 10px;background:var(--surface,#FBF8F0);font-size:11.5px}
.tc-log{display:grid;gap:4px;max-height:150px;overflow-y:auto;
  font:10.5px/1.5 var(--font-mono,monospace);color:var(--muted,#5E5A48)}
.tc-log div{padding:4px 7px;border-radius:6px;background:var(--sunken,#E9E3D3)}
.tc-note{font-size:10.5px;line-height:1.6;color:var(--faint,#6E6955);
  padding:9px 11px;border-radius:10px;background:var(--accent-soft,#E6E8D5)}
@media(max-width:640px){#tuanCuaFab{right:12px;bottom:14px;height:36px;padding:0 12px}
  #tuanCuaPanel{width:100vw}}
</style>
<button id="tuanCuaFab" type="button" title="后台可视操作">
  <span id="tuanCuaDot"></span><span id="tuanCuaFabText">后台操作 · 空闲</span><span id="tuanCuaFabStop" role="button" tabindex="0" aria-label="取消当前后台任务（急停）" title="取消当前后台任务（急停）">急停</span>
</button>
<aside id="tuanCuaPanel" aria-label="后台可视操作面板" role="complementary" aria-hidden="true">
  <div class="tc-head">
    <div><div class="tc-title">可视操作 · 后台 CUA</div>
      <div class="tc-sub" id="tcSub">不抢鼠标 · 用户动即让位</div></div>
    <div class="tc-x" id="tcClose" title="关闭" role="button" aria-label="关闭后台可视操作面板" tabindex="0">✕</div>
  </div>
  <div class="tc-body">
    <div class="tc-sec">
      <div class="tc-label">状态 <span class="tc-badge" id="tcBadge" role="status" aria-live="polite">探测中</span></div>
      <div class="tc-note" id="tcNote">后台模式只走结构化控件树，不注入全局键鼠；画面缩略仅供查看，不送模型。</div>
      <div class="tc-note" id="tcCaps" style="margin-top:8px">能力探测中…</div>
    </div>
    <div class="tc-sec">
      <div class="tc-label">画面 <span class="tc-xy" id="tcFrameInfo"></span></div>
      <img class="tc-frame" id="tcFrame" alt="桌面画面" style="display:none">
      <div class="tc-empty" id="tcFrameEmpty">未获取到画面（无 X11 显示或截图后端不可用）</div>
    </div>
    <div class="tc-sec">
      <div class="tc-label">编号观测 <span class="tc-xy" id="tcObsInfo"></span></div>
      <div class="tc-row">
        <select class="tc-select" id="tcAction" title="点击编号项时执行的动作">
          <option value="click">点击</option>
          <option value="dblclick">双击</option>
          <option value="rightclick">右键</option>
          <option value="scroll">滚动</option>
          <option value="type">输入</option>
          <option value="hotkey">热键</option>
        </select>
        <input class="tc-in" id="tcArg" placeholder="动作参数(可选): -3 / 文本 / ctrl+s" style="min-width:120px;flex:1">
      </div>
      <div class="tc-items" id="tcItems"></div>
    </div>
    <div class="tc-sec">
      <div class="tc-label">后台任务</div>
      <div class="tc-row"><input class="tc-in" id="tcTask" placeholder="例如：点一下第 3 项，或描述一个任务"></div>
      <div class="tc-row">
        <button class="tc-btn primary" id="tcRun">后台执行</button>
        <button class="tc-btn danger" id="tcStop">急停</button>
        <button class="tc-btn" id="tcResume">恢复</button>
      </div>
      <div class="tc-row">
        <select class="tc-select" id="tcMode">
          <option value="background">background · 静默（推荐）</option>
          <option value="dry-run">dry-run · 只预览</option>
          <option value="drive">drive · 前台（会抢鼠标）</option>
          <option value="guide">guide · 只标注</option>
        </select>
        <button class="tc-btn" id="tcRefresh">刷新观测</button>
      </div>
      <div class="tc-row">
        <select class="tc-select" id="tcPolicy" title="后台点击策略">
          <option value="window_click">window_click · 窗口级点击（XSendEvent，不抢鼠标）</option>
          <option value="strict">strict · 无元素后端则拒绝（最保守）</option>
          <option value="window_scoped">window_scoped · 窗口级按键（XSendEvent）</option>
          <option value="restorative">restorative · 真注入+还原现场（可产生真副作用）</option>
        </select>
        <span class="tc-xy" id="tcQueue">队列 0</span>
      </div>
    </div>
    <div class="tc-sec">
      <div class="tc-label">动作轨迹 / 事件 <button class="tc-btn" id="tcAudit" style="margin-left:auto">导出审计</button></div>
      <div class="tc-log" id="tcLog"></div>
      <div class="tc-note" id="tcAuditInfo" style="margin-top:8px">审计时间线未加载</div>
    </div>
  </div>
</aside>
<script>
(function(){
  var $=function(id){return document.getElementById(id)};
  var fab=$('tuanCuaFab'),panel=$('tuanCuaPanel');
  if(!fab||!panel)return;
  var fabStop=$('tuanCuaFabStop');
  function cancelFromFab(e){
    if(e){e.stopPropagation();if(e.preventDefault)e.preventDefault()}
    var st=$('tcStop');
    /* 离线预览(file://)下 /api/cua/stop 必然 Failed to fetch:
       不发无法完成的请求, 直接给本地可见反馈, 避免未捕获的 promise 异常 */
    if(!/^https?:$/.test(location.protocol)){
      var f=$('tuanCuaFabText'),b=$('tcBadge'),l=$('tcLog');
      if(f)f.textContent='后台操作 · 已请求急停（离线预览）';
      if(b)b.textContent='已急停（离线预览）';
      if(l){var d=document.createElement('div');d.textContent='急停：离线预览，未连接后端';l.appendChild(d)}
      return;
    }
    if(st)st.click();
    else{var f2=$('tuanCuaFabText');if(f2)f2.textContent='后台操作 · 已请求急停'}
  }
  if(fabStop){
    fabStop.addEventListener('click',cancelFromFab);
    fabStop.addEventListener('keydown',function(e){
      if(e.key==='Enter'||e.key===' '){cancelFromFab(e)}});
  }
  var open=false, timer=null;
  function req(path,opt){
    opt=opt||{};
    var init={method:opt.method||'GET',credentials:'same-origin',
      headers:{'Accept':'application/json'}};
    if(opt.body!==undefined){init.headers['Content-Type']='application/json';
      init.body=JSON.stringify(opt.body)}
    return fetch(path,init).then(function(r){return r.json()});
  }
  function log(s){var el=$('tcLog');if(!el)return;
    var d=document.createElement('div');d.textContent=s;el.appendChild(d);
    while(el.children.length>24)el.removeChild(el.firstChild);
    el.scrollTop=el.scrollHeight}
  function badge(s){
    var b=$('tcBadge'),dot=$('tuanCuaDot'),sub=$('tcSub');
    if(!b||!dot)return;
    var cls='',txt='';
    if(!s.available){cls='warn off';txt='不可用'}
    else if(s.stopped){cls='warn stopped';txt='已急停'}
    else if(s.monitor_degraded){cls='warn paused';txt='指针监视降级 · 保守'}
    else if(s.user_active||s.auto_paused){cls='warn paused';txt='用户使用中 · 已让位'}
    else if(s.busy){cls='';txt='后台执行中'}
    else{cls='';txt='后台就绪'}
    b.className='tc-badge'+(cls?' '+cls.split(' ')[0]:'');
    b.textContent=txt;
    dot.className=cls.split(' ').pop()||'';
    if(sub)sub.textContent=s.available
      ?('模式 '+String(s.mode||'-')+' · epoch '+String(s.epoch||0)+' · 不送图像给模型')
      :('降级：'+String(s.unavailable_reason||'CUA 模块不可用'));
    /* 悬浮胶囊显示「跑什么 / 进度 / 能否取消」, 不再只有一个状态点 */
    var ft=$('tuanCuaFabText'),st=$('tuanCuaFabStop');
    var busy=!!(s.available&&s.busy&&!s.stopped);
    fab.classList.toggle('busy',busy);
    var task=s.task||s.command||s.action||'当前任务';
    /* 后端没给 step/total/progress 时如实写「进度未知」, 不把缺失伪装成 0% */
    var step=(s.step!=null&&s.total!=null)?(' · '+s.step+'/'+s.total):
             (s.progress!=null?(' · '+s.progress+'%'):' · 进度未知');
    if(ft)ft.textContent=busy?('后台操作 · '+task+step):('后台操作 · '+txt);
    fab.title=busy?('运行中：'+task+step+'；点「急停」可取消，点胶囊看详情')
                  :('后台可视操作 · '+txt+'（无运行中任务）');
    if(ft)ft.title=busy?(task+step+' · 点「急停」取消'):('后台可视操作 · '+txt);
    if(st){st.style.display=busy?'inline-flex':'none';
      st.title=busy?('取消当前后台任务：'+task):'当前无运行中任务'}
  }
  function renderObs(d){
    var box=$('tcItems');if(!box)return;
    box.innerHTML='';
    var items=d.items||[];
    $('tcObsInfo').textContent=items.length?(items.length+' 项 · '+(d.tree_source||'')):'无结构化观测';
    items.forEach(function(it){
      var b=document.createElement('button');b.type='button';b.className='tc-item';
      var n=document.createElement('span');n.className='tc-n';n.textContent='#'+it.n;
      var nm=document.createElement('span');nm.className='tc-name';
      nm.textContent=it.label+(it.role?' · '+it.role:'');
      var xy=document.createElement('span');xy.className='tc-xy';
      xy.textContent=(it.x!=null&&it.y!=null)?('('+it.x+','+it.y+')'):'';
      b.appendChild(n);b.appendChild(nm);b.appendChild(xy);
      b.onclick=function(){
        var a=($('tcAction')||{}).value||'click',v=(($('tcArg')||{}).value||'').trim();
        var words={dblclick:'双击',rightclick:'右键',scroll:'滚动',type:'输入',hotkey:'热键'};
        var task='# '+it.n+(a!=='click'?(' '+(words[a]||a)+(v?' '+v:'')):'');
        var t=$('tcTask');if(t)t.value=task+' '+it.label;
        log('编号 #'+it.n+' → 后台直达 '+a+(v?' '+v:''));
        req('/api/cua/act',{method:'POST',body:{task:task}}).then(function(r){
          log(r.ok?('已排队 '+(r.job_id||'')+' · 队列 '+r.queued):('拒绝: '+r.error));
          refresh();
        }).catch(function(e){log('编号下发失败 '+e)});
      };
      box.appendChild(b);
    });
    var img=$('tcFrame'),emp=$('tcFrameEmpty');
    if(d.frame){if(img){img.src=d.frame;img.style.display='block'}
      if(emp)emp.style.display='none';
      $('tcFrameInfo').textContent='缩略图 · 仅供查看'}else{
      if(img)img.style.display='none';if(emp)emp.style.display='block';
      $('tcFrameInfo').textContent=''}
  }
  function refresh(){
    req('/api/cua/status').then(function(s){badge(s);
      if(s.job&&s.job.id)log('job '+s.job.id+' · '+s.job.state+
        (s.job.detail?(' · '+s.job.detail):''));
      (s.events||[]).slice(-6).forEach(function(e){log(e.kind||'event')});
      var q=$('tcQueue');if(q)q.textContent='队列 '+(s.queue_len||0);
      var pol=$('tcPolicy');if(pol&&s.background_click_policy)pol.value=s.background_click_policy;
      var cap=$('tcCaps');
      if(cap)req('/api/cua/caps').then(function(c){
        cap.textContent='契约 '+(c.contract||'-')+' · 编号直达 '+(c.numbered_click_route?'✓':'✗')
          +' · 队列 '+(c.task_queue?'✓':'✗')+' · 指针监视 '+(c.user_activity_monitor?'✓':'降级')
          +' · 后台点击 '+(c.background_click_policy||'-')
          +' · 图像送模型 '+(c.image_to_model?'是':'否');
      }).catch(function(){});
      var ai=$('tcAuditInfo');
      if(ai)req('/api/cua/timeline').then(function(t){
        var c=t.counts||{};ai.textContent='审计: 内存 '+(c.memory||0)+' · 落盘 '
          +(c.disk_lines||0)+' · 闸门 '+(c.gate||0)+' · 执行器 '+(c.executor||0)
          +' · 图像送模型 '+(t.image_to_model?'是':'否');
      }).catch(function(){});
    }).catch(function(e){log('status 失败 '+e)});
    if(open){req('/api/cua/observe').then(renderObs).catch(function(e){log('observe 失败 '+e)})}
  }
  function toggle(v){open=(v===undefined)?!open:v;
    panel.classList.toggle('open',open);
    /* 面板靠 transform 移出屏幕, visibility 始终 visible:
       显式同步 aria-hidden, 让关闭态退出可访问性树 */
    panel.setAttribute('aria-hidden',open?'false':'true');
    if(open)req('/api/cua/observe').then(renderObs).catch(function(){});
  }
  fab.onclick=function(){toggle()};
  $('tcClose').onclick=function(){toggle(false)};
  $('tcClose').onkeydown=function(e){if(e.key==='Enter'||e.key===' '){
    if(e.preventDefault)e.preventDefault();toggle(false);}};
  $('tcRefresh').onclick=function(){refresh();log('已刷新观测')};
  $('tcAudit').onclick=function(){
    req('/api/cua/timeline').then(function(t){
      var blob=new Blob([JSON.stringify(t,null,2)],{type:'application/json'});
      var u=URL.createObjectURL(blob),a=document.createElement('a');
      a.href=u;a.download='tuan-cua-audit.json';a.click();
      setTimeout(function(){URL.revokeObjectURL(u)},2000);
      log('审计已导出 · '+(t.counts?t.counts.rows:0)+' 项');
    }).catch(function(e){log('审计导出失败 '+e)});
  };
  $('tcRun').onclick=function(){
    var t=$('tcTask'),task=t?t.value.trim():'';
    if(!task){log('请先输入任务');return}
    req('/api/cua/act',{method:'POST',body:{task:task}}).then(function(r){
      log(r.ok?('已排队 '+r.job_id+'（后台执行）'):('拒绝: '+r.error));
      refresh();
    }).catch(function(e){log('下发失败 '+e)});
  };
  $('tcStop').onclick=function(){req('/api/cua/stop',{method:'POST',body:{}})
    .then(function(){log('已急停');refresh()})
    .catch(function(e){log('急停失败 '+(e&&e.message||e))})};
  $('tcResume').onclick=function(){req('/api/cua/resume',{method:'POST',body:{}})
    .then(function(){log('已恢复');refresh()})};
  $('tcPolicy').onchange=function(){
    var v=this.value;
    if(v==='restorative'&&!confirm('该策略会用 XTest 真实注入鼠标事件（可产生真实副作用），并在动作后立即还原指针/焦点。仅在后台静默且你已确认时开启。确定？')){
      this.value='window_click';return}
    if((v==='window_scoped'||v==='window_click')&&!confirm('该策略会向目标窗口发送 XSendEvent 合成事件（不移动全局指针/不抢焦点；合成事件常被应用忽略，不保证生效）。确定开启？')){
      this.value='strict';return}
    req('/api/cua/policy',{method:'POST',body:{policy:v,allow_injection:(v==='restorative')}})
      .then(function(r){log(r.ok?('后台点击策略 → '+r.policy):('拒绝: '+r.error));refresh()})
      .catch(function(e){log('策略切换失败 '+e)});
  };
  $('tcMode').onchange=function(){
    var m=this.value,fg=(m==='drive'||m==='guide');
    if(fg&&!confirm('前台模式会占用鼠标或绘制浮层，可能打扰你同时使用电脑。确定切换？')){
      this.value='background';return}
    req('/api/cua/mode',{method:'POST',body:{mode:m,allow_foreground:fg}})
      .then(function(r){log(r.ok?('模式 → '+r.mode):('拒绝: '+r.error));refresh()})
      .catch(function(e){log('切换失败 '+e)});
  };
  refresh();timer=setInterval(refresh,1500);
  window.addEventListener('beforeunload',function(){if(timer)clearInterval(timer)});
})();
</script>
"""

__all__ = ["CUA_PANEL_HTML"]
