# -*- coding: utf-8 -*-
"""Web 前端 (内联 HTML/CSS/JS + 自研设计令牌表, 无外链 CDN, 断网可用)。

样式来源: **原创** `assets/tuan-web.css` —— 按前端实际引用的令牌逐个定义
(颜色/间距/圆角/字号/字重/版式/动效/层级), 深浅主题由 `[data-color-scheme]`
自动切换。此前的实现是从第三方 npm 包 dist 目录拷贝的 minified CSS (640KB),
对 MIT 项目属版权风险, 已移除; 现文件约 7KB 且来源干净。

主题机制: localStorage "tuan-web.color-scheme" + <html data-color-scheme> 属性;
首次启动会从旧键 "kimi-web.color-scheme" 迁移一次 (老用户主题偏好不丢)。

品牌: TUAN; 欢迎屏为 "TUAN" 呼吸粒子 (canvas 采样文字像素, 粒子呼吸脉动,
随鼠标移动被推开/回位)。

功能: 会话持久化 / 上传(拖拽) / Markdown 渲染(含表格) / 安全面板 /
主题切换 / 导出 / 快捷键 / SSE 流式 / 右侧文件树·Diff 面板 / @ 引用文件 /
! 执行 shell / 会话分支 / 上下文与 token 监控 / MCP 状态 / 权限审批弹窗 / i18n。
"""
from __future__ import annotations

FRONTEND_HTML = r"""<!DOCTYPE html>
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
<body data-view="chat">
  <!-- 全局视图切换器: 右上角悬浮, 在所有视图上可见 -->
  <nav id="viewnav" aria-label="视图切换">
    <button class="vn-btn active" data-view-target="chat" type="button">对话</button>
    <button class="vn-btn" data-view-target="mh" type="button">动画</button>
    <button class="vn-btn" data-view-target="team" type="button">团队</button>
    <a class="vn-btn" href="/web/graph" title="数据流图工作台">数据流图</a>
  </nav>

  <!-- Claude App 布局对齐 · 56dp 固定顶栏 (仅几何, 不动设计语言)
       背景条 + 居中会话标题; 左把手 / 右动作沿用现有两个 .tb-btn。
       必须放在 #sidebar **之外**: 手机端侧栏默认 display:none,
       子元素即使 position:fixed 也不会显示。桌面端隐藏。 -->
  <header id="mobile-topbar" aria-hidden="true"></header>
  <div id="mobile-title" aria-label="当前会话"></div>
  <!-- 手机端顶部把手: 必须放在 #sidebar **之外** —— 手机端侧栏默认
       display:none, 子元素即使 position:fixed 也不会显示。桌面端隐藏。 -->
  <button id="menu-toggle" type="button" aria-label="展开会话列表" aria-expanded="false" title="展开会话列表">
    <svg viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M2.5 4h11M2.5 8h11M2.5 12h11"/></svg>
  </button>
  <!-- 手机端主题入口: 主题按钮原本在侧栏 .foot 里, 而手机端侧栏默认
       display:none, 用户得先开抽屉才够得着。这里放一个 body 直属的同款
       .tb-btn, 点击转发给 #btn-theme 复用 setTheme, 不复制一份逻辑。 -->
  <button id="mobile-theme-btn" class="tb-btn" type="button" aria-label="切换深浅主题" title="切换深浅主题">
    <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><circle cx="12" cy="12" r="9"/><path d="M12 3a9 9 0 0 1 0 18z" fill="currentColor" stroke="none"/></svg>
  </button>
  <aside id="sidebar">
    <div class="brand"><span class="mark"></span><span class="tuan">TUAN</span></div>
    <button id="newbtn">
      <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M8 2.5v11M2.5 8h11"/></svg>
      <span class="lbl" data-i18n="web.new_session">新建会话</span>
    </button>
    <input id="searchbox" type="text" data-i18n-ph="web.search" placeholder="搜索会话… (Ctrl+K)">
    <div class="ws-label" data-i18n="web.sessions">会话</div>
    <div id="ws-name"></div>
    <div id="sessions"></div>
    <div class="foot">
      <button class="tb-btn" id="btn-theme" title="切换主题">
        <svg class="ico-sun" viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><circle cx="12" cy="12" r="4.2"/><path d="M12 2v2.5M12 19.5V22M2 12h2.5M19.5 12H22M4.9 4.9l1.8 1.8M17.3 17.3l1.8 1.8M4.9 19.1l1.8-1.8M17.3 6.7l1.8-1.8"/></svg>
        <svg class="ico-moon" viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" style="display:none"><path d="M20.5 14.5A8.5 8.5 0 0 1 9.5 3.5a8.5 8.5 0 1 0 11 11z"/></svg>
      </button>
      <button class="tb-btn" id="btn-export" title="导出 Markdown (Ctrl+E)">
        <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M8 2v8.5M4.5 7l3.5 3.5L11.5 7"/><path d="M2.5 13.5h11"/></svg>
        <span data-i18n="web.export">导出</span>
      </button>
      <button class="tb-btn" id="btn-panel" title="工作面板 (Ctrl+B)">
        <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><rect x="1.8" y="2.5" width="12.4" height="11" rx="1.6"/><path d="M10 2.5v11"/></svg>
        <span data-i18n="web.panel">面板</span>
      </button>
      <button class="tb-btn" id="btn-settings" title="设置">
        <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33h.09a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51h.09a1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82v.09a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>
        <span data-i18n="web.settings">设置</span>
      </button>
      <a class="tb-btn" id="btn-graph" href="/web/graph" title="数据流图工作台">
        <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><circle cx="3" cy="3" r="1.4"/><circle cx="13" cy="3" r="1.4"/><circle cx="8" cy="8" r="1.4"/><circle cx="3" cy="13" r="1.4"/><circle cx="13" cy="13" r="1.4"/><path d="M4.3 3.6 6.7 7M9.3 7l2.4-3.4M4.3 11.6 6.7 9M9.3 9l2.4 2.6"/></svg>
        <span data-i18n="web.graph_workbench">数据流图</span>
      </a>
      <span class="sp"></span>
    </div>
    <div class="foot" style="padding-top:var(--space-05,2px)"><div id="sidefoot">…</div></div>
  </aside>
  <div id="side-scrim" aria-hidden="true"></div>
  <main id="main">
    <div id="msgs">
      <div id="welcome">
        <canvas id="tuan-canvas"></canvas>
        <div id="greet"></div>
        <div id="greet-sub">从一条消息开始 · 支持 @ 引用文件 / ! 执行命令 / 拖拽上传</div>
      </div>
    </div>
    <div id="inputbar">
      <!-- 连接状态: 仅在「底层 Agent 未连接 / 演示模式」时出现, 默认隐藏 -->
      <div id="agent-badge" role="status">未连接底层 Agent · 界面可离线预览</div>
      <!-- 模式切换: 一行四色分段按键; 点其它模式直选, 点当前模式循环下一个 -->
      <div id="mode-row" aria-label="模式切换">
        <div id="mode-cycle" class="mode-keys" role="group" aria-label="模式切换" data-mode="chat">
          <button class="mode-key active" data-mode="chat" type="button" aria-pressed="true" title="当前模式 chat"></button>
          <button class="mode-key" data-mode="sync" type="button" aria-pressed="false" title="切换到 sync"></button>
          <button class="mode-key" data-mode="auto" type="button" aria-pressed="false" title="切换到 auto"></button>
          <button class="mode-key" data-mode="yolo" type="button" aria-pressed="false" title="切换到 yolo"></button>
        </div>
        <button id="model-chip" class="chip" type="button" title="切换模型"><span class="ml">?</span></button>
        <span id="t-effort" class="chip" title="推理投入 (effort)"></span>
        <span id="git-chip" class="chip" title="git 分支"></span>
        <span id="mode-hint"></span>
      </div>
      <div id="think-pill"><span class="dot"></span><span id="think-label" data-i18n="web.thinking">思考中</span><span class="tt" id="think-time">0.0s</span></div>
      <div id="slash"><div class="sl-head" data-i18n="web.cmd_palette">命令面板 · 输入筛选, ↑↓ 选择, 回车插入</div><div id="slash-list"></div></div>
      <div id="composer">
        <div id="file-area"></div>
        <textarea id="inp" rows="1" data-i18n-ph="web.input" placeholder="输入消息..."></textarea>
        <input type="file" id="file-input" multiple accept="image/*,.txt,.md,.py,.js,.ts,.json,.yaml,.yml,.csv,.log">
        <button class="composer-btn" id="upload-btn" title="上传文件">
          <svg viewBox="0 0 16 16" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M7.5 1.5v8.5M4.5 3.5l3-2.5 3 2.5"/><path d="M2.5 9v4a1.5 1.5 0 0 0 1.5 1.5h8a1.5 1.5 0 0 0 1.5-1.5V9"/></svg>
        </button>
        <button id="send" title="发送">
          <svg viewBox="0 0 16 16" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M2.5 8L14 2.5 8 13.5V8.5"/><path d="M2.5 8l5.5.5"/></svg>
        </button>
        <button id="stop">■ 停止</button>
      </div>
      <!-- 首屏一键示例: 沿用 .chip 语言; 点一下填入输入框, 立刻可编辑/发送 -->
      <div id="starter-row" aria-label="快捷开始">
        <button class="starter" type="button" data-prompt="介绍一下这个仓库的结构和主要模块">了解这个仓库</button>
        <button class="starter" type="button" data-prompt="审查当前改动，指出潜在问题并给出修复建议">审查当前改动</button>
        <button class="starter" type="button" data-prompt="把 README 整理得更清晰，补充快速开始">整理文档</button>
        <button class="starter" type="button" data-prompt="@">引用一个文件</button>
        <button class="starter" type="button" data-prompt="!">执行一条命令</button>
      </div>
    </div>
  </main>
  <aside id="rpanel">
    <div class="rp-tabs">
      <button class="rp-tab active" data-tab="files" data-i18n="web.tab_files">文件</button>
      <button class="rp-tab" data-tab="diff" data-i18n="web.tab_diff">Diff</button>
      <button class="rp-tab" data-tab="ctx" data-i18n="web.tab_ctx">上下文</button>
      <button class="rp-tab" data-tab="mcp" data-i18n="web.tab_mcp">MCP</button>
      <button class="rp-tab" data-tab="plugins" data-i18n="web.tab_plugins">插件</button>
      <button class="rp-tab" data-tab="sec" data-i18n="web.tab_sec">安全</button>
    </div>
    <div class="rp-body" id="rp-files"><div class="rp-empty">加载中…</div></div>
    <div class="rp-body hidden" id="rp-diff"><div class="rp-empty">加载中…</div></div>
    <div class="rp-body hidden" id="rp-ctx"><div class="rp-empty">加载中…</div></div>
    <div class="rp-body hidden" id="rp-mcp"><div class="rp-empty">加载中…</div></div>
    <div class="rp-body hidden" id="rp-plugins"><div class="rp-empty">加载中…</div></div>
    <div class="rp-body hidden" id="rp-sec"><div class="rp-empty">加载中…</div></div>
  </aside>

<div id="approve"><div class="box">
  <div class="hd" data-i18n="web.approve_title">需要你确认</div>
  <div id="ap-risk"></div>
  <div class="cmd" id="ap-cmd"></div>
  <div id="ap-reasons"></div>
  <div id="ap-blast"></div>
  <div id="ap-sugg"></div>
  <div class="acts">
    <button id="ap-deny" data-i18n="web.approve_deny">拒绝</button>
    <button id="ap-allow" class="allow" data-i18n="web.approve_allow">允许执行</button>
  </div>
</div></div>

<!-- Agent ask_user 提问弹窗 -->
<div id="ask"><div class="box">
  <div class="hd">Agent 想问你</div>
  <div class="q" id="ask-q"></div>
  <div class="opts" id="ask-opts"></div>
  <div class="free"><input id="ask-input" type="text" placeholder="自定义回答…" /></div>
  <div class="acts">
    <button id="ask-skip">跳过</button>
    <button id="ask-submit" class="primary">回答</button>
  </div>
</div></div>

<div id="mention"></div>

<div id="trust"><div class="box">
  <div class="hd" data-i18n="web.trust_title">信任此工作区？</div>
  <div id="trust-path" class="cmd"></div>
  <div id="trust-desc" class="rp-empty">首次打开该目录，请选择信任级别。信任级别决定 Agent 在此目录的权限边界。</div>
  <div class="lvls">
    <button class="lvl" data-lvl="trusted"><h4 data-i18n="web.trust_trusted">完全信任</h4><p data-i18n="web.trust_trusted_d">完整权限（仍受安全引擎约束），可执行 shell 与写操作。</p></button>
    <button class="lvl" data-lvl="limited"><h4 data-i18n="web.trust_limited">受限</h4><p data-i18n="web.trust_limited_d">只读与规划可用，shell 需每次确认。</p></button>
    <button class="lvl" data-lvl="untrusted"><h4 data-i18n="web.trust_untrusted">不信任</h4><p data-i18n="web.trust_untrusted_d">只读，禁止执行 shell 命令。</p></button>
  </div>
</div></div>

<div id="settings"><div class="sbox">
  <div class="shead"><span class="stitle" data-i18n="web.settings">设置</span><button class="sclose" id="settings-close" title="关闭">✕</button></div>
  <div class="sbody">
    <nav class="snav" id="settings-nav"></nav>
    <div class="scontent" id="settings-content"><div class="rp-empty">加载中…</div></div>
  </div>
</div></div>

<!-- ================= 视图容器 (full-area, 与 chat 三件套互斥) ================= -->
<!-- MotionHarness 节点编辑器: 左调色板 / 中画布 / 右检查器+项目面板 -->
<section id="view-mh" class="app-view" hidden>
  <div id="mh-banner" role="status" aria-live="polite"></div>
  <div id="mh-main">
    <aside id="mh-palette">
      <h3>节点调色板</h3>
      <div class="mh-pal-group">基础</div>
      <div class="mh-pal" data-type="Code" draggable="true"><span class="pn">Code</span><span class="pd">源代码片段</span></div>
      <div class="mh-pal" data-type="Highlight" draggable="true"><span class="pn">Highlight</span><span class="pd">高亮指定行</span></div>
      <div class="mh-pal" data-type="Typewriter" draggable="true"><span class="pn">Typewriter</span><span class="pd">逐字显示</span></div>
      <div class="mh-pal" data-type="DataFlow" draggable="true"><span class="pn">DataFlow</span><span class="pd">数据流箭头</span></div>
      <div class="mh-pal-group">媒体 / 可视化</div>
      <div class="mh-pal" data-type="Caption" draggable="true"><span class="pn">Caption</span><span class="pd">字幕 / 标注</span></div>
      <div class="mh-pal" data-type="Image" draggable="true"><span class="pn">Image</span><span class="pd">图片叠加</span></div>
      <div class="mh-pal" data-type="Chart" draggable="true"><span class="pn">Chart</span><span class="pd">柱/折线图</span></div>
      <div class="mh-pal" data-type="Caption2" draggable="true"><span class="pn">CaptionBar</span><span class="pd">底部字幕栏</span></div>
      <div class="mh-pal" data-type="Logo" draggable="true"><span class="pn">Logo</span><span class="pd">品牌水印</span></div>
      <div class="mh-pal-group">组合</div>
      <div class="mh-pal" data-type="Transition" draggable="true"><span class="pn">Transition</span><span class="pd">过渡 (淡入/滑动)</span></div>
      <div class="mh-pal" data-type="Background" draggable="true"><span class="pn">Background</span><span class="pd">背景渐变</span></div>
      <div class="mh-pal" data-type="Export" draggable="true"><span class="pn">Export</span><span class="pd">分辨率/帧率/编码</span></div>
      <div class="mh-pal-group">模板</div>
      <div id="mh-template-list" style="font-size:11px;color:var(--muted);padding:4px 0;">加载中…</div>
    </aside>

    <div id="mh-canvas-wrap">
      <div id="mh-canvas-inner">
        <svg id="mh-svg"></svg>
        <!-- 节点 DOM 由 JS 动态注入 -->
      </div>
    </div>

    <aside id="mh-right">
      <div class="mh-rp-section" id="mh-inspector">
        <h3>检查器</h3>
        <div id="mh-inspector-body"><div class="mh-empty">未选中节点</div></div>
      </div>

      <div class="mh-rp-section" id="mh-project-panel">
        <h3>项目</h3>
        <div style="margin-bottom:6px;display:flex;gap:4px;flex-wrap:wrap">
          <button class="mh-btn" id="mh-btn-new-project" type="button">新建项目</button>
          <button class="mh-btn" id="mh-btn-refresh" type="button">刷新</button>
        </div>
        <ul id="mh-projects"></ul>
        <div id="mh-mhjson-info" class="mh-empty" style="margin-top:6px">未加载项目</div>
      </div>

      <div class="mh-rp-section" id="mh-scene-section" style="flex:1;display:flex;flex-direction:column;min-height:0">
        <h3>场景代码 (src/scene.js)</h3>
        <div style="margin-bottom:6px;display:flex;gap:4px;flex-wrap:wrap">
          <button class="mh-btn primary" id="mh-btn-compile" type="button" title="从节点图生成 scene.js">生成 scene.js</button>
          <button class="mh-btn" id="mh-btn-save" type="button" title="保存到当前项目">保存场景</button>
        </div>
        <textarea id="mh-scene-js" spellcheck="false" placeholder="// 点击「生成 scene.js」从节点图编译; 或直接手写。&#10;// 必须 export default ({root,width,height,pixelRatio}) => ({ prepareFrame(time){}, dispose(){} })"></textarea>
        <div style="margin-top:8px;display:flex;gap:4px;flex-wrap:wrap">
          <button class="mh-btn primary" id="mh-btn-preview" type="button">预览 (关键帧)</button>
          <button class="mh-btn" id="mh-btn-render" type="button">渲染 MP4</button>
        </div>
        <div id="mh-job-status"></div>
        <div id="mh-media-out"></div>
      </div>
    </aside>
  </div>
</section>

<!-- 团队视图: GitHub 登录 + 协作黑板 -->
<section id="view-team" class="app-view" hidden>
  <div class="team-wrap">
    <aside class="team-side">
      <div class="team-card">
        <div class="tc-title">GitHub 账号</div>
        <div id="gh-status" class="gh-status">检测中…</div>
        <div id="gh-user" class="gh-user" style="display:none">
          <img id="gh-avatar" class="gh-avatar" alt="avatar" />
          <div class="gh-meta">
            <div id="gh-login" class="gh-login"></div>
            <div id="gh-id" class="gh-id"></div>
          </div>
        </div>
        <button id="gh-btn-login" class="rp-btn primary" style="display:none" type="button">使用 GitHub 登录</button>
        <button id="gh-btn-logout" class="rp-btn" style="display:none" type="button">登出</button>
      </div>
      <div class="team-card">
        <div class="tc-title">发布更新</div>
        <div class="field-row"><label>类型</label>
          <select id="tm-type">
            <option value="status">状态</option>
            <option value="artifact">产出物</option>
            <option value="result">结果</option>
            <option value="request">请求</option>
            <option value="feedback">反馈</option>
            <option value="progress">进度</option>
          </select></div>
        <div class="field-row"><label>接收者</label>
          <input id="tm-recipient" type="text" placeholder="* (广播) 或成员 id" /></div>
        <div class="field-row"><label>键</label>
          <input id="tm-key" type="text" placeholder="如 status:T1" /></div>
        <div class="field-row"><label>内容</label>
          <textarea id="tm-value" rows="4" placeholder="要共享的笔记/状态/结果…"></textarea></div>
        <button id="tm-btn-post" class="rp-btn primary" type="button">发布到黑板</button>
        <button id="tm-btn-clear" class="rp-btn danger" type="button">清空黑板</button>
        <div id="tm-banner" class="team-banner" style="display:none"></div>
      </div>
    </aside>
    <main class="team-main">
      <div class="team-main-head">
        <div class="tc-title">协作黑板</div>
        <div class="tm-meta"><span id="tm-count">0 条</span>
          <button id="tg-btn-open" class="rp-btn sm" type="button">团组</button>
          <button id="tm-btn-refresh" class="rp-btn sm" type="button">刷新</button>
          <label class="tm-auto"><input id="tm-auto" type="checkbox" checked /> 自动刷新</label></div>
      </div>
      <div id="tm-messages" class="tm-messages"><div class="rp-empty">加载中…</div></div>
    </main>
  </div>
</section>

<!-- GitHub 登录弹窗 -->
<div id="gh-modal" class="gh-modal" hidden>
  <div class="gh-modal-card">
    <div class="gh-modal-title">GitHub 设备授权</div>
    <div id="gh-modal-body" class="gh-modal-body">正在申请设备码…</div>
    <div class="gh-modal-actions">
      <button id="gh-modal-close" class="rp-btn" type="button">关闭</button>
    </div>
  </div>
</div>

<!-- 团组面板 (v0.4.2): 本地团队 + 供应商/模型授权互通 -->
<div id="tg-panel" class="tg-panel" hidden>
  <div class="tg-head">
    <div class="tg-title">团组 <span class="tg-badge">v0.4.2 · 纯本地</span></div>
    <button id="tg-btn-close" class="rp-btn sm" type="button">收起</button>
  </div>
  <!-- 未创建态 -->
  <div id="tg-empty" class="tg-empty">
    <div class="rp-empty">还没有团组。创建一个团组, 最多 100 人共享供应商/模型 (授权需 key 所有者批准, 时限≤3月)。</div>
    <div class="tg-create-row">
      <input id="tg-name" type="text" placeholder="团组名称" />
      <input id="tg-owner" type="text" placeholder="团主 member_id" />
      <button id="tg-btn-create" class="rp-btn primary" type="button">创建团组</button>
    </div>
    <div id="tg-banner" class="team-banner" style="display:none"></div>
  </div>
  <!-- 已创建态 -->
  <div id="tg-body" class="tg-body" hidden>
    <div class="tg-cols">
      <!-- 成员 -->
      <div class="team-card">
        <div class="tc-title">成员 <span id="tg-mcount" class="tg-mcount"></span></div>
        <div id="tg-members" class="tg-list"></div>
        <div class="tg-add-row">
          <input id="tg-m-id" type="text" placeholder="member_id" />
          <input id="tg-m-role" type="text" placeholder="role (member/admin)" />
          <button id="tg-btn-addmember" class="rp-btn sm" type="button">添加</button>
        </div>
      </div>
      <!-- 供应商 -->
      <div class="team-card">
        <div class="tc-title">供应商凭证 (团主登记, 仅存指纹)</div>
        <div id="tg-providers" class="tg-list"></div>
        <div class="tg-add-row">
          <input id="tg-p-id" type="text" placeholder="provider_id" />
          <input id="tg-p-fp" type="text" placeholder="key 指纹" />
          <button id="tg-btn-regprovider" class="rp-btn sm" type="button">登记</button>
        </div>
      </div>
      <!-- 授权 -->
      <div class="team-card">
        <div class="tc-title">供应商授权 (≤90天)</div>
        <div id="tg-grants" class="tg-list"></div>
        <div class="tg-add-row">
          <input id="tg-g-prov" type="text" placeholder="provider_id" />
          <input id="tg-g-member" type="text" placeholder="member" />
          <input id="tg-g-days" type="number" placeholder="天数" min="1" max="90" />
          <button id="tg-btn-issuegrant" class="rp-btn sm" type="button">签发</button>
        </div>
      </div>
    </div>
    <!-- 能力矩阵 -->
    <div class="team-card">
      <div class="tc-title">Agent 能力矩阵 <span class="tg-mcount" id="tg-ccount"></span> <span class="tg-hint">融合多家 Agent 核心理念</span></div>
      <div id="tg-caps" class="tg-caps"></div>
    </div>
    <!-- 今日新增: 专家团 (ZCode 风格图标+动画) + Agent-of-Agents 图标 -->
    <div class="team-card">
      <div class="tc-title">今日新增 <span class="tg-hint">专家团 · 借鉴 ZCode 图标动画 · 各后端 Agent 图标</span></div>
      <div class="tg-caps">
        <div class="tg-cap" style="grid-column:1/-1">
          <div class="tg-cap-name" style="margin-bottom:6px">🧩 专家团 (12 位预置专家)</div>
          <div id="nx-experts" class="nx-row"></div>
        </div>
        <div class="tg-cap" style="grid-column:1/-1">
          <div class="tg-cap-name" style="margin-bottom:6px">🤖 Agent-of-Agents 后端 (10 家适配器)</div>
          <div id="nx-agents" class="nx-row"></div>
        </div>
      </div>
    </div>
  </div>
</div>

<script>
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
      tmCheckStatus().then(tmLoadBoard);
      if(!tmTimer){
        var auto = tm$('tm-auto');
        if(auto && auto.checked) tmTimer = setInterval(tmLoadBoard, 5000);
      }
    });

    // ====== MotionHarness 节点编辑器 (动画视图) ======
    // ComfyUI 风格节点图: 左调色板 / 中画布(SVG 连线) / 右检查器+项目+场景
    var MH_TYPES = {
      Code:        {label:'Code',        fields:[['code','textarea','源代码'],['lang','text','语言 (如 python)'],['start','num','start (s)'],['duration','num','duration (s)']]},
      Highlight:   {label:'Highlight',   fields:[['lines','text','行 (如 1,3-5)'],['color','text','高亮色'],['start','num','start (s)'],['duration','num','duration (s)']]},
      Typewriter:  {label:'Typewriter',  fields:[['cps','num','chars/sec'],['start','num','start (s)'],['duration','num','duration (s)']]},
      DataFlow:    {label:'DataFlow',    fields:[['steps','textarea','每行: A -> B: 标签'],['start','num','start (s)'],['duration','num','duration (s)']]},
      Caption:     {label:'Caption',     fields:[['text','text','字幕文本'],['start','num','start (s)'],['duration','num','duration (s)']]},
      Transition:  {label:'Transition',  fields:[['kind','select:fade,slide','类型'],['start','num','start (s)'],['duration','num','duration (s)']]},
      Background:  {label:'Background',  fields:[['colors','text','颜色 (逗号分隔)'],['direction','text','方向 (135deg)']]},
      Image:       {label:'Image',       fields:[['path','text','图片路径 (相对工作区)'],['x','num','x'],['y','num','y'],['w','num','w'],['h','num','h'],['fit','select:contain,cover','fit'],['opacity','num','不透明度 (0-1)'],['start','num','start (s)'],['duration','num','duration (s)']]},
      Chart:       {label:'Chart',       fields:[['chart_type','select:bar,line','图表类型'],['data','textarea','每行: 标签,数值'],['x','num','x'],['y','num','y'],['w','num','w'],['h','num','h'],['accent','text','强调色'],['start','num','start (s)'],['duration','num','duration (s)']]},
      Caption2:    {label:'CaptionBar',  fields:[['text','textarea','字幕文本'],['effect','select:fade,typewriter,slide','效果'],['font_size','num','字号'],['bg_opacity','num','背景不透明度'],['start','num','start (s)'],['duration','num','duration (s)']]},
      Logo:        {label:'Logo',        fields:[['text','text','Logo 文字'],['position','select:top_left,top_right,bottom_left,bottom_right,center','位置'],['font_size','num','字号'],['badge','select:0,1','圆形徽章'],['opacity','num','不透明度'],['start','num','start (s)'],['duration','num','duration (s)']]},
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
        function upd(){
          var v = inp.value;
          n.params[key] = (kind==='num') ? (parseFloat(v)||0) : v;
          mhRenderNodes();
        }
        inp.addEventListener('input', upd);
        inp.addEventListener('change', upd);
        wrap.appendChild(lab); wrap.appendChild(inp);
        body.appendChild(wrap);
      });
    }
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
      mhG.nodes.push(n);
      mhSelect({kind:'node', id:n.id});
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
        mhLoadProjects();
        mhSetBanner('已加载项目 '+pid, 'ok');
      });
    }
    function mhEnter(){
      if(mhEnterInit){ return; }
      mhEnterInit = true;
      mhBindCanvas(); mhBindPalette();
      mhRenderNodes(); mhRenderInspector();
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
          if(st) st.textContent = '任务 '+jobId+' · '+j.status + (j.returncode!=null?(' · rc='+j.returncode):'');
          if(j.status==='running'){ mhJobTimer = setTimeout(tick, 1200); return; }
          onDone(j);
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
        mhSetBanner('已从节点图生成 scene.js', 'ok');
      });
      on('mh-btn-save', function(){
        if(!mhProjectId){ mhSetBanner('请先新建/选择项目', 'err'); return; }
        var ta = mh$('mh-scene-js');
        mhApi('/api/mh/scene', {method:'PUT', headers:{'Content-Type':'application/json'},
          body: JSON.stringify({project_id: mhProjectId, scene_js: ta ? ta.value : ''})}).then(function(j){
          if(j.error) mhSetBanner('保存失败: '+j.error, 'err');
          else mhSetBanner('场景已保存', 'ok');
        });
      });
      on('mh-btn-preview', function(){
        mhEnsureProject().then(function(pid){
          if(!pid) return;
          mhSetBanner('预览任务提交中…', '');
          mhApi('/api/mh/preview', {method:'POST', headers:{'Content-Type':'application/json'},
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
          });
        });
      });
      on('mh-btn-render', function(){
        mhEnsureProject().then(function(pid){
          if(!pid) return;
          mhSetBanner('渲染任务提交中…', '');
          // 从 Export 节点取 fps/codec (若有)
          var fps=30, codec='h264';
          mhG.nodes.forEach(function(n){ if(n.type==='Export'){ fps=n.params.fps||fps; codec=n.params.codec||codec; } });
          mhApi('/api/mh/render', {method:'POST', headers:{'Content-Type':'application/json'},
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
