"""Web 工作台页面的 **主应用脚本** (<script> ... </script>) + 收尾 </body></html>。

从 frontend.py 的巨型 FRONTEND_HTML 拆出 (纯结构拆分, 内容逐字节不变)。"""

from __future__ import annotations

_FRONTEND_SCRIPT = r"""<script>
(function(){
  var msgsEl=document.getElementById('msgs');
  var inp=document.getElementById('inp');
  var send=document.getElementById('send');
  var stopBtn=document.getElementById('stop');
  var sessionsEl=document.getElementById('sessions');
  var searchBox=document.getElementById('searchbox');
  var welcomeEl=document.getElementById('welcome');
  var current=null, running=false, abortCtrl=null, allSessions=[], pendingFiles=[];
  var modelLabel='';
  /* hero 态 = 对话未开始: 输入区脱离底部、与粒子一起垂直居中 (Kimi 官网经典版式)。
     发出第一条消息即移除, 输入区回落到常规底部布局。 */
  /* 欢迎页随机问候语 (每次新建会话随机一句, hero 态每 6s 轮换一条) */
  var GREETINGS=[
    '今天想干什么呢？','今天想做点什么？','有什么可以帮你？','来聊聊吧，今天从哪开始？',
    '准备开始了吗？','今天的目标是什么？','我能帮你做些什么？','有什么新想法？',
    '从哪儿开始呢？','今天想攻克点什么？','需要我帮你做点什么？','聊聊你的计划吧',
    '今天状态如何，想做什么？','我准备好了，你说','有什么想让我看看的？','开始今天的探索吧',
    '想写点代码，还是聊聊天？','今天有什么难题？','我在这儿，随时开始','先从哪件事说起？',
    '今天想学点或做点什么？','给我个任务吧','准备好了吗，开始？','今天想实现什么？'
  ];
  var greetTimer=null;
  function pickGreet(){
    var el=document.getElementById('greet');if(!el)return;
    el.textContent=GREETINGS[Math.floor(Math.random()*GREETINGS.length)];
    /* 重放入场动画: 先清掉再强制回流, 让 CSS animation 重新触发 */
    el.style.animation='none';void el.offsetWidth;el.style.animation='';
  }
  function showWelcome(){
    document.body.classList.add('hero');welcomeEl.style.display='flex';startParticles();
    pickGreet();
    /* 不再每 6s 随机换一句并重放入场动画: 手机上那观感就是「点一下换一下」。
       问候语现在只在新建会话时定一句, 稳定显示; 交互交给粒子的滑动尾迹。 */
  }
  function hideWelcome(){
    document.body.classList.remove('hero');welcomeEl.style.display='none';stopParticles();
    if(greetTimer){clearInterval(greetTimer);greetTimer=null;}
  }
  /* 清空消息区, 但**保留** #welcome —— 它是 #msgs 的子节点。
     此前 6 处直接 msgsEl.innerHTML='' 会把 welcome 一起删掉: welcomeEl 变量仍指向
     那个已脱离文档的孤儿节点, 之后 showWelcome() 只是给孤儿设 display:flex, 而
     startParticles 里 `!welcomeEl.offsetParent` 直接 return。结果: 新建会话 /
     Ctrl+N / /clear / 删会话之后, 欢迎屏与粒子动画**永久消失**, 只能刷新页面恢复。 */
  function clearMessages(){
    Array.prototype.slice.call(msgsEl.children).forEach(function(el){
      if(el!==welcomeEl)el.remove();
    });
  }

  function esc(s){return String(s==null?'':s).replace(/[&<>"']/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];});}
  function nowStr(){return new Date().toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'});}

  /* ---- TUAN 呼吸粒子 (欢迎屏, 替换原 KIMI 标识) ----
     粒子采样 "TUAN" 文字像素, 各自围绕锚点呼吸脉动,
     鼠标靠近时被推开 (斥力), 移开后弹簧回位。
     颜色取自青奈 token: 浅色文字 ink #16160F / olive #7A9C22;
     深色文字 暖白 #F4F2E8 / lime #B8D640。 */
  var particle = {raf:null, cv:null, ctx:null, parts:[], mouse:{x:-9999,y:-9999},
                  trail:[], _last:null, _lastTouch:0, run:false};
  function buildParticleTargets(W,H){
    var off=document.createElement('canvas');
    var S=760, SH=240;
    off.width=S; off.height=SH;
    var octx=off.getContext('2d');
    octx.fillStyle='#000';
    /* 更小的字号 + 更密的采样步长 → 细砂感 (对标 Kimi 官网经典版的粒子字) */
    var fs=Math.min(92, S/7.6);
    octx.font='700 '+fs+'px system-ui,-apple-system,"Segoe UI",Arial,sans-serif';
    octx.textAlign='center'; octx.textBaseline='middle';
    octx.fillText('TUAN',S/2,SH/2+4);
    var img=octx.getImageData(0,0,S,SH), data=img.data;
    var targets=[], step=3;
    /* 手机: 等比缩小粒子字并放在欢迎区上部, 给下方问候语留白。
       原实现按 W/H 各自拉伸采样, 窄屏上 TUAN 被压扁且和文字叠成一团。
       桌面分支逐字保持原样, 设计语言不变。 */
    if(document.body.classList.contains('mobile-ready')){
      /* 横屏矮屏欢迎区很小, 占比再收一档, 别让粒子扫过来盖住问候语 */
      var frac=(H<220)?0.42:0.56;
      var sc=Math.min(W/S, H*frac/SH);
      var ox=(W-S*sc)/2, oy=(H*frac-SH*sc)/2;
      for(var y=0;y<SH;y+=step){
        for(var x=0;x<S;x+=step){
          if(data[(y*S+x)*4+3]>110){targets.push([ox+x*sc,oy+y*sc]);}
        }
      }
      return targets;
    }
    var scaleX=W/S, scaleY=H/SH;
    for(var y=0;y<SH;y+=step){
      for(var x=0;x<S;x+=step){
        if(data[(y*S+x)*4+3]>110){
          targets.push([x*scaleX, y*scaleY]);
        }
      }
    }
    return targets;
  }
  function startParticles(){
    var cv=document.getElementById('tuan-canvas');
    if(!cv||!welcomeEl.offsetParent)return;
    if(particle.run){resizeParticles();return;}
    particle.cv=cv;
    var ctx=cv.getContext('2d');
    particle.ctx=ctx; particle.run=true;
    var W,H,DPR=Math.min(2,window.devicePixelRatio||1);
    function resize(){
      W=welcomeEl.clientWidth||window.innerWidth;
      H=welcomeEl.clientHeight||Math.max(190,window.innerHeight*0.5);
      /* 尺寸未就绪 (display:none / 布局未完成) 时跳过, 避免按 0 尺寸建位图 */
      if(W<40||H<40){particle.run=false;return;}
      /* P0: 安卓软键盘/地址栏只改 visualViewport.height, 不一定触发
         window.resize。记录上次尺寸, 真的变了才重建位图与粒子。 */
      if(particle._w===W&&particle._h===H){particle.run=true;return;}
      particle._w=W;particle._h=H;
      particle.run=true;
      /* 位图必须与显示尺寸**完全一致**: 此前有 Math.max(320,·) 的最小值钳制,
         而 hero 态粒子区只有 190px 高 —— 位图 320 被压到 190 显示,
         所有粒子整体上移且纵向压缩 (观感"粒子错位")。 */
      cv.width=W*DPR; cv.height=H*DPR;
      cv.style.width=W+'px'; cv.style.height=H+'px';
      ctx.setTransform(DPR,0,0,DPR,0,0);
      var targets=buildParticleTargets(W,H);
      particle.parts=targets.map(function(t){
        /* 初始位置贴近锚点 (±30px), 首帧即成型, 呼吸/鼠标交互仍自然 */
        var jx=t[0]+(Math.random()*2-1)*30, jy=t[1]+(Math.random()*2-1)*30;
        return {tx:t[0], ty:t[1], x:jx, y:jy, vx:0, vy:0,
                ph:Math.random()*Math.PI*2, sp:0.7+Math.random()*1.4,
                amp:0.8+Math.random()*1.4, r:0.5+Math.random()*0.8};
      });
    }
    particle.resize=resize;
    resize();
    function frame(){
      if(!particle.run)return;
      var w=welcomeEl.clientWidth, h=welcomeEl.clientHeight;
      ctx.clearRect(0,0,w,h);
      var dark=document.documentElement.getAttribute('data-color-scheme')==='dark';
      /* 主题 token (青奈): 浅色 ink #16160F + olive #7A9C22 ; 深色 暖白 #F4F2E8 + lime #B8D640 */
      var base=dark?'244,242,232':'22,22,15';
      var brand=dark?'184,214,64':'122,156,34';
      var t=performance.now()/1000;
      var tn=t*1000;
      var mx=particle.mouse.x, my=particle.mouse.y;
      var parts=particle.parts;
      var trail=particle.trail;
      while(trail.length && tn-trail[0].t>260)trail.shift();
      for(var i=0;i<parts.length;i++){
        var p=parts[i];
        var br=Math.sin(t*p.sp+p.ph)*p.amp;
        var btx=p.tx+Math.sin(t*p.sp*0.7+p.ph)*p.amp*0.6;
        var bty=p.ty+Math.cos(t*p.sp*0.5+p.ph)*p.amp*0.6;
        /* 弹簧回锚点 */
        var dx=btx-p.x, dy=bty-p.y;
        p.vx+=dx*0.018; p.vy+=dy*0.018;
        /* 鼠标斥力 */
        var mdx=p.x-mx, mdy=p.y-my;
        var dist2=mdx*mdx+mdy*mdy;
        var MR=140;
        if(dist2<MR*MR){
          var d=Math.sqrt(dist2)||1;
          var f=(1-d/MR)*2.6;
          p.vx+=mdx/d*f; p.vy+=mdy/d*f;
        }
        /* 手指滑动尾迹: 最近 260ms 扫过的一串点, 越旧越弱。
           每点给径向斥力 + 沿滑动方向的切向带动力, 于是手指「滚过」时
           粒子被连续推开并缓慢回位 —— 不是点一下弹一下。 */
        for(var k=0;k<trail.length;k++){
          var q=trail[k], age=(tn-q.t)/260;
          if(age>=1)continue;
          var w=(1-age)*2.3;
          var qdx=p.x-q.x, qdy=p.y-q.y, qd2=qdx*qdx+qdy*qdy;
          var TR=96;
          if(qd2<TR*TR){
            var qd=Math.sqrt(qd2)||1, qf=(1-qd/TR)*w;
            p.vx+=qdx/qd*qf+q.dx*qf*0.30;
            p.vy+=qdy/qd*qf+q.dy*qf*0.30;
          }
        }
        /* 阻尼 */
        p.vx*=0.88; p.vy*=0.88;
        p.x+=p.vx; p.y+=p.vy;
        /* 绘制: 细砂感 —— 半径小、透明度低, 靠密度而非颗粒体积成型 */
        var alpha=0.42+Math.sin(t*p.sp+p.ph)*0.22;
        var isBrand=(i%9===0);
        ctx.beginPath();
        ctx.arc(p.x,p.y,p.r*(1+br*0.12),0,Math.PI*2);
        ctx.fillStyle='rgba('+(isBrand?brand:base)+','+alpha.toFixed(3)+')';
        ctx.fill();
      }
      particle.raf=requestAnimationFrame(frame);
    }
    particle.raf=requestAnimationFrame(frame);
  }
  function resizeParticles(){
    if(particle.resize)particle.resize();
  }
  function stopParticles(){
    if(!particle.run)return;
    particle.run=false;
    if(particle.raf)cancelAnimationFrame(particle.raf);
    particle.raf=null;
    if(particle.ctx&&particle.cv)particle.ctx.clearRect(0,0,particle.cv.width,particle.cv.height);
  }
  /* resize / mousemove 监听器**只绑一次** (在 IIFE 作用域内)。
     此前它们写在 startParticles 里: 每显示一次欢迎屏就新增一组, 而 stopParticles
     只 cancelAnimationFrame、从不 removeEventListener。反复新建会话十几轮后,
     每次 mousemove 都会执行十几次 getBoundingClientRect(), 明显卡顿。
     现用 particle.run 守卫: 未运行时直接 return, 零开销。 */
  window.addEventListener('resize',function(){ if(!particle.run)return; resizeParticles(); });
  /* P0: visualViewport 变化 (软键盘弹起/收起、地址栏收起/展开) 时重算
     粒子位图。实测 360x740 -> 360x560 时欢迎区由 442px 变 262px,
     canvas 位图却仍是 686x884, 粒子被裁切且整体错位。debounce 120ms
     等布局稳定, 且 resize() 内有尺寸相等短路, 不会每帧重建。 */
  if(window.visualViewport){
    try{
      window.visualViewport.addEventListener('resize',debounce(function(){
        if(!particle.run)return;resizeParticles();
      },120));
    }catch(e){}
  }

  /* ==================== W-7: 横竖屏 / 布局复位 ====================
     orientationchange 触发时浏览器尚未完成重排, innerWidth 仍是旧值,
     必须 setTimeout(120) 等尺寸稳定后再读, 否则断点判定全部错乱。 */
  function debounce(fn,wait){
    var t=null;
    return function(){
      var ctx=this,args=arguments;
      if(t)clearTimeout(t);
      t=setTimeout(function(){t=null;fn.apply(ctx,args);},wait);
    };
  }
  /* 断点区间, 与 CSS @media 760/640/480 对应, 返回递增 id */
  function bw(w){return w<=480?0:(w<=640?1:(w<=760?2:3));}
  var lastBW=Math.floor(window.innerWidth);
  var _orientTimer=null;

  /* 布局复位核心: 关抽屉 + 消息滚底 + 输入框自适应
     (画布由上方独立 resize 监听处理, 此处不管) */
  function resetLayout(){
    if(document.body.classList.contains('nav-open'))document.body.classList.remove('nav-open');
    if(rpanel&&rpanel.classList.contains('open')&&window.innerWidth>=760)togglePanel(false);
    if(msgsEl)msgsEl.scrollTop=msgsEl.scrollHeight;
    autoGrow();
    if(document.activeElement===inp&&inp.scrollIntoView)inp.scrollIntoView(false);
  }

  /* orientationchange 回调: 布局复位 + 画布重采样 (粒子画布尺寸必须跟着窗口变) */
  function onOrient(){
    resetLayout();
    if(particle.run)resizeParticles();
  }

  /* 延迟 120ms: 等浏览器完成重排, 窗口尺寸才稳定;
     用 clearTimeout 防抖: 快速连续旋转只执行最后一次 */
  window.addEventListener('orientationchange',function(){
    if(_orientTimer)clearTimeout(_orientTimer);
    _orientTimer=setTimeout(onOrient,120);
  });

  /* resize 防抖 160ms: 仅在宽度跨越断点时复位 (避免每次 resize 都重排) */
  window.addEventListener('resize',debounce(function(){
    var cur=Math.floor(window.innerWidth);
    if(bw(cur)===bw(lastBW))return;
    lastBW=cur;
    resetLayout();
  },160));

  /* matchMedia 兜底: Chrome 68 用 addListener (比 MediaQueryList.addEventListener 更稳) */
  try{
    var mql640=window.matchMedia('(max-width:640px)');
    var mql480=window.matchMedia('(max-width:480px)');
    var _p640=mql640.matches,_p480=mql480.matches;
    var _mq=function(){
      if(mql640.matches!==_p640||mql480.matches!==_p480){
        _p640=mql640.matches;_p480=mql480.matches;
        if(document.body.classList.contains('nav-open'))document.body.classList.remove('nav-open');
      }
    };
    if(mql640.addListener){mql640.addListener(_mq);mql480.addListener(_mq);}
  }catch(_){}

  /* 暴露给原生壳主动触发 */
  window.__nav=window.__nav||{};
  window.__nav.onOrientation=onOrient;

  /* screen.orientation.change 兜底: 现代浏览器中比 orientationchange 更可靠,
     两者共用同一个防抖定时器, 不会重复执行 */
  if(screen.orientation){
    try{
      if(screen.orientation.addEventListener){
        screen.orientation.addEventListener('change',function(){
          if(_orientTimer)clearTimeout(_orientTimer);
          _orientTimer=setTimeout(onOrient,120);
        });
      }
    }catch(_){}
  }

  /* visualViewport 键盘显隐监听: 软键盘弹出/收起时视口高度变化,
     重新对齐输入框与消息区, 避免输入框被键盘遮挡 */
  if(window.visualViewport){
    try{
      window.visualViewport.addEventListener('resize',debounce(function(){
        if(msgsEl)msgsEl.scrollTop=msgsEl.scrollHeight;
        autoGrow();
        if(document.activeElement===inp&&inp.scrollIntoView)inp.scrollIntoView(false);
      },100));
    }catch(_){}
  }

  /* screen.orientation.angle 一次性读取 (判空, 不阻塞) */
  if(screen.orientation){try{screen.orientation.angle;}catch(_){}}
  window.addEventListener('mousemove',function(e){
    if(!particle.run)return;
    /* 触屏点击后浏览器会合成一次 mousemove, 会把斥力点钉在点击处,
       破坏滑动的连续性; 刚发生过触摸就忽略它。 */
    if(Date.now()-(particle._lastTouch||0)<800)return;
    var r=welcomeEl.getBoundingClientRect();
    particle.mouse.x=e.clientX-r.left; particle.mouse.y=e.clientY-r.top;
  },{passive:true});

  /* 触屏滑动: 连续写入尾迹点。passive 监听, 不 preventDefault ——
     页面滚动 / 下拉刷新 / 输入框聚焦都不受影响。 */
  function particleTouch(e,dx,dy){
    if(!particle.run)return;
    var tp=e.touches&&e.touches[0];if(!tp)return;
    var r=welcomeEl.getBoundingClientRect();
    /* P2: 只让欢迎区内的滑动推开粒子。此前监听挂在 window 上,
       侧栏滚动 / 示例卡横滑 / 输入框拖拽都会往尾迹里写点,
       粒子在看不见的地方乱动, 还和白名单手势抢。 */
    if(tp.clientX<r.left||tp.clientX>r.right||tp.clientY<r.top||tp.clientY>r.bottom){
      particle.trail.length=0;return;
    }
    particle._lastTouch=Date.now();
    particle.mouse.x=tp.clientX-r.left;
    particle.mouse.y=tp.clientY-r.top;
    particle.trail.push({x:particle.mouse.x,y:particle.mouse.y,
                         t:performance.now(),dx:dx||0,dy:dy||0});
    if(particle.trail.length>16)particle.trail.shift();
  }
  window.addEventListener('touchstart',function(e){
    var tp=e.touches&&e.touches[0];if(!tp)return;
    particle._last={x:tp.clientX,y:tp.clientY};
    particleTouch(e,0,0);
  },{passive:true});
  window.addEventListener('touchmove',function(e){
    var tp=e.touches&&e.touches[0];if(!tp)return;
    var L=particle._last||{x:tp.clientX,y:tp.clientY};
    var dx=tp.clientX-L.x, dy=tp.clientY-L.y;
    particle._last={x:tp.clientX,y:tp.clientY};
    particleTouch(e,Math.max(-24,Math.min(24,dx)),
                    Math.max(-24,Math.min(24,dy)));
  },{passive:true});
  window.addEventListener('touchend',function(){particle._last=null;},{passive:true});
  window.addEventListener('touchcancel',function(){particle._last=null;},{passive:true});

  /* ---- 图片灯箱 ---- */
  var lightbox=document.createElement('div');lightbox.id='lightbox';lightbox.innerHTML='<img src="" alt="preview">';document.body.appendChild(lightbox);
  lightbox.addEventListener('click',function(){lightbox.classList.remove('open');});
  function openLightbox(src){lightbox.querySelector('img').src=src;lightbox.classList.add('open');}
  function autoGrow(){inp.style.height='auto';inp.style.height=Math.min(inp.scrollHeight,180)+'px';}
  inp.addEventListener('input',autoGrow);

  /* ---- 文件上传 ---- */
  var fileInput=document.getElementById('file-input');
  var uploadBtn=document.getElementById('upload-btn');
  var fileArea=document.getElementById('file-area');
  var composer=document.getElementById('composer');
  uploadBtn.addEventListener('click',function(){fileInput.click();});
  fileInput.addEventListener('change',function(){addFiles(fileInput.files);fileInput.value='';});
  function addFiles(files){
    for(var i=0;i<files.length;i++){
      var f=files[i];
      if(pendingFiles.some(function(p){return p.name===f.name&&p.size===f.size;}))continue;
      pendingFiles.push({file:f,dataUrl:null});
    }
    renderFileTags();loadPreviews();
  }
  function loadPreviews(){
    pendingFiles.forEach(function(pf){
      if(pf.dataUrl||!pf.file.type.match(/^image\//))return;
      var reader=new FileReader();
      reader.onload=function(e){pf.dataUrl=e.target.result;renderFileTags();};
      reader.readAsDataURL(pf.file);
    });
  }
  function renderFileTags(){
    fileArea.innerHTML='';
    pendingFiles.forEach(function(pf,i){
      var f=pf.file;
      var tag=document.createElement('span');tag.className='file-tag';
      if(pf.dataUrl){
        tag.innerHTML='<img src="'+pf.dataUrl+'" alt="'+esc(f.name)+'"><span class="name" title="'+esc(f.name)+'">'+esc(f.name)+'</span><span class="remove" data-idx="'+i+'">✕</span>';
      }else{
        tag.innerHTML='<span class="name" title="'+esc(f.name)+' ('+Math.round(f.size/1024)+'KB)">'+esc(f.name)+'</span><span class="remove" data-idx="'+i+'">✕</span>';
      }
      fileArea.appendChild(tag);
    });
    fileArea.querySelectorAll('.remove').forEach(function(el){
      el.addEventListener('click',function(){pendingFiles.splice(parseInt(el.dataset.idx,10),1);renderFileTags();});
    });
  }
  composer.addEventListener('dragover',function(e){e.preventDefault();e.stopPropagation();composer.classList.add('dragover');});
  composer.addEventListener('dragleave',function(e){e.preventDefault();e.stopPropagation();composer.classList.remove('dragover');});
  composer.addEventListener('drop',function(e){e.preventDefault();e.stopPropagation();composer.classList.remove('dragover');if(e.dataTransfer.files.length){addFiles(e.dataTransfer.files);}});

  /* ---- 主题切换 (data-color-scheme + tuan-web.color-scheme) ---- */
  var THEME_KEY='tuan-web.color-scheme';
  /* P0: 部分安卓 WebView / 严格 file:// 下 localStorage 会抛 SecurityError。
     此前 getTheme()/setTheme() 直接读写, 一次异常就让整个主 IIFE 从
     setTheme(getTheme()) 处中断 —— 模式按键没内容、问候语空白、输入与
     发送等后续事件全都没绑上, 页面「半残」。全部读写加 try/catch。 */
  function storageGet(k){try{return localStorage.getItem(k);}catch(e){return null;}}
  function storageSet(k,v){try{localStorage.setItem(k,v);}catch(e){}}
  function getTheme(){var t=storageGet(THEME_KEY);return t==='dark'?'dark':(t==='system'?'system':'light');}
  /* Android Chrome 地址栏染色: 每次主题变化都从设计令牌重读 --color-bg,
     零硬编码色值。此前只在启动脚本里写过一次, 用户切深浅主题后地址栏
     颜色不跟随 (实测 #FCFCFA 始终不变)。 */
  function syncThemeColor(){
    try{
      var bg=getComputedStyle(document.documentElement).getPropertyValue('--color-bg').trim();
      if(!bg)return;
      var m=document.querySelector('meta[name="theme-color"]');
      if(!m){m=document.createElement('meta');m.name='theme-color';document.head.appendChild(m);}
      m.content=bg;
    }catch(e){}
  }
  function setTheme(t){
    document.documentElement.setAttribute('data-color-scheme',t);
    storageSet(THEME_KEY,t);
    var dark=t==='dark'||(t==='system'&&window.matchMedia&&window.matchMedia('(prefers-color-scheme: dark)').matches);
    var btn=document.getElementById('btn-theme');
    if(btn){
      var sun=btn.querySelector('.ico-sun'), moon=btn.querySelector('.ico-moon');
      if(sun)sun.style.display=dark?'none':'block';
      if(moon)moon.style.display=dark?'block':'none';
    }
    if(particle.run&&particle.ctx&&particle.cv){
      particle.ctx.clearRect(0,0,particle.cv.width,particle.cv.height);
    }
    /* 属性改完立刻读令牌; 个别浏览器样式重算延迟一帧, 补一次 rAF */
    syncThemeColor();
    if(window.requestAnimationFrame){try{requestAnimationFrame(syncThemeColor);}catch(e){}}
  }
  setTheme(getTheme());
  document.getElementById('btn-theme').addEventListener('click',function(){setTheme(getTheme()==='dark'?'light':'dark');});
  /* system 模式下用户改系统深浅, data-color-scheme 不变但令牌会变 */
  try{
    var mq=window.matchMedia&&window.matchMedia('(prefers-color-scheme: dark)');
    if(mq&&mq.addEventListener){mq.addEventListener('change',function(){if(getTheme()==='system')syncThemeColor();});}
    else if(mq&&mq.addListener){mq.addListener(function(){if(getTheme()==='system')syncThemeColor();});}
  }catch(e){}

  /* ---- 轻量 Markdown 渲染 (安全: 先转义再处理标记) ---- */
  function inline(s){
    s=esc(s);
    s=s.replace(/`([^`]+)`/g,'<code>$1</code>');
    s=s.replace(/\*\*([^*]+)\*\*/g,'<strong>$1</strong>');
    s=s.replace(/(^|[^*])\*([^*\n]+)\*/g,'$1<em>$2</em>');
    s=s.replace(/~~([^~]+)~~/g,'<del>$1</del>');
    s=s.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,'<a href="$2" target="_blank" rel="noopener">$1</a>');
    return s;
  }
  function isBlockStart(t){
    return /^```/.test(t)||/^#{1,4}\s/.test(t)||/^>/.test(t)||/^[-*+]\s+/.test(t)||
           /^\d+[.)]\s+/.test(t)||/^(-{3,}|\*{3,}|_{3,})$/.test(t)||/^\|.*\|$/.test(t);
  }
  /* ---- 离线语法高亮 (零依赖, 正则分词; 覆盖常见语言) ---- */
  var KEYWORDS={
    _default:{},
    python:{'def':'1','class':'1','return':'1','if':'1','elif':'1','else':'1','for':'1','while':'1','in':'1',
      'import':'1','from':'1','as':'1','with':'1','try':'1','except':'1','finally':'1','raise':'1','yield':'1',
      'lambda':'1','and':'1','or':'1','not':'1','is':'1','None':'1','pass':'1','break':'1','continue':'1',
      'global':'1','nonlocal':'1','assert':'1','del':'1','async':'1','await':'1','self':'1'},
    js:{'function':'1','return':'1','if':'1','else':'1','for':'1','while':'1','var':'1','let':'1','const':'1',
      'new':'1','class':'1','extends':'1','import':'1','export':'1','from':'1','async':'1','await':'1','try':'1',
      'catch':'1','finally':'1','throw':'1','typeof':'1','instanceof':'1','of':'1','in':'1','this':'1','switch':'1',
      'case':'1','break':'1','continue':'1','default':'1','do':'1','void':'1','delete':'1','yield':'1'},
    ts:{'function':'1','return':'1','if':'1','else':'1','for':'1','while':'1','var':'1','let':'1','const':'1',
      'new':'1','class':'1','extends':'1','implements':'1','interface':'1','type':'1','enum':'1','import':'1',
      'export':'1','from':'1','async':'1','await':'1','try':'1','catch':'1','finally':'1','throw':'1','typeof':'1',
      'instanceof':'1','of':'1','in':'1','this':'1','public':'1','private':'1','readonly':'1','namespace':'1'},
    go:{'func':'1','return':'1','if':'1','else':'1','for':'1','range':'1','package':'1','import':'1','var':'1',
      'const':'1','type':'1','struct':'1','interface':'1','map':'1','go':'1','defer':'1','chan':'1','select':'1',
      'switch':'1','case':'1','default':'1','break':'1','continue':'1','go':'1','func':'1'},
    rust:{'fn':'1','let':'1','mut':'1','if':'1','else':'1','for':'1','while':'1','loop':'1','match':'1','return':'1',
      'struct':'1','enum':'1','impl':'1','trait':'1','pub':'1','use':'1','mod':'1','const':'1','static':'1','self':'1',
      'Self':'1','ref':'1','move':'1','async':'1','await':'1','where':'1','as':'1'},
    sql:{'select':'1','from':'1','where':'1','insert':'1','update':'1','delete':'1','create':'1','table':'1',
      'drop':'1','alter':'1','join':'1','left':'1','right':'1','inner':'1','outer':'1','on':'1','group':'1','by':'1',
      'order':'1','limit':'1','values':'1','into':'1','set':'1','and':'1','or':'1','not':'1','null':'1','as':'1',
      'distinct':'1','count':'1','sum':'1','avg':'1'}
  };
  function normalizeLang(lang){
    lang=String(lang||'').toLowerCase();
    if(lang==='py'||lang==='python3')return 'python';
    if(lang==='js'||lang==='javascript'||lang==='jsx'||lang==='node'||lang==='mjs'||lang==='cjs')return 'js';
    if(lang==='ts'||lang==='typescript'||lang==='tsx')return 'ts';
    if(lang==='golang')return 'go';
    if(lang==='rs'||lang==='rust')return 'rust';
    if(lang==='sh'||lang==='bash'||lang==='shell'||lang==='zsh'||lang==='console'||lang==='cmd'||lang==='powershell')return 'bash';
    if(lang==='yml')return 'yaml';
    if(lang==='htm')return 'html';
    if(lang==='sql'||lang==='postgres'||lang==='mysql'||lang==='sqlite')return 'sql';
    if(lang==='json'||lang==='jsonc'||lang==='yaml'||lang==='toml'||lang==='ini'||lang==='xml'||lang==='html'
      ||lang==='css'||lang==='bash'||lang==='dockerfile'||lang==='makefile')return lang;
    return lang||'text';
  }
  function hlCode(code,lang){
    var fam=normalizeLang(lang);
    var kw=KEYWORDS[fam]||KEYWORDS._default;
    var re=/(\/\*[\s\S]*?\*\/|\/\/[^\n]*|#[^\n]*|--[^\n]*)|("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`)|(\b\d[\d_.]*\b)|([A-Za-z_$][\w$]*)|(\s+)|([^\s\w])/g;
    var out='',m;
    while((m=re.exec(code))){
      if(m[1]){out+='<span class="tk-c">'+esc(m[1])+'</span>';}
      else if(m[2]){out+='<span class="tk-s">'+esc(m[2])+'</span>';}
      else if(m[3]){out+='<span class="tk-n">'+esc(m[3])+'</span>';}
      else if(m[4]){
        var w=m[4];
        if(kw[w]){out+='<span class="tk-k">'+esc(w)+'</span>';}
        else if(/^(true|false|null|None|True|False|nil|undefined|NaN|NULL)$/.test(w)){out+='<span class="tk-b">'+esc(w)+'</span>';}
        else if(code[re.lastIndex]==='('){out+='<span class="tk-f">'+esc(w)+'</span>';}
        else{out+=esc(w);}
      }
      else if(m[5]){out+=m[5];}
      else{out+=esc(m[0]);}
    }
    return out;
  }

  function renderMd(text){
    var lines=String(text==null?'':text).split('\n');
    var out=[], i=0;
    while(i<lines.length){
      var raw=lines[i], t=raw.trim();
      /* 围栏代码块 */
      if(/^```/.test(t)){
        var lang=t.replace(/^```+/,'').trim();
        var buf=[]; i++;
        while(i<lines.length && !/^```/.test(lines[i].trim())){ buf.push(lines[i]); i++; }
        i++;
        var _code=buf.join('\n');
        out.push('<div class="code-block"><div class="code-head"><span class="code-lang">'
          +esc(lang||'text')+'</span><button class="code-copy" type="button">复制</button></div>'
          +'<pre'+(lang?' data-lang="'+esc(lang)+'"':'')+'><code>'+hlCode(_code,lang)+'</code></pre></div>');
        continue;
      }
      if(!t){ i++; continue; }
      var hm=t.match(/^(#{1,4})\s+(.*)$/);
      if(hm){ var lv=hm[1].length; out.push('<h'+lv+'>'+inline(hm[2])+'</h'+lv+'>'); i++; continue; }
      if(/^(-{3,}|\*{3,}|_{3,})$/.test(t)){ out.push('<hr>'); i++; continue; }
      /* 引用块: 合并连续 > 行 */
      if(/^>/.test(t)){
        var qb=[];
        while(i<lines.length && /^\s*>/.test(lines[i])){ qb.push(lines[i].replace(/^\s*>\s?/,'')); i++; }
        out.push('<blockquote>'+qb.map(inline).join('<br>')+'</blockquote>');
        continue;
      }
      /* 无序列表: 合并连续项 */
      if(/^[-*+]\s+/.test(t)){
        var ul=[];
        while(i<lines.length && /^\s*[-*+]\s+/.test(lines[i])){ ul.push(lines[i].replace(/^\s*[-*+]\s+/,'')); i++; }
        out.push('<ul>'+ul.map(function(x){return '<li>'+inline(x)+'</li>';}).join('')+'</ul>');
        continue;
      }
      /* 有序列表: 合并连续项 */
      if(/^\d+[.)]\s+/.test(t)){
        var ol=[];
        while(i<lines.length && /^\s*\d+[.)]\s+/.test(lines[i])){ ol.push(lines[i].replace(/^\s*\d+[.)]\s+/,'')); i++; }
        out.push('<ol>'+ol.map(function(x){return '<li>'+inline(x)+'</li>';}).join('')+'</ol>');
        continue;
      }
      /* 表格: 表头行 + |---|---| 分隔行, 之后连续 | 行都是数据 */
      if(/^\|.*\|$/.test(t) && i+1<lines.length && /^\|[\s:|-]+\|$/.test(lines[i+1].trim())){
        var cells=function(row){return row.replace(/^\||\|$/g,'').split('|').map(function(x){return x.trim();});};
        var head=cells(t); i+=2; var rows=[];
        while(i<lines.length && /^\|.*\|$/.test(lines[i].trim())){ rows.push(cells(lines[i].trim())); i++; }
        out.push('<table><thead><tr>'
          +head.map(function(x){return '<th>'+inline(x)+'</th>';}).join('')
          +'</tr></thead><tbody>'
          +rows.map(function(r){return '<tr>'+r.map(function(x){return '<td>'+inline(x)+'</td>';}).join('')+'</tr>';}).join('')
          +'</tbody></table>');
        continue;
      }
      /* 段落: 合并连续普通行 (软换行按空格拼) */
      var para=[t]; i++;
      while(i<lines.length){
        var nt=lines[i].trim();
        if(!nt||isBlockStart(nt))break;
        para.push(nt); i++;
      }
      out.push('<p>'+inline(para.join(' '))+'</p>');
    }
    return out.join('\n');
  }

  /* ---- 消息流 ---- */
  function msgEl(role){
    /* 兜底: 只要产生了消息, 欢迎屏就不该再显示 (否则粒子 canvas 会叠在对话上)。
       集中在此处保证任何新增的渲染路径都不会漏掉隐藏。 */
    if(welcomeEl.style.display!=='none')hideWelcome();
    var m=document.createElement('div');m.className='msg '+role;
    var meta=document.createElement('div');meta.className='meta';
    var who=document.createElement('span');who.className='who';who.textContent=role==='user'?'你':'TUAN';
    var tm=document.createElement('span');tm.className='tm';tm.textContent=nowStr();
    meta.appendChild(who);meta.appendChild(tm);
    var body=document.createElement('div');body.className=role==='user'?'bubble':'bubble flow';
    m.appendChild(meta);m.appendChild(body);
    msgsEl.appendChild(m);
    return {el:m,body:body};
  }
  function appendText(body,text){
    var d=document.createElement('div');d.className='md';d.innerHTML=renderMd(text);
    body.appendChild(d);return d;
  }
  function appendTool(body,name,args){
    var t=document.createElement('div');t.className='tool';
    t.innerHTML='<div class="tool-head"><span class="caret">▸</span><span class="tname"></span></div><div class="tool-body"></div>';
    t.querySelector('.tname').textContent=name;
    var tb=t.querySelector('.tool-body');
    var a=document.createElement('div');a.className='lbl';a.textContent='参数';
    var ap=document.createElement('pre');ap.textContent=args||'';
    var rl=document.createElement('div');rl.className='lbl';rl.textContent='结果';
    var rp=document.createElement('pre');rp.className='tool-result';rp.textContent='…';
    tb.appendChild(a);tb.appendChild(ap);tb.appendChild(rl);tb.appendChild(rp);
    t.querySelector('.tool-head').addEventListener('click',function(){t.classList.toggle('open');});
    body.appendChild(t);
    return {setResult:function(out){rp.textContent=out||'(无输出)';},el:t};
  }
  function appendReason(body,text){
    var r=document.createElement('div');r.className='reason';
    r.innerHTML='<div class="reason-head"><span class="caret">▸</span><span class="dot"></span><span>'+esc(tr('web.thinking_process','思考过程'))+'</span><span class="reason-len"></span></div><div class="reason-body"></div>';
    var t=text||'';
    r.querySelector('.reason-body').textContent=t;
    r.querySelector('.reason-len').textContent=t.length>999?(Math.round(t.length/1000)+'k 字'):(t.length+' 字');
    r.querySelector('.reason-head').addEventListener('click',function(){r.classList.toggle('open');});
    body.appendChild(r);
    return r;
  }
  function renderParts(body,parts){
    (parts||[]).forEach(function(p){
      if(!p)return;
      if(p.type==='tool'){appendTool(body,p.name,p.args).setResult(p.out);}
      else if(p.type==='reason'){appendReason(body,p.text);}
      else{appendText(body,p.text);}
    });
  }
  function cleanUserText(content){
    return String(content||'').replace(/\n?\[附件: [^\]]+\]/g,'').replace(/\n?\[图片: [^\]]+\]/g,'').trim();
  }
  function appendUserImages(body){
    if(!window._sessionImages||!window._sessionImages.length)return;
    var grid=document.createElement('div');grid.className='img-grid';
    window._sessionImages.forEach(function(src){
      var img=document.createElement('img');img.src=src;img.alt='uploaded';
      img.addEventListener('click',function(){openLightbox(src);});
      grid.appendChild(img);
    });
    body.appendChild(grid);
    window._sessionImages=[];
  }
  function addMsg(role,content,tools,parts,idx){
    var m=msgEl(role);
    if(role==='assistant'){
      if(parts&&parts.length){renderParts(m.body,parts);}
      else{
        if(tools&&tools.length){tools.forEach(function(tc){appendTool(m.body,tc.name,tc.args).setResult(tc.out);});}
        appendText(m.body,content);
      }
    }else{
      m.body.textContent=cleanUserText(content);
      appendUserImages(m.body);
      /* 已发送消息可编辑: 从该条**之前**分叉出新分支, 文本回填输入框改完重发 ——
         原会话完整保留 (与"会话分支"同一机制, 不做破坏性修改)。 */
      if(typeof idx==='number'&&role==='user'){
        var eb=document.createElement('span');eb.className='edit-btn';eb.textContent='✎';
        eb.title='编辑并重新发送 (从此处分叉, 原会话保留)';
        eb.addEventListener('click',function(){editMessage(idx,content);});
        m.el.querySelector('.meta').appendChild(eb);
      }
    }
    return m.body;
  }
  function editMessage(idx,content){
    var text=cleanUserText(content);
    if(!current){inp.value=text;inp.focus();autoGrow();return;}
    fetch('/api/sessions/fork',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({session:current,upto:idx-1})})
    .then(function(r){return r.json();}).then(function(j){
      if(j.ok){current=j.id;loadSessions();loadHistory();}
      inp.value=text;inp.focus();autoGrow();
    }).catch(function(){inp.value=text;inp.focus();autoGrow();});
  }
  function renderHistory(msgs){
    clearMessages();
    if(!msgs||!msgs.length){showWelcome();return;}
    /* 有历史 → 必须显式隐藏欢迎屏。
       clearMessages() 按设计**保留** #welcome (它是 #msgs 的子节点), 若不在此隐藏,
       重开有历史的会话时粒子 canvas 会继续占位并叠在对话上方 (观感"一坨大的")。
       此前 msgsEl.innerHTML='' 会把 welcome 一起删掉, 所以掩盖了这个缺口。 */
    hideWelcome();
    (msgs||[]).forEach(function(m,i){addMsg(m.role,m.content,m.tools,m.parts,i);});
    scrollBottom();
  }
  function scrollBottom(){msgsEl.scrollTop=msgsEl.scrollHeight;}

  /* ---- 会话列表 ---- */
  function loadSessions(){
    fetch('/api/sessions').then(function(r){return r.json();}).then(function(j){
      allSessions=j.sessions||[];
      /* T-6.2: 成功拉取后缓存会话列表, 供离线时展示 */
      try{localStorage.setItem('tuan-web.sessions-cache',JSON.stringify(allSessions));}catch(e){}
      renderSessions();
    }).catch(function(){
      /* T-6.2: 离线 → 渲染上次缓存的会话列表 */
      try{var c=localStorage.getItem('tuan-web.sessions-cache');
        if(c){allSessions=JSON.parse(c);renderSessions();}}catch(e){}
    });
  }
  function renderSessions(){
      var filtered=filterSessions(searchBox.value.trim());
      sessionsEl.innerHTML='';
      filtered.forEach(function(s){
        var d=document.createElement('div');d.className='sess'+(s.id===current?' active':'');
        d.dataset.sid=s.id; /* T-6.1: 触控手势按 id 定位会话 */
        var t=document.createElement('span');t.className='t';
        t.textContent=(s.forked_from?'⑂ ':'')+s.title;
        if(s.forked_from){t.title='分支自 '+(allSessions.find(function(x){return x.id===s.forked_from;})||{}).title||s.forked_from;}
        var sh=document.createElement('span');sh.className='del';sh.textContent='⇪';sh.title='分享 (生成只读快照页)';
        var f=document.createElement('span');f.className='del';f.textContent='⑂';f.title='从此会话分叉 (fork)';
        var x=document.createElement('span');x.className='del';x.textContent='✕';x.title='删除会话';
        d.appendChild(t);d.appendChild(sh);d.appendChild(f);d.appendChild(x);
        d.addEventListener('click',function(ev){ if(ev.target===x||ev.target===f||ev.target===sh) return; current=s.id;loadHistory();loadSessions(); });
        sh.addEventListener('click',function(ev){ ev.stopPropagation(); window.open('/api/share?session='+encodeURIComponent(s.id),'_blank'); });
        f.addEventListener('click',function(ev){ ev.stopPropagation(); forkSession(s.id); });
        x.addEventListener('click',function(ev){ ev.stopPropagation();
          if(!confirm('删除该会话? 此操作不可恢复。'))return; /* 删除二次确认语义 */
          fetch('/api/sessions?session='+encodeURIComponent(s.id),{method:'DELETE'}).then(function(r){return r.json();}).then(function(j){
            if(j.ok){ if(current===s.id){current=null;clearMessages();showWelcome();} loadSessions(); }
          });
        });
        sessionsEl.appendChild(d);
      });
  }
  function filterSessions(q){
    if(!q){return allSessions;}
    q=q.toLowerCase();
    return allSessions.filter(function(s){return String(s.title||'').toLowerCase().indexOf(q)!==-1;});
  }
  searchBox.addEventListener('input',function(){loadSessions();});

  function loadHistory(){
    if(!current){clearMessages();showWelcome();return;}
    fetch('/api/history?session='+encodeURIComponent(current)).then(function(r){return r.json();}).then(function(j){
      if(j.ok){
        /* T-6.2: 缓存当前会话历史, 离线时可回看 */
        try{localStorage.setItem('tuan-web.history-'+current,JSON.stringify(j.messages||[]));}catch(e){}
        renderHistory(j.messages);
      }
    }).catch(function(){
      /* T-6.2: 离线 → 渲染缓存的历史 */
      try{var c=localStorage.getItem('tuan-web.history-'+current);
        if(c){renderHistory(JSON.parse(c));}}catch(e){}
    });
  }

  function fmtPct(v){ return v==null?'-':(Math.round(Number(v)*100)+'%'); }
  function fmtNum(v){ return v==null?'-':v; }
  /* ---- i18n: 语言包由 /api/info 下发 (与 CLI 共用同一份 locale, 10 语言) ---- */
  var T={};
  function tr(k,fb){return T[k]||fb||k;}
  function applyI18n(){
    Array.prototype.forEach.call(document.querySelectorAll('[data-i18n]'),function(el){
      var v=T[el.dataset.i18n];if(v)el.textContent=v;
    });
    Array.prototype.forEach.call(document.querySelectorAll('[data-i18n-ph]'),function(el){
      var v=T[el.getAttribute('data-i18n-ph')];if(v)el.placeholder=v;
    });
  }
  function loadInfo(){
    fetch('/api/info').then(function(r){return r.json();}).then(function(j){
      T=j.i18n||{};applyI18n();
      modelLabel=(j.model||'?').split('/').slice(-1)[0]||j.model||'';
      /* 模式 chip 与模型 chip 的可见性: 数据来自 /api/info 的 mode / model 字段。
         同时点亮推理投入 (effort) 与 git 分支两个只读状态 chip —— 此前这两个
         chip 元素缺失且 loadInfo 未调用对应更新函数, 功能是死的 (静默 no-op)。 */
      updateModeChip(j.mode);
      updateModelChip(j);
      updateEffortChip(j.effort);
      updateGitChip(j.git);
      document.getElementById('ws-name').textContent=j.workspace||'';
      document.getElementById('sidefoot').textContent='TUAN Tuan-CLI · '+(j.workspace||'');
      /* 工作区信任: 首次打开未知目录时弹确认 (对标 TUI prompt_trust) */
      if(j.trust && j.trust.needs_confirmation){ showTrust(j.trust); }
      /* 注: 侧栏原有一张"安全基准"静态卡片, 已移除 —— 未跑过 bench 时它只会显示
         一排破折号 (对抗拦截 - · 绕过 - · PS 5k 正确率 -), 既不简洁也不明了。
         安全信息统一收在右侧「安全」面板 (基准 + 闸门 + 近期拦截)。 */
    }).catch(function(){});
  }

  /* ---- 模式 / 推理投入 chip (可点击切换) ---- */
  var MODE_LABEL={chat:'chat',sync:'sync',auto:'auto',yolo:'yolo'};
  var MODE_ORDER=['chat','sync','auto','yolo'];
  var MODE_ALIAS={standard:'sync',plan:'chat',gantong:'auto',lingma:'auto',collaboration:'sync'};
  var EFFORT_ORDER=['low','medium','high'];
  function resolveModeId(m){return MODE_ALIAS[m]||m;}
  /* 模式图标: 14x14 线性 SVG, 用 currentColor 继承 chip 的文字色, 不写死颜色 */
  var MODE_ICON={
    chat:'<path d="M2.5 3.5h11v7.5H6.5l-4 3V3.5z" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/>',
    sync:'<circle cx="5.5" cy="5.5" r="2" fill="none" stroke="currentColor" stroke-width="1.4"/><circle cx="11" cy="6" r="1.6" fill="none" stroke="currentColor" stroke-width="1.4"/><path d="M2 12.5c.4-2 1.7-3 3.5-3s3.1 1 3.5 3" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/><path d="M9.5 12.5c.3-1.5 1.3-2.3 2.5-2.3s2.2.8 2.5 2.3" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/>',
    auto:'<path d="M6 4.5L2.5 8 6 11.5M10 4.5L13.5 8 10 11.5" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>',
    yolo:'<circle cx="8" cy="8" r="5.5" fill="none" stroke="currentColor" stroke-width="1.4"/><path d="M2.5 8h11M8 2.5c1.7 1.7 1.7 9.3 0 11M8 2.5c-1.7 1.7-1.7 9.3 0 11" fill="none" stroke="currentColor" stroke-width="1.1"/>'
  };
  /* 模式一句话说明 (无 emoji), 显示在切换行右侧 */
  var MODE_HINT={
    chat:'纯对话，不执行工具',
    sync:'读写文档表格，办公协作',
    auto:'通用自动模式（代码+创意）',
    yolo:'高权限，敏感操作会先确认'
  };
  function updateModeChip(mode){
    var id=resolveModeId(mode||'chat');
    if(MODE_ORDER.indexOf(id)<0)id='chat';
    var hintEl=document.getElementById('mode-hint');
    if(hintEl)hintEl.textContent=MODE_HINT[id]||'';
    /* 四色分段按键: 每个模式一个彩色按键, 当前项实底高亮。
       点其它按键直选, 点当前按键循环到下一个 (保留循环习惯)。 */
    var keys=document.querySelectorAll('#mode-cycle .mode-key');
    for(var i=0;i<keys.length;i++){
      var key=keys[i], mid=key.dataset.mode;
      var lbl=MODE_LABEL[mid]||mid, icon=MODE_ICON[mid]||MODE_ICON.chat;
      if(!key._populated){
        key._populated=1;
        key.innerHTML='<svg class="mi" viewBox="0 0 16 16" width="14" height="14" aria-hidden="true">'+icon+'</svg>'
          +'<span class="mk-label">'+esc(lbl)+'</span>';
      }
      var active=mid===id;
      key.classList.toggle('active',active);
      key.setAttribute('aria-pressed',active?'true':'false');
      /* 四个按键语义明确: 点哪个就是哪个, 不再「点当前却跳到下一个」 */
      key.title=(active?'当前模式: ':'切换到 ')+lbl+' · '+(MODE_HINT[mid]||'');
      key._mode=mid;
    }
    var wrap=document.getElementById('mode-cycle');
    if(wrap)wrap.dataset.mode=id;   /* 供外部 / 视口回归读取当前模式 */
    window._curMode=id;
  }
  /* 模型 chip: 从 j.model (字符串 "provider/model") 或 j.model_info / j.model.model 取 model 段,
     取不到显示 ?; 点击打开设置面板并定位到"模型与供应商" */
  function updateModelChip(j){
    var el=document.getElementById('model-chip');if(!el||!j)return;
    var m='';
    if(typeof j.model==='string'){m=j.model.split('/').slice(-1)[0]||j.model;}
    else if(j.model&&typeof j.model==='object'){m=j.model.model||'';}
    if(!m&&j.model_info){m=(typeof j.model_info==='string'?j.model_info.split('/').slice(-1)[0]:(j.model_info.model||''));}
    el.innerHTML='<span class="ml">'+esc(m||'?')+'</span>';
    el.title='当前模型: '+(m||'未配置')+' · 点击切换';
    /* 只绑一次点击, 避免 loadInfo 多次刷新后重复监听 */
    if(!el._wired){el._wired=1;el.addEventListener('click',function(){
      openSettings();SET.cat='模型与供应商';renderSettingsNav();renderSettings();
    });}
  }
  function updateEffortChip(effort){
    var el=document.getElementById('t-effort');if(!el)return;
    el.innerHTML='<b>effort</b> '+esc(effort||'high');
    el._effort=effort||'high';
  }
  /* 切到指定模式 (斜杠命令 / 设置面板也走这里)
     P2: 快速连点多个彩色按键时, 真实网络下响应可能乱序 —— 第 1 个请求
     比第 2 个晚回来, 就会把 UI 打回旧模式。给每次请求编序号, 只应用
     最后一次; 同时给目标键一个 pending 态, 失败不再静默吞掉。 */
  var _modeSeq=0;
  function setMode(mode){
    var seq=++_modeSeq;
    var wrap=document.getElementById('mode-cycle');
    var key=wrap&&wrap.querySelector('.mode-key[data-mode="'+mode+'"]');
    if(wrap)wrap.setAttribute('aria-busy','true');
    if(key)key.classList.add('pending');
    function cleanup(){
      if(seq!==_modeSeq)return;   /* 旧请求的收尾不许抢最后一次的状态 */
      if(wrap)wrap.removeAttribute('aria-busy');
      Array.prototype.forEach.call(document.querySelectorAll('#mode-cycle .mode-key.pending'),
        function(k){k.classList.remove('pending');});
    }
    function fail(msg){
      if(seq!==_modeSeq)return;
      var hint=document.getElementById('mode-hint');
      if(hint){hint.textContent=msg;setTimeout(function(){
        if(seq===_modeSeq){var cur=window._curMode||'chat';hint.textContent=MODE_HINT[cur]||'';}
      },2400);}
    }
    fetch('/api/mode',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({mode:mode})}).then(function(r){return r.json();}).then(function(j){
      if(seq!==_modeSeq)return;
      if(j.ok){updateModeChip(j.mode);}
      else{fail('模式切换失败，仍为 '+(window._curMode||'chat'));}
    }).catch(function(){fail('模式切换失败（网络），仍为 '+(window._curMode||'chat'));})
    .then(cleanup,cleanup);
  }
  /* 四色按键 (只绑一次): 点哪个就切到哪个, 点当前项幂等不发请求。
     一个容器内 4 个彩色按键, 单行不换行, 不回到旧版换行两排的乱布局。 */
  (function wireModeKeys(){
    var keys=document.querySelectorAll('#mode-cycle .mode-key');
    for(var i=0;i<keys.length;i++){
      (function(key){
        if(key._wired)return;key._wired=1;
        key.addEventListener('click',function(){
          var m=key.dataset.mode;
          if(m===(window._curMode||'chat'))return;  /* 已经是它, 不瞎跳 */
          setMode(m);
        });
      })(keys[i]);
    }
  })();

  /* ---- git 分支 chip ---- */
  function updateGitChip(git){
    var el=document.getElementById('git-chip');if(!el)return;
    if(git && git.repo && git.branch){
      el.innerHTML='<b>⑂</b> '+esc(git.branch)+(git.dirty?' <span style="opacity:.8">[±]</span>':'');
      el.className='chip'+(git.dirty?' dirty':'');
      el.title='git 分支: '+git.branch+(git.dirty?' (有未提交改动)':' (干净)');
    }else{
      el.innerHTML='';
      el.className='chip';
      el.title='非 git 仓库';
    }
  }

  /* ---- Markdown 导出 ---- */
  function exportMarkdown(){
    if(!current||!allSessions.length){return;}
    var sess=allSessions.find(function(s){return s.id===current;});
    var title=sess?sess.title:'未命名会话';
    fetch('/api/history?session='+encodeURIComponent(current))
      .then(function(r){return r.json();})
      .then(function(j){
        if(!j.ok)return;
        var md='# '+title+'\n\n';
        md+='> 导出时间: '+new Date().toLocaleString()+'\n> 模型: '+modelLabel+'\n\n';
        md+='---\n\n';
        (j.messages||[]).forEach(function(m){
          if(m.role==='user'){
            md+='## 你\n\n'+cleanUserText(m.content)+'\n\n';
          }else{
            md+='## TUAN\n\n';
            if(m.parts&&m.parts.length){
              m.parts.forEach(function(p){
                if(p.type==='tool'){md+='> 工具 `'+p.name+'`\n>\n> 参数: `'+(p.args||'').replace(/\n/g,' ')+'`\n>\n> 结果: '+(p.out||'(无输出)').replace(/\n/g,'\n> ')+'\n\n';}
                else if(p.type==='reason'){md+='<details><summary>思考过程</summary>\n\n'+(p.text||'')+'\n\n</details>\n\n';}
                else if(p.type==='text'){md+=p.text+'\n\n';}
              });
            }else{md+=(m.content||'')+'\n\n';}
          }
        });
        var blob=new Blob([md],{type:'text/markdown;charset=utf-8'});
        var a=document.createElement('a');
        a.href=URL.createObjectURL(blob);
        a.download=title.replace(/[\\/:*?"<>|]/g,'_')+'.md';
        a.click();
        URL.revokeObjectURL(a.href);
      });
  }
  document.getElementById('btn-export').addEventListener('click',exportMarkdown);

  /* ---- 发送 / SSE 流式 ---- */
  function setRunning(v){
    running=v;send.disabled=v;stopBtn.style.display=v?'block':'none';
    /* 同步 body 标记, 供 CSS 兜底关停光标闪烁 (见 .streaming-off 规则) */
    if(document.body)document.body.classList.toggle('streaming-off',!v);
  }
  function sendMsg(){
    var msg=inp.value.trim();if(!msg||running)return;
    /* ! 前缀 = 直接执行 shell (经安全引擎, 高危先弹审批) */
    if(msg.charAt(0)==='!'){
      inp.value='';autoGrow();
      var cmd=msg.slice(1).trim();
      if(cmd)runShell(cmd,false);
      return;
    }
    /* 斜杠命令: 已知命令在 Web 端本地处理 (/clear 在此分支里走既有逻辑) */
    if(msg.charAt(0)==='/'){
      if(handleSlash(msg)){ inp.value='';autoGrow();return; }
      /* handleSlash 仅对 /clear 返回 false, 其余已知命令已 return; 这里继续处理 /clear */
    }
    if(msg==='/clear'){
      if(current){ fetch('/api/sessions/clear',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({session:current})}).catch(function(){}); }
      clearMessages();showWelcome();inp.value='';return;
    }
    var fileMsg=msg, imgDataUrls=[];
    if(pendingFiles.length>0){
      var names=[];
      pendingFiles.forEach(function(pf){
        names.push(pf.file.name);
        if(pf.dataUrl){imgDataUrls.push(pf.dataUrl);}
      });
      fileMsg=msg+'\n\n[附件: '+names.join(', ')+']';
    }
    window._sessionImages=imgDataUrls;
    hideWelcome();
    addMsg('user',fileMsg,[],null);
    inp.value='';autoGrow();pendingFiles=[];renderFileTags();
    setRunning(true);

    var am=msgEl('assistant');
    var flow=am.body;
    var cursor=document.createElement('span');cursor.className='stream-cursor';
    var curSeg=null, curText='', lastTool=null;
    /* 思考过程 (reasoning) 实时累积: 模型每个 reasoning delta 都新建一个折叠块
       会堆出几百个碎片块 (观感即"思考过程不可见")。改为与正文文本一样累积 ——
       一个流式块随 delta 生长, 正文/工具到来时自动折叠, 头部留字数。 */
    var curReasonText='', curReasonEl=null, curReasonBody=null, curReasonLen=null;
    var reasonUserToggled=false, reasonQueued=false, reasonRaf=0;
    var gotAny=false;   /* 本轮是否已收到任何内容 (区分"输出中断"与"空回复") */
    function ensureReasonBlock(){
      if(curReasonEl){ if(!finished){flow.appendChild(cursor);} return curReasonEl; }
      /* 新思考阶段开始: 正文分段复位, 保证后续正文渲染在思考块**之后**
         (服务端 parts 顺序: reason → text → tool → reason → text ...)。 */
      curSeg=null; curText='';
      curReasonText=''; reasonUserToggled=false;
      var r=document.createElement('div');r.className='reason streaming';
      r.innerHTML='<div class="reason-head"><span class="caret">▸</span><span class="dot"></span>'
        +'<span>'+esc(tr('web.thinking_process','思考过程'))+'</span><span class="reason-len"></span></div>'
        +'<div class="reason-body"></div>';
      curReasonBody=r.querySelector('.reason-body');
      curReasonLen=r.querySelector('.reason-len');
      r.querySelector('.reason-head').addEventListener('click',function(){
        reasonUserToggled=true; r.classList.toggle('open');
      });
      r.classList.add('open');   /* 流式中默认展开, 让思考过程可见 */
      flow.appendChild(r);
      curReasonEl=r;
      if(!finished){flow.appendChild(cursor);}
      return r;
    }
    function reasonSchedule(){
      if(reasonQueued||finished)return;
      reasonQueued=true;
      reasonRaf=requestAnimationFrame(function(){
        reasonQueued=false;
        if(finished||!curReasonBody)return;
        curReasonBody.textContent=curReasonText;
        if(curReasonLen){
          curReasonLen.textContent=curReasonText.length>999
            ?(Math.round(curReasonText.length/1000)+'k 字'):(curReasonText.length+' 字');
        }
        flow.appendChild(cursor);scrollBottom();
      });
    }
    function closeReasonBlock(){
      if(reasonRaf){cancelAnimationFrame(reasonRaf);reasonRaf=0;}
      reasonQueued=false;
      var r=curReasonEl;
      curReasonEl=null; curReasonBody=null; curReasonLen=null;
      if(!r)return;
      if(curReasonBody)curReasonBody.textContent=curReasonText;
      r.classList.remove('streaming');   /* 去掉脉冲点/高亮, 变为普通折叠块 */
      if(curReasonLen){
        curReasonLen.textContent=curReasonText.length>999
          ?(Math.round(curReasonText.length/1000)+'k 字'):(curReasonText.length+' 字');
      }
      if(!reasonUserToggled)r.classList.remove('open');  /* 用户没手动展开过 → 自动折叠 */
    }
    /* 思考状态 pill: 从发送到首个增量 (reason/delta/tool) 之间显示"思考中 + 秒数" */
    var thinkPill=document.getElementById('think-pill'),
        thinkTime=document.getElementById('think-time'),
        thinkTimer=0, thinkStart=0;
    function startThinkPill(){
      if(!thinkPill)return;
      thinkStart=Date.now(); thinkPill.classList.add('on');
      if(thinkTimer)clearInterval(thinkTimer);
      thinkTimer=setInterval(function(){
        var s=(Date.now()-thinkStart)/1000;
        if(thinkTime)thinkTime.textContent=s<60?(s.toFixed(1)+'s'):(Math.floor(s/60)+'m '+(s%60).toFixed(0)+'s');
      },100);
    }
    function stopThinkPill(){
      if(thinkTimer){clearInterval(thinkTimer);thinkTimer=0;}
      if(thinkPill)thinkPill.classList.remove('on');
    }
    /* 流式渲染节流: 每个 token 都重渲染整段是 O(n²) —— 回复到 2000 字时累计解析
       量达百万字符级, 越流越卡。改为「一帧最多渲染一次」(rAF 合并), 视觉无差别。
       ⚠ 竞态修复: 早先 rAF 回调不保存句柄、finish() 也只置 renderQueued=false 而
       不取消已排队的帧, 于是「最后一个 delta 排的帧」会在 finish() 移除 cursor
       之后才执行, 把 cursor 又 appendChild 回 DOM —— 表现为输出结束后蓝色方块
       残留且持续闪烁(它靠 CSS animation infinite, 只要在 DOM 里就永远闪)。
       现在: 保存 rafId 供 finish() 取消, 并用 finished 标志兜住任何已在途的帧。 */
    var renderQueued=false, rafId=0, finished=false;
    function scheduleRender(){
      if(renderQueued||finished)return;
      renderQueued=true;
      rafId=requestAnimationFrame(function(){
        renderQueued=false;
        if(finished)return;
        if(curSeg)curSeg.innerHTML=renderMd(curText);
        flow.appendChild(cursor);scrollBottom();
      });
    }
    function flushRender(){
      if(renderQueued&&curSeg&&!finished){curSeg.innerHTML=renderMd(curText);}
      renderQueued=false;
    }
    flow.appendChild(cursor);
    scrollBottom();
    /* 首增量前的"思考中"指示: 推理模型静默期可达分钟级, 没有它用户会判死 */
    startThinkPill();

    abortCtrl=new AbortController();
    var sid=current||'';
    fetch('/api/chat',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({session:sid,message:fileMsg}),signal:abortCtrl.signal})
    .then(function(resp){
      if(!resp.ok||!resp.body){throw new Error('HTTP '+resp.status);}
      var reader=resp.body.getReader();
      var dec=new TextDecoder();var buf='';
      function pump(){
        return reader.read().then(function(r){
          if(r.done){finish();return;}
          buf+=dec.decode(r.value,{stream:true});
          var idx;
          while((idx=buf.indexOf('\n\n'))>=0){
            var chunk=buf.slice(0,idx);buf=buf.slice(idx+2);
            handleSSE(chunk);
          }
          return pump();
        });
      }
      return pump();
    }).catch(function(e){
      if(e.name!=='AbortError'){appendText(flow,'[错误] '+e.message);}
      else if(gotAny){
        /* 用户点"停止": 半截输出要有明确标记, 否则被当成完整答案 */
        var note=document.createElement('div');note.className='md';
        note.innerHTML='<p style="color:var(--color-text-faint);font-size:var(--text-xs)">■ '
          +esc(tr('web.stopped','已停止'))+'</p>';
        flow.appendChild(note);
      }
      finish();
    });

    function handleSSE(chunk){
      var ev='',data='';
      chunk.split('\n').forEach(function(l){
        if(l.indexOf('event:')===0)ev=l.slice(6).trim();
        else if(l.indexOf('data:')===0)data=l.slice(5).trim();
      });
      if(!data)return;
      var j;try{j=JSON.parse(data);}catch(e){return;}
      if(ev==='session'){current=j.id;loadSessions();}
      else if(ev==='delta'){
        stopThinkPill();
        closeReasonBlock();
        gotAny=true;
        curText+=j;
        if(!curSeg){curSeg=appendText(flow,'');}
        scheduleRender();
      }
      else if(ev==='tool'){
        stopThinkPill();
        closeReasonBlock();
        gotAny=true;
        curSeg=null;curText='';
        lastTool=appendTool(flow,j.name,j.args);
        if(!finished){flow.appendChild(cursor);scrollBottom();}
      }
      else if(ev==='tool_result'){if(lastTool)lastTool.setResult(j.out);scrollBottom();}
      /* 服务端显式收尾(done): 正常路径由 reader.done 触发 finish(), 但若代理/
         中间层把连接保持住不关闭, 就会永远等不到 r.done —— 蓝色光标于是无限
         闪烁。收到 done 立即收口, 与 finish() 幂等。 */
      else if(ev==='done'){finish();}
      else if(ev==='reason'){
        /* 思考过程: 累积进同一个流式块 (见 ensureReasonBlock), 不逐 delta 新建 */
        stopThinkPill();
        gotAny=true;
        curReasonText+=(j&&j.text!=null?j.text:j);
        ensureReasonBlock();
        reasonSchedule();
      }
      else if(ev==='approval'){
        /* 危险工具需要确认: 弹审批窗, 把结果回填 /api/approve */
        showApproval({prompt:j.prompt,verdict:j.verdict},function(d){
          fetch('/api/approve',{method:'POST',headers:{'Content-Type':'application/json'},
            body:JSON.stringify({id:j.id,decision:d})}).catch(function(){});
        });
      }
      else if(ev==='ask'){
        /* Agent 提问: 弹 ask_user 窗口, 把答案回填 /api/ask */
        showAsk({id:j.id,question:j.question,options:j.options},function(answer){
          fetch('/api/ask',{method:'POST',headers:{'Content-Type':'application/json'},
            body:JSON.stringify({id:j.id,answer:answer})}).catch(function(){});
        });
      }
      else if(ev==='error'){
        /* 出错也要把流式光标收掉并复位发送状态 —— 此前只有 done 事件才收,
           Agent 被打断/出错时蓝色光标一直闪, 让人误以为任务还在跑。 */
        endStream();
        /* 已流出部分内容再出错 = 输出中断 (与"完全没响应"区分开):
           给出醒目标记, 不让用户把半截输出当成完整答案。 */
        if(gotAny){
          var note=document.createElement('div');note.className='md';
          note.innerHTML='<p style="color:var(--color-danger);font-size:var(--text-xs)">⚠ '
            +esc(tr('web.interrupted','输出中断'))+' — '+esc(j.message||j)+'</p>';
          flow.appendChild(note);
        }else{
          appendText(flow,'[错误] '+(j.message||j));
        }
        setRunning(false);
      }
    }
    /* 流式结束统一收口: 先置 finished 再取消在途 rAF 帧, 确保任何已排队的帧
       都不会再把 cursor 挂回 DOM(它是 CSS infinite 动画, 残留即永久闪烁)。 */
    function endStream(){
      finished=true;
      if(rafId){cancelAnimationFrame(rafId);rafId=0;}
      renderQueued=false;
      closeReasonBlock();
      stopThinkPill();
      if(cursor.parentNode)cursor.parentNode.removeChild(cursor);
    }
    function finish(){
      if(finished)return;   /* 幂等: done 事件与 reader.done 可能都触发 */
      endStream();
      setRunning(false);loadSessions();
    }
  }

  stopBtn.addEventListener('click',function(){if(abortCtrl){abortCtrl.abort();}fetch('/api/stop',{method:'POST'}).catch(function(){});});

  /* ---- 键盘快捷键 ---- */
  document.addEventListener('keydown',function(e){
    if(e.ctrlKey&&e.key==='e'){e.preventDefault();exportMarkdown();}
    if(e.ctrlKey&&e.key==='k'){e.preventDefault();searchBox.focus();searchBox.select();}
    if(e.ctrlKey&&e.key==='n'){e.preventDefault();current=null;clearMessages();showWelcome();loadSessions();inp.focus();}
    if(e.ctrlKey&&e.key==='b'){e.preventDefault();togglePanel();}
    if(e.ctrlKey&&e.key==='/'){e.preventDefault();openSlash('');inp.focus();}
    if(e.ctrlKey&&e.key===','){e.preventDefault();if(SET.open){closeSettings();}else{openSettings();}}
    if(e.key==='Escape'&&SET.open){closeSettings();}
  });

  send.addEventListener('click',sendMsg);
  inp.addEventListener('keydown',function(e){
    if(slashOpen){
      if(e.key==='ArrowDown'){e.preventDefault();moveSlash(1);return;}
      if(e.key==='ArrowUp'){e.preventDefault();moveSlash(-1);return;}
      if(e.key==='Enter'||e.key==='Tab'){e.preventDefault();pickSlash(slashSel);return;}
      if(e.key==='Escape'){e.preventDefault();closeSlash();return;}
    }
    if(mentionOpen){
      if(e.key==='ArrowDown'){e.preventDefault();moveMention(1);return;}
      if(e.key==='ArrowUp'){e.preventDefault();moveMention(-1);return;}
      if(e.key==='Enter'||e.key==='Tab'){e.preventDefault();pickMention(mentionSel);return;}
      if(e.key==='Escape'){e.preventDefault();closeMention();return;}
    }
    if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();sendMsg();}
  });
  inp.addEventListener('input',function(){autoGrow();updateMention();updateSlash();});
  inp.addEventListener('blur',function(){setTimeout(closeMention,150);});
  document.getElementById('newbtn').addEventListener('click',function(){current=null;clearMessages();showWelcome();loadSessions();});

  /* ================================================================
     右侧工作面板: 文件树 / Diff / 上下文与 token / MCP / 安全
     ================================================================ */
  var rpanel=document.getElementById('rpanel');
  var RP_BODY={files:'rp-files',diff:'rp-diff',ctx:'rp-ctx',mcp:'rp-mcp',plugins:'rp-plugins',sec:'rp-sec'};
  function fmtSize(n){
    if(n==null)return '';
    if(n<1024)return n+'B';
    if(n<1048576)return (n/1024).toFixed(1)+'K';
    return (n/1048576).toFixed(1)+'M';
  }
  function togglePanel(force){
    var open=(typeof force==='boolean')?force:!rpanel.classList.contains('open');
    rpanel.classList.toggle('open',open);
    document.body.classList.toggle('rp-open',open);
    if(open)loadTab(document.querySelector('.rp-tab.active').dataset.tab);
  }
  function loadTab(tab){
    if(tab==='files')loadFiles(currentDir);
    else if(tab==='diff')loadDiff();
    else if(tab==='ctx')loadCtx();
    else if(tab==='mcp')loadMcp();
    else if(tab==='plugins')loadPlugins();
    else if(tab==='sec')loadSec();
  }
  document.getElementById('btn-panel').addEventListener('click',function(){togglePanel();});
  Array.prototype.forEach.call(document.querySelectorAll('.rp-tab'),function(b){
    b.addEventListener('click',function(){
      Array.prototype.forEach.call(document.querySelectorAll('.rp-tab'),function(x){x.classList.remove('active');});
      b.classList.add('active');
      Object.keys(RP_BODY).forEach(function(k){
        document.getElementById(RP_BODY[k]).classList.toggle('hidden',k!==b.dataset.tab);
      });
      loadTab(b.dataset.tab);
    });
  });

  /* ---- 文件树 ---- */
  var currentDir='';
  function loadFiles(dir){
    currentDir=(dir==null)?currentDir:dir;
    var el=document.getElementById('rp-files');
    fetch('/api/files?path='+encodeURIComponent(currentDir)).then(function(r){return r.json();}).then(function(j){
      if(!j.ok){el.innerHTML='<div class="rp-empty">'+esc(j.error||'读取失败')+'</div>';return;}
      var h='<div class="rp-sec">'+(esc(j.path)||'工作区根目录')+'</div>';
      if(currentDir){
        h+='<div class="rp-row dir" data-nav="up"><span class="ico">↑</span><span class="nm">..</span></div>';
      }
      (j.entries||[]).forEach(function(e){
        h+='<div class="rp-row'+(e.dir?' dir':'')+'" data-path="'+esc(e.path)+'" data-dir="'+(e.dir?1:0)+'">'
          +'<span class="ico">'+(e.dir?'▸':'·')+'</span><span class="nm">'+esc(e.name)+'</span>'
          +'<span class="sz">'+(e.dir?'':fmtSize(e.size))+'</span></div>';
      });
      if(!(j.entries||[]).length)h+='<div class="rp-empty">'+esc(tr('web.empty_dir','(空目录)'))+'</div>';
      el.innerHTML=h;
      Array.prototype.forEach.call(el.querySelectorAll('.rp-row.dir'),function(row){
        row.addEventListener('click',function(){
          if(row.dataset.nav==='up'){var p=currentDir.split('/');p.pop();loadFiles(p.join('/'));}
          else loadFiles(row.dataset.path);
        });
      });
      Array.prototype.forEach.call(el.querySelectorAll('.rp-row:not(.dir)'),function(row){
        row.addEventListener('click',function(){insertMention('@'+row.dataset.path+' ');});
      });
    }).catch(function(){});
  }

  /* ---- Diff ---- */
  function loadDiff(){
    var el=document.getElementById('rp-diff');
    el.innerHTML='<div class="rp-empty">加载中…</div>';
    fetch('/api/diff').then(function(r){return r.json();}).then(function(j){
      var d=j.diff||'';
      el.innerHTML='<div class="rp-sec">git diff</div>'
        +(d?'<div class="rp-pre">'+esc(d)+'</div>':'<div class="rp-empty">工作区无改动</div>');
    }).catch(function(){el.innerHTML='<div class="rp-empty">读取失败</div>';});
  }

  /* ---- 上下文与 token 用量 ---- */
  function loadCtx(){
    var el=document.getElementById('rp-ctx');
    fetch('/api/context').then(function(r){return r.json();}).then(function(j){
      var w=j.window||128000, tot=j.total_est_tokens||0;
      var pct=Math.min(100,Math.round(tot/w*100));
      var h='<div class="rp-sec">总用量 (估算)</div>';
      h+='<div class="rp-bar'+(pct>80?' warn':'')+'"><i style="width:'+pct+'%"></i></div>';
      h+='<div class="rp-kv"><span>est. tokens</span><b>'+tot+'</b></div>';
      h+='<div class="rp-kv"><span>上下文窗口</span><b>'+w+'</b></div>';
      h+='<div class="rp-kv"><span>占比</span><b>'+pct+'%</b></div>';
      h+='<div class="rp-sec">按会话</div>';
      (j.sessions||[]).forEach(function(s){
        h+='<div class="rp-row"><span class="nm">'+esc(s.title||s.id)+'</span>'
          +'<span class="sz">'+s.messages+'条 · '+s.est_tokens+'t</span></div>';
      });
      if(!(j.sessions||[]).length)h+='<div class="rp-empty">暂无会话</div>';
      h+='<div class="rp-empty">token 为字符数估算 (~3 字符/token), 非精确分词。</div>';
      el.innerHTML=h;
    }).catch(function(){el.innerHTML='<div class="rp-empty">读取失败</div>';});
  }

  /* ---- MCP 状态 ---- */
  function loadMcp(){
    var el=document.getElementById('rp-mcp');
    fetch('/api/mcp').then(function(r){return r.json();}).then(function(j){
      var s=j.servers||[];
      if(!s.length){el.innerHTML='<div class="rp-empty">'+esc(tr('web.mcp_none','未接入 MCP server'))+'</div>';return;}
      var h='<div class="rp-sec">MCP servers ('+s.length+')</div>';
      s.forEach(function(x){
        h+='<div class="rp-row"><span class="ico" style="color:var(--color-success)">●</span>'
          +'<span class="nm">'+esc(x.name)+'</span><span class="sz">'+x.tool_count+' 工具</span></div>';
      });
      el.innerHTML=h;
    }).catch(function(){el.innerHTML='<div class="rp-empty">读取失败</div>';});
  }

  /* ---- 安全: 基准 + 四道闸门 + 近期拦截 (引擎真实信息, 非静态卡片) ---- */
  function loadSec(){
    var el=document.getElementById('rp-sec');
    fetch('/api/security').then(function(r){return r.json();}).then(function(j){
      var b=j.benchmark||{}, core=b.core||{}, ps=b.ps||{};
      var h='';
      if(j.available){
        h+='<div class="rp-sec">安全基准 (本地可复现)</div>';
        h+='<div class="rp-kv"><span>对抗拦截召回</span><b>'+fmtPct(core.adversarial_recall)+'</b></div>';
        h+='<div class="rp-kv"><span>绕过数</span><b>'+fmtNum(core.bypass_count)+'</b></div>';
        h+='<div class="rp-kv"><span>PS 5k 正确率</span><b>'+fmtPct(ps.accuracy)+'</b></div>';
        h+='<div class="rp-kv"><span>误杀率</span><b>'+fmtPct(core.fp_rate||core.false_positive_rate)+'</b></div>';
      }else{
        h+='<div class="rp-empty">未找到 bench/security-bench.json<br>(跑 tuan safe bench 生成)</div>';
      }
      h+='<div class="rp-sec">闸门 (每次工具调用前)</div>';
      (j.gates||[]).forEach(function(g,i){
        h+='<div class="gate"><span class="n">'+(i+1)+'</span><div><div class="t">'+esc(g.label)+'</div>'
          +'<div class="d">'+esc(g.desc)+'</div></div></div>';
      });
      var rc=j.recent||[];
      h+='<div class="rp-sec">近期拦截 ('+rc.length+')</div>';
      if(rc.length){
        rc.forEach(function(r){
          h+='<div class="blk"><div class="h">'+esc(r.tool)+'</div><div>'+esc(r.args)+'</div></div>';
        });
      }else{
        h+='<div class="rp-empty">本会话暂无拦截记录</div>';
      }
      el.innerHTML=h;
    }).catch(function(){el.innerHTML='<div class="rp-empty">读取失败</div>';});
  }

  /* ---- 插件 / 工具 热插拔 (不输命令, 面板直接开关) ---- */
  function loadPlugins(){
    var el=document.getElementById('rp-plugins');
    fetch('/api/plugins').then(function(r){return r.json();}).then(function(j){
      if(!j.ok){el.innerHTML='<div class="rp-empty">读取失败</div>';return;}
      var h='';
      (j.groups||[]).forEach(function(g){
        var items=g.items||[];
        if(!items.length)return;
        var on=items.filter(function(x){return x.enabled;}).length;
        h+='<div class="pl-group"><span>'+esc(g.title)+'</span><span>'+on+'/'+items.length+'</span></div>';
        items.forEach(function(x){
          h+='<div class="pl" title="'+esc(x.desc||'')+'">'
            +'<span class="nm">'+esc(x.name)+'</span>'
            +(x.tag?'<span class="tag">'+esc(x.tag)+'</span>':'')
            +'<button class="sw'+(x.enabled?' on':'')+'" data-kind="'+esc(g.kind)+'"'
            +' data-name="'+esc(x.name)+'"'+(x.locked?' disabled':'')
            +' aria-label="'+esc(x.name)+'"></button></div>';
        });
      });
      el.innerHTML=h||'<div class="rp-empty">无可用插件</div>';
      Array.prototype.forEach.call(el.querySelectorAll('.sw'),function(b){
        b.addEventListener('click',function(){
          var next=!b.classList.contains('on');
          b.disabled=true;
          fetch('/api/plugins/toggle',{method:'POST',headers:{'Content-Type':'application/json'},
            body:JSON.stringify({kind:b.dataset.kind,name:b.dataset.name,enabled:next})})
            .then(function(r){return r.json();})
            .then(function(res){
              if(!res.ok){b.disabled=false;appendLogLine('插件开关失败: '+(res.error||''));return;}
              loadPlugins();
            }).catch(function(){b.disabled=false;});
        });
      });
    }).catch(function(){el.innerHTML='<div class="rp-empty">读取失败</div>';});
  }
  function appendLogLine(msg){
    var d=document.createElement('div');d.className='rp-empty';d.textContent=msg;
    var el=document.getElementById('rp-plugins');if(el)el.appendChild(d);
  }

  /* ================================================================
     审批弹窗 (allow / deny) —— 把引擎的 risk/reasons/blast_radius/suggestions
     摊开给用户看, 而不是只弹一句"是否继续"
     ================================================================ */
  var pendingApproval=null;
  function showApproval(payload,onDecide){
    pendingApproval={onDecide:onDecide};
    var v=payload.verdict||{};
    document.getElementById('ap-cmd').textContent=payload.prompt||payload.command||'';
    var risk=v.risk||'unknown';
    document.getElementById('ap-risk').innerHTML=
      '<span class="risk '+esc(risk)+'">风险 '+esc(risk)+(v.score==null?'':' · score '+v.score)+'</span>';
    var rs=v.reasons||[];
    document.getElementById('ap-reasons').innerHTML=rs.length
      ?('<div class="lbl">'+esc(tr('web.reasons','判定原因'))+'</div><ul>'+rs.map(function(x){return '<li>'+esc(x)+'</li>';}).join('')+'</ul>'):'';
    var br=v.blast_radius||{}, bits=[];
    ['files','services','data'].forEach(function(k){
      var arr=br[k]||[];
      if(arr.length)bits.push('<b>'+esc(k)+'</b>: '+arr.slice(0,8).map(esc).join(', '));
    });
    document.getElementById('ap-blast').innerHTML=bits.length
      ?('<div class="lbl">'+esc(tr('web.blast','影响半径'))+'</div><div>'+bits.join('<br>')+'</div>'):'';
    var sg=v.suggestions||[];
    document.getElementById('ap-sugg').innerHTML=sg.length
      ?('<div class="lbl">'+esc(tr('web.suggestions','安全替代建议'))+'</div><ul>'+sg.map(function(x){return '<li>'+esc(x)+'</li>';}).join('')+'</ul>'):'';
    document.getElementById('approve').classList.add('open');
  }
  function closeApproval(decision){
    document.getElementById('approve').classList.remove('open');
    var p=pendingApproval;pendingApproval=null;
    if(p&&p.onDecide)p.onDecide(decision);
  }
  document.getElementById('ap-allow').addEventListener('click',function(){closeApproval('allow');});
  document.getElementById('ap-deny').addEventListener('click',function(){closeApproval('deny');});

  /* ================================================================
     Agent ask_user 弹窗 —— 模型提问 + 可点选项 + 自由作答输入框
     SSE 推 "ask" 事件 {id, question, options} → showAsk() 渲染
     用户提交 → POST /api/ask {id, answer} → 服务端 resolve_ask() 唤醒 agent
     ================================================================ */
  var pendingAsk=null;
  function showAsk(payload,onAnswer){
    pendingAsk={id:payload.id,onAnswer:onAnswer};
    document.getElementById('ask-q').textContent=payload.question||'';
    var opts=payload.options||[];
    var optsEl=document.getElementById('ask-opts');
    optsEl.innerHTML='';
    for(var i=0;i<opts.length;i++){
      (function(o){
        var b=document.createElement('button');
        b.type='button';b.textContent=o;
        b.addEventListener('click',function(){
          submitAsk(o);
        });
        optsEl.appendChild(b);
      })(opts[i]);
    }
    var inp=document.getElementById('ask-input');
    inp.value='';
    document.getElementById('ask').classList.add('open');
    inp.focus();
  }
  function submitAsk(answer){
    var p=pendingAsk;pendingAsk=null;
    document.getElementById('ask').classList.remove('open');
    if(p&&p.onAnswer)p.onAnswer(answer);
  }
  function closeAsk(){
    /* 跳过: 提交空串 → 服务端按"用户未回答"降级 */
    var p=pendingAsk;pendingAsk=null;
    document.getElementById('ask').classList.remove('open');
    if(p&&p.onAnswer)p.onAnswer('');
  }
  document.getElementById('ask-submit').addEventListener('click',function(){
    submitAsk(document.getElementById('ask-input').value.trim());
  });
  document.getElementById('ask-skip').addEventListener('click',function(){
    closeAsk();
  });
  document.getElementById('ask-input').addEventListener('keydown',function(e){
    if(e.key==='Enter'){e.preventDefault();submitAsk(this.value.trim());}
  });

  /* ================================================================
     ! 执行 shell (经安全引擎评估; 高危先弹审批)
     ================================================================ */
  function runShell(cmd,approved){
    hideWelcome();
    var am=msgEl('assistant');
    var pre=document.createElement('div');pre.className='md';
    pre.innerHTML=renderMd('**$ '+cmd+'**\n\n```\n'+tr('web.running','执行中…')+'\n```');
    am.body.appendChild(pre);
    setRunning(true);
    fetch('/api/shell',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({command:cmd,approved:!!approved})})
    .then(function(r){return r.json();}).then(function(j){
      setRunning(false);
      if(j.needs_approval){
        pre.innerHTML=renderMd('**$ '+cmd+'**\n\n> 该命令被安全引擎标记为高风险, 等待确认…');
        showApproval({prompt:cmd,verdict:j.verdict},function(d){
          if(d==='allow')runShell(cmd,true);
          else pre.innerHTML=renderMd('**$ '+cmd+'**\n\n> '+tr('web.denied','已拒绝执行。'));
        });
        return;
      }
      pre.innerHTML=renderMd('**$ '+cmd+'**\n\n```\n'+(j.output||'(无输出)')+'\n```\n\n> exit='+j.exit);
      scrollBottom();
    }).catch(function(e){
      setRunning(false);
      pre.innerHTML=renderMd('**$ '+cmd+'**\n\n> 执行失败: '+e.message);
    });
  }

  /* ================================================================
     @ 引用文件 (输入 @ 弹工作区文件下拉, ↑↓ 选, Enter/Tab 插入)
     ================================================================ */
  var mentionEl=document.getElementById('mention');
  var mentionItems=[],mentionSel=0,mentionOpen=false,mentionDir='',mentionBase='';
  function closeMention(){mentionOpen=false;mentionEl.classList.remove('open');mentionItems=[];}
  function insertMention(text){
    var pos=inp.selectionStart||inp.value.length;
    var before=inp.value.slice(0,pos), after=inp.value.slice(pos);
    var m=/(?:^|\s)@[^\s@]*$/.exec(before);
    if(m){before=before.slice(0,m.index+(m[0][0]===' '?1:0));}
    inp.value=before+text+after;
    inp.focus();
    inp.selectionStart=inp.selectionEnd=(before+text).length;
    closeMention();autoGrow();
  }
  function pickMention(i){
    var e=mentionItems[i];if(!e)return;
    insertMention('@'+e.path+(e.dir?'/':' '));
  }
  function updateMention(){
    var pos=inp.selectionStart||0;
    var m=/(?:^|\s)@([^\s@]*)$/.exec(inp.value.slice(0,pos));
    if(!m){closeMention();return;}
    var q=m[1],dir='',base=q;
    var slash=q.lastIndexOf('/');
    if(slash>=0){dir=q.slice(0,slash);base=q.slice(slash+1);}
    mentionDir=dir;mentionBase=base;
    fetch('/api/files?path='+encodeURIComponent(dir)).then(function(r){return r.json();}).then(function(j){
      if(!j.ok){closeMention();return;}
      var ql=base.toLowerCase();
      mentionItems=(j.entries||[]).filter(function(e){
        return !ql||e.name.toLowerCase().indexOf(ql)!==-1;
      }).slice(0,12);
      if(!mentionItems.length){closeMention();return;}
      mentionSel=0;mentionOpen=true;
      mentionEl.innerHTML=mentionItems.map(function(e,i){
        return '<div class="mi'+(i===0?' sel':'')+'" data-i="'+i+'">'+(e.dir?'▸ ':'· ')+esc(e.path)+'</div>';
      }).join('');
      mentionEl.classList.add('open');
      Array.prototype.forEach.call(mentionEl.querySelectorAll('.mi'),function(el){
        el.addEventListener('mousedown',function(ev){ev.preventDefault();pickMention(parseInt(el.dataset.i,10));});
      });
    }).catch(function(){closeMention();});
  }
  function moveMention(d){
    if(!mentionOpen||!mentionItems.length)return false;
    mentionSel=(mentionSel+d+mentionItems.length)%mentionItems.length;
    Array.prototype.forEach.call(mentionEl.querySelectorAll('.mi'),function(el,i){
      el.classList.toggle('sel',i===mentionSel);
    });
    return true;
  }

  /* ================================================================
     会话分支 (fork)
     ================================================================ */
  function forkSession(sid){
    fetch('/api/sessions/fork',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({session:sid})})
    .then(function(r){return r.json();}).then(function(j){
      if(j.ok){current=j.id;loadSessions();loadHistory();}
    }).catch(function(){});
  }

  /* ================================================================
     斜杠命令面板 (对标 TUI /cmd 补全: 输入 / 即弹出, ↑↓ 选, 回车插入)
     ================================================================ */
  var slashCommands=[], slashOpen=false, slashItems=[], slashSel=0;
  var q_cache='';   /* 记录当前过滤词, 供 renderSlash 判断是否标 expert 记号 */
  /* MRU 历史: 记录最近用过的斜杠命令, 空输入 "/" 时按最近使用排到最前 (TUI 同款) */
  var SLASH_MRU_KEY='tuan_slash_mru';
  var slashMRU=(function(){
    try{ var r=JSON.parse(localStorage.getItem(SLASH_MRU_KEY)||'[]'); return Array.isArray(r)?r.slice(0,10):[]; }
    catch(e){ return []; }
  })();
  function recordSlashUse(name){
    slashMRU=slashMRU.filter(function(n){return n!==name;});
    slashMRU.unshift(name);
    slashMRU=slashMRU.slice(0,10);
    try{ localStorage.setItem(SLASH_MRU_KEY,JSON.stringify(slashMRU)); }catch(e){}
  }
  /* 模糊匹配打分 (TUI 同款): 前缀 > 子串 > 子序列, 返回 -1 表示不匹配 */
  function slashFuzzy(name,q){
    if(!q)return 0;
    var n=name.toLowerCase();
    if(n===q)return 100;
    if(n.indexOf(q)===0)return 90;
    var idx=n.indexOf(q);
    if(idx>0){
      var score=50-idx;   /* 越靠前分越高 */
      if(idx>0 && n[idx-1]===' '||n[idx-1]==='-')score+=10;   /* 词边界加分 */
      return score;
    }
    /* 子序列匹配 */
    var qi=0;
    for(var i=0;i<n.length&&qi<q.length;i++){ if(n[i]===q[qi])qi++; }
    if(qi===q.length){
      /* 子序列基础分 10, 连续子序列加分 */
      var consec=0,best=0;
      for(var j=0;j<q.length;j++){ if(n.indexOf(q[j])!==-1){consec++;best=Math.max(best,consec);}else consec=0; }
      return 10+best*2;
    }
    return -1;
  }
  function loadSlash(){
    fetch('/api/slash').then(function(r){return r.json();}).then(function(j){
      slashCommands=j.commands||[];
    }).catch(function(){});
  }
  /* 构建 slash 菜单 (TUI 同款):
     - 空 "/" 只显示 core 层命令, MRU 历史优先提到最前;
     - 输入前缀时全量命令模糊匹配, 按 前缀>子串>子序列 打分排序, MRU 同分提权。 */
  function openSlash(q){
    slashOpen=true; slashSel=0;
    q=(q||'').toLowerCase().trim();
    var scored=[];
    for(var i=0;i<slashCommands.length;i++){
      var c=slashCommands[i];
      var tier=c.tier||'expert';
      if(!q){
        /* 空输入: 只显示 core 层, 其余收起 (TUI 同款, 避免菜单爆长) */
        if(tier!=='core')continue;
        var mruIdx=slashMRU.indexOf(c.name);
        scored.push({c:c,score:mruIdx>=0?(1000-mruIdx):0});
      }else{
        var s=slashFuzzy(c.name,q);
        if(s<0){
          /* name 不匹配时, 描述子串匹配给个低分兜底 */
          var d=(c.desc||'').toLowerCase();
          if(d&&d.indexOf(q)!==-1)s=30; else continue;
        }
        /* MRU 历史同分提权 (每前进一位 +15, 最多 +135) */
        var mi=slashMRU.indexOf(c.name);
        if(mi>=0)s+=135-mi*15;
        scored.push({c:c,score:s});
      }
    }
    scored.sort(function(a,b){ return b.score-a.score || a.c.name.localeCompare(b.c.name); });
    slashItems=scored.slice(0,30).map(function(x){return x.c;});
    renderSlash();
  }
  function closeSlash(){slashOpen=false;document.getElementById('slash').classList.remove('open');}
  function renderSlash(){
    var el=document.getElementById('slash-list');
    if(!slashItems.length){el.innerHTML='<div class="sl-empty">无匹配命令</div>';document.getElementById('slash').classList.add('open');return;}
    var tierCount={};
    for(var t=0;t<slashItems.length;t++){
      var ti=slashItems[t].tier||'expert';tierCount[ti]=(tierCount[ti]||0)+1;
    }
    var headText=q_cache
      ?('搜索: '+q_cache+' · '+slashItems.length+' 个命令')
      :('命令 ('+slashItems.length+') · ↑↓ 选择 · Enter 执行');
    el.innerHTML='<div class="sl-head">'+headText+'</div>'
      +slashItems.map(function(c,i){
      var tier=c.tier||'expert';
      var tierLabel=tier==='core'?'常用':(tier==='expert'?'扩展':'隐藏');
      var tierClass=tier==='core'?'tier core':'tier';
      return '<div class="sl'+(i===0?' sel':'')+'" data-i="'+i+'">'
        +'<span class="nm">'+esc(c.name)+'</span>'
        +'<span class="ds">'+esc(c.desc||'')+'</span>'
        +'<span class="'+tierClass+'">'+tierLabel+'</span>'
        +'</div>';
    }).join('');
    document.getElementById('slash').classList.add('open');
    Array.prototype.forEach.call(el.querySelectorAll('.sl'),function(row){
      row.addEventListener('mousedown',function(ev){ev.preventDefault();pickSlash(parseInt(row.dataset.i,10));});
    });
  }
  function moveSlash(d){
    if(!slashOpen||!slashItems.length)return;
    slashSel=(slashSel+d+slashItems.length)%slashItems.length;
    Array.prototype.forEach.call(document.querySelectorAll('#slash .sl'),function(el,i){
      el.classList.toggle('sel',i===slashSel);
      if(i===slashSel)el.scrollIntoView({block:'nearest'});
    });
  }
  /* 无参命令: 选中即执行, 省掉"回车补全 → 再回车执行"的二次按键。
     其余命令仍只做补全 (填入输入框), 用户可继续输参数再回车。 */
  var SLASH_NOARG={ '/model':1,'/models':1,'/provider':1,'/export':1,'/diff':1,'/clear':1,'/plan':1 };
  function pickSlash(i){
    var c=slashItems[i];if(!c)return;
    recordSlashUse(c.name);
    inp.value=c.name+' ';closeSlash();autoGrow();
    if(SLASH_NOARG[c.name]){
      sendMsg();   /* 立即执行; sendMsg 内部会清空输入框 */
      return;
    }
    inp.focus();
  }
  function updateSlash(){
    var v=inp.value;
    if(/^\/[^\s]*$/.test(v)){q_cache=v.slice(1);openSlash(q_cache);}else{closeSlash();}
  }

  /* ================================================================
     工作区信任对话框 (对标 TUI prompt_trust)
     ================================================================ */
  function showTrust(info){
    document.getElementById('trust-path').textContent=(info&&info.path)||'';
    document.getElementById('trust').classList.add('open');
  }
  function closeTrust(){document.getElementById('trust').classList.remove('open');}
  Array.prototype.forEach.call(document.querySelectorAll('#trust .lvl'),function(b){
    b.addEventListener('click',function(){
      var lvl=b.dataset.lvl;
      fetch('/api/trust',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({level:lvl})}).then(function(){closeTrust();}).catch(function(){closeTrust();});
    });
  });

  /* ================================================================
     代码块复制按钮 (事件委托, 读取渲染后的 code 文本, 不依赖属性转义)
     ================================================================ */
  function copyText(t){
    try{ if(navigator.clipboard&&navigator.clipboard.writeText){navigator.clipboard.writeText(t);return true;} }catch(e){}
    try{ var ta=document.createElement('textarea');ta.value=t;ta.style.position='fixed';ta.style.opacity='0';
      document.body.appendChild(ta);ta.select();document.execCommand('copy');document.body.removeChild(ta);return true; }catch(e){ return false; }
  }
  document.addEventListener('click',function(e){
    var b=e.target&&e.target.closest?e.target.closest('.code-copy'):null;
    if(!b)return;
    var cb=b.closest('.code-block');if(!cb)return;
    var code=cb.querySelector('code');if(!code)return;
    if(copyText(code.textContent)){var o=b.textContent;b.textContent='已复制';setTimeout(function(){b.textContent=o;},1500);}
  });

  /* ================================================================
     斜杠命令本地处理 (/clear 已由 sendMsg 处理; 这里处理其余已知命令)
     ================================================================ */
  function handleSlash(msg){
    var parts=msg.slice(1).split(/\s+/);
    var cmd=(parts[0]||'').toLowerCase();
    var arg=parts.slice(1).join(' ').trim();
    if(cmd==='clear'){return false;}
    if(cmd==='new'){ if(current){fetch('/api/sessions/clear',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({session:current})}).catch(function(){});} clearMessages();showWelcome();inp.value='';return true; }
    if(cmd==='export'){exportMarkdown();return true;}
    if(cmd==='diff'){togglePanel(true);loadTab('diff');return true;}
    /* 异步命令展示气泡: 先插"加载中"占位, fetch 完成后回填 */
    function localNote(title,body){var m=msgEl('assistant');var w=m.el.querySelector('.who');if(w)w.textContent='⚡ 命令';appendText(m.body,'**'+title+'**\n\n'+body);scrollBottom();return m.body;}
    function fmtN(n){n=Number(n)||0;if(n>=1e6)return(n/1e6).toFixed(2)+'M';if(n>=1e3)return(n/1e3).toFixed(1)+'k';return String(n);}
    function slashAsync(title,url,render){
      var body=localNote(title,'加载中…');
      fetch(url).then(function(r){return r.json();}).then(function(j){
        body.innerHTML='';appendText(body,render(j));
      }).catch(function(e){body.innerHTML='';appendText(body,'加载失败: '+e);});
    }
    if(cmd==='context'||cmd==='usage'){
      slashAsync('/context 上下文用量','/api/context',function(j){
        var tot=j.total_est_tokens||0,win=j.window||0;
        var s=win?('窗口 '+fmtN(win)+' · 已用 '+fmtN(tot)+' ('+Math.round(tot/win*100)+'%)\n\n'):'est.'+fmtN(tot)+' tokens\n\n';
        (j.sessions||[]).slice(0,10).forEach(function(x){s+='- '+(x.title||x.id)+' · '+x.messages+' 条 · est.'+fmtN(x.est_tokens)+'\n';});
        return s||'(无会话)';
      });
      return true;
    }
    if(cmd==='status'||cmd==='cost'){
      slashAsync('/status 运行状态','/api/agent-status',function(j){
        var u=j.usage||{};
        var s='- 模型: **'+(j.provider||'?')+' / '+(j.model||'?')+'** · 模式: '+(j.mode||'?')+' · 推理投入: '+(j.effort||'?')+'\n';
        s+='- 会话消息: '+j.messages+' 条\n';
        s+='- Token: prompt '+fmtN(u.prompt_tokens)+' + completion '+fmtN(u.completion_tokens)+' = **'+fmtN(u.total_tokens)+'**\n';
        s+='- 成本(估算): **$'+(j.cost_est_usd||0).toFixed(4)+'**\n';
        var rb=j.resilience||{};
        s+='- 韧性: 熔断 '+rb.circuit_breaker+' · 限流 '+(rb.rate_limited?'已触发':'未触发');
        return s;
      });
      return true;
    }
    if(cmd==='tools'){
      slashAsync('/tools 工具清单','/api/plugins',function(j){
        var s='';(j.tools||[]).forEach(function(t){s+='- **'+(t.name||t)+'**'+(t.description?(' — '+String(t.description).split('\n')[0]):'')+'\n';});
        return s||'(未启用工具注册表)';
      });
      return true;
    }
    if(cmd==='skills'){
      slashAsync('/skills 技能清单','/api/skills',function(j){
        var list=Array.isArray(j)?j:(j.skills||[]);var s='';
        list.forEach(function(x){s+='- **'+(x.name||x.slug||'?')+'**'+(x.description?(' — '+String(x.description).split('\n')[0]):'')+'\n';});
        return s||'(无技能)';
      });
      return true;
    }
    if(cmd==='mcp'){
      slashAsync('/mcp 服务器状态','/api/mcp',function(j){
        var list=j.servers||[];if(!list.length)return '(未配置 MCP 服务器)';var s='';
        list.forEach(function(x){s+='- **'+(x.name||'?')+'** · '+(x.status||x.state||'?')+(x.tools?(' · '+x.tools.length+' 工具'):'')+'\n';});
        return s;
      });
      return true;
    }
    if(cmd==='undo'){
      fetch('/api/undo',{method:'POST'}).then(function(r){return r.json();}).then(function(j){
        localNote('/undo 撤销改动', j.ok?('✅ '+(j.message||'已撤销')):('⚠️ '+(j.error||'无可撤销改动')));
      }).catch(function(e){localNote('/undo 撤销改动','⚠️ 失败: '+e);});
      return true;
    }
    if(cmd==='compact'){
      fetch('/api/compact',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({session:current})}).then(function(r){return r.json();}).then(function(j){
        localNote('/compact 压缩上下文', j.ok?('✅ '+(j.message||('已压缩 '+j.compacted+' 条'))):('⚠️ '+(j.error||'压缩失败')));
      }).catch(function(e){localNote('/compact 压缩上下文','⚠️ 失败: '+e);});
      return true;
    }
    if(cmd==='help'){
      localNote('/help Web 端可用命令',
        '| 命令 | 作用 |\n|---|---|\n'+
        '| `/status` `/cost` | 运行状态 + token/成本 |\n'+
        '| `/usage` `/context` | 上下文与 token 用量 |\n'+
        '| `/tools` | 已加载工具清单 |\n'+
        '| `/skills` | 已安装技能 |\n'+
        '| `/mcp` | MCP 服务器状态 |\n'+
        '| `/undo` | 撤销最近文件改动 |\n'+
        '| `/compact` | 压缩当前会话上下文 |\n'+
        '| `/model` `/provider` | 切换模型/供应商(开设置面板) |\n'+
        '| `/mode <chat\\|sync\\|auto\\|yolo>` | 切换运行模式 |\n'+
        '| `/effort <low..max>` | 切换推理档位 |\n'+
        '| `/plan` | 切换规划模式 |\n'+
        '| `/diff` | 打开右侧 Diff 面板 |\n'+
        '| `/export` | 导出会话 Markdown |\n'+
        '| `/clear` `/new` | 清空/新建会话 |\n\n'+
        '其余命令将作为普通消息发给 Agent。');
      return true;
    }
    if(cmd==='plan'){
      var cur=window._curMode||'chat';var next=cur==='chat'?'sync':'chat';setMode(next);return true;
    }
    if(cmd==='mode'&&arg){
      fetch('/api/mode',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({mode:arg})}).then(function(r){return r.json();}).then(function(j){
        if(j.ok)updateModeChip(j.mode);
      }).catch(function(){});
      return true;
    }
    if(cmd==='effort'&&arg){
      fetch('/api/mode',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({effort:arg})}).then(function(r){return r.json();}).then(function(j){
        if(j.ok)updateEffortChip(j.effort);
      }).catch(function(){});
      return true;
    }
    if(cmd==='model'||cmd==='provider'||cmd==='models'){
      openSettings();
      SET.cat='模型与供应商';
      renderSettingsNav();
      renderSettings();
      if(arg){
        var _ps=document.getElementById('set-provider');
        if(_ps&&arg.indexOf('/')===-1){
          _ps.value=arg;
          _ps.dispatchEvent(new Event('change'));
        }
      }
      return true;
    }
    return false;
  }

  /* ================================================================
     设置面板 (对标 TUI 的 /config /model /permissions 控制面)
     ================================================================ */
  var SET={data:null, cat:'模型与供应商', open:false, q:''};
  var SET_CATS=['外观','模型与供应商','模型参数','运行','上下文','权限','沙箱','验证与自治','记忆','技能与提示','网络','MCP','智能路由','后台任务','键盘快捷键','关于'];
  function openSettings(){
    SET.open=true;
    document.getElementById('settings').classList.add('open');
    if(!SET.data){loadSettings();}else{renderSettingsNav();renderSettings();}
  }
  function closeSettings(){SET.open=false;document.getElementById('settings').classList.remove('open');}
  document.getElementById('btn-settings').addEventListener('click',openSettings);
  document.getElementById('settings-close').addEventListener('click',closeSettings);
  document.getElementById('settings').addEventListener('click',function(e){if(e.target===this)closeSettings();});
  function loadSettings(){
    var c=document.getElementById('settings-content');
    c.innerHTML='<div class="rp-empty">加载中…</div>';
    fetch('/api/config').then(function(r){return r.json();}).then(function(j){
      SET.data=j; renderSettingsNav(); renderSettings();
    }).catch(function(e){ c.innerHTML='<div class="rp-empty">读取失败: '+esc(e.message)+'</div>'; });
  }
  function renderSettingsNav(){
    var nav=document.getElementById('settings-nav');
    /* 搜索框只建一次 (nav._wired 守卫): 每次输入字符如果重建整个 nav 会销毁
       搜索框自身导致失焦。按钮列表放在单独 .nav-btns wrap 里, 每次只重建 wrap。 */
    if(!nav._wired){
      nav._wired=1;
      var f=document.createElement('input');
      f.type='search'; f.id='settings-filter'; f.autocomplete='off';
      f.placeholder='搜索设置…'; f.value=SET.q||'';
      f.addEventListener('input',function(){SET.q=f.value;renderSettingsNav();});
      nav.appendChild(f);
      nav.addEventListener('click',function(e){
        var b=e.target.closest('button[data-cat]');
        if(!b)return;
        SET.cat=b.dataset.cat;SET.q='';
        document.getElementById('settings-filter').value='';
        renderSettingsNav();renderSettings();
      });
    }
    var oldWrap=nav.querySelector('.nav-btns');
    if(oldWrap)oldWrap.remove();
    var wrap=document.createElement('div');wrap.className='nav-btns';
    var q=(SET.q||'').trim().toLowerCase();
    var hit=0;
    SET_CATS.forEach(function(cat){
      if(q&&cat.toLowerCase().indexOf(q)===-1){return;}
      hit++;
      var b=document.createElement('button');
      b.textContent=cat;b.dataset.cat=cat;
      if(cat===SET.cat)b.classList.add('active');
      wrap.appendChild(b);
    });
    nav.appendChild(wrap);
    if(hit===0){
      var e=document.createElement('div');e.className='nav-empty';
      e.textContent='没有匹配「'+(SET.q||'')+'」的设置项';
      nav.appendChild(e);
    }
  }
  function setNote(el,ok,msg){ if(el){el.textContent=msg||'';el.className='note'+(ok?'':' err');} }
  function setConfig(key,value,noteEl){
    return fetch('/api/config/set',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({key:key,value:value})}).then(function(r){return r.json();}).then(function(j){
      if(j.ok&&SET.data){SET.data.values[key]=j.value;}
      setNote(noteEl,j.ok,j.ok?'已保存':('失败: '+(j.error||'')));
      return j;
    }).catch(function(e){ setNote(noteEl,false,'失败: '+e.message); return {ok:false}; });
  }
  function sec(t){return '<div class="ssec">'+esc(t)+'</div>';}
  function fieldRow(m){
    var v=(SET.data&&SET.data.values)?SET.data.values[m.key]:undefined;
    var h='<div class="srow"><span class="lab">'+esc(m.label)+'</span>';
    if(m.type==='enum'){
      h+='<select data-key="'+esc(m.key)+'">';
      (m.enum||[]).forEach(function(o){h+='<option value="'+esc(o)+'"'+(String(v)===o?' selected':'')+'>'+esc(o)+'</option>';});
      h+='</select>';
    }else if(m.type==='bool'){
      h+='<input type="checkbox" data-key="'+esc(m.key)+'"'+(v?' checked':'')+'>';
    }else if(m.type==='int'){
      h+='<input type="number" step="1" data-key="'+esc(m.key)+'" value="'+(v==null?'':v)+'" style="width:120px">';
    }else if(m.type==='float'){
      h+='<input type="number" step="0.1" data-key="'+esc(m.key)+'" value="'+(v==null?'':v)+'" style="width:120px">';
    }else if(m.type==='list'){
      h+='<input type="text" data-key="'+esc(m.key)+'" value="'+esc((v||[]).join(', '))+'">';
      h+='<button class="btn sm" data-savelist="'+esc(m.key)+'">保存</button>';
    }else{
      h+='<input type="text" data-key="'+esc(m.key)+'" value="'+esc(v==null?'':v)+'">';
    }
    h+='</div>';
    if(m.hint){h+='<div class="hint">'+esc(m.hint)+'</div>';}
    return h;
  }
  function wireFields(c){
    Array.prototype.forEach.call(c.querySelectorAll('select[data-key]'),function(el){
      el.addEventListener('change',function(){setConfig(el.dataset.key,el.value,document.getElementById('set-note'));});
    });
    Array.prototype.forEach.call(c.querySelectorAll('input[type=checkbox][data-key]'),function(el){
      el.addEventListener('change',function(){setConfig(el.dataset.key,el.checked,document.getElementById('set-note'));});
    });
    Array.prototype.forEach.call(c.querySelectorAll('input[type=number][data-key]'),function(el){
      el.addEventListener('change',function(){setConfig(el.dataset.key,el.value,document.getElementById('set-note'));});
    });
    Array.prototype.forEach.call(c.querySelectorAll('button[data-savelist]'),function(el){
      el.addEventListener('click',function(){
        var key=el.dataset.savelist, inp=c.querySelector('input[data-key="'+key+'"]');
        setConfig(key,inp?inp.value:'',document.getElementById('set-note'));
      });
    });
  }
  function renderSettings(){
    var c=document.getElementById('settings-content'), d=SET.data||{};
    if(SET.cat==='关于'){renderAbout(c,d);return;}
    if(SET.cat==='模型与供应商'){renderModel(c,d);return;}
    if(SET.cat==='外观'){renderAppearance(c,d);return;}
    if(SET.cat==='键盘快捷键'){renderShortcuts(c);return;}
    var metas=(d.meta||[]).filter(function(m){return m.sec===SET.cat;});
    var h=''; metas.forEach(function(m){h+=fieldRow(m);});
    h+='<div class="note" id="set-note"></div>';
    c.innerHTML=h||'<div class="rp-empty">暂无设置</div>';
    wireFields(c);
  }
  /* 键盘快捷键速查: 此前 6+ 个快捷键只在代码里存在, 界面无任何入口, 用户
     无从发现。集中列在设置面板, 与 TUI 快捷键面板对位。 */
  var SHORTCUTS=[
    ['全局',[
      ['Ctrl + K','聚焦会话搜索'],
      ['Ctrl + N','新建会话'],
      ['Ctrl + B','开合右侧工作面板'],
      ['Ctrl + /','打开斜杠命令面板'],
      ['Ctrl + ,','打开 / 关闭设置'],
      ['Ctrl + E','导出当前会话为 Markdown'],
    ]],
    ['输入框',[
      ['Enter','发送'],
      ['Shift + Enter','换行'],
      ['↑ / ↓','历史消息 / 命令面板游走'],
      ['Esc','关闭命令面板 / @ 提及 / 设置'],
      ['@','唤起工作区文件提及'],
      ['/', '开头','唤起斜杠命令面板'],
    ]],
    ['会话流',[
      ['拖动滚动条 / 滚轮','浏览历史'],
      ['点击代码块「复制」','复制代码到剪贴板'],
    ]],
  ];
  function renderShortcuts(c){
    var h='';
    SHORTCUTS.forEach(function(g){
      h+=sec(g[0]);
      h+='<div class="srow kbd-row"><span class="kbd">'+esc(g[1][0][0])+'</span><span class="lab">'+esc(g[1][0][1])+'</span></div>';
      g[1].slice(1).forEach(function(k){
        h+='<div class="srow kbd-row"><span class="kbd">'+esc(k[0])+'</span><span class="lab">'+esc(k[1])+'</span></div>';
      });
    });
    h+='<div class="hint" style="margin-top:var(--space-3)">快捷键在浏览器窗口聚焦于工作台时生效; '
      +'若输入框未响应, 先点击页面任意空白处聚焦。</div>';
    c.innerHTML=h;
  }
  function renderAppearance(c,d){
    var cur=document.documentElement.dataset.colorScheme||'light';
    function radio(val,label){return '<label><input type="radio" name="cs" value="'+val+'"'+(cur===val?' checked':'')+'>'+esc(label)+'</label>';}
    var h=sec('颜色方案')+'<div class="srow"><span class="lab">主题</span><span class="cs-opt">'
      +radio('light','浅色')+radio('dark','深色')+radio('system','跟随系统')+'</span></div>';
    (d.meta||[]).filter(function(m){return m.sec==='外观';}).forEach(function(m){h+=fieldRow(m);});
    h+='<div class="note" id="set-note"></div>';
    c.innerHTML=h; wireFields(c);
    Array.prototype.forEach.call(c.querySelectorAll('input[name=cs]'),function(r){
      r.addEventListener('change',function(){
        try{localStorage.setItem('tuan-web.color-scheme',r.value);}catch(e){}
        document.documentElement.dataset.colorScheme=r.value;
      });
    });
  }
  function renderModel(c,d){
    var model=d.model||{}, provs=d.providers||[], curProv=model.provider;
    var h=sec('供应商与模型');
    h+='<div class="srow"><span class="lab">供应商</span><select id="set-provider"></select></div>';
    h+='<div class="srow"><span class="lab">模型</span><select id="set-model"></select></div>';
    h+='<div class="srow col"><span class="lab">API Key</span><div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">'
      +'<input type="password" id="set-apikey" placeholder="输入密钥后保存 (留空保存=清除)" style="flex:1;min-width:220px">'
      +'<span id="set-keystatus" class="badge no"></span>'
      +'<button class="btn sm" id="set-keysave">保存密钥</button>'
      +'<button class="btn sm ghost" id="set-keyclear">清除</button></div></div>';
    h+='<div class="srow"><span class="lab">端点 base_url</span><span class="kv" id="set-baseurl"></span></div>';
    h+='<div class="srow"><span class="lab">密钥环境变量</span><span class="kv" id="set-keyenv"></span></div>';
    h+='<div class="srow"><button class="btn" id="set-applymodel">切换到此模型</button><span class="note" id="set-modelnote" style="margin:0;flex:1"></span></div>';
    c.innerHTML=h;
    var psel=c.querySelector('#set-provider'), msel=c.querySelector('#set-model');
    var groups={};
    provs.forEach(function(p){var r=p.region||'global';(groups[r]=groups[r]||[]).push(p);});
    ['cn','global'].forEach(function(reg){
      if(!groups[reg])return;
      var og=document.createElement('optgroup'); og.label=(reg==='cn'?'国内':'海外');
      groups[reg].forEach(function(p){
        var o=document.createElement('option'); o.value=p.name;
        o.textContent=p.name+(p.free_tier?' · 免费额度':'');
        if(p.desc)o.title=p.desc;
        if(p.name===curProv)o.selected=true; og.appendChild(o);
      });
      psel.appendChild(og);
    });
    function selProv(){return provs.find(function(x){return x.name===psel.value;});}
    function fillModels(){
      var p=selProv(); msel.innerHTML='';
      var tags=(p&&p.tags)||{};
      (p&&p.models||[]).forEach(function(m){
        var o=document.createElement('option'); o.value=m;
        o.textContent=m+(tags[m]==='free'?' · 免费':(tags[m]==='paid'?' · 付费':''));
        if(p.name===curProv&&m===model.model)o.selected=true; msel.appendChild(o);
      });
      var st=c.querySelector('#set-keystatus');
      if(p&&p.key_set){st.textContent='已配置';st.className='badge ok';}else{st.textContent='未配置';st.className='badge no';}
      c.querySelector('#set-baseurl').textContent=(p&&p.base_url)||'';
      c.querySelector('#set-keyenv').textContent=(p&&p.api_key_env)||'';
    }
    psel.addEventListener('change',fillModels); fillModels();
    function keyAction(key){
      var p=selProv(); if(!p||!p.api_key_env){setNote(c.querySelector('#set-modelnote'),false,'该供应商无需密钥');return;}
      fetch('/api/config/apikey',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({env:p.api_key_env,key:key})}).then(function(r){return r.json();}).then(function(j){
        setNote(c.querySelector('#set-modelnote'),j.ok,j.ok?(key?'密钥已保存 (重启仍生效)':'密钥已清除'):('失败: '+(j.error||'')));
        if(j.ok){var st=c.querySelector('#set-keystatus');if(key){st.textContent='已配置';st.className='badge ok';}else{st.textContent='未配置';st.className='badge no';}}
      }).catch(function(e){setNote(c.querySelector('#set-modelnote'),false,'失败: '+e.message);});
    }
    c.querySelector('#set-keysave').addEventListener('click',function(){keyAction(c.querySelector('#set-apikey').value.trim());});
    c.querySelector('#set-keyclear').addEventListener('click',function(){c.querySelector('#set-apikey').value='';keyAction('');});
    c.querySelector('#set-applymodel').addEventListener('click',function(){
      var prov=psel.value, mdl=msel.value, key=c.querySelector('#set-apikey').value.trim();
      fetch('/api/config/model',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({provider:prov,model:mdl,api_key:key})}).then(function(r){return r.json();}).then(function(j){
        setNote(c.querySelector('#set-modelnote'),j.ok,j.ok?('已切换到 '+prov+'/'+mdl+(j.note?(' · '+j.note):'')):('失败: '+(j.error||'')));
        if(j.ok){updateModelChip({model:prov+'/'+mdl});}
      }).catch(function(e){setNote(c.querySelector('#set-modelnote'),false,'失败: '+e.message);});
    });
  }
  function renderAbout(c,d){
    var m=d.model||{};
    c.innerHTML=sec('关于')
      +'<div class="srow"><span class="lab">工作区</span><span class="kv">'+esc(d.workspace||'')+'</span></div>'
      +'<div class="srow"><span class="lab">引擎</span><span class="kv">'+esc(d.engine||'')+'</span></div>'
      +'<div class="srow"><span class="lab">当前模型</span><span class="kv">'+esc((m.provider||'')+'/'+(m.model||''))+'</span></div>'
      +'<div class="srow"><span class="lab">端点</span><span class="kv">'+esc(m.base_url||'')+'</span></div>'
      +'<div class="hint">Web 工作台与 TUI 共用同一份配置 (~/.tuan/config.yaml 与 ~/.tuan/.env)。此处改动即时持久化, 对当前及后续会话生效。</div>';
  }

  /* ================================================================
     T-2.6 设置引擎同步 / T-6.1 触控手势 / T-6.2 离线模式
     ================================================================ */
  /* ---- T-2.6: 启动时拉取 /api/settings 并应用 (失败则回退 localStorage 缓存) ---- */
  var TSETTINGS={};
  function applySettings(s){
    if(!s)return;
    TSETTINGS=s;
    try{localStorage.setItem('tuan-web.settings',JSON.stringify(s));}catch(e){}
    /* theme: light/dark/system —— 与首屏预涂同一套键 */
    if(s.theme==='light'||s.theme==='dark'||s.theme==='system'){
      document.documentElement.dataset.colorScheme=s.theme;
      try{localStorage.setItem('tuan-web.color-scheme',s.theme);}catch(e){}
    }
    /* accentColor: 强调色直接覆盖 CSS 变量, 全站即时生效 */
    if(s.accentColor){document.documentElement.style.setProperty('--color-accent',s.accentColor);}
    /* fontSize: 数字按 px 应用到正文 */
    if(s.fontSize){document.body.style.fontSize=Number(s.fontSize)+'px';}
  }
  function bootSettings(){
    fetch('/api/settings').then(function(r){return r.json();}).then(function(j){
      if(j.ok){applySettings(j.settings||{});}
    }).catch(function(){
      try{var c=localStorage.getItem('tuan-web.settings');if(c)applySettings(JSON.parse(c));}catch(e){}
    });
  }
  /* 供设置分片调用: 写入任意键设置并同步引擎 (落盘在服务端) */
  function saveSettings(patch){
    return fetch('/api/settings',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify(patch)}).then(function(r){return r.json();}).then(function(j){
      if(j.ok){applySettings(j.settings||{});}return j;
    }).catch(function(){return {ok:false};});
  }

  /* ---- T-6.2: 离线指示器 (navigator.onLine) + 缓存会话/历史 ---- */
  var offBanner=null;
  function ensureOfflineBanner(){
    if(offBanner)return offBanner;
    offBanner=document.createElement('div');
    offBanner.id='offline-banner';
    offBanner.textContent='离线模式 · 显示缓存内容';
    offBanner.style.cssText='position:fixed;top:0;left:0;right:0;z-index:9999;display:none;'
      +'background:var(--color-warning,#b2620a);color:#fff;text-align:center;'
      +'font-size:12px;padding:4px 8px;';
    document.body.appendChild(offBanner);
    return offBanner;
  }
  function refreshOfflineBanner(){
    ensureOfflineBanner().style.display=navigator.onLine?'none':'block';
  }
  window.addEventListener('online',function(){refreshOfflineBanner();loadSessions();loadHistory();});
  window.addEventListener('offline',refreshOfflineBanner);

  /* ---- T-6.1: 会话行触控手势 —— 左滑删除 / 右滑新建 ---- */
  var tchX=0,tchY=0,tchRow=null,tchSwiped=false;
  sessionsEl.addEventListener('touchstart',function(ev){
    if(ev.touches.length!==1)return;
    var t=ev.touches[0];
    tchX=t.clientX;tchY=t.clientY;tchSwiped=false;
    tchRow=ev.target.closest?ev.target.closest('.sess'):null;
  },{passive:true});
  sessionsEl.addEventListener('touchmove',function(ev){
    if(!tchRow||ev.touches.length!==1)return;
    var t=ev.touches[0],dx=t.clientX-tchX,dy=t.clientY-tchY;
    /* 横滑占主导 (>1.5x 纵向) 才跟手位移, 纵向滚动不干预 */
    if(Math.abs(dx)>10&&Math.abs(dx)>Math.abs(dy)*1.5){
      tchSwiped=true;
      tchRow.style.transition='none';
      tchRow.style.transform='translateX('+dx+'px)';
    }
  },{passive:true});
  sessionsEl.addEventListener('touchend',function(ev){
    if(!tchRow)return;
    var row=tchRow;tchRow=null;
    var dx=ev.changedTouches[0].clientX-tchX;
    row.style.transition='';
    row.style.transform='';
    if(!tchSwiped)return;
    tchSwiped=false;
    var sid=row.dataset.sid;
    if(dx<-50){
      /* 左滑 → 删除 (二次确认属前端分片; 此处给浏览器默认确认兜底) */
      if(sid&&confirm('删除该会话? 此操作不可恢复。')){
        fetch('/api/sessions?session='+encodeURIComponent(sid),{method:'DELETE'}).then(function(r){return r.json();}).then(function(j){
          if(j.ok){if(current===sid){current=null;clearMessages();showWelcome();}loadSessions();}
        }).catch(function(){});
      }
    }else if(dx>50){
      /* 右滑 → 新建会话 (与新建按钮同一行为) */
      current=null;clearMessages();showWelcome();loadSessions();
    }
  });

  /* ---- T-6.1: 下拉刷新 (消息流顶部下拉 → 重拉会话列表与当前历史) ---- */
  var ptrStartY=0,ptrArmed=false;
  msgsEl.addEventListener('touchstart',function(ev){
    if(ev.touches.length!==1)return;
    ptrStartY=ev.touches[0].clientY;
    ptrArmed=(msgsEl.scrollTop<=0); /* 仅在顶部才响应 */
  },{passive:true});
  msgsEl.addEventListener('touchmove',function(ev){
    if(!ptrArmed||ev.touches.length!==1)return;
    var dy=ev.touches[0].clientY-ptrStartY;
    if(dy>60){ptrArmed=false;loadSessions();loadHistory();}
  },{passive:true});

  /* ---- 工作面板的初始加载 (面板打开时才拉, 省流量) ---- */
  togglePanel(false);

  loadSlash();
  loadInfo();loadSessions();
  bootSettings();refreshOfflineBanner();
  /* 初始: 显示欢迎屏并启动粒子 */
  showWelcome();

  /* ==================== 视图路由 (App.switchView / App.onView) ====================
     契约: body[data-view] = 'chat' | 'mh' | 'team' | ...; 每个 view 对应一个
     <section id="view-<name>" class="app-view" hidden>。切换时:
       * body.dataset.view 被设置;
       * 对应 section 取消 hidden, 其它 section 加 hidden;
       * #viewnav .vn-btn[data-view-target="name"] 加 .active, 其它去掉;
       * 调用注册的 onEnter 钩子 (App.onView 注册; 仅首次进入时 lazy-init)。
     chat 视图没有 #view-chat 节点 (它就是 #sidebar/#main/#rpanel 那套原 SPA)。 */
  window.App = window.App || {};
  (function(){
    var _hooks = {};   // { name: fn }  — 进入该视图时调用 (首次 + 每次进入)
    var _inited = {};  // { name: true } — 是否已 lazy-init 过

    App.onView = function(name, fn){
      if(typeof fn === 'function') _hooks[name] = fn;
    };

    App.switchView = function(name){
      name = String(name||'chat');
      if(name !== 'team'){ try{ tbStopSse(); }catch(e){} }
      document.body.dataset.view = name;
      // 切 section 显隐
      var secs = document.querySelectorAll('section.app-view');
      for(var i=0;i<secs.length;i++){
        var sec = secs[i];
        var secName = sec.id.replace(/^view-/, '');
        if(secName === name){ sec.hidden = false; sec.classList.add('active'); }
        else { sec.hidden = true; sec.classList.remove('active'); }
      }
      // 切 nav 按钮 active
      var btns = document.querySelectorAll('#viewnav .vn-btn');
      for(var j=0;j<btns.length;j++){
        var b = btns[j];
        if(b.dataset.viewTarget === name) b.classList.add('active');
        else b.classList.remove('active');
      }
      // 通知 chat 视图: 离开时停粒子 (省 CPU); 回到 chat 时如果 msgs 空, 重启
      if(name !== 'chat' && typeof stopParticles === 'function'){
        try{ stopParticles(); }catch(e){}
      }
      if(name === 'chat' && typeof showWelcome === 'function'){
        try{ if(msgsEl && msgsEl.children.length<=1) showWelcome(); }catch(e){}
      }
      // 调用 onEnter 钩子
      try{
        if(_hooks[name]){
          if(!_inited[name]){ _inited[name] = true; _hooks[name]('init'); }
          else _hooks[name]('enter');
        }
      }catch(e){ console.error('[App.switchView] hook '+name+' failed:', e); }
    };

    // 绑定 nav 按钮
    var navBtns = document.querySelectorAll('#viewnav .vn-btn');
    for(var k=0;k<navBtns.length;k++){
      (function(btn){
        btn.addEventListener('click', function(){
          App.switchView(btn.dataset.viewTarget);
        });
      })(navBtns[k]);
    }

    // ====== 团队协作视图 (GitHub 登录 + 协作黑板) ======
    var ghState = { identity: null, configured: false, authOptional: false };
    var tmTimer = null;
    function tm$(id){ return document.getElementById(id); }
    function tmApi(url, opt){
      return fetch(url, opt).then(function(r){
        return r.json().catch(function(){return {};}).then(function(j){
          if(!r.ok && !j.error) j.error = 'HTTP '+r.status;
          return j;
        });
      }).catch(function(e){ return {error: String(e && e.message || e)}; });
    }
    function tmEsc(s){
      return String(s==null?'':s).replace(/[&<>"']/g, function(c){
        return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];
      });
    }
    function tmSetBanner(msg, cls){
      var b = tm$('tm-banner'); if(!b) return;
      b.style.display = msg ? 'block' : 'none';
      b.textContent = msg || ''; b.className = 'team-banner ' + (cls||'');
    }
    function tmRenderIdentity(){
      var st = tm$('gh-status'), user = tm$('gh-user'),
          btnIn = tm$('gh-btn-login'), btnOut = tm$('gh-btn-logout');
      if(!st) return;
      if(!ghState.configured){
        st.textContent = '未配置 TUAN_GITHUB_CLIENT_ID, GitHub 登录不可用 (可匿名使用黑板)';
        if(user) user.style.display='none';
        if(btnIn) btnIn.style.display='none';
        if(btnOut) btnOut.style.display='none';
        return;
      }
      if(ghState.identity){
        st.textContent = '已登录';
        if(user){
          user.style.display='flex';
          var av = tm$('gh-avatar'); if(av && ghState.identity.avatar_url) av.src = ghState.identity.avatar_url;
          var lg = tm$('gh-login'); if(lg) lg.textContent = ghState.identity.login || '';
          var gi = tm$('gh-id'); if(gi) gi.textContent = ghState.identity.id ? ('id:'+ghState.identity.id) : '';
        }
        if(btnIn) btnIn.style.display='none';
        if(btnOut) btnOut.style.display='inline-block';
      } else {
        st.textContent = ghState.authOptional ? '未登录 (匿名)' : '未登录';
        if(user) user.style.display='none';
        if(btnIn) btnIn.style.display='inline-block';
        if(btnOut) btnOut.style.display='none';
      }
    }
    function tmCheckStatus(){
      return tmApi('/api/auth/status').then(function(j){
        ghState.configured = !j.auth_optional;
        ghState.authOptional = !!j.auth_optional;
        ghState.identity = j.authenticated ? {login:j.login, avatar_url:j.avatar_url, id:j.id} : null;
        tmRenderIdentity();
        return j;
      });
    }
    function tmOpenModal(html){
      var m = tm$('gh-modal'), b = tm$('gh-modal-body');
      if(b) b.innerHTML = html;
      if(m) m.hidden = false;
    }
    function tmCloseModal(){
      var m = tm$('gh-modal'); if(m) m.hidden = true;
      if(tmPollHandle){ clearTimeout(tmPollHandle); tmPollHandle = null; }
    }
    var tmPollHandle = null;
    function tmDeviceFlow(){
      tmSetBanner('');
      tmOpenModal('正在申请设备码…');
      tmApi('/api/auth/github/start', {method:'POST'}).then(function(j){
        if(j.error){ tmOpenModal('登录失败: '+tmEsc(j.error)); return; }
        var da = j.device_auth || {};
        var uri = da.verification_uri_complete || da.verification_uri || '';
        var interval = Math.max(3, da.interval || 5);
        var html = '在浏览器打开 <a class="gh-uri" href="'+tmEsc(uri)+'" target="_blank" rel="noopener noreferrer">'+tmEsc(uri)+'</a>'
          + ' 并输入以下代码完成授权:';
        html += '<div><span class="gh-code">'+tmEsc(da.user_code||'')+'</span></div>';
        html += '<div class="gh-status">等待授权中… (每 '+interval+'s 轮询一次)</div>';
        tmOpenModal(html);
        var deviceCode = da.device_code || '';
        if(!deviceCode){ tmOpenModal('设备码缺失, 无法轮询'); return; }
        function poll(){
          tmApi('/api/auth/github/poll', {
            method:'POST',
            headers:{'Content-Type':'application/json'},
            body: JSON.stringify({device_code: deviceCode})
          }).then(function(pj){
            if(pj.pending){ tmPollHandle = setTimeout(poll, interval*1000); return; }
            if(pj.error && !pj.login){ tmOpenModal('登录失败: '+tmEsc(pj.error)); return; }
            // 成功
            ghState.identity = {login:pj.login, avatar_url:pj.avatar_url, id:pj.id};
            tmRenderIdentity();
            tmCloseModal();
            tmLoadBoard();
          });
        }
        poll();
      });
    }
    function tmLogout(){
      tmApi('/api/auth/logout', {method:'POST'}).then(function(){
        ghState.identity = null;
        tmRenderIdentity();
        tmLoadBoard();
      });
    }
    function tmTimeStr(ts){
      if(!ts) return '';
      try {
        var d = new Date(ts*1000);
        return d.toLocaleTimeString();
      } catch(e){ return ''; }
    }
    function tmLoadBoard(){
      return tmApi('/api/team/board').then(function(j){
        var box = tm$('tm-messages'); if(!box) return;
        if(j.error){ box.innerHTML = '<div class="rp-empty">'+tmEsc(j.error)+'</div>'; return; }
        var msgs = j.messages || [];
        var cnt = tm$('tm-count'); if(cnt) cnt.textContent = msgs.length + ' 条';
        if(!msgs.length){
          box.innerHTML = '<div class="rp-empty">黑板暂无消息, 在左侧发布第一条更新</div>';
          return;
        }
        var html = '';
        msgs.forEach(function(m){
          html += '<div class="tm-msg">'
            + '<div class="tm-msg-head">'
            + '<span class="tm-msg-type">'+tmEsc(m.msg_type)+'</span>'
            + '<span class="tm-msg-key">'+tmEsc(m.key)+'</span>'
            + '<span class="tm-msg-from">'+tmEsc(m.sender)+(m.recipient && m.recipient!=='*' ? (' → '+tmEsc(m.recipient)) : '')+'</span>'
            + '<span class="tm-msg-time">'+tmEsc(tmTimeStr(m.timestamp))+'</span>'
            + '</div>'
            + '<div class="tm-msg-val">'+tmEsc(m.value)+'</div>'
            + '</div>';
        });
        box.innerHTML = html;
      });
    }
    function tmPost(){
      var key = (tm$('tm-key')||{}).value || '';
      var value = (tm$('tm-value')||{}).value || '';
      var type = (tm$('tm-type')||{}).value || 'status';
      var recip = (tm$('tm-recipient')||{}).value || '*';
      if(!key || !value){ tmSetBanner('键和内容不能为空', 'err'); return; }
      tmSetBanner('');
      tmApi('/api/team/post', {
        method:'POST',
        headers:{'Content-Type':'application/json'},
        body: JSON.stringify({key:key, value:value, msg_type:type, recipient:recip})
      }).then(function(j){
        if(j.error){ tmSetBanner('发布失败: '+j.error, 'err'); return; }
        tmSetBanner('已发布', 'ok');
        var ta = tm$('tm-value'); if(ta) ta.value = '';
        tmLoadBoard();
      });
    }
    function tmClear(){
      if(!confirm('确定清空黑板?')) return;
      tmApi('/api/team/clear', {method:'POST'}).then(function(j){
        if(j.error){ tmSetBanner('清空失败: '+j.error, 'err'); return; }
        tmSetBanner('已清空', 'ok');
        tmLoadBoard();
      });
    }
    function tmBind(){
      var bi = tm$('gh-btn-login'); if(bi) bi.addEventListener('click', tmDeviceFlow);
      var bo = tm$('gh-btn-logout'); if(bo) bo.addEventListener('click', tmLogout);
      var bp = tm$('tm-btn-post'); if(bp) bp.addEventListener('click', tmPost);
      var bc = tm$('tm-btn-clear'); if(bc) bc.addEventListener('click', tmClear);
      var br = tm$('tm-btn-refresh'); if(br) br.addEventListener('click', tmLoadBoard);
      var mc = tm$('gh-modal-close'); if(mc) mc.addEventListener('click', tmCloseModal);
      var auto = tm$('tm-auto');
      if(auto) auto.addEventListener('change', function(){
        if(tmTimer){ clearInterval(tmTimer); tmTimer = null; }
        if(auto.checked){ tmTimer = setInterval(tmLoadBoard, 5000); }
      });
      tmBound = true;
    }

    // ====== 共享任务板 (kanban, 角色化权限) ======
    var TB_STATUSES = [
      {key:'todo',        label:'待办'},
      {key:'in_progress', label:'进行中'},
      {key:'review',      label:'评审'},
      {key:'done',        label:'完成'}
    ];
    var TB_PRIORITIES = {low:'低', normal:'普通', high:'高', urgent:'紧急'};
    function tb$(id){ return document.getElementById(id); }
    function tbBanner(msg, cls){
      var b = tb$('tb-banner'); if(!b) return;
      b.style.display = msg ? 'block' : 'none';
      b.textContent = msg || ''; b.className = 'team-banner ' + (cls||'');
    }
    function tbDueStr(ts){
      if(!ts) return '';
      try {
        var d = new Date(ts*1000);
        return d.toLocaleDateString() + ' ' + d.toLocaleTimeString();
      } catch(e){ return ''; }
    }
    function tbDueToTs(text){
      var s = String(text||'').trim(); if(!s) return null;
      var ts = Date.parse(s);
      if(isNaN(ts)) ts = Date.parse(s + 'T23:59:59');
      if(isNaN(ts)) return null;
      return ts/1000;
    }
    function tbLoad(){
      return tmApi('/api/team/tasks/list').then(function(j){
        var cols = tb$('tb-cols'); if(!cols) return;
        if(j.error || j.ok === false){ cols.innerHTML = '<div class="rp-empty">'+tmEsc(j.error||'任务板不可用')+'</div>'; return; }
        tbRender(j.tasks || [], j.stats || {});
      });
    }
    function tbRender(tasks, stats){
      var cols = tb$('tb-cols'); if(!cols) return;
      var total = 0, html = '';
      TB_STATUSES.forEach(function(s){
        var items = tasks.filter(function(t){ return t.status === s.key; });
        total += items.length;
        html += '<div class="tb-col" data-tb-status="'+s.key+'"><div class="tb-col-head">'+tmEsc(s.label)
          + ' <span class="tb-col-cnt">'+items.length+'</span></div>';
        if(!items.length){
          html += '<div class="rp-empty">空</div>';
        } else {
          items.forEach(function(t){ html += tbCard(t, s.key); });
        }
        html += '</div>';
      });
      cols.innerHTML = html;
      var st = tb$('tb-stats');
      if(st) st.textContent = '共 ' + (stats.total != null ? stats.total : total)
        + ' 项 · 逾期 ' + (stats.overdue || 0) + ' 项';
    }
    function tbCard(t, status){
      var pri = TB_PRIORITIES[t.priority] || tmEsc(String(t.priority||''));
      var acts = '';
      TB_STATUSES.forEach(function(s){
        if(s.key === status) return;
        acts += '<button class="rp-btn sm" data-tb-to="'+s.key+'" type="button">'+tmEsc(s.label)+'</button>';
      });
      acts += '<button class="rp-btn sm" data-tb-edit type="button">编辑</button>'
        + '<button class="rp-btn sm" data-tb-assign type="button">改派</button>'
        + '<button class="rp-btn sm danger" data-tb-del type="button">删除</button>';
      return '<div class="tb-card tb-pri-'+tmEsc(String(t.priority||'normal'))+'" draggable="true" data-tb-id="'+tmEsc(String(t.task_id))+'">'
        + '<div class="tb-card-head"><span class="tb-pri">'+pri+'</span>'
        + '<span class="tb-card-title">'+tmEsc(String(t.title))+'</span></div>'
        + (t.description ? '<div class="tb-card-desc">'+tmEsc(String(t.description))+'</div>' : '')
        + '<div class="tb-card-meta">'
        + '<span class="tb-who">'+tmEsc(String(t.assignee||'(未指派)'))+'</span>'
        + (t.due ? '<span class="tb-due'+((t.due < Date.now()/1000 && status!=='done')?' overdue':'')+'">截止 '+tmEsc(tbDueStr(t.due))+'</span>' : '')
        + '</div>'
        + '<div class="tb-card-acts">'+acts+'</div>'
        + '</div>';
    }
    function tbDo(ev){
      var card = ev.target.closest('[data-tb-id]'); if(!card) return;
      var id = card.getAttribute('data-tb-id');
      var btn = ev.target.closest('button'); if(!btn) return;
      var to = btn.getAttribute('data-tb-to');
      var post = function(path, payload, okMsg){
        tmApi(path, {method:'POST', headers:{'Content-Type':'application/json'},
                     body: JSON.stringify(payload||{})}).then(function(j){
          if(j.error || j.ok === false){ tbBanner('操作失败: '+(j.error||''), 'err'); return; }
          tbBanner(okMsg || '已更新', 'ok'); tbLoad();
        });
      };
      if(to){
        post('/api/team/tasks/transition', {task_id:id, status:to}, '已更新');
        return;
      }
      if(btn.getAttribute('data-tb-edit') !== null){
        var nt = prompt('新的任务标题 (留空不改):'); if(nt === null) return;
        var nd = prompt('新的描述 (留空不改):'); if(nd === null) return;
        var upd = {task_id:id};
        if(nt.trim()) upd.title = nt.trim();
        if(nd.trim()) upd.description = nd.trim();
        if(Object.keys(upd).length <= 1){ tbBanner('未改动', ''); return; }
        post('/api/team/tasks/update', upd, '已保存');
        return;
      }
      if(btn.getAttribute('data-tb-assign') !== null){
        var who = prompt('改派给哪个 member_id?'); if(who === null) return;
        post('/api/team/tasks/assign', {task_id:id, assignee:String(who||'').trim()}, '已改派');
        return;
      }
      if(btn.getAttribute('data-tb-del') !== null){
        if(!confirm('确定删除该任务?')) return;
        post('/api/team/tasks/delete', {task_id:id}, '已删除');
        return;
      }
    }
    function tbCreate(){
      var title = (tb$('tb-title')||{}).value || '';
      if(!title.trim()){ tbBanner('任务标题不能为空', 'err'); return; }
      tmApi('/api/team/tasks/create', {method:'POST', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({
          title:title,
          assignee:(tb$('tb-assignee')||{}).value||'',
          priority:(tb$('tb-priority')||{}).value||'normal',
          due:tbDueToTs((tb$('tb-due')||{}).value||'')
        })}).then(function(j){
        if(j.error || j.ok === false){ tbBanner('创建失败: '+(j.error||''), 'err'); return; }
        tbBanner('已创建', 'ok');
        var ti = tb$('tb-title'); if(ti) ti.value = '';
        var ta = tb$('tb-assignee'); if(ta) ta.value = '';
        tbLoad();
      });
    }
    function tbAudit(){
      var pane = tb$('tb-audit-pane'); if(!pane) return;
      pane.hidden = false;
      tmApi('/api/team/tasks/audit').then(function(j){
        if(j.error || j.ok === false){
          pane.innerHTML = '<div class="rp-empty">'+tmEsc(j.error||'审计不可用')+'</div>'; return;
        }
        var rows = (j.audit||[]).map(function(a){
          return '<div class="tb-audit-row"><span class="tb-audit-act">'+tmEsc(String(a.action||''))+'</span>'
            + '<span class="tb-audit-tid">'+tmEsc(String(a.task_id||''))+'</span>'
            + '<span class="tb-audit-who">'+tmEsc(String(a.actor||''))+'</span>'
            + '<span class="tb-audit-ts">'+tmEsc(tbDueStr(a.ts))+'</span></div>';
        }).join('') || '<div class="rp-empty">暂无审计记录</div>';
        pane.innerHTML = rows;
      });
    }
    // 任务板实时推送 (SSE): 进入任务板订阅, 离开关闭; 不可用则退回 tbLoad 轮询。
    var tbSse = null;
    function tbStartSse(){
      if(tbSse || typeof EventSource === 'undefined') return;
      try{ tbSse = new EventSource('/api/team/tasks/events'); }catch(e){ tbSse = null; return; }
      tbSse.onmessage = function(ev){
        try{
          var d = JSON.parse(ev.data);
          if(!d || d.type === 'ping' || !d.tasks) return;
          tbRender(d.tasks, d.stats || {});
        }catch(e){}
      };
      tbSse.onerror = function(){ /* 浏览器自动重连; tbLoad 仍作兜底 */ };
    }
    function tbStopSse(){
      if(!tbSse) return;
      try{ tbSse.close(); }catch(e){}
      tbSse = null;
    }
    function tbShowPane(which){
      var paneB = tb$('tm-pane'), paneK = tb$('tb-pane');
      if(!paneB || !paneK) return;
      var showTasks = (which === 'tasks');
      paneB.hidden = showTasks; paneK.hidden = !showTasks;
      var b1 = tb$('tm-tab-board'), b2 = tb$('tm-tab-tasks');
      if(b1) b1.className = 'rp-btn sm tm-tab' + (showTasks ? '' : ' active');
      if(b2) b2.className = 'rp-btn sm tm-tab' + (showTasks ? ' active' : '');
      if(showTasks){ tbLoad(); tbStartSse(); }
      else { tbStopSse(); }
    }
    function tbBind(){
      var bc = tb$('tb-btn-create'); if(bc) bc.addEventListener('click', tbCreate);
      var cols = tb$('tb-cols');
      if(cols){
        cols.addEventListener('click', tbDo);
        cols.addEventListener('dragstart', function(ev){
          var card = ev.target.closest('[data-tb-id]'); if(!card) return;
          try{ ev.dataTransfer.setData('text/plain', card.getAttribute('data-tb-id')); }catch(e){}
          ev.dataTransfer.effectAllowed = 'move';
          card.classList.add('dragging');
        });
        cols.addEventListener('dragend', function(ev){
          var card = ev.target.closest('[data-tb-id]'); if(card) card.classList.remove('dragging');
        });
        cols.addEventListener('dragover', function(ev){
          var col = ev.target.closest('[data-tb-status]'); if(!col) return;
          ev.preventDefault(); col.classList.add('drop-hover');
        });
        cols.addEventListener('dragleave', function(ev){
          var col = ev.target.closest('[data-tb-status]'); if(col) col.classList.remove('drop-hover');
        });
        cols.addEventListener('drop', function(ev){
          var col = ev.target.closest('[data-tb-status]'); if(!col) return;
          ev.preventDefault(); col.classList.remove('drop-hover');
          var id, to = col.getAttribute('data-tb-status');
          try{ id = ev.dataTransfer.getData('text/plain'); }catch(e){ id = ''; }
          if(!id || !to) return;
          tmApi('/api/team/tasks/transition', {method:'POST', headers:{'Content-Type':'application/json'},
            body: JSON.stringify({task_id:id, status:to})}).then(function(j){
            if(j.error || j.ok === false){ tbBanner('移动失败: '+(j.error||''), 'err'); return; }
            tbBanner('已移动', 'ok'); tbLoad();
          });
        });
      }
      var au = tb$('tb-btn-audit'); if(au) au.addEventListener('click', tbAudit);
      var t1 = tb$('tm-tab-board'); if(t1) t1.addEventListener('click', function(){ tbShowPane('board'); });
      var t2 = tb$('tm-tab-tasks'); if(t2) t2.addEventListener('click', function(){ tbShowPane('tasks'); });
      tbBound = true;
    }
    var tbBound = false;

    // ====== 媒体工作流 (Comfy-UI 式队列) ======
    var mqKind = 't2i';
    var mqTimer = null;
    var mqKinds = {
      t2i: {label:'文生图', ext:'png', flds:['prompt','dur','wh','ar','prov']},
      t2v: {label:'文生视频', ext:'mp4', flds:['prompt','dur','ar','prov']},
      i2v: {label:'图生视频', ext:'mp4', flds:['prompt','image','dur','ar','prov']},
      tts: {label:'语音合成', ext:'wav', flds:['text','dur','prov']},
      music:{label:'音乐合成', ext:'wav', flds:['freq','wave','dur']}
    };
    function md$(id){ return document.getElementById(id); }
    function mdBanner(msg, cls){
      var b = md$('md-banner'); if(!b) return;
      b.style.display = msg ? 'block' : 'none';
      b.textContent = msg || ''; b.className = 'team-banner ' + (cls||'');
    }
    function mdSetKind(k){
      mqKind = k;
      var ks = document.querySelectorAll('#md-kinds .md-kind');
      for(var i=0;i<ks.length;i++){
        ks[i].className = 'md-kind' + (ks[i].getAttribute('data-kind') === k ? ' active' : '');
      }
      var want = (mqKinds[k]||{}).flds || [];
      function show(id, on){ var el = md$(id); if(el) el.hidden = !on; }
      show('md-fld-image', want.indexOf('image')>=0);
      show('md-fld-text', want.indexOf('text')>=0);
      show('md-fld-freq', want.indexOf('freq')>=0);
      show('md-fld-wave', want.indexOf('wave')>=0);
      show('md-fld-ar', want.indexOf('ar')>=0);
      show('md-fld-wh', want.indexOf('wh')>=0);
    }
    function mdOutPath(){
      var k = (mqKinds[mqKind]||{});
      var ext = k.ext || 'bin';
      return 'media/mq_' + mqKind + '_' + Date.now() + '.' + ext;
    }
    function mdSubmit(){
      var kind = mqKind;
      var params = {};
      if(kind === 't2i'){
        params.prompt = (md$('md-prompt')||{}).value || '';
        params.width = parseInt((md$('md-width')||{}).value, 10) || 1024;
        params.height = parseInt((md$('md-height')||{}).value, 10) || 1024;
      } else if(kind === 't2v'){
        params.prompt = (md$('md-prompt')||{}).value || '';
      } else if(kind === 'i2v'){
        params.prompt = (md$('md-prompt')||{}).value || '';
        params.image_path = (md$('md-image')||{}).value || '';
      } else if(kind === 'tts'){
        params.text = (md$('md-text')||{}).value || '';
      } else if(kind === 'music'){
        params.freq = parseFloat((md$('md-freq')||{}).value) || 440;
        params.waveform = (md$('md-wave')||{}).value || 'sine';
      }
      params.provider = (md$('md-provider')||{}).value || 'auto';
      params.model = (md$('md-model')||{}).value || '';
      if(kind === 't2v' || kind === 'i2v') params.aspect_ratio = (md$('md-ar')||{}).value || '16:9';
      if(kind !== 'music') params.duration = parseFloat((md$('md-duration')||{}).value) || 5.0;
      params.out_path = mdOutPath();
      mdBanner('');
      tmApi('/api/media/submit', {method:'POST', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({kind:kind, params:params})}).then(function(j){
        if(j.error || j.ok === false){ mdBanner('提交失败: '+(j.error||''), 'err'); return; }
        mdBanner('已入队: '+j.job_id, 'ok');
        mqLoad();
      });
    }
    function mdStatusBadge(st){
      var cls = (st==='pending'||st==='running'||st==='done'||st==='error'||st==='cancelled') ? st : 'pending';
      return '<span class="md-st '+cls+'">'+tmEsc(st||'pending')+'</span>';
    }
    function mdPreview(job){
      var op = (job.params||{}).out_path || '';
      var rel = op.indexOf('media/') === 0 ? op.slice(6) : '';
      if(!rel) return '';
      var url = '/api/media?path=' + encodeURIComponent(rel);
      var kind = job.kind;
      if(kind === 't2i') return '<div class="md-preview"><img src="'+url+'" alt="preview" /></div>';
      if(kind === 't2v' || kind === 'i2v') return '<div class="md-preview"><video src="'+url+'" controls></video></div>';
      if(kind === 'tts' || kind === 'music') return '<div class="md-preview"><audio src="'+url+'" controls></audio></div>';
      return '';
    }
    function mdJobCard(job){
      var pj = job.params || {};
      var head = '<div class="md-job-head">'
        + '<span class="md-job-kind">'+tmEsc(job.kind)+'</span>'
        + '<span class="md-job-id">'+tmEsc(job.id)+'</span>'
        + mdStatusBadge(job.status)
        + '<span class="md-job-elapsed">'+tmEsc(tmTimeStr(job.created_at))+'</span></div>';
      var params = '';
      if(pj.prompt) params += ' prompt=' + tmEsc(pj.prompt);
      if(pj.text) params += ' text=' + tmEsc(pj.text);
      if(pj.out_path) params += ' out=' + tmEsc(pj.out_path);
      var err = job.error ? '<div class="md-job-err">'+tmEsc(job.error)+'</div>' : '';
      var prog = '';
      if(job.status === 'running' || job.status === 'pending'){
        var pct = Math.max(0, Math.min(1, (job.progress==null?0:job.progress)));
        var stage = job.stage ? tmEsc(job.stage) : (job.status==='pending'?'排队中':'运行中');
        prog = '<div class="md-job-prog">'
          + '<div class="md-job-bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="'+Math.round(pct*100)+'">'
          + '<span style="width:'+(pct*100).toFixed(0)+'%"></span></div>'
          + '<div class="md-job-stage">'+stage+' · '+Math.round(pct*100)+'%</div></div>';
      } else if(job.status === 'done' && job.stage){
        prog = '<div class="md-job-stage">'+tmEsc(job.stage)+'</div>';
      }
      var acts = '';
      if(job.status === 'pending' || job.status === 'running'){
        acts = '<div class="md-job-acts"><button class="rp-btn sm" data-md-cancel="'+tmEsc(job.id)+'" type="button">取消</button></div>';
      }
      return '<div class="md-job" data-md-id="'+tmEsc(job.id)+'">' + head
        + (params ? '<div class="md-job-params">'+params+'</div>' : '')
        + err + prog + (job.status === 'done' ? mdPreview(job) : '') + acts + '</div>';
    }
    function mqRender(jobs, stats){
      var q = md$('md-queue'); if(!q) return;
      if(!jobs || !jobs.length){
        q.innerHTML = '<div class="rp-empty">队列为空 — 左侧选择一个工作流并提交</div>';
      } else {
        q.innerHTML = jobs.map(mdJobCard).join('');
      }
      var st = md$('md-stats'); if(st){
        var s = stats || {};
        st.textContent = '共 ' + (s.total||0) + ' · 运行 ' + (s.running||0)
          + ' · 等待 ' + (s.pending||0) + ' · 完成 ' + (s.done||0);
      }
    }
    function mqLoad(){
      return tmApi('/api/media/jobs?limit=50').then(function(j){
        if(j.error || j.ok === false){ mqRender([], {}); return; }
        mqRender(j.jobs || [], j.stats || {});
      });
    }
    function mqDo(ev){
      var btn = ev.target.closest ? ev.target.closest('button') : null;
      if(!btn) return;
      var jid = btn.getAttribute('data-md-cancel');
      if(jid){
        tmApi('/api/media/cancel', {method:'POST', headers:{'Content-Type':'application/json'},
          body: JSON.stringify({job_id:jid})}).then(function(j){
          if(j.error || j.ok === false){ mdBanner('取消失败: '+(j.error||''), 'err'); return; }
          mqLoad();
        });
      }
    }
    function mqStartPoll(){
      if(mqTimer){ clearInterval(mqTimer); mqTimer = null; }
      mqTimer = setInterval(mqLoad, 2500);
    }
    function mqStopPoll(){
      if(mqTimer){ clearInterval(mqTimer); mqTimer = null; }
    }
    function mdBind(){
      var ks = document.querySelectorAll('#md-kinds .md-kind');
      for(var i=0;i<ks.length;i++){
        (function(btn){
          btn.addEventListener('click', function(){ mdSetKind(btn.getAttribute('data-kind')); });
        })(ks[i]);
      }
      var sub = md$('md-btn-submit'); if(sub) sub.addEventListener('click', mdSubmit);
      var g = md$('md-btn-graph'); if(g) g.addEventListener('click', function(){
        window.open('/web/graph', '_blank');
      });
      var clr = md$('md-btn-clear'); if(clr) clr.addEventListener('click', function(){
        tmApi('/api/media/clear', {method:'POST'}).then(function(){ mqLoad(); });
      });
      var q = md$('md-queue'); if(q) q.addEventListener('click', mqDo);
      mdSetKind(mqKind);
      mqBound = true;
    }
    var mqBound = false;

    // ====== 团组面板 (v0.4.2) ======
    var tgBound = false;
    function tg$(id){ return document.getElementById(id); }
    function tgApi(url, opt){
      return fetch(url, opt).then(function(r){
        return r.json().catch(function(){return {};}).then(function(j){
          if(!r.ok && !j.error) j.error = 'HTTP '+r.status;
          return j;
        });
      }).catch(function(e){ return {error: String(e && e.message || e)}; });
    }
    function tgPost(path, payload){
      return tgApi(path, { method:'POST', headers:{'Content-Type':'application/json'},
                           body: JSON.stringify(payload||{}) });
    }
    function tgBanner(msg, cls){
      var b = tg$('tg-banner'); if(!b) return;
      b.style.display = msg ? 'block' : 'none';
      b.textContent = msg || ''; b.className = 'team-banner ' + (cls||'');
    }
    function tgToggle(open){
      var panel = tg$('tg-panel');
      if(!panel) return;
      panel.hidden = !open;
      if(open){ tgRefresh(); loadNewToday(); }
    }
    function tgRender(snapshot){
      var g = snapshot.group || {};
      var created = !!g.created;
      tg$('tg-empty').hidden = created;
      tg$('tg-body').hidden = !created;
      if(!created) return;
      // 成员
      var members = snapshot.members || [];
      var mc = tg$('tg-mcount'); if(mc) mc.textContent = '(' + members.filter(function(m){return !m.revoked;}).length + '/' + (g.max_members||100) + ')';
      var mh = '';
      members.forEach(function(m){
        if(m.revoked){
          mh += '<div class="tg-item"><span class="tg-mono">'+tmEsc(m.member_id)+'</span><span class="tg-revoked">已移除</span></div>';
        } else {
          mh += '<div class="tg-item"><span class="tg-mono">'+tmEsc(m.member_id)+'</span>'
            + '<span>'+tmEsc(m.display_name||'')+'</span>'
            + '<span class="tg-role">'+tmEsc(m.role||'member')+'</span>';
          if(m.role !== 'owner') mh += '<button class="rp-btn sm" data-tg-revoke-member="'+tmEsc(m.member_id)+'" type="button">移除</button>';
          mh += '</div>';
        }
      });
      tg$('tg-members').innerHTML = mh || '<div class="rp-empty">暂无成员</div>';
      // 供应商
      var providers = snapshot.providers || [];
      var ph = '';
      providers.forEach(function(p){
        ph += '<div class="tg-item"><span class="tg-mono">'+tmEsc(p.provider_id)+'</span>'
          + '<span class="tg-mono tg-hint">'+tmEsc(p.key_fingerprint||'')+'</span></div>';
      });
      tg$('tg-providers').innerHTML = ph || '<div class="rp-empty">暂无供应商</div>';
      // 授权
      var grants = snapshot.grants || [];
      var gh = '';
      var now = Date.now()/1000;
      grants.forEach(function(gr){
        var expired = gr.expires_at && now > gr.expires_at;
        var st = gr.revoked ? '<span class="tg-revoked">已撤销</span>'
               : expired ? '<span class="tg-revoked">已过期</span>'
               : '<span class="tg-role">有效</span>';
        gh += '<div class="tg-item"><span class="tg-mono">'+tmEsc(gr.provider)+'</span>'
          + '<span class="tg-mono">→'+tmEsc(gr.member)+'</span>'
          + '<span class="tg-hint">'+tmEsc(gr.days)+'天</span>'
          + st
          + (!gr.revoked && !expired ? '<button class="rp-btn sm" data-tg-revoke-grant="'+tmEsc(gr.grant_id)+'" type="button">撤销</button>' : '')
          + '</div>';
      });
      tg$('tg-grants').innerHTML = gh || '<div class="rp-empty">暂无授权</div>';
      // 能力矩阵
      var caps = snapshot.capabilities || [];
      var cc = tg$('tg-ccount'); if(cc) cc.textContent = '(' + caps.filter(function(c){return c.enabled;}).length + '/' + caps.length + ')';
      var ch = '';
      caps.forEach(function(c){
        var dot = c.enabled ? 'on' : (c.restricted ? 'rest' : 'off');
        ch += '<div class="tg-cap"><span class="tg-cap-dot '+dot+'"></span>'
          + '<div class="tg-cap-meta"><div class="tg-cap-name">'+tmEsc(c.name)+'</div>'
          + '<div class="tg-cap-src">'+tmEsc(c.source||'')+'</div>'
          + '<div class="tg-cap-desc">'+tmEsc(c.description||'')+'</div></div></div>';
      });
      tg$('tg-caps').innerHTML = ch || '<div class="rp-empty">无能力</div>';
    }
    function tgRefresh(){
      return tgApi('/api/teamgroup/snapshot').then(function(j){
        if(j.error){ tgBanner(j.error, 'err'); return; }
        tgBanner('');
        tgRender(j);
      });
    }
    /* ===== 今日新增: 专家团图标动画 + Agent-of-Agents 图标 ===== */
    function nxIconSvg(inner){
      return '<svg viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg" fill="none" aria-hidden="true">'+inner+'</svg>';
    }
    function nxDefaultIco(name){
      /* 无图标回退: 首字母圆点 */
      var ch=(name||'?').charAt(0).toUpperCase();
      return nxIconSvg('<circle cx="12" cy="12" r="10" fill="#7A9C22" opacity="0.2"/>'
        +'<text x="12" y="16.5" text-anchor="middle" font-size="12" font-weight="bold" fill="#5F6B43" font-family="sans-serif">'+ch+'</text>');
    }
    function nxRenderExperts(list){
      var el=document.getElementById('nx-experts'); if(!el) return;
      var h='';
      (list||[]).forEach(function(e){
        var ico = e.icon ? nxIconSvg(e.icon) : nxDefaultIco(e.name);
        h += '<div class="nx-item"><div class="nx-ico"><div class="'+(e.anim||'')+'">'+ico+'</div></div>'
          + '<div class="nx-meta"><div class="nx-name">'+tmEsc(e.name)+'</div>'
          + '<div class="nx-sub">'+tmEsc(e.role_name||'')+' · '+tmEsc(e.personality_name||'')+'</div></div></div>';
      });
      el.innerHTML = h || '<div class="rp-empty">暂无专家</div>';
    }
    function nxRenderAgents(list){
      var el=document.getElementById('nx-agents'); if(!el) return;
      var h='';
      (list||[]).forEach(function(a){
        var ico = a.icon ? nxIconSvg(a.icon) : nxDefaultIco(a.name);
        var st = a.healthy ? '<span class="tg-role">就绪</span>' : '<span class="tg-hint">未安装</span>';
        h += '<div class="nx-item"><div class="nx-ico">'+ico+'</div>'
          + '<div class="nx-meta"><div class="nx-name">'+tmEsc(a.name)+'</div>'
          + '<div class="nx-sub">'+tmEsc(a.version||a.description||'')+' '+st+'</div></div></div>';
      });
      el.innerHTML = h || '<div class="rp-empty">暂无 Agent</div>';
    }
    function loadNewToday(){
      return Promise.all([
        fetch('/api/experts/registry').then(function(r){return r.json();}).catch(function(){return {experts:[]};}),
        fetch('/api/agents/registry').then(function(r){return r.json();}).catch(function(){return {agents:[]};})
      ]).then(function(rs){
        nxRenderExperts((rs[0]&&rs[0].experts)||[]);
        nxRenderAgents((rs[1]&&rs[1].agents)||[]);
      });
    }
    function tgCreate(){
      var name = (tg$('tg-name')||{}).value || '';
      var owner = (tg$('tg-owner')||{}).value || '';
      if(!name || !owner){ tgBanner('团组名称和团主 member_id 不能为空', 'err'); return; }
      tgPost('/api/teamgroup/create', {name:name, owner_member_id:owner}).then(function(j){
        if(j.error || j.ok===false){ tgBanner(j.error||'创建失败', 'err'); return; }
        tgBanner('团组已创建', 'ok');
        tgRefresh();
      });
    }
    function tgBind(){
      var bo = tg$('tg-btn-open'); if(bo) bo.addEventListener('click', function(){ tgToggle(tg$('tg-panel').hidden); });
      var bc = tg$('tg-btn-close'); if(bc) bc.addEventListener('click', function(){ tgToggle(false); });
      var bcr = tg$('tg-btn-create'); if(bcr) bcr.addEventListener('click', tgCreate);
      var bam = tg$('tg-btn-addmember'); if(bam) bam.addEventListener('click', function(){
        var id = (tg$('tg-m-id')||{}).value||'', role = (tg$('tg-m-role')||{}).value||'member';
        if(!id){ tgBanner('member_id 不能为空', 'err'); return; }
        tgPost('/api/teamgroup/member/add', {member_id:id, display_name:id, role:role, actor:(tg$('tg-owner')||{}).value||''}).then(function(j){
          if(j.error||j.ok===false){ tgBanner(j.error||'添加失败', 'err'); return; }
          tg$('tg-m-id').value=''; tgBanner('成员已加入','ok'); tgRefresh();
        });
      });
      var brp = tg$('tg-btn-regprovider'); if(brp) brp.addEventListener('click', function(){
        var pid=(tg$('tg-p-id')||{}).value||'', fp=(tg$('tg-p-fp')||{}).value||'';
        if(!pid||!fp){ tgBanner('provider_id 和指纹不能为空', 'err'); return; }
        tgPost('/api/teamgroup/provider/register', {provider_id:pid, key_fingerprint:fp, owner:(tg$('tg-owner')||{}).value||''}).then(function(j){
          if(j.error||j.ok===false){ tgBanner(j.error||'登记失败', 'err'); return; }
          tg$('tg-p-id').value=''; tg$('tg-p-fp').value=''; tgBanner('供应商已登记','ok'); tgRefresh();
        });
      });
      var big = tg$('tg-btn-issuegrant'); if(big) big.addEventListener('click', function(){
        var pid=(tg$('tg-g-prov')||{}).value||'', mem=(tg$('tg-g-member')||{}).value||'', days=parseInt((tg$('tg-g-days')||{}).value||'0',10);
        if(!pid||!mem||!days){ tgBanner('供应商/成员/天数都要填', 'err'); return; }
        if(days>90){ tgBanner('授权时限最长 90 天', 'err'); return; }
        tgPost('/api/teamgroup/grant/issue', {provider_id:pid, member:mem, days:days, owner:(tg$('tg-owner')||{}).value||''}).then(function(j){
          if(j.error||j.ok===false){ tgBanner(j.error||'签发失败', 'err'); return; }
          tgBanner('授权已签发','ok'); tgRefresh();
        });
      });
      // 委托: 撤销成员/授权
      tg$('tg-body').addEventListener('click', function(ev){
        var t = ev.target.closest('button'); if(!t) return;
        var rm = t.getAttribute('data-tg-revoke-member');
        var rg = t.getAttribute('data-tg-revoke-grant');
        if(rm){
          tgPost('/api/teamgroup/member/revoke', {member_id:rm, actor:(tg$('tg-owner')||{}).value||''}).then(tgRefresh);
        } else if(rg){
          tgPost('/api/teamgroup/grant/revoke', {grant_id:rg, actor:(tg$('tg-owner')||{}).value||''}).then(tgRefresh);
        }
      });
      tgBound = true;
    }
    var tmBound = false;
    App.onView('team', function(){
      if(!tmBound) tmBind();
      if(!tgBound) tgBind();
      if(!tbBound) tbBind();
      tmCheckStatus().then(tmLoadBoard);
      if(!tmTimer){
        var auto = tm$('tm-auto');
        if(auto && auto.checked) tmTimer = setInterval(tmLoadBoard, 5000);
      }
    });

    // ====== 媒体工作流 (Comfy-UI 式队列) 视图 ======
    App.onView('media', function(){
      if(!mqBound) mdBind();
      mqLoad();
      mqStartPoll();
    });

    // ====== MotionHarness 节点编辑器 (动画视图) ======
    // ComfyUI 风格节点图: 左调色板 / 中画布(SVG 连线) / 右检查器+项目+场景
    // 缓动字段 (命名缓动 + cubic-bezier; 曲线编辑器在检查器底部可视编辑)
    var MH_EASE = ['ease','select:linear,easeout,easein,easeinout,easeoutback,easeoutbounce,easeoutelastic,easeinoutback,cubic-bezier','缓动'];
    var MH_TYPES = {
      Code:        {label:'Code',        fields:[['code','textarea','源代码'],['lang','text','语言 (如 python)'],['start','num','start (s)'],['duration','num','duration (s)'],MH_EASE.slice()]},
      Highlight:   {label:'Highlight',   fields:[['lines','text','行 (如 1,3-5)'],['color','text','高亮色'],['start','num','start (s)'],['duration','num','duration (s)'],MH_EASE.slice()]},
      Typewriter:  {label:'Typewriter',  fields:[['cps','num','chars/sec'],['start','num','start (s)'],['duration','num','duration (s)'],MH_EASE.slice()]},
      DataFlow:    {label:'DataFlow',    fields:[['steps','textarea','每行: A -> B: 标签'],['start','num','start (s)'],['duration','num','duration (s)'],MH_EASE.slice()]},
      Caption:     {label:'Caption',     fields:[['text','text','字幕文本'],['start','num','start (s)'],['duration','num','duration (s)'],MH_EASE.slice()]},
      Transition:  {label:'Transition',  fields:[['kind','select:fade,slide','类型'],['start','num','start (s)'],['duration','num','duration (s)'],MH_EASE.slice()]},
      Background:  {label:'Background',  fields:[['colors','text','颜色 (逗号分隔)'],['direction','text','方向 (135deg)']]},
      Image:       {label:'Image',       fields:[['path','text','图片路径 (相对工作区)'],['x','num','x'],['y','num','y'],['w','num','w'],['h','num','h'],['fit','select:contain,cover','fit'],['opacity','num','不透明度 (0-1)'],['start','num','start (s)'],['duration','num','duration (s)'],MH_EASE.slice()]},
      Chart:       {label:'Chart',       fields:[['chart_type','select:bar,line','图表类型'],['data','textarea','每行: 标签,数值'],['x','num','x'],['y','num','y'],['w','num','w'],['h','num','h'],['accent','text','强调色'],['start','num','start (s)'],['duration','num','duration (s)'],MH_EASE.slice()]},
      Caption2:    {label:'CaptionBar',  fields:[['text','textarea','字幕文本'],['effect','select:fade,typewriter,slide','效果'],['font_size','num','字号'],['bg_opacity','num','背景不透明度'],['start','num','start (s)'],['duration','num','duration (s)'],MH_EASE.slice()]},
      Logo:        {label:'Logo',        fields:[['text','text','Logo 文字'],['position','select:top_left,top_right,bottom_left,bottom_right,center','位置'],['font_size','num','字号'],['badge','select:0,1','圆形徽章'],['opacity','num','不透明度'],['start','num','start (s)'],['duration','num','duration (s)'],MH_EASE.slice()]},
      Particles:   {label:'Particles',   fields:[['count','num','粒子数'],['origin','select:center,top,bottom','原点'],['spread','num','扩散半径'],['life','num','寿命 (s)'],['color','text','颜色'],['stagger','num','错峰总时长 (s, 0=齐发)'],['stagger_from','select:start,center,end','错峰起点'],['stagger_each','num','相邻间隔 (s, 0=按总时长均分)'],['start','num','start (s)'],['duration','num','duration (s)'],MH_EASE.slice()]},
      Kinetic:     {label:'Kinetic',     fields:[['text','text','文本'],['mode','select:char,scale,rotate','模式'],['font_size','num','字号'],['color','text','颜色'],['stagger','num','错峰总时长 (s)'],['stagger_from','select:start,center,end','错峰起点'],['stagger_each','num','相邻间隔 (s, 0=按总时长均分)'],['start','num','start (s)'],['duration','num','duration (s)'],MH_EASE.slice()]},
      Export:      {label:'Export',      fields:[['resolution','text','分辨率 (1920x1080)'],['fps','num','fps'],['codec','select:h264,hevc,prores','编码']]}
    };
    var mhG = {nodes:[], edges:[], nextId:1, sel:null};
    var mhView = {tx:0, ty:0, scale:1};
    var mhProjectId = null;
    var mhEnterInit = false;
    var mhJobTimer = null;
    var SVGNS = 'http://www.w3.org/2000/svg';

    function mh$(id){ return document.getElementById(id); }
    function mhDef(type){ return MH_TYPES[type] || {label:type, fields:[]}; }
    // 无输入口的节点 (Background/Export); 无输出口的 (Export)
    function mhNoIn(type){ return type==='Background' || type==='Export'; }
    function mhNoOut(type){ return type==='Export'; }

    function mhSetView(){
      var inner = mh$('mh-canvas-inner');
      if(inner) inner.style.transform = 'translate('+mhView.tx+'px,'+mhView.ty+'px) scale('+mhView.scale+')';
    }
    function mhNodeById(id){
      for(var i=0;i<mhG.nodes.length;i++){ if(mhG.nodes[i].id===id) return mhG.nodes[i]; }
      return null;
    }
    function mhPortCenter(node, dir){
      // 估计端口在 canvas-inner 坐标里的中心 (相对节点左上角)
      var nx = node.x, ny = node.y;
      if(dir==='out') return {x: nx + 186, y: ny + 18};
      return {x: nx - 4, y: ny + 18};
    }
    function mhBezier(a, b){
      var dx = Math.max(30, Math.abs(b.x-a.x)*0.45);
      return 'M '+a.x+' '+a.y+' C '+(a.x+dx)+' '+a.y+', '+(b.x-dx)+' '+b.y+', '+b.x+' '+b.y;
    }
    function mhDrawEdges(){
      var svg = mh$('mh-svg'); if(!svg) return;
      while(svg.firstChild) svg.removeChild(svg.firstChild);
      for(var i=0;i<mhG.edges.length;i++){
        var e = mhG.edges[i];
        var a = mhNodeById(e.from.node), b = mhNodeById(e.to.node);
        if(!a||!b) continue;
        var p = document.createElementNS(SVGNS,'path');
        p.setAttribute('class','edge'+(mhG.sel && mhG.sel.kind==='edge' && mhG.sel.id===i?' selected':''));
        p.setAttribute('d', mhBezier(mhPortCenter(a,'out'), mhPortCenter(b,'in')));
        p.dataset.edge = String(i);
        svg.appendChild(p);
      }
    }
    function mhParamPreview(n){
      var t=n.type, p=n.params;
      if(t==='Code') return (p.code||'').split('\n')[0].slice(0,22);
      if(t==='Highlight') return '行 '+(p.lines||'')+' '+(p.color||'');
      if(t==='Typewriter') return (p.cps||0)+' 字符/秒';
      if(t==='DataFlow') return ((p.steps||'').split('\n')[0]||'').slice(0,22);
      if(t==='Caption') return (p.text||'').slice(0,22);
      if(t==='Transition') return (p.kind||'fade');
      if(t==='Background') return (p.colors||'').slice(0,22);
      if(t==='Export') return (p.resolution||'')+' '+(p.fps||'')+'fps';
      return '';
    }
    function mhRenderNodes(){
      var inner = mh$('mh-canvas-inner'); if(!inner) return;
      // 移除旧节点 div (保留 svg)
      var olds = inner.querySelectorAll('.mh-node');
      for(var i=olds.length-1;i>=0;i--) olds[i].parentNode.removeChild(olds[i]);
      mhG.nodes.forEach(function(n){
        var d = document.createElement('div');
        d.className = 'mh-node' + (mhNoIn(n.type)?' no-in':'') + (mhNoOut(n.type)?' no-out':'') + (mhG.sel&&mhG.sel.kind==='node'&&mhG.sel.id===n.id?' selected':'');
        d.style.left = n.x+'px'; d.style.top = n.y+'px';
        d.dataset.node = n.id; d.dataset.type = n.type;
        d.innerHTML = '<div class="mh-node-head"><span class="nd"></span><span class="nt">'+mhDef(n.type).label+' #'+n.id+'</span></div>'+
                      '<div class="mh-node-body"></div>'+
                      '<span class="mh-port port-in" data-dir="in" data-node="'+n.id+'"></span>'+
                      '<span class="mh-port port-out" data-dir="out" data-node="'+n.id+'"></span>';
        d.querySelector('.mh-node-body').textContent = mhParamPreview(n);
        inner.appendChild(d);
      });
      mhDrawEdges();
    }
    function mhRenderInspector(){
      var body = mh$('mh-inspector-body'); if(!body) return;
      body.innerHTML = '';
      var sel = mhG.sel;
      if(!sel || sel.kind!=='node'){
        body.innerHTML = '<div class="mh-empty">未选中节点</div>'; return;
      }
      var n = mhNodeById(sel.id);
      if(!n){ body.innerHTML = '<div class="mh-empty">节点已删除</div>'; return; }
      var def = mhDef(n.type);
      def.fields.forEach(function(f){
        var key=f[0], kind=f[1], label=f[2];
        var wrap = document.createElement('div'); wrap.className='mh-field';
        var lab = document.createElement('label'); lab.textContent = label;
        var cur = n.params[key];
        var inp;
        if(kind==='textarea'){ inp = document.createElement('textarea'); inp.value = cur==null?'':String(cur); }
        else if(kind.indexOf('select:')===0){
          inp = document.createElement('select');
          kind.slice(7).split(',').forEach(function(opt){
            var o=document.createElement('option'); o.value=opt; o.textContent=opt;
            if(String(cur)===opt) o.selected=true; inp.appendChild(o);
          });
        } else {
          inp = document.createElement('input');
          inp.type = (kind==='num')?'number':'text';
          inp.value = cur==null?'':String(cur);
        }
        if(key==='ease') inp.id = 'mh-ease-select';
        function upd(){
          var v = inp.value;
          n.params[key] = (kind==='num') ? (parseFloat(v)||0) : v;
          // 选命名缓动 → 丢弃曲线四点 (后端 ease_cubic 优先, 不清会盖住命名缓动);
          // 选 cubic-bezier → 无四点时给一条 CSS ease-in-out 默认曲线。
          if(key==='ease'){
            if(v!=='cubic-bezier'){ delete n.params.ease_cubic; }
            else if(!Array.isArray(n.params.ease_cubic)){ n.params.ease_cubic=[0.42,0,0.58,1]; }
            mhRenderInspector();
          }
          mhRenderNodes();
        }
        inp.addEventListener('input', upd);
        inp.addEventListener('change', upd);
        wrap.appendChild(lab); wrap.appendChild(inp);
        body.appendChild(wrap);
      });
      // cubic-bezier 曲线编辑器 (可视编辑缓动): 仅对带缓动字段的节点显示。
      if(def.fields.some(function(f){ return f[0]==='ease'; })){
        var cw = document.createElement('div'); cw.className='mh-field';
        var cl = document.createElement('label'); cl.textContent='缓动曲线 (cubic-bezier)';
        var cv = document.createElement('canvas');
        cv.id='mh-curve'; cv.width=220; cv.height=160;
        cv.style.cssText='width:100%;height:auto;background:var(--color-bg);border:1px solid var(--color-line);border-radius:6px;touch-action:none;cursor:crosshair';
        cw.appendChild(cl); cw.appendChild(cv);
        body.appendChild(cw);
        mhDrawCurve(cv, n);
        mhBindCurve(cv, n);
      }
    }
    // ---- cubic-bezier 曲线编辑器: 两个控制点可拖, 写入 params.ease_cubic ----
    var MH_CURVE_PAD = 20;
    function mhCurvePoints(n){
      var c = n.params.ease_cubic;
      if(Array.isArray(c) && c.length===4){
        return c.map(function(v){ var f=parseFloat(v); return isNaN(f)?0:f; });
      }
      // 无曲线四点: cubic-bezier 模式给 CSS ease-in-out 默认; 其余画对角线 (线性示意)
      if(n.params.ease==='cubic-bezier') return [0.42,0,0.58,1];
      return [0,0,1,1];
    }
    function mhCurveXY(cv, x, y){
      var P=MH_CURVE_PAD;
      return [P + x*(cv.width-2*P), cv.height-P - y*(cv.height-2*P)];
    }
    function mhDrawCurve(cv, n){
      var ctx = cv.getContext && cv.getContext('2d'); if(!ctx) return;
      var W=cv.width, H=cv.height, P=MH_CURVE_PAD;
      ctx.clearRect(0,0,W,H);
      ctx.strokeStyle='rgba(148,163,184,0.35)'; ctx.lineWidth=1;
      ctx.beginPath(); ctx.moveTo(P,H-P); ctx.lineTo(W-P,H-P); ctx.moveTo(P,P); ctx.lineTo(P,H-P); ctx.stroke();
      var c=mhCurvePoints(n);
      var p0=mhCurveXY(cv,0,0), p3=mhCurveXY(cv,1,1);
      var p1=mhCurveXY(cv,c[0],c[1]), p2=mhCurveXY(cv,c[2],c[3]);
      ctx.strokeStyle='#4FC3F7'; ctx.lineWidth=2; ctx.beginPath();
      ctx.moveTo(p0[0],p0[1]); ctx.bezierCurveTo(p1[0],p1[1],p2[0],p2[1],p3[0],p3[1]); ctx.stroke();
      ctx.strokeStyle='rgba(79,195,247,0.5)'; ctx.lineWidth=1; ctx.beginPath();
      ctx.moveTo(p0[0],p0[1]); ctx.lineTo(p1[0],p1[1]);
      ctx.moveTo(p3[0],p3[1]); ctx.lineTo(p2[0],p2[1]); ctx.stroke();
      [p1,p2].forEach(function(pt){ ctx.fillStyle='#4FC3F7'; ctx.beginPath(); ctx.arc(pt[0],pt[1],5,0,Math.PI*2); ctx.fill(); });
      ctx.fillStyle='rgba(148,163,184,0.95)'; ctx.font='10px monospace';
      var mode = n.params.ease || 'linear';
      var label = (mode==='cubic-bezier')
        ? 'cubic-bezier('+c.map(function(v){return v.toFixed(2);}).join(', ')+')'
        : ('ease: '+mode+' (拖动切换为 cubic-bezier)');
      ctx.fillText(label, 4, 12);
    }
    function mhBindCurve(cv, n){
      if(!cv || cv.dataset.bound==='1') return;
      cv.dataset.bound='1';
      var drag = 0;
      function pos(ev){
        var r=cv.getBoundingClientRect(), P=MH_CURVE_PAD;
        var x=(ev.clientX-r.left)/r.width*cv.width, y=(ev.clientY-r.top)/r.height*cv.height;
        return [(x-P)/(cv.width-2*P), 1-(y-P)/(cv.height-2*P)];
      }
      function pick(ev){
        var p=pos(ev), c=mhCurvePoints(n);
        var d1=Math.hypot(p[0]-c[0],p[1]-c[1]), d2=Math.hypot(p[0]-c[2],p[1]-c[3]);
        return d1<=d2?1:2;
      }
      cv.addEventListener('pointerdown', function(ev){
        drag = pick(ev);
        try{ cv.setPointerCapture(ev.pointerId); }catch(e){}
        n.params.ease='cubic-bezier';
        var sel=mh$('mh-ease-select'); if(sel) sel.value='cubic-bezier';
        ev.preventDefault();
      });
      cv.addEventListener('pointermove', function(ev){
        if(!drag) return;
        var p=pos(ev), c=mhCurvePoints(n);
        var nx=Math.max(0,Math.min(1,p[0]));      // CSS cubic-bezier: x ∈ [0,1]
        var ny=Math.max(-0.5,Math.min(1.5,p[1])); // y 允许溢出 (back 曲线)
        if(drag===1){ c[0]=nx; c[1]=ny; } else { c[2]=nx; c[3]=ny; }
        n.params.ease_cubic=[r3(c[0]),r3(c[1]),r3(c[2]),r3(c[3])];
        mhDrawCurve(cv, n);
        mhRenderNodes();
      });
      function stop(){ drag=0; }
      cv.addEventListener('pointerup', stop);
      cv.addEventListener('pointercancel', stop);
    }
    function r3(v){ return Math.round(v*1000)/1000; }
    function mhSelect(sel){ mhG.sel = sel; mhRenderNodes(); mhRenderInspector(); }
    function mhAddNode(type, x, y){
      var n = {id: mhG.nextId++, type: type, x: x==null?60:x, y: y==null?60:y, params:{}};
      MH_TYPES[type].fields.forEach(function(f){
        var k=f[0], kind=f[1];
        if(kind==='num') n.params[k]=0;
        else if(kind.indexOf('select:')===0) n.params[k]=kind.slice(7).split(',')[0];
        else if(kind==='textarea') n.params[k]='';
        else n.params[k]='';
      });
      // 合理默认
      if(type==='Export'){ n.params.resolution='1920x1080'; n.params.fps=30; n.params.codec='h264'; }
      if(type==='Background'){ n.params.colors='#0d1117,#161b22'; n.params.direction='135deg'; }
      if(type==='Transition'){ n.params.kind='fade'; n.params.duration=0.5; }
      if(type==='Typewriter'){ n.params.cps=12; n.params.duration=2; }
      if(type==='Caption'){ n.params.duration=2; }
      if(type==='Highlight'){ n.params.duration=1; }
      if(type==='DataFlow'){ n.params.duration=2; }
      if(type==='Code'){ n.params.lang='python'; n.params.duration=2; n.params.code='# 在此输入代码'; }
      if(type==='Particles'){ n.params.count=60; n.params.spread=120; n.params.life=1.2; n.params.duration=1.5; }
      if(type==='Kinetic'){ n.params.text='Tuan'; n.params.mode='char'; n.params.font_size=40; n.params.duration=2; }
      mhG.nodes.push(n);
      mhSelect({kind:'node', id:n.id});
      mhRenderTimeline();
      return n;
    }
    function mhDeleteSel(){
      if(!mhG.sel) return;
      if(mhG.sel.kind==='node'){
        var id=mhG.sel.id;
        mhG.nodes = mhG.nodes.filter(function(n){return n.id!==id;});
        mhG.edges = mhG.edges.filter(function(e){return e.from.node!==id && e.to.node!==id;});
      } else if(mhG.sel.kind==='edge'){
        mhG.edges.splice(mhG.sel.id, 1);
      }
      mhSelect(null);
      mhRenderTimeline();
    }

    function mhBindCanvas(){
      var wrap = mh$('mh-canvas-wrap'); if(!wrap || wrap.dataset.bound==='1') return;
      wrap.dataset.bound='1';
      var inner = mh$('mh-canvas-inner');
      var drag = null; // {mode:'move'|'pan'|'connect', ...}
      wrap.addEventListener('mousedown', function(ev){
        var t = ev.target;
        var port = t.closest ? t.closest('.mh-port') : null;
        if(port){
          var dir = port.dataset.dir;
          if(dir==='out'){
            drag = {mode:'connect', from:{node:parseInt(port.dataset.node,10)}};
            wrap.classList.add('mh-connecting');
          }
          return;
        }
        var head = t.closest ? t.closest('.mh-node-head') : null;
        if(head){
          var nd = head.closest('.mh-node');
          var id = parseInt(nd.dataset.node,10);
          drag = {mode:'move', id:id, ox:ev.clientX, oy:ev.clientY, nx:0, ny:0};
          var n = mhNodeById(id); if(n){ drag.nx=n.x; drag.ny=n.y; }
          mhSelect({kind:'node', id:id});
          ev.preventDefault(); return;
        }
        var nodeEl = t.closest ? t.closest('.mh-node') : null;
        if(nodeEl){ mhSelect({kind:'node', id:parseInt(nodeEl.dataset.node,10)}); return; }
        // 空白: 取消选择 + 平移
        mhSelect(null);
        drag = {mode:'pan', ox:ev.clientX, oy:ev.clientY, tx:mhView.tx, ty:mhView.ty};
      });
      window.addEventListener('mousemove', function(ev){
        if(!drag) return;
        if(drag.mode==='move'){
          var n = mhNodeById(drag.id); if(!n) return;
          var dx=(ev.clientX-drag.ox)/mhView.scale, dy=(ev.clientY-drag.oy)/mhView.scale;
          n.x = drag.nx+dx; n.y = drag.ny+dy;
          var el = mh$('mh-canvas-inner').querySelector('.mh-node[data-node="'+drag.id+'"]');
          if(el){ el.style.left=n.x+'px'; el.style.top=n.y+'px'; }
          mhDrawEdges();
        } else if(drag.mode==='pan'){
          mhView.tx = drag.tx + (ev.clientX-drag.ox);
          mhView.ty = drag.ty + (ev.clientY-drag.oy);
          mhSetView();
        } else if(drag.mode==='connect'){
          // 临时连线跟随 (简化: 不画 temp path, 仅视觉提示由 crosshair 提供)
        }
      });
      window.addEventListener('mouseup', function(ev){
        if(drag && drag.mode==='connect'){
          wrap.classList.remove('mh-connecting');
          var t = ev.target;
          var port = t.closest ? t.closest('.mh-port.port-in') : null;
          if(port){
            var toNode = parseInt(port.dataset.node,10);
            if(toNode !== drag.from.node){
              // 去重
              var dup = mhG.edges.some(function(e){return e.from.node===drag.from.node && e.to.node===toNode;});
              if(!dup){ mhG.edges.push({from:{node:drag.from.node}, to:{node:toNode}}); mhDrawEdges(); }
            }
          }
        }
        drag = null;
      });
      wrap.addEventListener('wheel', function(ev){
        ev.preventDefault();
        var f = ev.deltaY<0 ? 1.1 : 0.9;
        mhView.scale = Math.max(0.3, Math.min(2, mhView.scale*f));
        mhSetView();
      }, {passive:false});
      // Delete 键删除选中 (不在输入框内时)
      window.addEventListener('keydown', function(ev){
        if(document.body.dataset.view!=='mh') return;
        var tag = (ev.target && ev.target.tagName || '').toLowerCase();
        if(tag==='input'||tag==='textarea'||tag==='select') return;
        if(ev.key==='Delete'||ev.key==='Backspace'){ if(mhG.sel){ ev.preventDefault(); mhDeleteSel(); } }
      });
    }
    function mhBindPalette(){
      var pal = mh$('mh-palette'); if(!pal || pal.dataset.bound==='1') return;
      pal.dataset.bound='1';
      var items = pal.querySelectorAll('.mh-pal');
      for(var i=0;i<items.length;i++){
        (function(it){
          it.addEventListener('click', function(){
            mhAddNode(it.dataset.type, 60 + (mhG.nodes.length%6)*30, 60 + (mhG.nodes.length%6)*24);
          });
          it.addEventListener('dragstart', function(ev){
            ev.dataTransfer.setData('text/mh-type', it.dataset.type);
          });
        })(items[i]);
      }
      var wrap = mh$('mh-canvas-wrap');
      wrap.addEventListener('dragover', function(ev){ ev.preventDefault(); });
      wrap.addEventListener('drop', function(ev){
        ev.preventDefault();
        var type = ev.dataTransfer.getData('text/mh-type');
        if(!type || !MH_TYPES[type]) return;
        var rect = wrap.getBoundingClientRect();
        var x = (ev.clientX-rect.left-mhView.tx)/mhView.scale - 85;
        var y = (ev.clientY-rect.top-mhView.ty)/mhView.scale - 14;
        mhAddNode(type, Math.round(x), Math.round(y));
      });
    }
    function mhSetBanner(msg, cls){
      var b = mh$('mh-banner'); if(!b) return;
      b.style.display='block'; b.textContent = msg; b.className = cls||'';
    }
    function mhApi(url, opt){
      return fetch(url, opt).then(function(r){
        return r.json().catch(function(){return {};}).then(function(j){
          if(!r.ok && !j.error) j.error = 'HTTP '+r.status;
          return j;
        });
      }).catch(function(e){ return {error: String(e && e.message || e)}; });
    }
    function mhLoadProjects(){
      return mhApi('/api/mh/projects').then(function(j){
        var ul = mh$('mh-projects'); if(!ul) return;
        ul.innerHTML='';
        (j.projects||[]).forEach(function(p){
          var li=document.createElement('li');
          li.textContent = p.project_id;
          if(p.project_id===mhProjectId) li.className='active';
          li.addEventListener('click', function(){ mhLoadProject(p.project_id); });
          ul.appendChild(li);
        });
      });
    }
    function mhLoadTemplates(){
      var el = mh$('mh-template-list'); if(!el) return;
      mhApi('/api/mh/templates').then(function(j){
        if(j.error || !j.templates){ el.textContent = '加载模板失败'; return; }
        el.innerHTML = '';
        (j.templates||[]).forEach(function(t){
          var d = document.createElement('div');
          d.className = 'mh-tpl';
          d.innerHTML = '<span class="tn">'+(t.name||t.id)+'</span><span class="td">'+(t.resolution||'')+' · '+(t.duration||0)+'s</span>';
          d.title = t.description || t.id;
          d.addEventListener('click', function(){
            if(!confirm('用模板 "'+(t.name||t.id)+'" 新建项目? (将创建一个新项目)')) return;
            var nm = prompt('项目名称 (可留空)', t.name || '');
            mhApi('/api/mh/project', {method:'POST', headers:{'Content-Type':'application/json'},
              body: JSON.stringify({template: t.id, name: nm || t.name})}).then(function(r){
              if(r.error){ mhSetBanner('模板创建失败: '+r.error, 'err'); return; }
              mhProjectId = r.project_id;
              var ta = mh$('mh-scene-js'); if(ta && r.scene_js!=null) ta.value = r.scene_js;
              mhLoadProjects();
              mhSetBanner('已用模板 '+(t.name||t.id)+' 创建项目 '+r.project_id, 'ok');
            });
          });
          el.appendChild(d);
        });
      }).catch(function(){ el.textContent = '模板不可用'; });
    }
    function mhLoadProject(pid){
      mhProjectId = pid;
      mhApi('/api/mh/project?id='+encodeURIComponent(pid)).then(function(j){
        if(j.error){ mhSetBanner('读取项目失败: '+j.error, 'err'); return; }
        var ta = mh$('mh-scene-js'); if(ta && j.scene_js!=null) ta.value = j.scene_js;
        var info = mh$('mh-mhjson-info');
        if(info){
          var m = j.mh_json || {};
          info.textContent = '项目 '+pid+' · '+(m.width||'?')+'x'+(m.height||'?')+' @ '+(m.fps||'?')+'fps · '+(m.duration||'?')+'s';
        }
        mhRenderTimeline();
        mhLoadProjects();
        mhSetBanner('已加载项目 '+pid, 'ok');
      });
    }
    function mhEnter(){
      if(mhEnterInit){ return; }
      mhEnterInit = true;
      mhBindCanvas(); mhBindPalette();
      mhRenderNodes(); mhRenderInspector(); mhRenderTimeline();
      mhApi('/api/mh/status').then(function(j){
        if(!j.available){
          mhSetBanner('视频渲染未就绪: '+(j.reason||'未找到 ffmpeg')+' — 请安装 ffmpeg 并加入 PATH (或设置 TUAN_FFMPEG)', 'err');
        } else {
          mhSetBanner('视频渲染就绪 (自研 ffmpeg 渲染)', 'ok');
          mhLoadProjects();
          mhLoadTemplates();
        }
      });
    }
    function mhPollJob(jobId, onDone){
      if(mhJobTimer){ clearTimeout(mhJobTimer); mhJobTimer=null; }
      function tick(){
        mhApi('/api/mh/job?id='+encodeURIComponent(jobId)).then(function(j){
          var st = mh$('mh-job-status');
          if(j.error){ if(st) st.textContent='查询失败: '+j.error; return; }
          // 服务端契约: 单个 job 嵌套在 ``job`` 字段 (列表接口是 ``jobs``),
          // 与 /api/media/jobs 同一风格。旧实现直接读 j.status, 恒为 undefined ——
          // 轮询立即收尾且渲染/预览都报「未产出」。这里解包后传给 onDone。
          var job = (j && j.job) || {};
          if(st) st.textContent = '任务 '+jobId+' · '+job.status + (job.returncode!=null?(' · rc='+job.returncode):'');
          if(job.status==='running'){ mhJobTimer = setTimeout(tick, 1200); return; }
          onDone(job);
        });
      }
      tick();
    }
    function mhEnsureProject(){
      if(mhProjectId) return Promise.resolve(mhProjectId);
      return mhApi('/api/mh/project', {method:'POST', headers:{'Content-Type':'application/json'}, body:'{}'}).then(function(j){
        if(j.error || !j.project_id){ mhSetBanner('新建项目失败: '+(j.error||'无 project_id'), 'err'); return null; }
        mhProjectId = j.project_id;
        var ta = mh$('mh-scene-js'); if(ta && j.scene_js!=null) ta.value = j.scene_js;
        mhLoadProjects();
        return mhProjectId;
      });
    }

    function mhBindButtons(){
      function on(id, fn){
        var b = mh$(id); if(b && b.dataset.mhbound!=='1'){ b.dataset.mhbound='1'; b.addEventListener('click', fn); }
      }
      on('mh-btn-new-project', function(){ mhEnsureProject(); });
      on('mh-btn-refresh', function(){ mhLoadProjects(); });
      on('mh-btn-compile', function(){
        var ta = mh$('mh-scene-js'); if(ta) ta.value = mhCompileScene();
        if(mhProjectId){
          mhSyncProject(mhProjectId).then(function(ok){
            mhSetBanner(ok ? '已编译: scene.js + mh.json (节点图→渲染就绪)' : 'scene.js 已生成, mh.json 同步失败', ok?'ok':'err');
          });
        } else {
          mhSetBanner('已从节点图生成 scene.js (新建项目后可同步 mh.json)', 'ok');
        }
      });
      on('mh-btn-save', function(){
        if(!mhProjectId){ mhSetBanner('请先新建/选择项目', 'err'); return; }
        var ta = mh$('mh-scene-js');
        mhApi('/api/mh/scene', {method:'PUT', headers:{'Content-Type':'application/json'},
          body: JSON.stringify({project_id: mhProjectId, scene_js: ta ? ta.value : ''})}).then(function(j){
          if(j.error){ mhSetBanner('保存失败: '+j.error, 'err'); return; }
          return mhSyncProject(mhProjectId).then(function(ok){
            mhSetBanner(ok ? '场景 + 节点图已保存 (渲染将用节点图)' : '场景已保存 (mh.json 同步失败)', ok?'ok':'err');
          });
        });
      });
      on('mh-btn-preview', function(){
        mhEnsureProject().then(function(pid){
          if(!pid) return;
          mhSetBanner('预览任务提交中…', '');
          mhSyncProject(pid).then(function(){ return mhApi('/api/mh/preview', {method:'POST', headers:{'Content-Type':'application/json'},
            body: JSON.stringify({project_id: pid, times:[0,1,2,3], contact_sheet:true})}).then(function(j){
            if(j.error || !j.job_id){ mhSetBanner('预览失败: '+(j.error||'无 job_id'), 'err'); return; }
            mhPollJob(j.job_id, function(res){
              var out = mh$('mh-media-out'); if(!out) return;
              out.innerHTML='';
              var media = res.out_rel || (res.result && res.result.contact_sheet) || '';
              if(res.status==='done' && media){
                var img = document.createElement('img');
                img.src = '/api/mh/media?path='+encodeURIComponent(media);
                out.appendChild(img);
                mhSetBanner('预览完成', 'ok');
              } else {
                mhSetBanner('预览未产出: '+(res.stderr_tail||res.status||''), 'err');
              }
            });
          }); });
        });
      });
      on('mh-btn-render', function(){
        mhEnsureProject().then(function(pid){
          if(!pid) return;
          mhSetBanner('渲染任务提交中…', '');
          // 从 Export 节点取 fps/codec (若有)
          var fps=30, codec='h264';
          mhG.nodes.forEach(function(n){ if(n.type==='Export'){ fps=n.params.fps||fps; codec=n.params.codec||codec; } });
          mhSyncProject(pid).then(function(){ return mhApi('/api/mh/render', {method:'POST', headers:{'Content-Type':'application/json'},
            body: JSON.stringify({project_id: pid, fps:fps, codec:codec})}).then(function(j){
            if(j.error || !j.job_id){ mhSetBanner('渲染失败: '+(j.error||'无 job_id'), 'err'); return; }
            mhSetBanner('渲染中… (任务 '+j.job_id+')', '');
            mhPollJob(j.job_id, function(res){
              var out = mh$('mh-media-out'); if(!out) return;
              out.innerHTML='';
              if(res.status==='done' && res.out_rel){
                var v = document.createElement('video');
                v.controls = true;
                v.src = '/api/mh/media?path='+encodeURIComponent(res.out_rel);
                out.appendChild(v);
                mhSetBanner('渲染完成', 'ok');
              } else {
                mhSetBanner('渲染未产出: '+(res.stderr_tail||res.status||''), 'err');
              }
            });
          }); });
        });
      });
      var tls = mh$('mh-tl-scrub'); if(tls) tls.addEventListener('input', mhScrub);
      var tlp = mh$('mh-btn-tl-preview'); if(tlp) tlp.addEventListener('click', mhPreviewAt);
      var tlb = mh$('mh-btn-tl-play'); if(tlb) tlb.addEventListener('click', mhPlayToggle);
    }

    // 节点图 → 真实 project_json (mh.json): 渲染器只读 mh.json, 故必须落盘;
    // 对齐 OpenMotion/Anime.js 的「画布=成品」语义, 不再让节点图只是装饰。
    function mhUpstreamText(n){
      var ein = mhG.edges.find(function(e){return e.to.node===n.id;});
      if(ein){ var src = mhNodeById(ein.from.node); if(src && src.params && src.params.code) return src.params.code; }
      return '';
    }
    function mhParseChartData(raw){
      var out=[];
      String(raw||'').split('\n').forEach(function(line){
        line=line.trim(); if(!line) return;
        var parts=line.split(',');
        if(parts.length<2) return;
        var label=parts.slice(0,parts.length-1).join(',').trim();
        var val=parseFloat(parts[parts.length-1]);
        if(isNaN(val)) return;
        out.push({label:label, value:val});
      });
      return out;
    }
    // 节点缓动 → 渲染 props: 命名缓动 (ease) 或 cubic-bezier 四点 (ease_cubic)。
    // 后端 _fade_eased 以 ease_cubic 优先, 未知值回落线性 (fail-safe)。
    function mhEaseProps(p){
      var out = {};
      var cubic = p.ease_cubic;
      if(Array.isArray(cubic) && cubic.length===4){
        out.ease_cubic = cubic.map(function(v){ return parseFloat(v)||0; });
      }
      if(p.ease && p.ease!=='linear') out.ease = String(p.ease);
      return out;
    }
    function mhCompileProject(){
      var ex = mhG.nodes.find(function(n){return n.type==='Export';});
      var W=1280, H=720, fps=30, dur=0;
      if(ex){
        var m=String(ex.params.resolution||'').match(/(\d+)\s*[xX]\s*(\d+)/);
        if(m){ W=+m[1]; H=+m[2]; }
        if(ex.params.fps) fps=+ex.params.fps;
      }
      function num(v,d){ var n=parseFloat(v); return isNaN(n)?d:n; }
      function withEase(base, p){ return Object.assign({}, base, mhEaseProps(p)); }
      var nodes=[], bgs=[];
      mhG.nodes.forEach(function(n){
        var p=n.params||{};
        if(n.type==='Background'){
          var colors=String(p.colors||'#0d1117,#161b22').split(',');
          bgs.push({type:'bg', start:0, end:1, props:{type:'solid', color:(colors[0]||'#0d1117')}});
          return;
        }
        if(n.type==='Export') return;
        var s=num(p.start,0), d=(p.duration==null||p.duration==='')?1:num(p.duration,1);
        if(d<=0) d=1;
        var e=s+d; if(e>dur) dur=e;
        if(n.type==='Code'){
          nodes.push({type:'code', start:s, end:e, props:withEase({code:String(p.code||''), language:String(p.lang||'python'), x:80, y:80, font_size:26, line_height:34}, p)});
        } else if(n.type==='Typewriter'){
          nodes.push({type:'subtitle', start:s, end:e, props:withEase({text:(mhUpstreamText(n)||String(p.text||'')), typewriter:true}, p)});
        } else if(n.type==='Highlight'){
          nodes.push({type:'caption', start:s, end:e, props:withEase({text:'▶ 高亮 '+(p.lines||''), effect:'fade', color:String(p.color||'#f9d76c')}, p)});
        } else if(n.type==='DataFlow'){
          var steps=String(p.steps||'').split('\n').filter(Boolean);
          nodes.push({type:'caption', start:s, end:e, props:withEase({text:steps.join('   '), effect:'fade', font_size:24, bg_opacity:0.4}, p)});
        } else if(n.type==='Caption'){
          nodes.push({type:'subtitle', start:s, end:e, props:withEase({text:String(p.text||'')}, p)});
        } else if(n.type==='Caption2'){
          nodes.push({type:'caption', start:s, end:e, props:withEase({text:String(p.text||''), effect:String(p.effect||'fade'), font_size:num(p.font_size,32), bg_opacity:num(p.bg_opacity,0.5)}, p)});
        } else if(n.type==='Transition'){
          nodes.push({type:'transition', start:s, end:e, props:withEase({type:String(p.kind||'fade')}, p)});
        } else if(n.type==='Image'){
          nodes.push({type:'image', start:s, end:e, props:withEase({path:String(p.path||''), x:num(p.x,0), y:num(p.y,0), w:num(p.w,0), h:num(p.h,0), fit:String(p.fit||'contain'), opacity:num(p.opacity,1)}, p)});
        } else if(n.type==='Chart'){
          nodes.push({type:'chart', start:s, end:e, props:withEase({chart_type:String(p.chart_type||'bar'), data:mhParseChartData(p.data), x:num(p.x,80), y:num(p.y,80), w:num(p.w,600), h:num(p.h,360), accent:String(p.accent||'')}, p)});
        } else if(n.type==='Logo'){
          nodes.push({type:'logo', start:s, end:e, props:withEase({text:String(p.text||''), position:String(p.position||'bottom_right'), font_size:num(p.font_size,28), badge:!!num(p.badge,0), opacity:num(p.opacity,1)}, p)});
        } else if(n.type==='Particles'){
          // stagger: 显式间隔 (stagger_each) 优先; 否则把总时长 (stagger) 均摊到粒子间。
          var pc=Math.max(1,Math.round(num(p.count,60)));
          var pe=num(p.stagger_each,0), pg=num(p.stagger,0);
          var peff = pe>0 ? pe : (pg>0 && pc>1 ? pg/(pc-1) : 0);
          var pprops={count:pc, origin:String(p.origin||'center'), spread:num(p.spread,120), life:num(p.life,1.2), color:String(p.color||''), stagger_from:String(p.stagger_from||'start')};
          if(peff>0) pprops.stagger=peff;
          if(pe>0) pprops.stagger_each=pe;
          nodes.push({type:'particles', start:s, end:e, props:withEase(pprops, p)});
        } else if(n.type==='Kinetic'){
          var kt=String(p.text||'');
          var ke=num(p.stagger_each,0), kg=num(p.stagger,0);
          var keff = ke>0 ? ke : (kg>0 && kt.length>1 ? kg/(kt.length-1) : 0);
          var kprops={text:kt, mode:String(p.mode||'char'), font_size:num(p.font_size,40), color:String(p.color||''), stagger_from:String(p.stagger_from||'start')};
          if(keff>0) kprops.stagger=keff;
          if(ke>0) kprops.stagger_each=ke;
          nodes.push({type:'kinetic', start:s, end:e, props:withEase(kprops, p)});
        }
      });
      if(dur<=0) dur=3;
      bgs.forEach(function(b){ b.end=dur; });
      return {width:W, height:H, fps:fps, duration:dur, nodes:bgs.concat(nodes)};
    }
    function mhSyncProject(pid){
      if(!pid) return Promise.resolve(false);
      var mh_json = mhCompileProject();
      return mhApi('/api/mh/mhjson', {method:'PUT', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({project_id: pid, mh_json: mh_json})}).then(function(j){
          return !!(j && j.ok);
      });
    }

    // 时间线: 节点时间窗可视化 + 播放头 + 单帧预览 (对齐 OpenMotion/Anime.js 的时间轴).
    function mhTimelineDuration(){
      var d = 0;
      mhG.nodes.forEach(function(n){
        if(n.type==='Export'||n.type==='Background') return;
        var p=n.params||{}, s=parseFloat(p.start)||0;
        var du=(p.duration==null||p.duration==='')?1:(parseFloat(p.duration)||1);
        if(s+du>d) d=s+du;
      });
      return d>0?d:5;
    }
    function mhRenderTimeline(){
      var wrap = mh$('mh-tl-tracks'); if(!wrap) return;
      var dur = mhTimelineDuration();
      var sc = mh$('mh-tl-scrub');
      if(sc){ sc.max=String(dur); if(parseFloat(sc.value)>dur) sc.value=String(dur); }
      var rows = mhG.nodes.filter(function(n){ return n.type!=='Export'&&n.type!=='Background'; }).map(function(n){
        var p=n.params||{}, s=parseFloat(p.start)||0;
        var du=(p.duration==null||p.duration==='')?1:(parseFloat(p.duration)||1);
        var left=(s/dur*100), w=Math.max(1,(du/dur*100));
        return '<div class="mh-tl-row"><span class="mh-tl-row-label">'+esc(n.type)+'</span>'
          + '<span class="mh-tl-bar" style="left:'+left+'%;width:'+w+'%"></span></div>';
      }).join('');
      wrap.innerHTML = rows || '<div class="mh-empty">节点图为空</div>';
      mhScrub();
    }
    function mhScrub(){
      var sc = mh$('mh-tl-scrub'); var t = sc?parseFloat(sc.value):0;
      var lab = mh$('mh-tl-time'); if(lab) lab.textContent = (isNaN(t)?0:t).toFixed(2)+'s';
    }
    // 实时播放: 定时推进播放头 (50ms 步进 0.05s), 到结尾自动停; 离开动画视图即停。
    var mhPlayTimer = null;
    function mhStopPlay(){
      if(mhPlayTimer){ clearInterval(mhPlayTimer); mhPlayTimer = null; }
      var b = mh$('mh-btn-tl-play'); if(b) b.textContent = '▶ 播放';
    }
    function mhPlayToggle(){
      if(mhPlayTimer){ mhStopPlay(); return; }
      var sc = mh$('mh-tl-scrub'); if(!sc) return;
      var dur = mhTimelineDuration();
      var t = parseFloat(sc.value) || 0;
      if(t >= dur) t = 0;                 // 播到结尾再按 → 从头开始
      sc.value = String(t);
      var btn = mh$('mh-btn-tl-play');
      if(btn) btn.textContent = '⏸ 暂停';
      mhPlayTimer = setInterval(function(){
        if(document.body.dataset.view !== 'mh'){ mhStopPlay(); return; }
        var s2 = mh$('mh-tl-scrub');
        if(!s2){ mhStopPlay(); return; }
        var cur = (parseFloat(s2.value) || 0) + 0.05;
        if(cur >= dur){ cur = dur; s2.value = String(cur); mhScrub(); mhStopPlay(); return; }
        s2.value = String(cur);
        mhScrub();
      }, 50);
    }
    function mhPreviewAt(){
      var sc = mh$('mh-tl-scrub'); var t = sc?parseFloat(sc.value):0;
      mhEnsureProject().then(function(pid){
        if(!pid) return;
        mhSetBanner('帧预览提交中… ('+t.toFixed(2)+'s)', '');
        mhSyncProject(pid).then(function(){ return mhApi('/api/mh/preview', {method:'POST', headers:{'Content-Type':'application/json'},
          body: JSON.stringify({project_id: pid, times:[t], contact_sheet:false})}); }).then(function(j){
          if(!j || j.error || !j.job_id){ mhSetBanner('帧预览失败: '+((j&&j.error)||'无 job_id'), 'err'); return; }
          mhPollJob(j.job_id, function(res){
            var out = mh$('mh-media-out'); if(!out) return;
            out.innerHTML='';
            var media = res.out_rel || (res.result && res.result.contact_sheet) || '';
            if(res.status==='done' && media){
              var img=document.createElement('img');
              img.src='/api/mh/media?path='+encodeURIComponent(media);
              out.appendChild(img);
              mhSetBanner('帧预览完成 ('+t.toFixed(2)+'s)', 'ok');
            } else {
              mhSetBanner('帧预览未产出: '+(res.stderr_tail||res.status||''), 'err');
            }
          });
        });
      });
    }

    function mhCompileScene(){
      var bg = mhG.nodes.find(function(n){return n.type==='Background';});
      var colors = bg ? (bg.params.colors||'#0d1117,#161b22') : '#0d1117,#161b22';
      var direction = bg ? (bg.params.direction||'135deg') : '135deg';
      var lines = [];
      lines.push('// 由 Tuan-CLI 节点图自动生成 (可手改)');
      lines.push('export default ({ root, width, height, pixelRatio }) => {');
      lines.push('  const els = {};');
      lines.push('  function ensureEl(key, tag, style){');
      lines.push('    if(!els[key]){ const e=document.createElement(tag); Object.assign(e.style, style); root.appendChild(e); els[key]=e; }');
      lines.push('    return els[key];');
      lines.push('  }');
      lines.push('  function clamp(v,a,b){ return v<a?a:(v>b?b:v); }');
      lines.push('  function ramp(t,d){ return d>0?clamp(t/d,0,1):1; }');
      lines.push('  function prepareFrame(time){');
      lines.push('    root.style.background = "linear-gradient('+direction+', '+colors+')";');
      mhG.nodes.forEach(function(n){
        var s = n.params.start||0, dur = n.params.duration==null?1:n.params.duration;
        var key = 'n'+n.id;
        if(n.type==='Code'){
          lines.push('    { const t=time-'+s+', d='+dur+'; if(t>=0&&t<=d){ const e=ensureEl('+JSON.stringify(key)+',"pre",{position:"absolute",left:"80px",top:"80px",margin:"0",fontFamily:"monospace",fontSize:"28px",whiteSpace:"pre",color:"#e6edf3"}); e.textContent='+JSON.stringify(n.params.code||'')+'; e.style.opacity=1; } else { const e=els['+JSON.stringify(key)+']; if(e) e.style.opacity=0; } }');
        } else if(n.type==='Highlight'){
          lines.push('    { const t=time-'+s+', d='+dur+'; const e=ensureEl('+JSON.stringify(key)+',"div",{position:"absolute",left:"80px",top:"80px",pointerEvents:"none",fontFamily:"monospace",fontSize:"28px",color:'+JSON.stringify(n.params.color||'#f9d76c')+'}); if(t>=0&&t<=d){ e.textContent="▶ 高亮 "+'+JSON.stringify(n.params.lines||'')+'; e.style.opacity=ramp(t,d); } else e.style.opacity=0; }');
        } else if(n.type==='Typewriter'){
          var srcNode = null;
          var ein = mhG.edges.find(function(e){return e.to.node===n.id;});
          if(ein) srcNode = mhNodeById(ein.from.node);
          var codeText = (srcNode && srcNode.params.code) ? srcNode.params.code : (n.params.text||'');
          lines.push('    { const t=time-'+s+', d='+dur+'; if(t>=0&&t<=d){ const e=ensureEl('+JSON.stringify(key)+',"pre",{position:"absolute",left:"80px",top:"80px",margin:"0",fontFamily:"monospace",fontSize:"28px",whiteSpace:"pre-wrap",color:"#e6edf3"}); const full='+JSON.stringify(codeText)+'; const cps='+((n.params.cps==null?12:n.params.cps))+'; e.textContent=full.slice(0, Math.floor(cps*t)); e.style.opacity=1; } else { const e=els['+JSON.stringify(key)+']; if(e) e.style.opacity=0; } }');
        } else if(n.type==='DataFlow'){
          var steps = (n.params.steps||'');
          lines.push('    { const t=time-'+s+', d='+dur+'; const e=ensureEl('+JSON.stringify(key)+',"div",{position:"absolute",left:"80px",bottom:"80px",fontFamily:"sans-serif",fontSize:"26px",color:"#79c0ff",whiteSpace:"pre"}); if(t>=0&&t<=d){ const all='+JSON.stringify(steps)+'; const prog=ramp(t,d); const lines=all.split("\\n").filter(Boolean); const k=Math.ceil(prog*lines.length); e.textContent=lines.slice(0,k).join("\\n"); e.style.opacity=1; } else e.style.opacity=0; }');
        } else if(n.type==='Caption'){
          lines.push('    { const t=time-'+s+', d='+dur+'; const e=ensureEl('+JSON.stringify(key)+',"div",{position:"absolute",left:"50%",bottom:"60px",transform:"translateX(-50%)",fontFamily:"sans-serif",fontSize:"30px",color:"#fff"}); if(t>=0&&t<=d){ e.textContent='+JSON.stringify(n.params.text||'')+'; e.style.opacity=ramp(t,d); } else e.style.opacity=0; }');
        } else if(n.type==='Transition'){
          var kind = n.params.kind||'fade';
          if(kind==='slide'){
            lines.push('    { const t=time-'+s+', d='+dur+'; const e=ensureEl('+JSON.stringify(key)+',"div",{position:"absolute",inset:"0",pointerEvents:"none"}); const p=ramp(t,d); e.style.opacity=1; e.style.transform="translateX("+((1-p)*width)+"px)"; e.style.background="rgba(0,0,0,"+(0.35*(1-p))+")"; }');
          } else {
            lines.push('    { const t=time-'+s+', d='+dur+'; const e=ensureEl('+JSON.stringify(key)+',"div",{position:"absolute",inset:"0",pointerEvents:"none"}); e.style.opacity=1-ramp(t,d); e.style.background="rgba(0,0,0,0.35)"; }');
          }
        }
        // Background / Export 在上方/别处处理, 不进 prepareFrame
      });
      lines.push('  }');
      lines.push('  function dispose(){ Object.keys(els).forEach(function(k){ if(els[k].parentNode) els[k].parentNode.removeChild(els[k]); }); }');
      lines.push('  return { prepareFrame, dispose };');
      lines.push('};');
      return lines.join('\n');
    }

    App.onView('mh', function(){
      mhEnter();
      mhBindButtons();
    });

    // 初始视图 = chat (与原 SPA 一致)
    document.body.dataset.view = 'chat';
  })();

})();

  /* =================================================================
     体验完善层 JS —— 独立 IIFE, 只通过 DOM 与既有输入框交互,
     不改动任何既有函数 / 事件绑定 / API 调用。
     ================================================================= */
  (function(){
    var inp=document.getElementById('inp');
    var toggle=document.getElementById('menu-toggle');
    var scrim=document.getElementById('side-scrim');

    /* 抽屉打开时把 #viewnav 临时搬进 #sidebar (字标之后), 让它成为
       flex 流内元素。此前它是 position:fixed 浮层, 只能靠 #searchbox
       一个 152px 魔法 margin 避让; 横屏只有 360dp 高时, 这个 margin
       连同工具行把底部「+ 新建会话」主 CTA 整个顶出屏幕 (实测 y=419)。
       关闭时按原位置还原; 桌面端 (无 mobile-ready) 完全不动。
       移动的是同一个节点, 已绑定的 click 监听不会丢。 */
    var viewnav=document.getElementById('viewnav');
    var sidebar=document.getElementById('sidebar');
    var vnHome=null,vnNext=null;
    function parkViewnav(open){
      if(!viewnav||!sidebar)return;
      if(!document.body.classList.contains('mobile-ready'))return;
      if(open&&viewnav.parentNode!==sidebar){
        vnHome=viewnav.parentNode;vnNext=viewnav.nextSibling;
        var brand=sidebar.querySelector('.brand');
        if(brand&&brand.nextSibling)sidebar.insertBefore(viewnav,brand.nextSibling);
        else sidebar.appendChild(viewnav);
      }else if(!open&&vnHome&&viewnav.parentNode===sidebar){
        if(vnNext&&vnNext.parentNode===vnHome)vnHome.insertBefore(viewnav,vnNext);
        else vnHome.appendChild(viewnav);
      }
    }
    /* 旋转屏幕 / 外部改 body class 时也保持同步 (函数本身幂等) */
    if(window.MutationObserver){
      try{new MutationObserver(function(){
        parkViewnav(document.body.classList.contains('side-open'));
      }).observe(document.body,{attributes:true,attributeFilter:['class']});}catch(e){}
    }

    function setSide(open){
      document.body.classList.toggle('side-open',open);
      parkViewnav(open);
      if(toggle){
        toggle.setAttribute('aria-expanded',open?'true':'false');
        toggle.setAttribute('aria-label',open?'收起会话列表':'展开会话列表');
      }
    }
    if(toggle)toggle.addEventListener('click',function(){
      setSide(!document.body.classList.contains('side-open'));
    });
    if(scrim)scrim.addEventListener('click',function(){setSide(false);});
    document.addEventListener('keydown',function(e){
      if(e.key==='Escape'&&document.body.classList.contains('side-open'))setSide(false);
    });
    /* 窄屏点会话 / 新建后自动收起, 少一次手动关闭 */
    ['sessions','newbtn'].forEach(function(id){
      var el=document.getElementById(id);
      if(el)el.addEventListener('click',function(){setSide(false);});
    });
    /* 手机端视图切换器收在抽屉里: 点「动画 / 团队 / 对话」后自动收起,
       否则切过去了还盖着一层侧栏。桌面端 viewnav 一直可见, 这条无副作用。 */
    Array.prototype.forEach.call(
      document.querySelectorAll('#viewnav .vn-btn'),function(b){
        b.addEventListener('click',function(){setSide(false);});
      });

    var starters=document.getElementById('starter-row');
    if(starters&&inp)starters.addEventListener('click',function(e){
      var btn=(e.target&&e.target.closest)?e.target.closest('.starter'):null;
      if(!btn)return;
      inp.value=btn.getAttribute('data-prompt')||'';
      inp.focus();
      /* 触发既有 input 监听: autoGrow / updateMention / updateSlash。
         填 "@" 会立刻拉起文件引用面板 (正则 /(?:^|\s)@([^\s@]*)$/ 匹配
         空查询); 注意别带尾空格 —— "@ " 反而弹不出来。填 "!" 后接着敲
         命令, 回车由 sendMsg 走安全引擎执行。 */
      inp.dispatchEvent(new Event('input',{bubbles:true}));
      if(inp.setSelectionRange){var n=inp.value.length;inp.setSelectionRange(n,n);}
    });
  })();


  /* =================================================================
     安卓 / 触屏运行时适配 + 连接状态 —— 独立 IIFE
     不改任何既有函数 / 事件绑定 / API 形状, 只做渐进增强。
     ================================================================= */
  (function(){
    var d=document,b=d.body,root=d.documentElement;
    var coarse=false;
    try{coarse=window.matchMedia&&window.matchMedia('(pointer:coarse)').matches;}catch(e){}
    var touch=('ontouchstart' in window)||(navigator.maxTouchPoints>0);
    if(coarse||touch||window.innerWidth<=768)b.classList.add('mobile-ready');

    /* --app-h: 安卓地址栏收起/展开 + 软键盘都会改变可视高度。
       visualViewport 在 Android Chrome / X5 可用; 老 WebView 无该 API 时
       用 innerHeight, 再不行就什么都不写, CSS 自动回退 height:100%。 */
    function setAppH(){
      var h=0;
      try{h=window.visualViewport?window.visualViewport.height:window.innerHeight;}catch(e){}
      if(h&&h>200){root.style.setProperty('--app-h',h+'px');}
      else{root.style.removeProperty('--app-h');}
    }
    setAppH();
    window.addEventListener('resize',setAppH,false);
    window.addEventListener('orientationchange',function(){setTimeout(setAppH,250);},false);
    if(window.visualViewport){
      try{window.visualViewport.addEventListener('resize',setAppH);
          window.visualViewport.addEventListener('scroll',setAppH);}catch(e){}
    }

    /* Android Chrome 地址栏染色: 主 IIFE 的 syncThemeColor() 已在每次
       setTheme 里从令牌重读并更新; 这里只做幂等兜底 —— 老 WebView 或
       主 IIFE 尚未创建 meta 时补一个, 绝不重复 append。 */
    try{
      var bg=getComputedStyle(root).getPropertyValue('--color-bg').trim();
      if(bg){
        var m=d.querySelector('meta[name="theme-color"]');
        if(!m){m=d.createElement('meta');m.name='theme-color';d.head.appendChild(m);}
        m.content=bg;
      }
    }catch(e){}

    /* Claude App 顶栏: 空态显示产品名, 激活会话显示会话名。
       只做文本镜像, 不改任何既有会话状态与 API。 */
    var mt=d.getElementById('mobile-title');
    if(mt){
      function syncMobileTitle(){
        var n=d.getElementById('ws-name');
        var txt=n?(n.textContent||'').trim():'';
        mt.textContent=txt||'Tuan';
      }
      syncMobileTitle();
      var wn=d.getElementById('ws-name');
      if(wn&&window.MutationObserver){
        try{new MutationObserver(syncMobileTitle).observe(wn,
          {childList:true,subtree:true,characterData:true});}catch(e){}
      }
      /* 会话列表点击后 #ws-name 可能被整体重建, 用捕获阶段兜一次 */
      try{d.addEventListener('click',function(e){
        var el=e.target;
        while(el&&el!==d){if(el.id==='sessions'){setTimeout(syncMobileTitle,0);break;}
                          el=el.parentNode;}
      },true);}catch(e){}
    }

    /* 手机端顶部主题按钮: 转发给侧栏里那个 #btn-theme, 复用同一份
       setTheme / syncThemeColor, 不复制逻辑也不另存一份主题状态。 */
    var mtb=d.getElementById('mobile-theme-btn');
    if(mtb){
      function syncThemeLabel(){
        var cur=root.getAttribute('data-color-scheme');
        var next=cur==='dark'?'浅色':'深色';
        mtb.setAttribute('aria-label','切换到'+next+'主题');
        mtb.title='切换到'+next+'主题';
      }
      syncThemeLabel();
      mtb.addEventListener('click',function(){
        var src=d.getElementById('btn-theme');
        if(src)src.click();
        setTimeout(syncThemeLabel,0);
      });
      /* 设置面板里改主题 / system 模式跟随系统时, 标签也别过期 */
      if(window.MutationObserver){
        try{new MutationObserver(syncThemeLabel).observe(root,
          {attributes:true,attributeFilter:['data-color-scheme']});}catch(e){}
      }
    }

    /* 演示页非 chat 视图: 原本是空数据面板, 用户点「动画 / 团队」会以为
       页面坏了。插一条用原 chip 语言的说明, 明确不绑定底层 Agent。 */
    if(b.classList.contains('agent-demo')){
      Array.prototype.forEach.call(d.querySelectorAll('.app-view'),function(v){
        if(d.getElementById('demo-note-'+v.id))return;
        var tip=d.createElement('div');
        tip.id='demo-note-'+v.id;tip.className='demo-view-note';
        tip.textContent='演示模式 · 此视图不连接底层 Agent，数据为本地占位';
        v.insertBefore(tip,v.firstChild);
      });
    }

    /* 抽屉展开时锁背景滚动 (安卓橡皮筋 + 背景穿透) */
    if(window.MutationObserver){
      try{new MutationObserver(function(){
        b.style.overflow=b.classList.contains('side-open')?'hidden':'';
      }).observe(b,{attributes:true,attributeFilter:['class']});}catch(e){}
    }

    /* 连接状态: 只**观察** fetch, 不改变返回值也不吞异常。
       演示页会把 fetch 整换成 mock, 这段包装对它是透明的。 */
    var badge=d.getElementById('agent-badge');
    var raw=window.fetch;
    if(typeof raw==='function'){
      window.fetch=function(){
        var p;
        try{p=raw.apply(this,arguments);}catch(e){b.classList.add('agent-offline');throw e;}
        if(p&&typeof p.then==='function'){
          p.then(function(r){
            if(r&&r.ok)b.classList.remove('agent-offline');
            else b.classList.add('agent-offline');
          },function(){b.classList.add('agent-offline');});
        }
        return p;
      };
    }
    if(badge&&b.classList.contains('agent-demo')){
      badge.textContent='演示模式 · 不绑定底层 Agent';
    }
  })();

</script>
</body>
</html>
"""
