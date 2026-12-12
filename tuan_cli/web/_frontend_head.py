"""Web 工作台页面的 **文档头**: doctype / <head> / 内联 CSS / 早期脚本, 到 </head> 为止。

从 frontend.py 的巨型 FRONTEND_HTML 拆出 (纯结构拆分, 内容逐字节不变)。
由 frontend.py 组装成 FRONTEND_HTML。"""

from __future__ import annotations

_FRONTEND_HEAD = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover, interactive-widget=resizes-content">
<meta name="color-scheme" content="light dark">
<title>TUAN · Web Workbench</title>
<link rel="icon" type="image/svg+xml" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Crect width='64' height='64' rx='3' fill='%237A9C22'/%3E%3Ctext x='32' y='44' font-family='Georgia,serif' font-size='30' font-weight='bold' fill='%23FCFCFA' text-anchor='middle'%3ET%3C/text%3E%3C/svg%3E">
<script>
/* 预涂 color-scheme, 避免首屏闪烁; 顺带从旧键 kimi-web.color-scheme 迁移一次 */
(function(){try{
  var K='tuan-web.color-scheme', OLD='kimi-web.color-scheme';
  var v=localStorage.getItem(K);
  if(v===null){var old=localStorage.getItem(OLD);
    if(old!==null){v=old;localStorage.setItem(K,old);localStorage.removeItem(OLD);}}
  if(v==='light'||v==='dark'||v==='system'){document.documentElement.dataset.colorScheme=v;}
  else{document.documentElement.dataset.colorScheme='light';}
}catch(e){document.documentElement.dataset.colorScheme='light';}})();
</script>
<link rel="stylesheet" href="/assets/tuan-web.css">
<style>
  /* =================================================================
     TUAN 工作台骨架 —— 全部引用青奈设计系统令牌 (官网同款暖纸底/深青柠),
     深浅自动适配; 令牌真源在 assets/tuan-web.css
     ================================================================= */
  *{box-sizing:border-box;margin:0;padding:0}
  html,body{width:100%;height:100%}
  body{background:var(--color-bg);color:var(--color-text);font-family:var(--font-ui);
       font-size:var(--text-base);font-weight:var(--weight-regular);line-height:1.6;
       display:flex;overflow:hidden;
       -webkit-font-smoothing:antialiased;text-rendering:optimizeLegibility;
       transition:background-color var(--duration-base) var(--ease-out),color var(--duration-base) var(--ease-out)}

  ::-webkit-scrollbar{width:5px;height:5px}
  ::-webkit-scrollbar-thumb{background:var(--color-text-faint);border-radius:var(--radius-full)}
  ::-webkit-scrollbar-thumb:hover{background:var(--color-text-muted)}
  ::-webkit-scrollbar-track{background:transparent}

  /* ===== 左栏 (青奈: --color-sidebar-bg panel-2 / --p-sidebar-w 264px) ===== */
  #sidebar{width:var(--p-sidebar-w);min-width:var(--p-sidebar-w);background:var(--color-sidebar-bg);
           border-right:var(--p-hairline) solid var(--color-line);
           display:flex;flex-direction:column;position:relative}
  .brand{display:flex;align-items:center;gap:var(--space-2-5,10px);padding:var(--space-5) var(--space-5) 0}
  /* 品牌 Logo mark (手绘"团"字, mask 染统一品牌色 olive-ink, 深浅主题自适配) */
  .brand .mark{width:26px;height:26px;flex:none;
               background:var(--color-text-strong);
               -webkit-mask:url(/assets/tuan-logo-mask.png) center/contain no-repeat;
                       mask:url(/assets/tuan-logo-mask.png) center/contain no-repeat}
  .brand .tuan{font-size:15px;font-weight:var(--weight-semibold);letter-spacing:.03em;
              color:var(--color-text-strong);font-family:var(--font-ui)}
  #newbtn{display:flex;align-items:center;gap:var(--space-2);margin:var(--space-4) var(--space-3) var(--space-2);
          padding:var(--space-2) var(--space-3);font-family:var(--font-ui);font-size:var(--text-sm);
          font-weight:var(--weight-medium);color:var(--color-text);background:var(--color-surface-raised);
          border:var(--p-hairline) solid var(--color-line-strong);border-radius:var(--radius-md);
          cursor:pointer;transition:background var(--duration-base) var(--ease-out),
          border-color var(--duration-base) var(--ease-out),color var(--duration-base) var(--ease-out)}
  #newbtn:hover{background:var(--color-hover);border-color:var(--color-line-strong)}
  #newbtn svg{flex:none;color:var(--color-text-muted)}
  #searchbox{margin:var(--space-05,2px) var(--space-3) var(--space-3);padding:var(--space-2) var(--space-3);
             border:var(--p-hairline) solid var(--color-line);border-radius:var(--radius-md);
             background:var(--color-bg);color:var(--color-text);font-size:var(--text-sm);
             width:calc(100% - 2 * var(--space-3));outline:none;font-family:var(--font-ui);
             transition:border-color var(--duration-base) var(--ease-out),box-shadow var(--duration-base) var(--ease-out)}
  #searchbox:focus{border-color:var(--color-accent);box-shadow:var(--p-focus-ring)}
  #searchbox::placeholder{color:var(--color-text-faint)}
  .ws-label{padding:var(--space-2) var(--space-5) var(--space-1);font-size:var(--text-2xs);
            font-weight:var(--weight-section-label);letter-spacing:.05em;color:var(--color-text-faint);
            font-family:var(--font-ui);text-transform:uppercase}
  #ws-name{padding:0 var(--space-5) var(--space-3);font-size:var(--text-xs);color:var(--color-text-muted);
           white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  #sessions{flex:1;overflow-y:auto;padding:0 var(--space-2);scrollbar-width:thin}
  .sess{display:flex;align-items:center;border-radius:var(--radius-md);cursor:pointer;font-size:var(--text-sm);
        color:var(--color-text-muted);margin-bottom:var(--space-05,2px);
        transition:background var(--duration-base) var(--ease-out),color var(--duration-base) var(--ease-out)}
  .sess .t{flex:1;padding:var(--space-2) var(--space-1) var(--space-2) var(--space-3);
           white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .sess .del{padding:var(--space-2) var(--space-2) var(--space-2) var(--space-05,2px);
             color:var(--color-text-faint);opacity:0;font-size:var(--text-sm);transition:opacity var(--duration-base)}
  .sess:hover{background:var(--color-hover);color:var(--color-text)}
  .sess:hover .del{opacity:1}
  .sess .del:hover{color:var(--color-danger)}
  .sess.active{background:var(--color-accent-soft);color:var(--color-text)}
  .sess.active .t{color:var(--color-text);font-weight:var(--weight-medium)}
  #sidebar .foot{padding:var(--space-3) var(--space-3) var(--space-4);border-top:var(--p-hairline) solid var(--color-line);
                 display:flex;align-items:center;gap:var(--space-1)}
  #sidebar .foot .tb-btn{background:transparent;border:var(--p-hairline) solid transparent;
        border-radius:var(--radius-md);padding:var(--space-1-5) var(--space-2);color:var(--color-text-muted);
        cursor:pointer;font-size:var(--text-xs);font-family:var(--font-ui);
        display:inline-flex;align-items:center;justify-content:center;gap:var(--space-1-5);
        text-decoration:none;white-space:nowrap;
        transition:background var(--duration-base) var(--ease-out),color var(--duration-base) var(--ease-out)}
  #sidebar .foot .tb-btn:hover{background:var(--color-hover);color:var(--color-text)}
  #sidebar .foot .tb-btn svg{flex:none}
  #sidebar .foot .sp{flex:1}
  #sidefoot{flex:1;display:block;padding:0 var(--space-5) var(--space-3);font-size:10px;color:var(--color-text-faint);
            word-break:break-all;line-height:1.6}

  /* ===== 主区 ===== */
  #main{flex:1;display:flex;flex-direction:column;min-width:0;position:relative;background:var(--color-bg)}

  /* ===== 对话流 ===== */
  #msgs{flex:1;overflow-y:auto;padding:var(--space-8) 6vw var(--space-3);display:flex;flex-direction:column;scrollbar-width:thin}
  /* 欢迎屏: TUAN 呼吸粒子 (与官方 Kimi Chat 首页一致: 仅粒子主视觉, 无提示文案) */
  #welcome{position:relative;display:flex;flex-direction:column;align-items:center;justify-content:center;
           text-align:center;width:100%;height:100%;min-height:340px;margin:auto}
  #tuan-canvas{position:absolute;inset:0;width:100%;height:100%;display:block;pointer-events:none}
  /* 问候语 (hero 态显示, 每次新建会话随机一句, 每 6s 轮换) */
  #greet{display:none}
  .msg{max-width:var(--p-content-max);margin:0 auto var(--space-5);display:flex;flex-direction:column;gap:var(--space-1-5);width:100%}
  .msg .meta{display:flex;align-items:center;gap:var(--space-3);font-size:var(--text-xs);color:var(--color-text-faint)}
  .msg .meta .who{font-weight:var(--weight-semibold);color:var(--color-text);letter-spacing:.02em;font-size:var(--text-xs)}
  .msg .meta .tm{font-size:var(--text-2xs);color:var(--color-text-faint);font-family:var(--font-mono)}
  .bubble{background:var(--color-surface-raised);border:var(--p-hairline) solid var(--color-line);
          border-radius:var(--radius-lg);padding:var(--space-4) var(--space-4);
          font-size:var(--text-sm);line-height:1.75;word-break:break-word;color:var(--color-text)}
  .bubble p{margin:0 0 var(--space-3)}
  .bubble p:last-child{margin-bottom:0}
  .bubble h1,.bubble h2,.bubble h3{margin:var(--space-4) 0 var(--space-2);line-height:1.4;
                                   font-weight:var(--weight-semibold);color:var(--color-text-strong);font-family:var(--font-ui)}
  .bubble h1{font-size:21px}.bubble h2{font-size:19px}.bubble h3{font-size:18px}
  .bubble ul,.bubble ol{margin:var(--space-1-5) 0 var(--space-3);padding-left:var(--space-6)}
  .bubble li{margin:var(--space-1) 0}
  .bubble blockquote{border-left:3px solid var(--color-accent-bd);margin:var(--space-2) 0;
                     padding:var(--space-05,2px) var(--space-4);color:var(--color-text-muted)}
  .bubble code{font-family:var(--font-mono);font-size:var(--text-xs);background:var(--color-inline-code-bg);
               border-radius:var(--radius-xs);padding:1px var(--space-1);color:var(--color-text)}
  .bubble pre{background:var(--color-surface);border:var(--p-hairline) solid var(--color-line);
              border-radius:var(--radius-lg);padding:var(--space-3) var(--space-4);overflow-x:auto;
              margin:var(--space-3) 0;font-family:var(--font-mono);font-size:var(--text-xs);line-height:1.6;color:var(--color-text)}
  .bubble pre code{background:none;border:none;padding:0;color:inherit;font-size:inherit}
  .bubble a{color:var(--color-accent);text-decoration:none}
  .bubble a:hover{text-decoration:underline;color:var(--color-accent-hover)}
  .bubble hr{border:none;border-top:var(--p-hairline) solid var(--color-line);margin:var(--space-3) 0}
  .msg.user{align-items:flex-end}
  .msg.user .meta{flex-direction:row-reverse}
  .edit-btn{cursor:pointer;color:var(--color-text-faint);font-size:var(--text-xs);
            margin-left:var(--space-1);opacity:0;transition:opacity var(--duration-base)}
  .msg:hover .edit-btn{opacity:1}
  .edit-btn:hover{color:var(--color-accent)}
  /* 用户消息: 官方 --color-user-bubble-bg 气泡 */
  .msg.user .bubble{background:var(--color-user-bubble-bg);border-color:transparent;color:var(--color-text)}
  .msg.user .bubble code{background:var(--color-bg)}
  .msg.user .bubble pre{background:var(--color-bg);border-color:var(--color-line)}
  /* 助手消息: 无边框 (官方简洁风格) */
  .msg.assistant .bubble{background:transparent;border:none;padding:0;display:flex;flex-direction:column;gap:var(--space-2)}
  .msg.assistant .bubble>.md{font-size:var(--text-sm);line-height:1.75;word-break:break-word;color:var(--color-text)}
  .msg.assistant .bubble>.md>*:first-child{margin-top:0}
  .msg.assistant .bubble>.md>*:last-child{margin-bottom:0}

  /* 工具调用 (折叠块) */
  .tool{margin:var(--space-2) 0 var(--space-1);background:var(--color-surface);border:var(--p-hairline) solid var(--color-line);
        border-radius:var(--radius-lg);overflow:hidden}
  .tool-head{padding:var(--space-2) var(--space-3);font-family:var(--font-mono);font-size:var(--text-xs);
             color:var(--color-text-muted);cursor:pointer;display:flex;align-items:center;gap:var(--space-2);
             user-select:none;transition:background var(--duration-base) var(--ease-out)}
  .tool-head:hover{background:var(--color-hover)}
  .tool-head .caret{transition:transform var(--duration-base) var(--ease-out);color:var(--color-text-faint);font-size:10px}
  .tool.open .caret{transform:rotate(90deg)}
  .tool-head .tname{font-weight:var(--weight-medium);color:var(--color-text)}
  .tool-body{display:none;padding:0 var(--space-3) var(--space-3);font-family:var(--font-mono);
             font-size:var(--text-xs);color:var(--color-text-muted);border-top:var(--p-hairline) solid var(--color-line)}
  .tool.open .tool-body{display:block}
  .tool-body pre{white-space:pre-wrap;word-break:break-all;margin:var(--space-1-5) 0;color:var(--color-text)}
  .tool-body .lbl{color:var(--color-text-faint);margin-top:var(--space-2);font-size:var(--text-2xs);letter-spacing:.04em}
  .tool-result{color:var(--color-success)}
  .tools{display:flex;flex-direction:column;gap:var(--space-1-5)}
  .tools:empty{display:none}
  .reason{border:var(--p-hairline) solid var(--color-line);border-radius:var(--radius-lg);
          overflow:hidden;margin:var(--space-2) 0 var(--space-1)}
  .reason-head{padding:var(--space-1-5) var(--space-3);font-size:var(--text-xs);color:var(--color-text-faint);
               cursor:pointer;display:flex;align-items:center;gap:var(--space-2);user-select:none;
               transition:background var(--duration-base) var(--ease-out)}
  .reason-head:hover{background:var(--color-hover)}
  .reason-head .caret{transition:transform var(--duration-base) var(--ease-out);font-size:10px}
  .reason.open .caret{transform:rotate(90deg)}
  .reason-body{display:none;padding:var(--space-05,2px) var(--space-3) var(--space-3);font-size:var(--text-xs);
               color:var(--color-text-muted);white-space:pre-wrap;line-height:1.75;
               border-top:var(--p-hairline) solid var(--color-line)}
  .reason.open .reason-body{display:block}
  /* 思考过程流式态: 思考中 = 品牌蓝描边 + 脉冲点; 思考结束自动折叠, 头部留字数 */
  .reason.streaming{border-color:var(--color-accent);background:var(--color-accent-soft)}
  .reason.streaming .reason-head{color:var(--color-accent)}
  .reason-head .dot{width:6px;height:6px;border-radius:50%;background:var(--color-accent);flex:none;
                    animation:pulse 1.2s var(--ease-out) infinite}
  .reason:not(.streaming) .reason-head .dot{display:none}
  @keyframes pulse{0%,100%{opacity:.25;transform:scale(.8)}50%{opacity:1;transform:scale(1.15)}}
  .reason-len{margin-left:auto;color:var(--color-text-faint);font-size:var(--text-2xs);
              font-variant-numeric:tabular-nums}
  /* 输入栏上方的思考状态 pill: 首 token 到达前也让用户看到"还在思考" + 已用秒数,
     避免长思考(推理模型静默期可逾分钟)被误判为卡死/中断。 */
  #think-pill{display:none;align-items:center;gap:var(--space-2);width:100%;
              padding:var(--space-1) var(--space-3) 0;font-size:var(--text-xs);color:var(--color-text-muted)}
  #think-pill.on{display:inline-flex}
  #think-pill .dot{width:6px;height:6px;border-radius:50%;background:var(--color-accent);flex:none;
                   animation:pulse 1.2s var(--ease-out) infinite}
  #think-pill .tt{font-variant-numeric:tabular-nums}
  .bubble pre[data-lang]::before{content:attr(data-lang);display:block;font-size:10px;letter-spacing:.08em;
                                 text-transform:uppercase;color:var(--color-text-faint);margin-bottom:var(--space-1-5)}
  .bubble del{color:var(--color-text-faint)}
  /* 表格 (CLI 输出常用, 此前会退化成竖线文本) */
  .bubble table{border-collapse:collapse;margin:var(--space-3) 0;font-size:var(--text-xs);
                display:block;overflow-x:auto;max-width:100%}
  .bubble th,.bubble td{border:var(--p-hairline) solid var(--color-line);padding:var(--space-1-5) var(--space-3);
                        text-align:left;vertical-align:top;white-space:nowrap}
  .bubble th{background:var(--color-surface);color:var(--color-text-strong);
             font-weight:var(--weight-section-label)}
  .bubble tbody tr:nth-child(even){background:var(--color-hover)}
  .bubble .chat-img{max-width:320px;max-height:240px;border-radius:var(--radius-md);margin:var(--space-1-5) 0;
                    cursor:pointer;transition:transform var(--duration-base) var(--ease-out)}
  .bubble .chat-img:hover{transform:scale(1.01)}
  .bubble .img-grid{display:flex;flex-wrap:wrap;gap:var(--space-1-5);margin:var(--space-1-5) 0}
  .bubble .img-grid img{max-width:160px;max-height:120px;border-radius:var(--radius-sm);object-fit:cover;
                        cursor:pointer;transition:transform var(--duration-base) var(--ease-out)}
  .bubble .img-grid img:hover{transform:scale(1.02)}
  #lightbox{display:none;position:fixed;inset:0;background:var(--color-scrim-strong);z-index:var(--z-max);
            justify-content:center;align-items:center;cursor:zoom-out}
  #lightbox.open{display:flex}
  #lightbox img{max-width:90vw;max-height:90vh;border-radius:var(--radius-lg);box-shadow:var(--shadow-lg)}
  .stream-cursor{display:inline-block;width:7px;height:15px;background:var(--color-accent);
                 border-radius:1px;vertical-align:-2px;animation:blink 1s step-start infinite}
  @keyframes blink{50%{opacity:0}}
  /* 兜底: 流式结束 (body 打上 .streaming-off) 后若光标因任何异常仍留在 DOM,
     立刻停止闪烁动画 —— 无限动画只要元素还在就永远闪, 这是「输出结束后
     蓝块还在闪」最刺眼的表现。JS 侧已在 endStream() 里移除元素, 这里
     是不依赖 JS 路径的第二道保险。 */
  body.streaming-off .stream-cursor{animation:none;opacity:0}

  /* ===== 输入区 (官方 composer: 32px 大圆角 + 右下模型标识) ===== */
  #inputbar{border-top:var(--p-hairline) solid var(--color-line);padding:var(--space-4) 6vw var(--space-4);
            background:var(--color-bg);flex:none;position:relative}
  #composer{max-width:var(--p-content-max);margin:0 auto;background:var(--color-composer-bg);
            border:var(--p-hairline) solid var(--color-composer-line);border-radius:var(--radius-composer);
            display:flex;flex-wrap:wrap;align-items:flex-end;padding:var(--space-3) var(--space-3) var(--space-3) var(--space-5);
            box-shadow:var(--shadow-input);transition:border-color var(--duration-base) var(--ease-out),
            box-shadow var(--duration-base) var(--ease-out)}
  #composer:focus-within{border-color:var(--color-composer-focus-line);box-shadow:var(--shadow-input)}
  #composer.dragover{border-color:var(--color-accent);background:var(--color-accent-soft)}
  #inp{flex:1;background:transparent;border:none;outline:none;color:var(--color-text);font-size:var(--text-base);
       resize:none;max-height:180px;font-family:var(--font-ui);line-height:1.7;padding:var(--space-1) var(--space-1-5);
       font-weight:var(--weight-regular)}
  #inp::placeholder{color:var(--color-text-faint)}
  #file-input{display:none}
  /* 附件区: 默认空(隐藏) 不挤占输入行 —— 此前 width:100% 的空 div 把 textarea 挤成 0 宽,
     导致"输入框无法输入"。改为 flex-wrap 布局: 有文件时占最上整行(order:-1), 空时 display:none。 */
  #file-area{display:flex;flex-wrap:wrap;gap:var(--space-1);order:-1;flex-basis:100%;width:100%;
             margin-bottom:var(--space-1)}
  #file-area:empty{display:none}
  .file-tag{display:inline-flex;align-items:center;gap:var(--space-1);background:var(--color-surface);
            border:var(--p-hairline) solid var(--color-line);border-radius:var(--radius-md);
            padding:var(--space-05,2px) var(--space-2);margin:var(--space-1) var(--space-05,2px) 0;
            font-size:var(--text-xs);color:var(--color-text-muted)}
  .file-tag .name{max-width:130px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .file-tag .remove{cursor:pointer;color:var(--color-text-faint);font-size:var(--text-sm);
                    transition:color var(--duration-base)}
  .file-tag .remove:hover{color:var(--color-danger)}
  .file-tag img{height:30px;width:auto;border-radius:var(--radius-xs);object-fit:cover}
  .composer-btn{background:transparent;border:var(--p-hairline) solid transparent;border-radius:var(--radius-md);
                padding:var(--space-1-5) var(--space-2);color:var(--color-text-faint);cursor:pointer;
                font-size:var(--text-sm);line-height:1.4;display:inline-flex;align-items:center;
                justify-content:center;flex:none;transition:background var(--duration-base) var(--ease-out),
                color var(--duration-base) var(--ease-out);font-family:var(--font-ui)}
  .composer-btn:hover{color:var(--color-accent);background:var(--color-accent-soft)}
  /* 发送键: 官方 --color-send-bg / --color-send-icon (浅色黑底白箭头, 深色白底黑箭头) */
  #send{margin-left:var(--space-1-5);width:32px;height:32px;border:var(--p-hairline) solid transparent;
        border-radius:50%;background:var(--color-send-bg);color:var(--color-send-icon);cursor:pointer;flex:none;
        display:inline-flex;align-items:center;justify-content:center;
        box-shadow:var(--shadow-send);transition:background var(--duration-base) var(--ease-out),
        box-shadow var(--duration-base) var(--ease-out),opacity var(--duration-base) var(--ease-out)}
  #send:hover{opacity:.9;background:var(--color-send-bg-hover);box-shadow:var(--shadow-send-hover)}
  #send:disabled{opacity:.35;cursor:not-allowed;background:var(--color-send-bg-disabled);color:var(--color-send-icon-disabled)}
  #send svg{flex:none}
  #stop{display:none;margin-left:var(--space-1-5);padding:var(--space-1-5) var(--space-3);
        border:var(--p-hairline) solid var(--color-line);border-radius:var(--radius-md);
        background:transparent;color:var(--color-text-muted);font-size:var(--text-xs);cursor:pointer;
        font-family:var(--font-ui);transition:border-color var(--duration-base) var(--ease-out),
        color var(--duration-base) var(--ease-out),background var(--duration-base) var(--ease-out);flex:none}
  #stop:hover{border-color:var(--color-danger);color:var(--color-danger);background:var(--color-danger-soft)}
  #upload-btn{background:transparent;border:none;border-radius:var(--radius-md);padding:var(--space-1) var(--space-2);
              color:var(--color-text-faint);cursor:pointer;font-size:var(--text-sm);margin-left:var(--space-1);
              line-height:1.4;display:inline-flex;align-items:center;justify-content:center;
              transition:background var(--duration-base) var(--ease-out),color var(--duration-base) var(--ease-out)}
  #upload-btn:hover{color:var(--color-accent);background:var(--color-accent-soft)}

  /* ===== 右侧工作面板 (文件 / Diff / 上下文 / MCP / 安全) ===== */
  #rpanel{width:0;min-width:0;overflow:hidden;background:var(--color-sidebar-bg);
          border-left:var(--p-hairline) solid var(--color-line);display:flex;flex-direction:column;
          transition:width var(--duration-base) var(--ease-out),min-width var(--duration-base) var(--ease-out)}
  #rpanel.open{width:340px;min-width:340px}
  .rp-tabs{display:flex;gap:var(--space-05,2px);padding:var(--space-3) var(--space-2) 0;flex:none}
  .rp-tab{flex:1;background:transparent;border:none;border-bottom:2px solid transparent;cursor:pointer;
          padding:var(--space-1-5) var(--space-1);font-size:var(--text-xs);color:var(--color-text-faint);
          font-family:var(--font-ui);white-space:nowrap;transition:color var(--duration-base) var(--ease-out),
          border-color var(--duration-base) var(--ease-out)}
  .rp-tab:hover{color:var(--color-text)}
  .rp-tab.active{color:var(--color-text);border-bottom-color:var(--color-accent);font-weight:var(--weight-medium)}
  .rp-body{flex:1;overflow-y:auto;padding:var(--space-3);font-size:var(--text-xs);color:var(--color-text-muted);
           scrollbar-width:thin;line-height:1.7}
  .rp-body.hidden{display:none}
  .rp-sec{font-size:var(--text-2xs);letter-spacing:.05em;text-transform:uppercase;color:var(--color-text-faint);
          margin:var(--space-3) 0 var(--space-1);font-weight:var(--weight-section-label)}
  .rp-sec:first-child{margin-top:0}
  .rp-row{display:flex;align-items:center;gap:var(--space-2);padding:var(--space-1) var(--space-1-5);
          border-radius:var(--radius-sm);cursor:default;word-break:break-all}
  .rp-row.dir{cursor:pointer}
  .rp-row:hover{background:var(--color-hover)}
  .rp-row .ico{flex:none;color:var(--color-text-faint);font-family:var(--font-mono);font-size:var(--text-xs)}
  .rp-row .nm{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--color-text)}
  .rp-row .sz{flex:none;color:var(--color-text-faint);font-family:var(--font-mono);font-size:10px}
  .rp-empty{color:var(--color-text-faint);padding:var(--space-3) 0}
  .rp-pre{background:var(--color-surface);border:var(--p-hairline) solid var(--color-line);
          border-radius:var(--radius-md);padding:var(--space-2) var(--space-3);overflow-x:auto;
          font-family:var(--font-mono);font-size:10px;line-height:1.6;color:var(--color-text);
          white-space:pre;max-height:52vh}
  .rp-bar{height:6px;border-radius:var(--radius-full);background:var(--color-surface);
          overflow:hidden;margin:var(--space-1) 0 var(--space-2)}
  .rp-bar i{display:block;height:100%;background:var(--color-accent);border-radius:var(--radius-full);
            transition:width var(--duration-base) var(--ease-out)}
  .rp-bar.warn i{background:var(--color-danger)}
  .rp-kv{display:flex;justify-content:space-between;gap:var(--space-2);padding:1px 0}
  .rp-kv b{color:var(--color-text);font-weight:var(--weight-medium);font-family:var(--font-mono)}
  .gate{display:flex;gap:var(--space-2);padding:var(--space-1-5) 0;border-bottom:var(--p-hairline) dashed var(--color-line)}
  .gate:last-child{border-bottom:none}
  .gate .n{width:16px;flex:none;color:var(--color-accent);font-family:var(--font-mono)}
  .gate .t{color:var(--color-text);font-weight:var(--weight-medium)}
  .gate .d{color:var(--color-text-faint);font-size:10px}
  .blk{border-left:2px solid var(--color-danger);padding:var(--space-1) var(--space-2);margin:var(--space-1) 0;
       background:var(--color-danger-soft);border-radius:0 var(--radius-sm) var(--radius-sm) 0}
  .blk .h{color:var(--color-text);font-weight:var(--weight-medium)}
  #rp-toggle{position:absolute;right:var(--space-3);top:var(--space-3);z-index:var(--z-tooltip)}

  /* ===== 审批弹窗 (allow / deny) ===== */
  #approve,#trust{display:none;position:fixed;inset:0;background:var(--color-scrim-strong);z-index:var(--z-modal);
           justify-content:center;align-items:center;padding:var(--space-5)}
  #approve.open,#trust.open{display:flex}
  #approve .box,#trust .box{background:var(--color-surface-raised);border:var(--p-hairline) solid var(--color-line-strong);
                border-radius:var(--radius-lg);box-shadow:var(--shadow-lg);max-width:560px;width:100%;
                max-height:86vh;overflow-y:auto;padding:var(--space-5)}
  #approve .hd,#trust .hd{font-size:var(--text-base);font-weight:var(--weight-semibold);color:var(--color-text-strong);
               margin-bottom:var(--space-2)}
  #approve .risk{display:inline-block;padding:1px var(--space-2);border-radius:var(--radius-full);
                 font-size:var(--text-2xs);font-weight:var(--weight-medium);margin-bottom:var(--space-3)}
  #approve .risk.critical,#approve .risk.high{background:var(--color-danger-soft);color:var(--color-danger)}
  #approve .risk.medium{background:var(--color-accent-soft);color:var(--color-accent)}
  #approve .cmd,#trust .cmd{font-family:var(--font-mono);font-size:var(--text-xs);background:var(--color-surface);
                border:var(--p-hairline) solid var(--color-line);border-radius:var(--radius-md);
                padding:var(--space-2) var(--space-3);white-space:pre-wrap;word-break:break-all;
                color:var(--color-text);margin-bottom:var(--space-3)}
  #approve .lbl{font-size:var(--text-2xs);letter-spacing:.05em;text-transform:uppercase;
                color:var(--color-text-faint);margin:var(--space-3) 0 var(--space-1)}
  #approve ul{margin:0;padding-left:var(--space-5);color:var(--color-text-muted)}
  #approve li{margin:var(--space-05,2px) 0}
  #approve .acts{display:flex;gap:var(--space-2);justify-content:flex-end;margin-top:var(--space-5)}
  #approve .acts button{padding:var(--space-2) var(--space-4);border-radius:var(--radius-md);
                        font-size:var(--text-sm);font-family:var(--font-ui);cursor:pointer;
                        border:var(--p-hairline) solid var(--color-line-strong);background:transparent;
                        color:var(--color-text);transition:background var(--duration-base) var(--ease-out)}
  #approve .acts button:hover{background:var(--color-hover)}
  #approve .acts button.allow{background:var(--color-danger);color:#fff;border-color:transparent}
  #approve .acts button.allow:hover{opacity:.9}

  /* ===== ask_user 弹窗 (Agent 提问 / 选项 / 自由作答) ===== */
  #ask{display:none;position:fixed;inset:0;background:var(--color-scrim-strong);z-index:var(--z-modal);
       justify-content:center;align-items:center;padding:var(--space-5)}
  #ask.open{display:flex}
  #ask .box{background:var(--color-surface-raised);border:var(--p-hairline) solid var(--color-line-strong);
            border-radius:var(--radius-lg);box-shadow:var(--shadow-lg);max-width:560px;width:100%;
            max-height:86vh;overflow-y:auto;padding:var(--space-5)}
  #ask .hd{font-size:var(--text-base);font-weight:var(--weight-semibold);color:var(--color-text-strong);
           margin-bottom:var(--space-2)}
  #ask .q{font-size:var(--text-sm);color:var(--color-text);margin-bottom:var(--space-3);
          white-space:pre-wrap;word-break:break-word}
  #ask .opts{display:flex;flex-direction:column;gap:var(--space-2);margin-bottom:var(--space-3)}
  #ask .opts button{padding:var(--space-2) var(--space-3);border-radius:var(--radius-md);
                    font-size:var(--text-sm);font-family:var(--font-ui);cursor:pointer;text-align:left;
                    border:var(--p-hairline) solid var(--color-line-strong);background:transparent;
                    color:var(--color-text);transition:background var(--duration-base) var(--ease-out)}
  #ask .opts button:hover{background:var(--color-hover)}
  #ask .free{display:flex;gap:var(--space-2);margin-bottom:var(--space-3)}
  #ask .free input{flex:1;padding:var(--space-2) var(--space-3);border-radius:var(--radius-md);
                   font-size:var(--text-sm);font-family:var(--font-ui);
                   border:var(--p-hairline) solid var(--color-line-strong);
                   background:var(--color-surface);color:var(--color-text)}
  #ask .acts{display:flex;gap:var(--space-2);justify-content:flex-end;margin-top:var(--space-4)}
  #ask .acts button{padding:var(--space-2) var(--space-4);border-radius:var(--radius-md);
                    font-size:var(--text-sm);font-family:var(--font-ui);cursor:pointer;
                    border:var(--p-hairline) solid var(--color-line-strong);background:transparent;
                    color:var(--color-text);transition:background var(--duration-base) var(--ease-out)}
  #ask .acts button:hover{background:var(--color-hover)}
  #ask .acts button.primary{background:var(--color-accent);color:#fff;border-color:transparent}
  #ask .acts button.primary:hover{opacity:.9}

  /* ===== @ 文件提及下拉 ===== */
  #mention{display:none;position:absolute;left:0;right:0;bottom:calc(100% + var(--space-1));
           background:var(--color-surface-raised);border:var(--p-hairline) solid var(--color-line-strong);
           border-radius:var(--radius-md);box-shadow:var(--shadow-lg);max-height:220px;overflow-y:auto;
           z-index:var(--z-tooltip)}
  #mention.open{display:block}
  #mention .mi{padding:var(--space-1-5) var(--space-3);font-size:var(--text-xs);cursor:pointer;
               color:var(--color-text);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;
               font-family:var(--font-mono)}
  #mention .mi:hover,#mention .mi.sel{background:var(--color-accent-soft)}
  #composer{position:relative}

  /* ===== 空会话 Hero 态 (Kimi 官网经典版式: 粒子在上, 输入框居中) =====
     由 body.hero 驱动: 对话未开始时输入区脱离底部、与粒子一起垂直居中;
     发出第一条消息后移除 hero, 输入区回落到底部, 布局与常规对话一致。 */
  body.hero #main{justify-content:center}
  body.hero #msgs{flex:none;overflow:visible;padding:0 6vw}
  body.hero #welcome{height:236px;min-height:0;margin:0;padding:0;justify-content:flex-end}
  body.hero #tuan-canvas{position:absolute;inset:0}
  body.hero #greet{display:block;width:100%;text-align:center;font-family:var(--font-ui);
      font-size:22px;font-weight:var(--weight-semibold);color:var(--color-text-strong);
      letter-spacing:.01em;line-height:1.3;padding:0 0 var(--space-3);animation:greetIn .5s var(--ease-out)}
  @keyframes greetIn{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:none}}
  body.hero #inputbar{border-top:none;background:transparent;padding-bottom:var(--space-2)}
  body.hero #composer{box-shadow:var(--shadow-lg)}
    /* 常规态: 粒子区不占高度 (欢迎屏仅作隐藏占位) */
  body:not(.hero) #welcome{height:0;min-height:0;overflow:hidden}

  /* ===== 插件面板 (可视化热插拔) ===== */
  .pl-group{font-size:var(--text-2xs);letter-spacing:.05em;text-transform:uppercase;
            color:var(--color-text-faint);margin:var(--space-3) 0 var(--space-1);
            font-weight:var(--weight-section-label);display:flex;justify-content:space-between}
  .pl{display:flex;align-items:center;gap:var(--space-2);padding:var(--space-1-5) var(--space-2);
      border-radius:var(--radius-sm);transition:background var(--duration-base) var(--ease-out)}
  .pl:hover{background:var(--color-hover)}
  .pl .nm{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;
          color:var(--color-text);font-family:var(--font-mono);font-size:var(--text-xs)}
  .pl .tag{font-size:10px;color:var(--color-text-faint);flex:none;font-family:var(--font-mono)}
  /* 开关 */
  .sw{position:relative;width:32px;height:18px;flex:none;border-radius:var(--radius-full);
      background:var(--color-line-strong);cursor:pointer;border:none;padding:0;
      transition:background var(--duration-base) var(--ease-out)}
  .sw::after{content:'';position:absolute;top:2px;left:2px;width:14px;height:14px;border-radius:50%;
             background:#fff;box-shadow:0 1px 2px rgba(0,0,0,.25);
             transition:transform var(--duration-base) var(--ease-out)}
  .sw.on{background:var(--color-accent)}
  .sw.on::after{transform:translateX(14px)}
  .sw:disabled{opacity:.45;cursor:not-allowed}

  /* ===== 圆角化微调 (面板 / 气泡 / 控件) ===== */
  .bubble{border-radius:var(--radius-lg)}
  .msg.user .bubble{border-radius:var(--radius-lg) var(--radius-lg) var(--radius-xs) var(--radius-lg)}
  .tool,.reason{border-radius:var(--radius-lg)}
  .file-tag,.chip{border-radius:var(--radius-full)}
  #newbtn,#searchbox,.sess{border-radius:var(--radius-md)}
  #rpanel{--rp-w:min(340px,86vw)}
  #rpanel.open{width:var(--rp-w);min-width:var(--rp-w)}

  @media (max-width:760px){
    #sidebar{width:208px;min-width:208px}
    #msgs,#inputbar{padding-left:4vw;padding-right:4vw}
    #rpanel.open{width:280px;min-width:280px}
  }
  @media (max-width:640px){
    #sidebar{width:64px;min-width:64px}
    .brand .tuan,#searchbox,.ws-label,#ws-name,
    #newbtn{justify-content:center;padding:var(--space-2) 0}
    #newbtn .lbl{display:none}
    #inp{font-size:16px}
    #msgs{padding-top:var(--space-5)}
    .brand{padding:var(--space-4) var(--space-3) 0}
    #sidebar .foot{flex-direction:column;align-items:flex-start;gap:0}
    #sidefoot{display:none}
    #rpanel.open{position:absolute;right:0;top:0;bottom:0;z-index:var(--z-modal);width:86vw;min-width:86vw}
  }

  /* ===== 代码块: 语言标签 + 复制按钮 + 语法高亮 (离线零依赖) ===== */
  .md pre{margin:var(--space-2) 0;padding:var(--space-3);background:var(--color-code-bg,#0d1117);
          border:var(--p-hairline) solid var(--color-line);border-radius:var(--radius-md);
          overflow:auto;scrollbar-width:thin;max-height:520px}
  .md pre code{font-family:var(--font-mono);font-size:var(--text-sm);line-height:1.6;
               color:var(--color-code,#e6edf3);white-space:pre;display:block}
  .code-block{margin:var(--space-2) 0}
  .code-block>.code-head{display:flex;align-items:center;justify-content:space-between;
          background:var(--color-code-bg,#0d1117);border:var(--p-hairline) solid var(--color-line);
          border-bottom:none;border-radius:var(--radius-md) var(--radius-md) 0 0;padding:var(--space-1) var(--space-2)}
  .code-block>.code-head .code-lang{font-family:var(--font-mono);font-size:var(--text-2xs);
          color:var(--color-text-faint);text-transform:uppercase;letter-spacing:.04em}
  .code-block>.code-head .code-copy{background:transparent;border:var(--p-hairline) solid var(--color-line);
          color:var(--color-text-faint);font-size:var(--text-2xs);border-radius:var(--radius-sm);
          padding:2px var(--space-2);cursor:pointer;font-family:var(--font-ui);transition:all var(--duration-base) var(--ease-out)}
  .code-block>.code-head .code-copy:hover{color:var(--color-accent);border-color:var(--color-accent)}
  .code-block>.md pre{border-radius:0 0 var(--radius-md) var(--radius-md);margin:0}
  /* 语法高亮 token (青奈暖黑底: lime/amber/zhu 调; 浅色主题用下方规则覆盖) */
  .tk-c{color:#7d7a6e;font-style:italic}
  .tk-s{color:#b8d640}
  .tk-n{color:#d6a23e}
  .tk-k{color:#f0603f}
  .tk-b{color:#a6c532}
  .tk-f{color:#d8e4a9}
  .tk-o{color:#a8a496}
  :root[data-color-scheme="light"] .md pre{background:var(--color-code-bg,#f0f0e9)}
  :root[data-color-scheme="light"] .code-block>.code-head{background:var(--color-code-bg,#f0f0e9);border-color:var(--color-line)}
  :root[data-color-scheme="light"] .md pre code{color:var(--color-code,#16160f)}
  :root[data-color-scheme="light"] .tk-c{color:#8a8a7d}
  :root[data-color-scheme="light"] .tk-s{color:#4f6b12}
  :root[data-color-scheme="light"] .tk-n{color:#b2620a}
  :root[data-color-scheme="light"] .tk-k{color:#b92a15}
  :root[data-color-scheme="light"] .tk-b{color:#7a9c22}
  :root[data-color-scheme="light"] .tk-f{color:#3e5210}
  :root[data-color-scheme="light"] .tk-o{color:#6a6a5e}

  /* ===== 斜杠命令面板 (对标 TUI /cmd 补全) ===== */
  /* ===== Web slash 面板 (web 工作台自己的语言: 任务栏浮层, 官网暖纸底) ===== */
  #slash{display:none;position:absolute;left:var(--space-3);right:var(--space-3);
         bottom:calc(100% + var(--space-2));
         background:var(--color-bg);border:var(--p-hairline) solid var(--color-line);
         border-radius:var(--radius-md);box-shadow:var(--shadow-pop);
         max-height:360px;overflow-y:auto;scrollbar-width:thin;
         z-index:var(--z-pop,40);padding:var(--space-2) 0}
  #slash.open{display:block}
  #slash .sl-head{font-family:var(--font-mono);font-size:var(--text-2xs);color:var(--color-text-faint);
          padding:var(--space-1) var(--space-3) var(--space-2);
          text-transform:uppercase;letter-spacing:.08em;
          border-bottom:var(--p-hairline) solid var(--color-line);
          margin-bottom:var(--space-1)}
  #slash .sl{display:grid;grid-template-columns:auto 1fr auto;align-items:baseline;
          gap:var(--space-3);padding:var(--space-2) var(--space-3);
          cursor:pointer;position:relative;
          transition:background var(--duration-fast) var(--ease-out)}
  #slash .sl.sel{background:var(--color-accent-soft)}
  #slash .sl.sel::before{content:\'\';position:absolute;left:0;top:var(--space-1);bottom:var(--space-1);
          width:2px;background:var(--color-accent);border-radius:0 2px 2px 0}
  #slash .sl .nm{font-family:var(--font-mono);font-size:var(--text-sm);color:var(--color-accent);
          font-weight:var(--weight-medium);flex:none}
  #slash .sl .ds{font-family:var(--font-ui);font-size:var(--text-xs);color:var(--color-text-muted);
          line-height:1.4;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  #slash .sl .tier{font-family:var(--font-mono);font-size:9px;color:var(--color-text-faint);
          text-transform:uppercase;letter-spacing:.06em;flex:none;
          padding:1px var(--space-1);border:var(--p-hairline) solid var(--color-line);
          border-radius:var(--radius-xs);opacity:.7}
  #slash .sl .tier.core{color:var(--color-accent);border-color:rgba(122,156,34,.3);opacity:1}
  #slash .sl-empty{padding:var(--space-4);color:var(--color-text-faint);
          font-size:var(--text-xs);text-align:center;font-family:var(--font-ui)}

  /* ===== 工作区信任对话框 (对标 TUI prompt_trust) ===== */
  #trust .box{max-width:440px}
  #trust .lvls{display:flex;gap:var(--space-2);margin-top:var(--space-3)}
  #trust .lvl{flex:1;background:var(--color-surface);border:var(--p-hairline) solid var(--color-line);
          border-radius:var(--radius-md);padding:var(--space-3);cursor:pointer;text-align:left;
          transition:all var(--duration-base) var(--ease-out)}
  #trust .lvl:hover{border-color:var(--color-accent)}
  #trust .lvl h4{margin:0 0 var(--space-1);font-size:var(--text-sm);font-family:var(--font-ui)}
  #trust .lvl p{margin:0;font-size:var(--text-2xs);color:var(--color-text-muted);line-height:1.5}
  #trust .lvl[data-lvl="trusted"]:hover{border-color:var(--color-success,#2da44e)}
  #trust .lvl[data-lvl="untrusted"]:hover{border-color:var(--color-danger)}

  /* ===== 设置面板 (对标 Tuan-Chat 桌面端: 卡片化分组 + 充足留白 + 胶囊控件) ===== */
  #settings{display:none;position:fixed;inset:0;background:var(--color-scrim-strong);z-index:var(--z-modal);
            justify-content:center;align-items:center;padding:var(--space-5)}
  #settings.open{display:flex}
  /* 面板底色用主背景而非浮层色, 让卡片靠投影与描边分层, 而不是靠整块大色块压住内容 */
  #settings .sbox{background:var(--color-bg);border:var(--p-hairline) solid var(--color-line-strong);
            border-radius:var(--radius-lg);box-shadow:var(--shadow-lg);
            width:min(880px,94vw);height:min(640px,88vh);max-height:min(640px,88vh);
            display:flex;flex-direction:column;overflow:hidden}
  #settings .shead{display:flex;align-items:center;justify-content:space-between;padding:var(--space-4) var(--space-6);
            border-bottom:var(--p-hairline) solid var(--color-line);flex:none;background:var(--color-surface-raised)}
  #settings .stitle{font-size:var(--text-base);font-weight:var(--weight-semibold);color:var(--color-text-strong);font-family:var(--font-ui);letter-spacing:.01em}
  #settings .sclose{background:transparent;border:none;color:var(--color-text-muted);font-size:16px;cursor:pointer;line-height:1;
            width:28px;height:28px;border-radius:var(--radius-full);display:inline-flex;align-items:center;justify-content:center;
            transition:background var(--duration-base) var(--ease-out),color var(--duration-base) var(--ease-out)}
  #settings .sclose:hover{background:var(--color-hover);color:var(--color-text)}
  #settings .sbody{flex:1;display:flex;min-height:0}
  /* 左侧导航: 独立底色 + 充足内边距, 选中项浮起成一张"当前页"卡片 */
  #settings .snav{width:192px;flex:none;border-right:var(--p-hairline) solid var(--color-line);padding:var(--space-4) var(--space-3);
            overflow-y:auto;display:flex;flex-direction:column;gap:2px;background:var(--color-sidebar-bg)}
  /* 分类筛选框: 16 个分类靠滚动找太慢, 顶部输入即过滤 */
  #settings-filter{width:100%;box-sizing:border-box;margin:0 0 var(--space-2);
            background:var(--color-bg);color:var(--color-text);
            border:var(--p-hairline) solid var(--color-line);border-radius:var(--radius-md);
            padding:var(--space-1-5) var(--space-3);font-size:var(--text-sm);font-family:var(--font-ui);
            outline:none;
            transition:border-color var(--duration-base) var(--ease-out),box-shadow var(--duration-base) var(--ease-out)}
  #settings-filter:focus{border-color:var(--color-accent);box-shadow:0 0 0 3px var(--color-accent-soft)}
  #settings .nav-empty{padding:var(--space-3) var(--space-2);font-size:var(--text-2xs);color:var(--color-text-faint);line-height:1.5}
  #settings .snav button{text-align:left;background:transparent;border:none;border-radius:var(--radius-md);
            padding:var(--space-2) var(--space-3);font-size:var(--text-sm);color:var(--color-text-muted);cursor:pointer;font-family:var(--font-ui);
            transition:background var(--duration-base) var(--ease-out),color var(--duration-base) var(--ease-out)}
  #settings .snav button:hover{background:var(--color-hover);color:var(--color-text)}
  #settings .snav button.active{background:var(--color-surface-raised);color:var(--color-text-strong);font-weight:var(--weight-medium);
            box-shadow:var(--shadow-input)}
  #settings .scontent{flex:1;overflow-y:auto;padding:var(--space-5) var(--space-6);min-width:0}
  /* 分组标题: 左侧品牌色短竖条 + 中文小标题, 与下方卡片形成"标题 - 卡片"节奏 */
  #settings .ssec{font-size:var(--text-sm);color:var(--color-text-strong);font-weight:var(--weight-medium);
            margin:var(--space-5) 0 var(--space-2);padding-left:var(--space-2);
            border-left:3px solid var(--color-accent);line-height:1.3}
  #settings .ssec:first-child{margin-top:0}
  /* 设置行 = 一张卡片: 标签在上, 控件在下, 不再左右挤压 —— 这是原版"拥挤"的主要来源 */
  #settings .srow{display:flex;align-items:center;justify-content:space-between;gap:var(--space-4);
            padding:var(--space-3) var(--space-4);background:var(--color-surface-raised);
            border:var(--p-hairline) solid var(--color-line);border-radius:var(--radius-md);
            margin-bottom:var(--space-2);flex-wrap:wrap;
            transition:border-color var(--duration-base) var(--ease-out),box-shadow var(--duration-base) var(--ease-out)}
  #settings .srow:hover{border-color:var(--color-line-strong);box-shadow:var(--shadow-input)}
  #settings .srow.col{flex-direction:column;align-items:stretch;gap:var(--space-2)}
  #settings .srow .lab{font-size:var(--text-sm);color:var(--color-text-strong);font-weight:var(--weight-medium)}
  /* 说明文字: fieldRow 生成的 .hint 是 srow 的兄弟节点 (见 fieldRow),
     原先只有 ".srow .hint" 规则, 兄弟节点无样式落为裸文本 —— 挤的另一半原因 */
  #settings .hint{font-size:var(--text-2xs);color:var(--color-text-muted);margin:var(--space-1) var(--space-4);line-height:1.6}
  #settings .srow .hint{width:100%;margin:var(--space-1) 0 0}
  /* 控件: 圆角 12, 内边距充足, 焦点用品牌色描边 + 光晕 */
  #settings select,#settings input[type=text],#settings input[type=number],#settings input[type=password]{
            background:var(--color-bg);color:var(--color-text);border:var(--p-hairline) solid var(--color-line);
            border-radius:var(--radius-md);padding:var(--space-2) var(--space-3);font-size:var(--text-sm);
            font-family:var(--font-ui);min-width:220px;max-width:360px;outline:none;
            transition:border-color var(--duration-base) var(--ease-out),box-shadow var(--duration-base) var(--ease-out)}
  /* 数字输入单独放宽: fieldRow 给数字框写了内联 width:120px, 若共用上面的 min-width:220px
     会被强行撑到 220px, 失去"窄数字框"的意图 */
  #settings input[type=number]{min-width:110px;max-width:160px}
  #settings select:focus,#settings input:focus{border-color:var(--color-accent);box-shadow:0 0 0 3px var(--color-accent-soft)}
  #settings select:disabled,#settings input:disabled{opacity:.55;cursor:not-allowed}
  #settings input[type=checkbox]{width:18px;height:18px;accent-color:var(--color-accent);cursor:pointer;flex:none}
  /* 主按钮: 近黑实心全圆角 (对齐 Tuan-Chat 的 cc-btn-primary);
     背景/前景复用 send 令牌, 深浅主题自动反色 */
  #settings .btn{background:var(--color-send-bg);color:var(--color-send-icon);border:none;border-radius:var(--radius-full);
            padding:var(--space-2) var(--space-4);font-size:var(--text-sm);cursor:pointer;font-family:var(--font-ui);
            font-weight:var(--weight-medium);
            transition:background var(--duration-base) var(--ease-out),opacity var(--duration-base) var(--ease-out)}
  #settings .btn:hover{background:var(--color-send-bg-hover)}
  #settings .btn:disabled{opacity:.5;cursor:not-allowed}
  #settings .btn.ghost{background:transparent;color:var(--color-text);border:var(--p-hairline) solid var(--color-line-strong)}
  #settings .btn.ghost:hover{background:var(--color-hover);color:var(--color-text)}
  #settings .btn.sm{padding:var(--space-1-5) var(--space-3);font-size:var(--text-xs)}
  #settings .badge{font-size:var(--text-2xs);padding:2px var(--space-2);border-radius:var(--radius-full);font-family:var(--font-ui);
            font-weight:var(--weight-medium);white-space:nowrap}
  #settings .badge.ok{background:var(--color-success);color:#fff}
  #settings .badge.no{background:var(--color-hover);color:var(--color-text-muted)}
  #settings .kv{font-size:var(--text-xs);color:var(--color-text-muted);font-family:var(--font-mono);word-break:break-all;line-height:1.5}
  #settings .note{font-size:var(--text-2xs);color:var(--color-success);margin-top:var(--space-3);min-height:14px;line-height:1.5}
  #settings .note.err{color:var(--color-danger)}
  /* 颜色方案单选组: 三个胶囊并排, 悬停整组提亮 */
  #settings .cs-opt{display:inline-flex;gap:var(--space-1-5)}
  #settings .cs-opt label{display:inline-flex;align-items:center;gap:var(--space-1);font-size:var(--text-sm);
            color:var(--color-text-muted);cursor:pointer;padding:var(--space-1-5) var(--space-3);
            border:var(--p-hairline) solid var(--color-line);border-radius:var(--radius-full);
            transition:background var(--duration-base) var(--ease-out),color var(--duration-base) var(--ease-out)}
  #settings .cs-opt label:hover{background:var(--color-hover);color:var(--color-text)}
  #settings .cs-opt input{accent-color:var(--color-accent);margin:0}
  /* 快捷键速查: 键帽 + 说明, 与设置行同一栅格 */
  #settings .srow.kbd-row{gap:var(--space-4)}
  #settings .kbd-row .kbd{flex:none;font-family:var(--font-mono);font-size:var(--text-xs);
            background:var(--color-bg);color:var(--color-text-strong);border:var(--p-hairline) solid var(--color-line-strong);
            border-radius:var(--radius-sm);padding:var(--space-05,2px) var(--space-3);min-width:130px;text-align:center;
            box-shadow:0 1px 0 var(--color-line-strong);font-weight:var(--weight-medium)}
  #settings .kbd-row .lab{flex:1;min-width:0;color:var(--color-text)}
  /* 设置面板断点: 720px 以下把左侧导航收成顶栏横排, 内容区占满 */
  @media (max-width:720px){
    #settings .sbox{width:96vw;max-height:94vh}
    #settings .sbody{flex-direction:column}
    #settings .snav{width:auto;flex-direction:row;border-right:none;border-bottom:var(--p-hairline) solid var(--color-line);
            padding:var(--space-2);overflow-x:auto;overflow-y:hidden;flex-wrap:nowrap}
    #settings .snav button{flex:none;padding:var(--space-1-5) var(--space-3);border-radius:var(--radius-full);font-size:var(--text-xs)}
    /* 横排导航里筛选框改为定宽首项, 不跟随 flex:1 的宽度语义 */
    #settings-filter{width:auto;flex:none;margin:0 var(--space-1) 0 0;max-width:110px}
    #settings .scontent{padding:var(--space-4)}
    #settings .srow{padding:var(--space-2-5) var(--space-3)}
  }
  @media (max-width:480px){
    #settings .sbox{border-radius:var(--radius-md)}
    #settings .shead{padding:var(--space-3) var(--space-4)}
    #settings .scontent{padding:var(--space-3)}
    #settings .srow{border-radius:var(--radius-sm);gap:var(--space-3)}
    #settings select,#settings input[type=text],#settings input[type=number],#settings input[type=password]{min-width:0;max-width:100%}
  }
  /* ===== 模式 / 模型切换行 (W-4) =====
     切换入口原先挤在输入卡里且界面已摘掉 chip, 这里提到 composer 上方独立成行:
     模式 chip 点击循环切换, 模型 chip 点击跳设置面板, 右侧一句话说明当前模式。
     细描边胶囊 + 悬浮高亮, 过渡统一走 var(--duration-base) var(--ease-out)。 */
  #mode-row{display:flex;align-items:center;gap:var(--space-2);min-height:34px;
            padding:0 var(--space-2);max-width:var(--p-content-max);margin:0 auto var(--space-2);
            width:100%;box-sizing:border-box;flex-wrap:wrap}
  #mode-row .chip{flex:none;padding:var(--space-1-5) var(--space-3);
                  background:var(--color-surface);border:var(--p-hairline) solid var(--color-line);
                  border-radius:var(--radius-full);font-size:var(--text-xs);font-family:var(--font-ui);
                  color:var(--color-text-muted);cursor:pointer;line-height:1.3;white-space:nowrap;
                  display:inline-flex;align-items:center;gap:var(--space-1-5);min-height:28px;
                  transition:background var(--duration-base) var(--ease-out),color var(--duration-base) var(--ease-out),
                             border-color var(--duration-base) var(--ease-out),box-shadow var(--duration-base) var(--ease-out)}
  #mode-row .chip:hover{background:var(--color-accent-soft);color:var(--color-accent);border-color:var(--color-accent-bd)}
  #mode-row .chip:active{box-shadow:0 1px 3px var(--color-line)}
  #mode-row .chip .mi{flex:none;opacity:.95}
  #mode-row .chip .mshort{display:none}
  /* 五模式按权限分档: chat中性 → sync蓝 → auto中性+强描边(无紫色令牌)
     → auto暖色 → yolo危险色 (最醒目, 暗示高权限) */
  #mode-row .chip[data-mode="chat"]{background:var(--color-surface);color:var(--color-text-muted);border-color:var(--color-line)}
  #mode-row .chip[data-mode="sync"]{background:var(--color-accent-soft);color:var(--color-accent);border-color:var(--color-accent-bd)}
  #mode-row .chip[data-mode="auto"]{background:var(--color-surface);color:var(--color-warn);border-color:var(--color-warn)}
  #mode-row .chip[data-mode="auto"]:hover{background:var(--color-accent-soft);color:var(--color-warn);border-color:var(--color-warn)}
  #mode-row .chip[data-mode="yolo"]{background:var(--color-danger-soft);color:var(--color-danger);border-color:var(--color-danger)}
  #mode-row .chip[data-mode="yolo"]:hover{background:var(--color-danger-soft);color:var(--color-danger);border-color:var(--color-danger)}
  /* 模式切换 = 一行四色分段按键 (彩, 但整齐)
     ---------------------------------------------------------------
     沿用原仓库按权限分档的四组色令牌: chat 中性墨 / sync 青柠 /
     auto 琥珀 / yolo 朱红; 未选用各色 soft 底 + 同色描边, 选用实底。
     与旧版区别: 旧版是 4 个独立 chip, 窄屏换行两排 + 模型 chip +
     说明文字, 所以乱; 现在收进一个 group, 单行 nowrap, 手机端等宽
     4 格, 模型 chip 与说明文字在手机端仍隐藏。 */
  #mode-row #mode-cycle{display:flex;flex-wrap:nowrap;align-items:stretch;
    gap:var(--space-1);flex:none;min-height:34px}
  .mode-key{display:inline-flex;align-items:center;justify-content:center;
    gap:var(--space-1);min-height:34px;padding:var(--space-1) var(--space-3);
    font-family:var(--font-ui);font-size:var(--text-xs);
    font-weight:var(--weight-semibold);line-height:1.2;white-space:nowrap;
    border:var(--p-hairline) solid var(--color-line-strong);
    border-radius:var(--radius-md);cursor:pointer;
    transition:background var(--duration-base) var(--ease-out),
               color var(--duration-base) var(--ease-out),
               border-color var(--duration-base) var(--ease-out),
               box-shadow var(--duration-base) var(--ease-out)}
  .mode-key .mi{flex:none;opacity:.95}
  .mode-key:hover{box-shadow:var(--shadow-pop)}
  /* 四个按键各一色: 不选也是彩的, 一眼分清 */
  .mode-key[data-mode="chat"]{background:var(--color-surface);color:var(--color-text-muted);border-color:var(--color-line)}
  .mode-key[data-mode="sync"]{background:var(--color-accent-soft);color:var(--color-accent);border-color:var(--color-accent-bd)}
  .mode-key[data-mode="auto"]{background:var(--color-warn-soft);color:var(--color-warn);border-color:var(--color-warn)}
  .mode-key[data-mode="yolo"]{background:var(--color-danger-soft);color:var(--color-danger);border-color:var(--color-danger)}
  /* 选中: 该模式的实底 + 反差字 (随深浅主题自动换), 不引入硬编码色值 */
  .mode-key.active{box-shadow:var(--shadow-input)}
  .mode-key.active[data-mode="chat"]{background:var(--color-text-muted);color:var(--color-bg);border-color:var(--color-text-muted)}
  .mode-key.active[data-mode="sync"]{background:var(--color-accent);color:var(--color-surface-raised);border-color:var(--color-accent)}
  .mode-key.active[data-mode="auto"]{background:var(--color-warn);color:var(--color-surface-raised);border-color:var(--color-warn)}
  .mode-key.active[data-mode="yolo"]{background:var(--color-danger);color:var(--color-surface-raised);border-color:var(--color-danger)}
  /* P1: 全局 :focus-visible 的 box-shadow 会被上面的 .active 规则盖掉
     (特异性 0,1,0 < 0,2,0), 实测键盘聚焦时只剩普通阴影、看不见焦点环。
     放在 active 之后, 用同/更高特异性把原 --p-focus-ring 令牌抢回来。 */
  .mode-key:focus-visible,
  .mode-key.active:focus-visible{box-shadow:var(--p-focus-ring);outline:none}
  /* 切换请求在途: 目标键半透明, 让用户知道点到了 */
  .mode-key.pending{opacity:.6}
  /* P2: 演示页非 chat 视图的「不绑定 Agent」提示条, 用原 chip 语言 */
  .demo-view-note{display:none}
  body.agent-demo .demo-view-note{display:block;max-width:var(--p-content-max);
    margin:0 auto var(--space-3);padding:var(--space-2) var(--space-3);
    font-family:var(--font-ui);font-size:var(--text-2xs);
    color:var(--color-text-muted);background:var(--color-surface);
    border:var(--p-hairline) solid var(--color-line);
    border-radius:var(--radius-md);box-shadow:var(--shadow-input)}
  /* 模型 chip: 显示 provider/model 的 model 段, 点击跳设置面板 */
  #mode-row #model-chip{background:var(--color-bg);color:var(--color-text);border-color:var(--color-line-strong);max-width:200px}
  #mode-row #model-chip:hover{background:var(--color-accent-soft);color:var(--color-accent);border-color:var(--color-accent-bd)}
  #mode-row #model-chip .ml{font-family:var(--font-mono);font-size:var(--text-2xs);overflow:hidden;
                            text-overflow:ellipsis;white-space:nowrap;max-width:150px}
  /* 信息 chip (推理投入 effort / git 分支): 只读状态, 不响应 hover 点击。
     用 id 而非 .info 类是为了在 updateGitChip 直接改 className 后样式仍生效。 */
  #mode-row #t-effort,#mode-row #git-chip{background:var(--color-bg);color:var(--color-text-muted);
                    border-color:var(--color-line-strong);cursor:default;max-width:180px}
  #mode-row #t-effort:hover,#mode-row #git-chip:hover{background:var(--color-bg);color:var(--color-text-muted);
                    border-color:var(--color-line-strong)}
  #mode-row #git-chip.dirty{color:var(--color-warn);border-color:var(--color-warn)}
  #mode-row #t-effort b,#mode-row #git-chip b{font-weight:var(--weight-medium);color:var(--color-text)}
  /* 当前模式一句话说明 (无 emoji) */
  #mode-hint{flex:1;min-width:0;font-size:var(--text-2xs);color:var(--color-text-faint);line-height:1.4;
             text-align:right;margin-left:var(--space-1);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  /* 空会话 hero 态: 输入区脱底, 切换行随之下移并保持居中 */
  body.hero #mode-row{margin-bottom:var(--space-2)}
  @media (max-width:760px){
    #mode-row{gap:var(--space-1-5);margin-bottom:var(--space-1-5)}
    #mode-row .chip{padding:var(--space-1) var(--space-2-5)}
    #mode-row #model-chip{max-width:150px}
    #mode-row #model-chip .ml{max-width:110px}
    #mode-hint{font-size:10px}
  }
  @media (max-width:480px){
    #mode-row{gap:var(--space-1);margin-bottom:var(--space-1)}
    #mode-row .chip{padding:var(--space-1) var(--space-2)}
    /* 极窄屏只留图标 + 简称, 说明文案隐藏, 把宽度让给输入框 */
    #mode-row .chip .mt{display:none}
    #mode-row .chip .mshort{display:inline}
    #mode-hint{display:none}
    #mode-row #model-chip{max-width:110px}
    #mode-row #model-chip .ml{max-width:80px}
    /* 输入框防溢出: flex:1 在窄容器里若没有 min-width:0 会被内容撑破 */
    #inp{min-width:0}
    #composer{padding:var(--space-2) var(--space-2) var(--space-2) var(--space-3)}
  }
  /* =================================================================
     视图路由 —— body[data-view] 切换 chat / mh / team 三个全屏视图。
     默认 data-view="chat", 与原 SPA 行为完全一致 (不破坏现有对话/侧栏/右面板)。
     切到非 chat 视图时, 隐藏聊天三件套 (#sidebar / #main / #rpanel), body 改 block,
     让 .app-view 以 width:100%;height:100% 铺满; body 已 width/height:100%+overflow:hidden。
     ================================================================= */
  body:not([data-view="chat"]) #main,
  body:not([data-view="chat"]) #sidebar,
  body:not([data-view="chat"]) #rpanel { display: none !important; }
  body:not([data-view="chat"]) { display: block; }

  .app-view { position: relative; width: 100%; height: 100%; overflow: auto;
              background: var(--color-bg); color: var(--color-text);
              font-family: var(--font-ui); }
  .app-view[hidden] { display: none !important; }

  /* 全局视图切换器 (右上角悬浮, 覆盖在所有视图之上) */
  #viewnav { position: fixed; top: 12px; right: 14px; z-index: 60;
             display: flex; gap: 2px; padding: 3px;
             background: var(--color-surface-raised); border: var(--p-hairline) solid var(--color-line-strong);
             border-radius: var(--radius-full); box-shadow: var(--shadow-pop,0 4px 14px rgba(0,0,0,.12)); }
  #viewnav .vn-btn { background: transparent; border: none; color: var(--color-text-muted);
                     font-family: var(--font-ui); font-size: var(--text-xs); font-weight: var(--weight-medium);
                     padding: 4px 12px; border-radius: var(--radius-full); cursor: pointer;
                     line-height: 1.4; transition: background var(--duration-base) var(--ease-out),
                     color var(--duration-base) var(--ease-out); white-space: nowrap;
                     text-decoration: none; display: inline-flex; align-items: center; }
  #viewnav .vn-btn:hover { color: var(--color-text); background: var(--color-hover); }
  #viewnav .vn-btn.active { background: var(--color-accent); color: #fff; }
  /* 右面板打开时 viewnav 左移让位, 避免遮挡 rp-tabs (右上角悬浮钮与面板tab重叠) */
  body.rp-open #viewnav { right: calc(340px + 14px); }
  @media (max-width:760px){ body.rp-open #viewnav { right: 14px; } }

  /* =================================================================
     MotionHarness (mh) 节点编辑器视图 —— 三栏: 调色板 / 画布 / 检查器+项目
     ================================================================= */
  #view-mh { display: flex; flex-direction: column; }
  #mh-banner { display: none; padding: 10px 16px; font-size: var(--text-sm);
               background: var(--color-warn-soft, #fef3c7); color: var(--color-warn, #b2620a);
               border-bottom: var(--p-hairline) solid var(--color-line); line-height: 1.5; }
  body[data-color-scheme="dark"] #mh-banner { background: rgba(178,98,10,.18); }
  #mh-banner.err { background: var(--color-danger-soft, #fee2e2); color: var(--color-danger, #b91c1c); }
  #mh-banner.ok { background: var(--color-success-soft, #dcfce7); color: #15803d; }
  #mh-main { flex: 1; display: flex; min-height: 0; }

  /* 左栏: 节点调色板 */
  #mh-palette { width: 200px; flex: none; background: var(--color-sidebar-bg);
                border-right: var(--p-hairline) solid var(--color-line);
                padding: 12px; overflow-y: auto; display: flex; flex-direction: column; gap: 6px; }
  #mh-palette h3 { font-size: var(--text-2xs); font-weight: var(--weight-section-label);
                   letter-spacing: .06em; text-transform: uppercase; color: var(--color-text-faint);
                   margin: 0 0 4px; }
  .mh-pal { background: var(--color-surface-raised); border: var(--p-hairline) solid var(--color-line);
            border-radius: var(--radius-md); padding: 7px 10px; font-size: var(--text-xs);
            color: var(--color-text); cursor: grab; user-select: none;
            transition: background var(--duration-base) var(--ease-out),
                        border-color var(--duration-base) var(--ease-out), transform var(--duration-base) var(--ease-out);
            line-height: 1.4; }
  .mh-pal:hover { background: var(--color-accent-soft); border-color: var(--color-accent-bd); transform: translateY(-1px); }
  .mh-pal:active { cursor: grabbing; transform: none; }
  .mh-pal .pn { font-weight: var(--weight-semibold); display: block; }
  .mh-pal .pd { color: var(--color-text-faint); font-size: 10px; display: block; margin-top: 1px; }
  .mh-pal-group { font-size: 10px; color: var(--color-text-faint); text-transform: uppercase;
                  letter-spacing: .06em; margin: 8px 0 2px; padding-left: 2px; }
  .mh-tpl { background: var(--color-surface-raised); border: var(--p-hairline) solid var(--color-line);
            border-radius: var(--radius-sm); padding: 5px 8px; font-size: 10px; cursor: pointer;
            margin-bottom: 3px; line-height: 1.3; transition: border-color var(--duration-base) var(--ease-out); }
  .mh-tpl:hover { border-color: var(--color-accent-bd); background: var(--color-accent-soft); }
  .mh-tpl .tn { font-weight: var(--weight-semibold); color: var(--color-text); display: block; }
  .mh-tpl .td { color: var(--color-text-faint); display: block; margin-top: 1px; }

  /* 中央: 节点画布 */
  #mh-canvas-wrap { flex: 1; position: relative; overflow: hidden;
                    background:
                      radial-gradient(circle at 1px 1px, var(--color-line-strong) 1px, transparent 0);
                    background-size: 20px 20px; background-color: var(--color-bg); }
  #mh-canvas-inner { position: absolute; left: 0; top: 0; transform-origin: 0 0;
                     will-change: transform; }
  .mh-tl-tracks { position: relative; display: flex; flex-direction: column; gap: 3px;
                  margin-bottom: 6px; max-height: 160px; overflow: auto; }
  .mh-tl-row { position: relative; height: 14px; background: var(--color-bg);
               border-radius: 3px; overflow: hidden; }
  .mh-tl-row-label { position: absolute; left: 3px; top: 0; font-size: 9px;
                     color: var(--color-text); z-index: 1; pointer-events: none; }
  .mh-tl-bar { position: absolute; top: 2px; height: 10px; border-radius: 2px;
               background: var(--color-accent); opacity: 0.8; }
  .mh-tl-time { font-family: var(--font-mono); font-size: 12px; color: var(--color-text); }
  #mh-svg { position: absolute; inset: 0; width: 100%; height: 100%;
            pointer-events: none; overflow: visible; }
  #mh-svg .edge { fill: none; stroke: var(--color-accent); stroke-width: 2;
                  stroke-linecap: round; pointer-events: stroke; cursor: pointer;
                  opacity: .8; transition: stroke-width var(--duration-base) var(--ease-out); }
  #mh-svg .edge:hover { stroke-width: 3.5; opacity: 1; }
  #mh-svg .edge.selected { stroke: var(--color-danger); stroke-width: 3.5; opacity: 1; }
  #mh-svg .edge.temp { stroke-dasharray: 6 4; opacity: .55; stroke: var(--color-text-muted); }

  .mh-node { position: absolute; min-width: 170px; max-width: 240px;
             background: var(--color-surface-raised); border: var(--p-hairline) solid var(--color-line-strong);
             border-radius: var(--radius-md); box-shadow: 0 2px 8px rgba(0,0,0,.08);
             font-size: var(--text-xs); font-family: var(--font-ui); user-select: none; }
  .mh-node.selected { border-color: var(--color-accent); box-shadow: 0 0 0 2px var(--color-accent-soft), 0 4px 16px rgba(0,0,0,.14); }
  .mh-node .mh-node-head { padding: 6px 10px; background: var(--color-surface);
                           border-bottom: var(--p-hairline) solid var(--color-line);
                           font-weight: var(--weight-semibold); color: var(--color-text-strong);
                           cursor: move; display: flex; align-items: center; gap: 6px;
                           border-radius: var(--radius-md) var(--radius-md) 0 0; }
  .mh-node .mh-node-head .nd { width: 8px; height: 8px; border-radius: 50%; background: var(--color-accent); flex: none; }
  .mh-node[data-type="Code"] .mh-node-head .nd { background: #79c0ff; }
  .mh-node[data-type="Highlight"] .mh-node-head .nd { background: #f9d76c; }
  .mh-node[data-type="Typewriter"] .mh-node-head .nd { background: #a5d6a7; }
  .mh-node[data-type="DataFlow"] .mh-node-head .nd { background: #ce93d8; }
  .mh-node[data-type="Caption"] .mh-node-head .nd { background: #90caf9; }
  .mh-node[data-type="Transition"] .mh-node-head .nd { background: #ffb74d; }
  .mh-node[data-type="Background"] .mh-node-head .nd { background: #80cbc4; }
  .mh-node[data-type="Export"] .mh-node-head .nd { background: #ef9a9a; }
  .mh-node .mh-node-body { padding: 7px 10px; color: var(--color-text-muted); font-size: 10px; line-height: 1.5;
                           white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 240px; }
  .mh-node .mh-port { position: absolute; width: 10px; height: 10px; border-radius: 50%;
                      background: var(--color-surface-raised); border: 2px solid var(--color-accent);
                      cursor: crosshair; top: 50%; transform: translateY(-50%); z-index: 2;
                      transition: transform var(--duration-base) var(--ease-out), background var(--duration-base) var(--ease-out); }
  .mh-node .mh-port:hover { transform: translateY(-50%) scale(1.4); background: var(--color-accent); }
  .mh-node .mh-port.port-in { left: -6px; }
  .mh-node .mh-port.port-out { right: -6px; border-color: var(--color-success, #2da44e); }
  .mh-node .mh-port.port-out:hover { background: var(--color-success, #2da44e); }
  .mh-node.no-in .mh-port.port-in { display: none; }
  .mh-node.no-out .mh-port.port-out { display: none; }

  /* 右栏: 检查器 + 项目面板 */
  #mh-right { width: 300px; flex: none; background: var(--color-sidebar-bg);
              border-left: var(--p-hairline) solid var(--color-line);
              display: flex; flex-direction: column; overflow: hidden; }
  #mh-right > .mh-rp-section { border-bottom: var(--p-hairline) solid var(--color-line);
                               padding: 10px 12px; flex: none; }
  #mh-scene-section { flex: 1; min-height: 0; display: flex; flex-direction: column;
                      border-bottom: none; overflow-y: auto; }
  #mh-right h3 { font-size: var(--text-2xs); font-weight: var(--weight-section-label);
                 letter-spacing: .06em; text-transform: uppercase; color: var(--color-text-faint);
                 margin: 0 0 8px; }
  .mh-field { display: flex; flex-direction: column; gap: 3px; margin-bottom: 8px; }
  .mh-field label { font-size: 10px; color: var(--color-text-faint); font-family: var(--font-mono);
                    letter-spacing: .03em; }
  .mh-field input, .mh-field textarea, .mh-field select {
    background: var(--color-bg); color: var(--color-text); border: var(--p-hairline) solid var(--color-line);
    border-radius: var(--radius-sm); padding: 5px 8px; font-family: var(--font-mono); font-size: var(--text-xs);
    outline: none; transition: border-color var(--duration-base) var(--ease-out); width: 100%; box-sizing: border-box; }
  .mh-field input:focus, .mh-field textarea:focus, .mh-field select:focus {
    border-color: var(--color-accent); }
  .mh-field textarea { min-height: 70px; resize: vertical; line-height: 1.5; }
  .mh-empty { color: var(--color-text-faint); font-size: var(--text-xs); font-style: italic;
              padding: 4px 0; }
  .mh-btn { background: var(--color-surface-raised); color: var(--color-text);
            border: var(--p-hairline) solid var(--color-line-strong); border-radius: var(--radius-sm);
            padding: 6px 10px; font-family: var(--font-ui); font-size: var(--text-xs);
            font-weight: var(--weight-medium); cursor: pointer;
            transition: background var(--duration-base) var(--ease-out),
                        border-color var(--duration-base) var(--ease-out), color var(--duration-base) var(--ease-out);
            margin: 3px 3px 3px 0; display: inline-flex; align-items: center; gap: 4px; }
  .mh-btn:hover { background: var(--color-hover); border-color: var(--color-accent); color: var(--color-accent); }
  .mh-btn.primary { background: var(--color-accent); color: #fff; border-color: transparent; }
  .mh-btn.primary:hover { opacity: .9; background: var(--color-accent); color: #fff; }
  .mh-btn:disabled { opacity: .45; cursor: not-allowed; }
  #mh-projects { list-style: none; padding: 0; margin: 0; max-height: 140px; overflow-y: auto; }
  #mh-projects li { padding: 5px 8px; font-family: var(--font-mono); font-size: var(--text-xs);
                    border-radius: var(--radius-sm); cursor: pointer; color: var(--color-text-muted);
                    transition: background var(--duration-base) var(--ease-out), color var(--duration-base) var(--ease-out);
                    white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  #mh-projects li:hover { background: var(--color-hover); color: var(--color-text); }
  #mh-projects li.active { background: var(--color-accent-soft); color: var(--color-text); font-weight: var(--weight-medium); }
  #mh-scene-js { width: 100%; min-height: 140px; background: var(--color-code-bg, #0d1117);
                 color: var(--color-code, #e6edf3); border: var(--p-hairline) solid var(--color-line);
                 border-radius: var(--radius-sm); padding: 8px; font-family: var(--font-mono);
                 font-size: 11px; line-height: 1.5; resize: vertical; outline: none; }
  :root[data-color-scheme="light"] #mh-scene-js { background: #f6f8fa; color: #24292f; }
  #mh-job-status { font-family: var(--font-mono); font-size: 10px; color: var(--color-text-muted);
                   margin-top: 6px; min-height: 14px; }
  #mh-media-out { margin-top: 8px; }
  #mh-media-out img, #mh-media-out video { max-width: 100%; border-radius: var(--radius-sm);
                                           border: var(--p-hairline) solid var(--color-line); display: block; }
  #mh-canvas-wrap.mh-connecting, #mh-canvas-wrap.mh-connecting * { cursor: crosshair !important; }
  #mh-svg .mh-conn-line { fill: none; stroke: var(--color-accent); stroke-width: 2;
                          stroke-dasharray: 5 4; opacity: .8; pointer-events: none; }

  /* 团队视图: GitHub 登录 + 协作黑板 */
  #view-team { display: block; padding: 20px; overflow: auto; }
  .team-wrap { display: flex; gap: 16px; max-width: 1280px; margin: 0 auto; align-items: flex-start; }
  .team-side { flex: 0 0 320px; display: flex; flex-direction: column; gap: 16px; }
  .team-main { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 10px; }
  .team-card { background: var(--color-bg-elev); border: var(--p-hairline) solid var(--color-line);
               border-radius: var(--radius-md); padding: 14px; display: flex; flex-direction: column; gap: 10px; }
  .tc-title { font-weight: 600; font-size: var(--text-sm); color: var(--color-text); }
  .gh-status { font-size: var(--text-xs); color: var(--color-text-muted); }
  .gh-user { display: flex; align-items: center; gap: 10px; }
  .gh-avatar { width: 36px; height: 36px; border-radius: 50%; border: var(--p-hairline) solid var(--color-line); }
  .gh-login { font-weight: 600; font-size: var(--text-sm); }
  .gh-id { font-size: var(--text-xs); color: var(--color-text-faint); font-family: var(--font-mono); }
  .field-row { display: flex; flex-direction: column; gap: 4px; }
  .field-row label { font-size: var(--text-xs); color: var(--color-text-faint); }
  .field-row input, .field-row textarea, .field-row select {
    background: var(--color-bg); color: var(--color-text); border: var(--p-hairline) solid var(--color-line);
    border-radius: var(--radius-sm); padding: 6px 8px; font-size: var(--text-sm); font-family: inherit; }
  .field-row textarea { resize: vertical; font-family: var(--font-mono); }
  .team-banner { font-size: var(--text-xs); padding: 6px 8px; border-radius: var(--radius-sm); }
  .team-banner.err { color: var(--color-danger); background: rgba(220,38,38,.08); }
  .team-banner.ok { color: var(--color-success, #16a34a); background: rgba(22,163,74,.08); }
  .rp-btn.danger { color: var(--color-danger); border-color: var(--color-danger); }
  .rp-btn.sm { padding: 3px 8px; font-size: var(--text-xs); }
  .team-main-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
  .tm-meta { display: flex; align-items: center; gap: 10px; font-size: var(--text-xs); color: var(--color-text-muted); }
  .tm-auto { display: flex; align-items: center; gap: 4px; cursor: pointer; }
  .tm-messages { display: flex; flex-direction: column; gap: 8px; max-height: calc(100vh - 140px); overflow: auto; }
  .tm-msg { background: var(--color-bg-elev); border: var(--p-hairline) solid var(--color-line);
            border-radius: var(--radius-sm); padding: 10px 12px; }
  .tm-msg-head { display: flex; align-items: center; gap: 8px; margin-bottom: 6px; flex-wrap: wrap; }
  .tm-msg-type { font-size: 10px; padding: 1px 6px; border-radius: var(--radius-xs);
                 background: var(--color-accent); color: #fff; text-transform: uppercase; }
  .tm-msg-key { font-family: var(--font-mono); font-size: var(--text-xs); color: var(--color-text); font-weight: 600; }
  .tm-msg-from { font-size: var(--text-xs); color: var(--color-text-faint); }
  .tm-msg-time { font-size: 10px; color: var(--color-text-faint); margin-left: auto; font-family: var(--font-mono); }
  .tm-msg-val { font-size: var(--text-sm); color: var(--color-text); white-space: pre-wrap;
                word-break: break-word; font-family: var(--font-mono); }
  /* 子视图切换 + 共享任务板 (kanban) */
  .tm-tabs { display: flex; align-items: center; gap: 8px; }
  .tm-tab.active { color: #fff; background: var(--color-accent); border-color: var(--color-accent); }
  #tm-pane[hidden], #tb-pane[hidden] { display: none; }
  .tb-new { display: flex; gap: 8px; flex-wrap: wrap; align-items: flex-end; }
  .tb-new input, .tb-new select {
    background: var(--color-bg); color: var(--color-text); border: var(--p-hairline) solid var(--color-line);
    border-radius: var(--radius-sm); padding: 6px 8px; font-size: var(--text-sm); font-family: inherit; }
  .tb-new #tb-title { flex: 1 1 220px; }
  .tb-new #tb-assignee, .tb-new #tb-due { flex: 0 1 160px; }
  .tb-cols { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; align-items: start; }
  .tb-col { background: var(--color-bg); border: var(--p-hairline) solid var(--color-line);
             border-radius: var(--radius-md); padding: 10px; display: flex; flex-direction: column;
             gap: 8px; max-height: calc(100vh - 280px); overflow: auto; }
  .tb-col-head { font-weight: 600; font-size: var(--text-xs); color: var(--color-text);
                 display: flex; align-items: center; gap: 6px; position: sticky; top: 0;
                 background: var(--color-bg); }
  .tb-col-cnt { font-family: var(--font-mono); background: var(--color-accent); color: #fff;
               border-radius: var(--radius-xs); padding: 0 6px; font-size: 10px; }
  .tb-card { background: var(--color-bg-elev); border: var(--p-hairline) solid var(--color-line);
             border-radius: var(--radius-sm); padding: 8px 10px; display: flex;
             flex-direction: column; gap: 5px; }
  .tb-card[draggable="true"] { cursor: grab; }
  .tb-card.dragging { opacity: 0.4; }
  .tb-col.drop-hover { border-color: var(--color-accent);
                       background: color-mix(in srgb, var(--color-accent) 8%, var(--color-bg)); }
  .tb-audit { margin-top: 10px; display: flex; flex-direction: column; gap: 4px;
              max-height: 320px; overflow: auto; }
  .tb-audit-row { display: flex; gap: 8px; font-size: var(--text-xs); color: var(--color-text);
                  padding: 4px 6px; border-bottom: var(--p-hairline) solid var(--color-line); }
  .tb-audit-act { font-weight: 600; min-width: 64px; }
  .tb-audit-who { color: var(--color-text-faint); }
  .tb-audit-ts { margin-left: auto; color: var(--color-text-faint); font-family: var(--font-mono); }
  .tb-card-head { display: flex; align-items: flex-start; gap: 6px; }
  .tb-pri { font-size: 10px; padding: 1px 6px; border-radius: var(--radius-xs);
            background: var(--color-accent); color: #fff; white-space: nowrap; }
  .tb-card.tb-pri-urgent .tb-pri { background: var(--color-danger); }
  .tb-card.tb-pri-high .tb-pri { background: #d97706; }
  .tb-card.tb-pri-low .tb-pri { background: var(--color-text-faint); }
  .tb-card-title { font-size: var(--text-sm); color: var(--color-text); word-break: break-word; }
  .tb-card-desc { font-size: var(--text-xs); color: var(--color-text-muted);
                  white-space: pre-wrap; word-break: break-word; }
  .tb-card-meta { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .tb-who { font-size: var(--text-xs); color: var(--color-text-faint); font-family: var(--font-mono); }
  .tb-due { font-size: 10px; color: var(--color-text-faint); font-family: var(--font-mono); }
  .tb-due.overdue { color: var(--color-danger); font-weight: 600; }
  .tb-card-acts { display: flex; gap: 4px; flex-wrap: wrap; margin-top: 2px; }
  @media (max-width: 900px) { .tb-cols { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
  /* ====== 媒体工作流 (Comfy-UI 式队列) ====== */
  .md-wrap { display: flex; gap: 14px; align-items: flex-start; padding: 16px; max-width: 1280px; margin: 0 auto; }
  .md-side { width: 300px; flex: 0 0 300px; display: flex; flex-direction: column; gap: 10px; }
  .md-main { flex: 1; min-width: 0; }
  .md-kinds { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 10px; }
  .md-kind { background: var(--color-bg); color: var(--color-text);
    border: var(--p-hairline) solid var(--color-line); border-radius: var(--radius-sm);
    padding: 5px 10px; font-size: var(--text-sm); font-family: inherit; cursor: pointer; }
  .md-kind.active { color: #fff; background: var(--color-accent); border-color: var(--color-accent); }
  .md-fields { display: flex; flex-direction: column; gap: 8px; }
  .md-fields textarea, .md-fields input, .md-fields select { background: var(--color-bg);
    color: var(--color-text); border: var(--p-hairline) solid var(--color-line);
    border-radius: var(--radius-sm); padding: 6px 8px; font-size: var(--text-sm); font-family: inherit; width: 100%; }
  .md-queue { display: flex; flex-direction: column; gap: 8px; }
  .md-job { background: var(--color-bg); border: var(--p-hairline) solid var(--color-line);
    border-radius: var(--radius-md); padding: 10px 12px; }
  .md-job-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .md-job-id { font-family: var(--font-mono); font-size: var(--text-xs); color: var(--color-text-muted); }
  .md-job-kind { font-family: var(--font-mono); font-size: var(--text-xs); color: var(--color-text-muted); }
  .md-st { font-size: 10px; padding: 1px 8px; border-radius: var(--radius-xs); color: #fff; white-space: nowrap; }
  .md-st.pending { background: var(--color-text-faint); }
  .md-st.running { background: var(--color-accent); }
  .md-st.done { background: #16a34a; }
  .md-st.error { background: var(--color-danger); }
  .md-st.cancelled { background: var(--color-text-faint); }
  .md-job-elapsed { font-family: var(--font-mono); font-size: var(--text-xs); color: var(--color-text-muted); }
  .md-job-params { font-size: var(--text-xs); color: var(--color-text-muted); margin-top: 4px;
    font-family: var(--font-mono); word-break: break-all; }
  .md-job-err { font-size: var(--text-xs); color: var(--color-danger); margin-top: 4px; }
  .md-job-prog { margin-top: 6px; }
  .md-job-bar { height: 6px; background: var(--color-bg-elev); border-radius: 999px; overflow: hidden; }
  .md-job-bar > span { display: block; height: 100%; background: var(--color-accent);
                       transition: width .25s ease; }
  .md-job-stage { font-size: var(--text-xs); color: var(--color-text-muted); margin-top: 3px;
                  font-family: var(--font-mono); }
  .md-preview { margin-top: 8px; }
  .md-preview img, .md-preview video, .md-preview audio { max-width: 100%; max-height: 320px;
    border-radius: var(--radius-sm); display: block; }
  .md-job-acts { display: flex; gap: 6px; margin-top: 8px; flex-wrap: wrap; }
  @media (max-width: 860px) { .md-wrap { flex-direction: column; } .md-side { width: 100%; flex: 1 1 auto; } }
  /* GitHub 设备授权弹窗 */
  .gh-modal { position: fixed; inset: 0; background: rgba(0,0,0,.5); display: flex;
              align-items: center; justify-content: center; z-index: 1000; }
  .gh-modal[hidden] { display: none; }
  .gh-modal-card { background: var(--color-bg-elev); border: var(--p-hairline) solid var(--color-line);
                   border-radius: var(--radius-md); padding: 20px; width: 380px; max-width: 90vw;
                   display: flex; flex-direction: column; gap: 14px; }
  .gh-modal-title { font-weight: 600; font-size: var(--text-md); }
  .gh-modal-body { font-size: var(--text-sm); color: var(--color-text); line-height: 1.6; }
  .gh-modal-body .gh-code { font-family: var(--font-mono); font-size: 20px; font-weight: 700;
                            letter-spacing: 2px; padding: 8px 12px; background: var(--color-bg);
                            border: var(--p-hairline) solid var(--color-line); border-radius: var(--radius-sm);
                            display: inline-block; margin: 6px 0; user-select: all; }
  .gh-modal-body .gh-uri { color: var(--color-accent); word-break: break-all; }
  /* 团组面板 (v0.4.2) */
  .tg-panel { max-width: 1280px; margin: 16px auto; padding: 16px;
              background: var(--color-bg-elev); border: var(--p-hairline) solid var(--color-line);
              border-radius: var(--radius-md); display: flex; flex-direction: column; gap: 14px; }
  .tg-panel[hidden] { display: none; }
  .tg-head { display: flex; align-items: center; justify-content: space-between; }
  .tg-title { font-weight: 700; font-size: var(--text-md); display: flex; align-items: center; gap: 8px; }
  .tg-badge { font-size: 10px; padding: 2px 7px; border-radius: var(--radius-xs);
              background: var(--color-accent); color: #fff; font-weight: 600; }
  .tg-empty { display: flex; flex-direction: column; gap: 12px; }
  .tg-create-row { display: flex; gap: 8px; flex-wrap: wrap; }
  .tg-create-row input, .tg-add-row input {
    background: var(--color-bg); color: var(--color-text); border: var(--p-hairline) solid var(--color-line);
    border-radius: var(--radius-sm); padding: 6px 8px; font-size: var(--text-sm); font-family: inherit; }
  .tg-body { display: flex; flex-direction: column; gap: 14px; }
  .tg-body[hidden] { display: none; }
  .tg-cols { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 14px; }
  .tg-list { display: flex; flex-direction: column; gap: 6px; margin: 8px 0; max-height: 220px; overflow: auto; }
  .tg-item { display: flex; align-items: center; gap: 8px; font-size: var(--text-xs);
             padding: 5px 8px; background: var(--color-bg); border: var(--p-hairline) solid var(--color-line);
             border-radius: var(--radius-sm); }
  .tg-item .tg-mono { font-family: var(--font-mono); }
  .tg-item .tg-role { margin-left: auto; font-size: 10px; padding: 1px 6px; border-radius: var(--radius-xs);
                      background: var(--color-accent); color: #fff; }
  .tg-item .tg-revoked { color: var(--color-danger); }
  .tg-item button { margin-left: 6px; }
  .tg-add-row { display: flex; gap: 6px; flex-wrap: wrap; }
  .tg-mcount { font-size: var(--text-xs); color: var(--color-text-faint); font-weight: 400; }
  .tg-hint { font-size: 10px; color: var(--color-text-faint); font-weight: 400; }
  .tg-caps { display: grid; grid-template-columns: repeat(auto-fill, minmax(210px, 1fr)); gap: 8px; }
  /* ===== 今日新增: 专家团 + Agent 图标 (ZCode 风格) ===== */
  .nx-row { display:flex; flex-wrap:wrap; gap:10px; align-items:stretch; }
  .nx-item { display:flex; align-items:center; gap:8px; padding:8px 10px;
             background:var(--color-surface-raised); border:var(--p-hairline) solid var(--color-line);
             border-radius:var(--radius-md); min-width:150px; flex:1 1 auto; max-width:230px;
             transition:border-color var(--duration-base) var(--ease-out), transform var(--duration-base) var(--ease-out); }
  .nx-item:hover { border-color:var(--color-line-strong); transform:translateY(-1px); }
  .nx-ico { width:26px; height:26px; flex:none; display:flex; align-items:center; justify-content:center; }
  .nx-ico svg { width:24px; height:24px; display:block; }
  .nx-meta { display:flex; flex-direction:column; min-width:0; }
  .nx-name { font-size:var(--text-sm); font-weight:var(--weight-semibold); color:var(--color-text-strong);
             white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .nx-sub { font-size:11px; color:var(--color-text-muted); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  /* 专家图标动画 (借鉴 ZCode 灵动感) */
  .ex-shield{animation:exShield 2.4s ease-in-out infinite}
  @keyframes exShield{0%,100%{transform:translateY(0)}50%{transform:translateY(-2px)}}
  .ex-spin-slow{animation:exSpin 6s linear infinite}
  @keyframes exSpin{to{transform:rotate(360deg)}}
  .ex-bob{animation:exBob 2s ease-in-out infinite}
  @keyframes exBob{0%,100%{transform:translateY(0)}50%{transform:translateY(-3px)}}
  .ex-pulse{animation:exPulse 1.6s ease-in-out infinite}
  @keyframes exPulse{0%,100%{opacity:1}50%{opacity:.55}}
  .ex-search{animation:exSearch 2.8s ease-in-out infinite}
  @keyframes exSearch{0%,100%{transform:translate(0,0)}25%{transform:translate(2px,-2px)}50%{transform:translate(-1px,1px)}75%{transform:translate(1px,0)}}
  .ex-zen{animation:exZen 5s ease-in-out infinite}
  @keyframes exZen{0%,100%{transform:scale(1)}50%{transform:scale(1.08)}}
  .ex-wave{animation:exWave 2.6s ease-in-out infinite}
  @keyframes exWave{0%,100%{transform:rotate(0)}30%{transform:rotate(-8deg)}60%{transform:rotate(8deg)}}
  .ex-glow{animation:exGlow 2s ease-in-out infinite}
  @keyframes exGlow{0%,100%{filter:drop-shadow(0 0 2px rgba(168,85,247,.6))}50%{filter:drop-shadow(0 0 8px rgba(168,85,247,.9))}}
  .ex-grow{animation:exGrow 2.2s ease-in-out infinite}
  @keyframes exGrow{0%,100%{transform:scaleY(1)}50%{transform:scaleY(.85)}}
  .ex-focus{animation:exFocus 2.4s ease-in-out infinite}
  @keyframes exFocus{0%,100%{transform:scale(1)}50%{transform:scale(1.12)}}
  .ex-rotate{animation:exRotate 8s linear infinite}
  @keyframes exRotate{to{transform:rotate(360deg)}}
  .tg-cap { display: flex; align-items: flex-start; gap: 8px; padding: 8px;
            background: var(--color-bg); border: var(--p-hairline) solid var(--color-line);
            border-radius: var(--radius-sm); }
  .tg-cap-dot { width: 8px; height: 8px; border-radius: 50%; margin-top: 5px; flex: none; }
  .tg-cap-dot.on { background: #16a34a; }
  .tg-cap-dot.off { background: var(--color-text-faint); }
  .tg-cap-dot.rest { background: var(--color-warning, #d97706); }
  .tg-cap-meta { min-width: 0; }
  .tg-cap-name { font-family: var(--font-mono); font-size: var(--text-xs); font-weight: 600; color: var(--color-text); }
  .tg-cap-src { font-size: 10px; color: var(--color-accent); }
  .tg-cap-desc { font-size: 10px; color: var(--color-text-faint); line-height: 1.4; }
  .gh-modal-actions { display: flex; justify-content: flex-end; gap: 8px; }

  /* =================================================================
     体验完善层 —— 严格沿用青奈设计令牌, 只做增量微调
     -----------------------------------------------------------------
     约束: 不引入任何新色值 / 新圆角 / 新字体 / 新断点;
           不覆盖任何既有规则 (原 760/640/480 三档响应式逐字保留);
           原 640px 档的 64px 图标条仍是收起态, 只在 body.side-open
           时按需展开为完整侧栏浮层。
     ================================================================= */

  /* 首屏: 副标题 + 一键示例 (沿用 .chip 语言: 3px 圆角 / 发丝线 / surface 底) */
  #greet-sub{display:none}
  body.hero #greet-sub{display:block;width:100%;text-align:center;
      font-family:var(--font-ui);font-size:var(--text-xs);
      color:var(--color-text-faint);line-height:1.7;
      padding:0 0 var(--space-3);
      animation:greetIn .5s var(--ease-out) .08s both}
  #starter-row{display:none}
  body.hero #starter-row{display:flex;flex-wrap:wrap;justify-content:center;
      gap:var(--space-2);max-width:var(--p-content-max);
      margin:var(--space-3) auto 0;padding:0 var(--space-2)}
  .starter{font-family:var(--font-ui);font-size:var(--text-xs);line-height:1.5;
      color:var(--color-text-muted);background:var(--color-surface);
      border:var(--p-hairline) solid var(--color-line-strong);
      border-radius:var(--radius-md);
      padding:var(--space-2) var(--space-3);cursor:pointer;
      transition:color var(--duration-base) var(--ease-out),
                 background var(--duration-base) var(--ease-out),
                 border-color var(--duration-base) var(--ease-out)}
  .starter:hover{color:var(--color-text-strong);
      background:var(--color-accent-soft);border-color:var(--color-accent-bd)}
  .starter:active{background:var(--color-hover)}

  /* 微动效与焦点: 一律用原缓动 / 原焦点环令牌 */
  .msg{animation:msgIn .26s var(--ease-out) both}
  @keyframes msgIn{from{opacity:0;transform:translateY(6px)}to{opacity:1;transform:none}}
  body.hero #main{background-image:radial-gradient(ellipse 60% 42% at 50% 38%,
      var(--color-accent-soft) 0%, transparent 72%)}
  :focus-visible{box-shadow:var(--p-focus-ring)}
  @media (prefers-reduced-motion:reduce){
    *,*::before,*::after{animation-duration:.01ms !important;
      animation-iteration-count:1 !important;transition-duration:.01ms !important}
  }

  /* 窄屏「按需展开」: 默认仍是原 640 档 64px 图标条, 不改动它。
     按钮半嵌在侧栏右缘 (position:absolute 相对 #sidebar, 原已 relative),
     不悬浮进主内容区, 因此不遮挡消息也不与 #viewnav 打架。 */
  #menu-toggle{display:none}
  #mobile-theme-btn{display:none}   /* 手机端由骨架段覆盖为 inline-flex */
  /* Claude App 对齐层的两个新增元素: 桌面一律不出现 */
  #mobile-topbar,#mobile-title{display:none}
  #side-scrim{display:none}
  body.side-open #menu-toggle{display:none}
  @media (max-width:640px){
    #menu-toggle{display:flex;align-items:center;justify-content:center;
      position:absolute;top:var(--space-4);right:calc(-1 * var(--space-3));
      z-index:var(--z-pop);width:26px;height:26px;
      font-family:var(--font-ui);font-size:var(--text-xs);
      color:var(--color-text-muted);background:var(--color-surface-raised);
      border:var(--p-hairline) solid var(--color-line-strong);
      border-radius:var(--radius-md);box-shadow:var(--shadow-pop);cursor:pointer;
      transition:color var(--duration-base) var(--ease-out),
                 background var(--duration-base) var(--ease-out)}
    #menu-toggle:hover{color:var(--color-text);background:var(--color-hover)}
    #side-scrim{display:block;position:fixed;inset:0;
      z-index:calc(var(--z-modal) - 1);background:var(--color-scrim-strong);
      opacity:0;pointer-events:none;
      transition:opacity var(--duration-base) var(--ease-out)}
    body.side-open #side-scrim{opacity:1;pointer-events:auto}
    /* 展开态才浮起; 收起态的 width:64px / min-width:64px 原规则完全不动 */
    body.side-open #sidebar{position:fixed;left:0;top:0;bottom:0;
      z-index:var(--z-modal);width:var(--p-sidebar-w);
      min-width:var(--p-sidebar-w);box-shadow:var(--shadow-lg)}
    body.side-open #newbtn{justify-content:flex-start;
      padding:var(--space-4) var(--space-3) var(--space-2)}
    body.side-open #newbtn .lbl{display:inline}
    body.side-open #sidebar .foot{flex-direction:row;align-items:center;
      gap:var(--space-1)}
    body.side-open #sidefoot{display:block}
    body.hero #starter-row .starter{padding:var(--space-1-5) var(--space-2)}
  }
  /* 非 chat 视图一律不出现抽屉控件 */
  /* 手机端汉堡在所有视图都要可用 (否则切到「动画」就回不来), 只对桌面隐藏 */
  body:not([data-view="chat"]):not(.mobile-ready) #menu-toggle,
  body:not([data-view="chat"]):not(.mobile-ready) #side-scrim{display:none !important}

  /* =================================================================
     安卓 / 触屏兼容层 —— 只在 body.mobile-ready 下生效, 桌面零影响
     -----------------------------------------------------------------
     启动脚本在 (pointer:coarse) / 有触摸 / 窄屏时加类; 全部走原令牌,
     不新增色板 / 字体 / 圆角口径, 不改原 760/640/480 三档响应式。
     覆盖: Android 8~15 Chrome / 系统 WebView / 微信 X5 / 三星浏览器,
     320~480dp 窄屏, 刘海与手势导航安全区, 软键盘与地址栏高度抖动。
     一律渐进增强: 不依赖 dvh / :has / container query, 老 WebView 回退。
     ================================================================= */
  /* 可视高度: 安卓地址栏收起/展开 + 软键盘会改变可视区。启动脚本把
     visualViewport.height 写进 --app-h(px); 无该 API 时自动回退原
     html,body{height:100%}, 不白屏。 */
  body.mobile-ready{height:var(--app-h,100%);min-height:var(--app-h,100%);
    -webkit-tap-highlight-color:transparent;touch-action:manipulation;
    overscroll-behavior:none}
  body.mobile-ready #msgs,body.mobile-ready .app-view,
  body.mobile-ready #view-team,body.mobile-ready #settings .scontent{
    overscroll-behavior:contain;-webkit-overflow-scrolling:touch}

  /* 安全区 (meta 已有 viewport-fit=cover): 刘海 / 挖孔 / 手势条 / 导航栏 */
  body.mobile-ready #main{padding-top:env(safe-area-inset-top,0px)}
  body.mobile-ready #inputbar{
    padding-bottom:calc(var(--space-4) + env(safe-area-inset-bottom,0px));
    padding-left:calc(var(--space-3) + env(safe-area-inset-left,0px));
    padding-right:calc(var(--space-3) + env(safe-area-inset-right,0px))}
  body.mobile-ready #msgs{
    padding-left:calc(var(--space-3) + env(safe-area-inset-left,0px));
    padding-right:calc(var(--space-3) + env(safe-area-inset-right,0px))}
  body.mobile-ready #sidebar{padding-left:env(safe-area-inset-left,0px)}
  body.mobile-ready #viewnav{top:calc(var(--space-3) + env(safe-area-inset-top,0px));
    right:calc(var(--space-3) + env(safe-area-inset-right,0px))}
  body.mobile-ready.side-open{overflow:hidden}
  body.mobile-ready.side-open #sidebar{
    padding-top:env(safe-area-inset-top,0px);
    padding-bottom:env(safe-area-inset-bottom,0px)}

  /* 手机端骨架重排见本层末尾的「手机端骨架」段。 */
  /* 极窄 320~360dp: 复用原 480 档再收一档 (Galaxy Fold 外屏 / 老机型) */
  @media (max-width:360px){
    body.mobile-ready #msgs,body.mobile-ready #inputbar{
      padding-left:var(--space-2);padding-right:var(--space-2)}
    body.mobile-ready.hero #msgs{padding-left:var(--space-2);padding-right:var(--space-2)}
    body.mobile-ready #greet-sub{font-size:var(--text-2xs)}
    body.mobile-ready #starter-row .starter{
      font-size:var(--text-2xs);padding:var(--space-1-5) var(--space-2)}
    body.mobile-ready #composer{padding-left:var(--space-3)}
  }
  /* 横屏矮屏: 别让 hero 把输入框顶出屏幕 */
  @media (max-height:480px) and (orientation:landscape){
    body.mobile-ready.hero #welcome{height:96px}
    body.mobile-ready.hero #greet{font-size:var(--text-base)}
    body.mobile-ready #starter-row{display:none}
    body.mobile-ready #msgs{padding-top:var(--space-2);padding-bottom:var(--space-2)}
  }

  /* 触摸目标 >=44dp (Material 口径) + 输入框 16px 防 Android 聚焦缩放 */
  @media (pointer:coarse){
    body.mobile-ready #send{width:44px;height:44px;margin-left:var(--space-2)}
    body.mobile-ready #stop{min-height:44px;padding:var(--space-2) var(--space-3)}
    body.mobile-ready .starter{min-height:44px}
    body.mobile-ready #menu-toggle{width:44px;height:44px;
      right:calc(-1 * var(--space-4))}
    body.mobile-ready .vn-btn{min-height:44px;padding:var(--space-2) var(--space-3)}
    body.mobile-ready #newbtn{min-height:44px}
    body.mobile-ready .mode-key{min-height:44px}
    body.mobile-ready #inp{font-size:16px}
    body.mobile-ready input[type=text],body.mobile-ready input[type=password],
    body.mobile-ready input[type=number],body.mobile-ready input[type=search],
    body.mobile-ready select,body.mobile-ready textarea{font-size:16px}
  }
  /* 触屏点完 :hover 会粘住 (Android WebView 常见), 还原为常态 */
  @media (hover:none){
    body.mobile-ready .starter:hover{color:var(--color-text-muted);
      background:var(--color-surface);border-color:var(--color-line-strong)}
    body.mobile-ready #send:hover{opacity:1;background:var(--color-send-bg);
      box-shadow:var(--shadow-send)}
    body.mobile-ready #menu-toggle:hover{color:var(--color-text-muted);
      background:var(--color-surface-raised)}
    body.mobile-ready .vn-btn:hover{background:var(--color-surface)}
  }

  /* 连接状态徽标: 明确「未连接 / 不绑定底层 Agent」, 不谎称已连服务。
     放在输入卡上方, 不用 fixed, 不与右上视图切换器 / 抽屉抢层级。 */
  #agent-badge{display:none;max-width:var(--p-content-max);
    margin:0 auto var(--space-2);font-family:var(--font-ui);
    font-size:var(--text-2xs);color:var(--color-text-muted);
    background:var(--color-surface);
    border:var(--p-hairline) solid var(--color-line);
    border-radius:var(--radius-md);
    padding:var(--space-1) var(--space-3);text-align:center;
    box-shadow:var(--shadow-input);
    transition:opacity var(--duration-base) var(--ease-out)}
  body.agent-offline #agent-badge,
  body.agent-demo #agent-badge{display:block}

  /* =================================================================
     手机端骨架重排 —— 真·适配, 不是微调
     -----------------------------------------------------------------
     只在 body.mobile-ready + 窄屏生效。桌面 / 窄桌面仍保持原 640 档
     64px 图标条; 令牌表零改动, 原 760/640/480 三档逐字保留。
     目标: 主内容全宽、输入区贴底、顶部只留一个把手、一行放得下。
     ================================================================= */
  /* 用「触屏 + 窄/矮视口」判定, 不能只写 max-width:640px ——
     手机横屏 740x360 宽度大于 640, 上一版骨架就整段失效了。 */
  @media (max-width:820px), (max-height:480px) and (pointer:coarse){
    /* 侧栏默认完全收起, 不再占 64px, 也不再出现竖排截断的文字 */
    body.mobile-ready #sidebar{display:none}
    /* 遮罩必须跟着骨架一起生效: 上一版只写在 640 档里, 横屏 740px 宽
       抽屉能打开却没有遮罩可点关闭。 */
    body.mobile-ready #side-scrim{display:block;position:fixed;inset:0;
      z-index:calc(var(--z-modal) - 1);background:var(--color-scrim-strong);
      opacity:0;pointer-events:none;
      transition:opacity var(--duration-base) var(--ease-out)}
    body.mobile-ready.side-open #side-scrim{opacity:1;pointer-events:auto}
    body.mobile-ready.side-open #sidebar{display:flex;position:fixed;
      left:0;top:0;bottom:0;z-index:var(--z-modal);
      width:min(84vw,var(--p-sidebar-w));min-width:0;
      box-shadow:var(--shadow-lg);
      padding-top:calc(env(safe-area-inset-top,0px) + var(--space-2));
      padding-bottom:calc(env(safe-area-inset-bottom,0px) + var(--space-2));
      padding-left:calc(env(safe-area-inset-left,0px) + var(--space-2));
      padding-right:var(--space-2)}
    /* 把手固定左上; 因为已移出 #sidebar, display:none 不会连带隐藏它 */
    body.mobile-ready #menu-toggle{display:flex;position:fixed;
      left:calc(env(safe-area-inset-left,0px) + var(--space-3));
      top:calc(env(safe-area-inset-top,0px) + var(--space-2));
      right:auto;z-index:var(--z-pop);width:44px;height:44px}
    body.mobile-ready.side-open #menu-toggle{display:none}
    /* 主题按钮与把手并排, 同为 44dp 触摸目标; 抽屉展开时一起收起 */
    body.mobile-ready #mobile-theme-btn{display:inline-flex;align-items:center;
      justify-content:center;position:fixed;
      left:calc(env(safe-area-inset-left,0px) + var(--space-3) + 52px);
      top:calc(env(safe-area-inset-top,0px) + var(--space-2));
      z-index:var(--z-pop);width:44px;height:44px;
      color:var(--color-text-muted);background:var(--color-surface-raised);
      border:var(--p-hairline) solid var(--color-line-strong);
      border-radius:var(--radius-md);box-shadow:var(--shadow-pop)}
    body.mobile-ready.side-open #mobile-theme-btn{display:none}
    /* 视图切换收进抽屉, 默认不占右上角 —— 顶部只留一个按钮 */
    body.mobile-ready #viewnav{display:none;top:auto;right:auto}
    /* 抽屉打开时 viewnav 由体验完善层临时搬进 #sidebar, 成为 flex 流内
       元素。此前用 position:fixed 浮在抽屉上, 只能靠 #searchbox 一个
       152px 魔法 margin 避让 —— 横屏 360dp 高时直接把底部 CTA 顶出屏幕。 */
    body.mobile-ready.side-open #viewnav{display:flex;position:static;
      z-index:auto;box-shadow:none}
    body.mobile-ready #main{
      padding-top:calc(env(safe-area-inset-top,0px) + 52px)}

    /* hero: 粒子/问候占上半, 输入区贴底 (不再整块垂直居中) */
    body.mobile-ready.hero #main{justify-content:center}
    body.mobile-ready.hero #msgs{flex:1;min-height:0;overflow:hidden;
      padding-top:var(--space-2);padding-bottom:var(--space-2)}
    body.mobile-ready.hero #welcome{height:100%;min-height:0;
      justify-content:center;padding-bottom:var(--space-2)}
    body.mobile-ready.hero #greet{padding-bottom:var(--space-1)}
    body.mobile-ready #greet-sub{font-size:var(--text-2xs);
      white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:100%}

    /* 输入区: 徽标一行 / 模式单按钮 / 示例卡横向滑动 (不换行堆叠) */
    body.mobile-ready #inputbar{padding-top:var(--space-2)}
    body.mobile-ready #agent-badge{white-space:nowrap;overflow:hidden;
      text-overflow:ellipsis;font-size:var(--text-2xs);
      padding:var(--space-1) var(--space-2)}
    body.mobile-ready #mode-row{flex-wrap:nowrap;gap:var(--space-2);
      min-height:0;margin-bottom:var(--space-2)}
    body.mobile-ready #mode-hint,body.mobile-ready #model-chip{display:none}
    /* 四色按键: 一行等宽 4 格, 不换行; 完整模式名 + 图标都放得下 */
    body.mobile-ready #mode-cycle{flex:1;min-width:0}
    body.mobile-ready .mode-key{flex:1;min-width:0;min-height:44px;
      padding:var(--space-1);gap:var(--space-1);font-size:var(--text-2xs)}
    body.mobile-ready #starter-row{flex-wrap:nowrap;justify-content:flex-start;
      overflow-x:auto;-webkit-overflow-scrolling:touch;scrollbar-width:none;
      padding-bottom:var(--space-1);margin-top:var(--space-2)}
    body.mobile-ready #starter-row::-webkit-scrollbar{display:none}
    body.mobile-ready #starter-row .starter{flex:none;white-space:nowrap}
  }
    /* ================================================================
       布局对齐 Claude App —— 仅几何 / 层级 / 顺序, 设计语言零改动
       ----------------------------------------------------------------
       56dp TopBar: 左菜单 / 居中会话标题 / 右动作图标;
       hero 居中偏上 (不再贴着输入区); 底部停靠 composer 卡:
       starter chips 在输入卡上方, 模式控制行在输入卡下方;
       抽屉覆盖 ~84vw: 字标 -> 导航列表 -> 会话列表 -> 底部 New chat CTA。
       全部沿用原令牌与 .tb-btn / .vn-btn / .starter / .chip 语言,
       零硬编码色值 / 零新圆角 / 零新字体 / 零新断点。
       ================================================================ */
    /* 固定顶栏: 发丝线 + 原 --color-bg, 高度含安全区 */
    body.mobile-ready #mobile-topbar{display:block;position:fixed;
      top:0;left:0;right:0;
      height:calc(env(safe-area-inset-top,0px) + 56px);
      padding-top:env(safe-area-inset-top,0px);
      background:var(--color-bg);
      border-bottom:var(--p-hairline) solid var(--color-line);
      z-index:calc(var(--z-pop) - 1)}
    body.mobile-ready #mobile-title{display:block;position:fixed;
      top:calc(env(safe-area-inset-top,0px) + 17px);
      left:50%;transform:translateX(-50%);
      max-width:calc(100vw - 120px);overflow:hidden;
      text-overflow:ellipsis;white-space:nowrap;
      font-family:var(--font-ui);font-size:var(--text-sm);
      font-weight:var(--weight-medium);color:var(--color-text);
      text-align:center;pointer-events:none;z-index:var(--z-pop)}
    /* 抽屉覆盖时顶栏一起收起, 不在抽屉上浮一层 */
    body.mobile-ready.side-open #mobile-topbar,
    body.mobile-ready.side-open #mobile-title{display:none}
    /* 右侧动作: 主题切换占 Claude 顶栏右侧图标位 (原在左侧第二格) */
    body.mobile-ready #mobile-theme-btn{
      left:auto;right:calc(env(safe-area-inset-right,0px) + var(--space-3))}
    /* 主内容让位给固定顶栏 */
    body.mobile-ready #main{
      padding-top:calc(env(safe-area-inset-top,0px) + 56px)}
    /* hero: 居中偏上, 与底部 composer 拉开距离 (Claude 空态 Top ~180dp) */
    body.mobile-ready.hero #main{justify-content:center}
    body.mobile-ready.hero #welcome{justify-content:center;
      padding-top:var(--space-4);padding-bottom:var(--space-4)}
    /* 底部停靠 composer 卡: 用 order 重排, 不增删任何元素 */
    body.mobile-ready #inputbar{display:flex;flex-direction:column;
      min-width:0;max-width:100%;
      padding-bottom:calc(env(safe-area-inset-bottom,0px) + var(--space-2))}
    /* flex 列陷阱: #starter-row 的 overflow-x:auto 在部分 WebView 里
       仍按 min-content 撑到 446px, 把整个 layout viewport 放大到 454px,
       于是 fixed 顶栏 / 遮罩 / 右侧按钮全部跑到屏幕外。显式归零。 */
    body.mobile-ready #inputbar > *{min-width:0;max-width:100%}
    body.mobile-ready #agent-badge{order:0}
    body.mobile-ready #starter-row{order:1;margin-top:0;
      margin-bottom:var(--space-2)}
    body.mobile-ready #composer{order:2}
    body.mobile-ready #mode-row{order:3;margin-top:var(--space-2);
      margin-bottom:0}
    /* 思考中提示属于「输入卡上方」的信息, 不是控制行下方。
       上一轮对齐 composer 顺序时误给 order:4, 实测它落到四色模式行
       下面 (y=709, 输入卡 y=595), 发消息时提示与输入区脱节。 */
    body.mobile-ready #think-pill{order:1}
    /* #slash 是 position:absolute, 不参与 flex 排序, 显式不设 order。
       它相对 #inputbar 用 bottom:100% 向上弹, 横屏只有 360dp 时面板
       271px 会顶到 y=-93 被状态栏裁掉 (实测)。按可视高限高, 内容靠
       既有 overflow-y:auto 滚动; --app-h 由 visualViewport 实时写入,
       老 WebView 无该变量时回退 100vh, 再由 min-height 兜底。 */
    body.mobile-ready #slash{
      max-height:calc(var(--app-h, 100vh) - 286px);min-height:96px}
    /* 抽屉: 视图切换器变成字标下的导航列表 (Claude Chats/Projects/Code) */
    body.mobile-ready.side-open #viewnav{
      flex-direction:column;align-items:stretch;gap:var(--space-1);
      width:auto;max-width:none;margin:var(--space-2) var(--space-3);
      background:transparent;border:0;box-shadow:none;padding:0}
    body.mobile-ready.side-open #viewnav .vn-btn{
      justify-content:flex-start;text-align:left;min-height:44px;
      padding-left:var(--space-3)}
    /* 导航进流后不再需要任何魔法 margin; 抽屉自身可滚动, 底部 CTA 用
       sticky 兜底, 保证任何高度/机型下都留在可视区内。 */
    body.mobile-ready.side-open #sidebar{overflow-y:auto}
    body.mobile-ready.side-open #searchbox{margin-top:0}
    body.mobile-ready.side-open #sessions{flex:1;min-height:44px}
    /* 新建会话 = 抽屉底部唯一高对比主 CTA (Claude "+ New chat")。
       用 flex order 放到流末尾 + #sessions flex:1 顶到底, 不用 absolute
       压在工具行上 (那样第二行工具按钮会被盖住)。 */
    body.mobile-ready.side-open #newbtn{position:sticky;bottom:0;
      z-index:1;order:99;
      margin:var(--space-2) var(--space-3)
             calc(env(safe-area-inset-bottom,0px) + var(--space-3));
      min-height:44px;justify-content:center;
      background:var(--color-accent);color:var(--color-surface-raised);
      border-color:var(--color-accent);box-shadow:var(--shadow-input)}
    body.mobile-ready.side-open .foot{display:flex;flex-wrap:wrap;
      gap:var(--space-1);padding-bottom:var(--space-1)}
    /* 窄抽屉里 4 个工具按钮原本被压到 ~30px, 中文逐字竖排; 让它们
       按自然宽度自动换行, 不新增任何视觉元素 */
    body.mobile-ready.side-open .foot .tb-btn{flex:none;white-space:nowrap}
    body.mobile-ready.side-open .foot .sp{display:none}
    body.mobile-ready.side-open #sidefoot{display:none}
  /* 横屏矮屏: 示例卡本来就该让位, 别和输入区抢高度 */
  @media (max-height:480px) and (orientation:landscape){
    body.mobile-ready.hero #welcome{min-height:0;justify-content:flex-end}
    body.mobile-ready #starter-row{display:none}
    /* 抽屉只有 ~360dp: 保留字标 / 导航 / 会话 / 主 CTA, 收起搜索框、
       工作区标签与工具行 (顶栏已有主题入口)。实测这样 CTA 才留在屏内。 */
    body.mobile-ready.side-open #viewnav .vn-btn{min-height:40px}
    body.mobile-ready.side-open #searchbox,
    body.mobile-ready.side-open #ws-name,
    body.mobile-ready.side-open .ws-label,
    body.mobile-ready.side-open .foot{display:none}
    body.mobile-ready.side-open #sessions{min-height:40px}
  }
</style>
</head>
"""
