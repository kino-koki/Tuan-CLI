# -*- coding: utf-8 -*-
"""生成「手机实操预览页」—— 最新版 Web 工作台的**自包含单文件**副本。

用途: 不启动 ``tuan web``、不配置任何模型/Agent、不连任何后端, 把本脚本
产出的 HTML 直接拷到手机浏览器 (Chrome / 微信 / 系统 WebView) 打开, 就能
实操检验移动端布局、触摸目标、侧栏抽屉、示例卡、深浅主题、软键盘留白等。

做法:
- 逐字取 ``tuan_cli/web/frontend.py`` 的 ``FRONTEND_HTML`` (最新版本体);
- 把外链 ``/assets/tuan-web.css`` **内联**进 ``<style>``, 断网可用;
- 注入演示 shim 接管 ``window.fetch`` / ``window.open``: 所有 ``/api/*``
  返回本地合成数据, ``/api/chat`` 返回一段本地 SSE 流 (页面能真收到
  演示回复), **一次真实网络请求都不发**;
- 页面显式挂 ``agent-demo`` 类并显示「不绑定底层 Agent」徽标;
- 强制挂 ``mobile-ready``, 桌面浏览器打开也能看到移动端样式。

这是「页面显示不绑定底层 Agent」的交付形态: 视觉与交互是最新版工作台,
数据层完全本地, 不依赖 kernel / provider / 会话文件。

    python scripts/build_mobile_preview.py --output /path/预览.html
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tuan_cli.web.frontend import FRONTEND_HTML  # noqa: E402

TOKENS_CSS = ROOT / "tuan_cli" / "web" / "assets" / "tuan-web.css"
STYLESHEET_LINK = '<link rel="stylesheet" href="/assets/tuan-web.css">'

#: 演示模式 shim —— 必须在任何业务脚本之前执行 (注入到 <head>)。
#: 用 raw string 保留 JS 里的 \n 字面转义。
DEMO_SHIM = r"""<script>
/* ===================================================================
   演示模式 shim —— 本页不绑定任何底层 Agent, 零网络请求
   -------------------------------------------------------------------
   接管 window.fetch / window.open; /api/* 一律返回本地合成数据,
   /api/chat 返回一段本地 SSE 流, 让最新版前端的流式渲染照常工作。
   =================================================================== */
(function(){
  'use strict';
  window.__TUAN_DEMO__=true;

  function bytes(s){
    if(window.TextEncoder){return new TextEncoder().encode(s);}
    var u=unescape(encodeURIComponent(s)),a=new Uint8Array(u.length),i;
    for(i=0;i<u.length;i++)a[i]=u.charCodeAt(i);
    return a;
  }
  /* 模拟 SSE: 按小片返回, TextDecoder({stream:true}) 会正确跨片解中文 */
  function sseStream(text){
    var payload='event: session\ndata: {"id":"demo"}\n\n'
      +'event: delta\ndata: '+JSON.stringify(text)+'\n\n'
      +'event: done\ndata: {}\n\n';
    var raw=bytes(payload),chunks=[],i,size=28;
    for(i=0;i<raw.length;i+=size)chunks.push(raw.subarray(i,i+size));
    var idx=0;
    return {getReader:function(){
      return {read:function(){
        return new Promise(function(res){
          setTimeout(function(){
            if(idx>=chunks.length){res({done:true,value:undefined});return;}
            res({done:false,value:chunks[idx++]});
          },24);
        });
      },releaseLock:function(){},cancel:function(){return Promise.resolve();}};
    }};
  }
  function response(data,stream){
    return {
      ok:true,status:200,statusText:'OK',url:'',
      headers:{get:function(){return stream?'text/event-stream':'application/json';},
               has:function(){return true;}},
      json:function(){return Promise.resolve(data);},
      text:function(){return Promise.resolve(typeof data==='string'?data:JSON.stringify(data));},
      body:stream?sseStream(data):null,
      clone:function(){return response(data,stream);}
    };
  }

  /* 初始化会拉的几个端点, 给最小可用形状; 其余一律 {ok:true} */
  var DATA={
    '/api/info':{ok:true,i18n:{},model:'demo/no-agent',mode:'chat',
                 workspace:'（演示工作区 · 未连接 Agent）'},
    '/api/sessions':{ok:true,sessions:[{id:'demo',title:'演示会话',updated:'刚刚'}]},
    '/api/history':{ok:true,messages:[]},
    '/api/slash':{ok:true,commands:[
      {name:'/new',desc:'新建会话',tier:'core'},
      {name:'/clear',desc:'清空当前会话',tier:'core'},
      {name:'/diff',desc:'查看改动',tier:'core'},
      {name:'/export',desc:'导出对话',tier:'core'},
      {name:'/help',desc:'帮助',tier:'core'}]},
    '/api/settings':{ok:true,settings:{}},
    '/api/config':{ok:true,model:{},provider:{},security:{}},
    '/api/mode':{ok:true,mode:'chat'},
    '/api/files':{ok:true,files:[],dirs:[]},
    '/api/diff':{ok:true,diff:''},
    '/api/context':{ok:true,used:0,total:0},
    '/api/mcp':{ok:true,servers:[]},
    '/api/security':{ok:true},
    '/api/plugins':{ok:true,plugins:[]},
    '/api/skills':{ok:true,skills:[]},
    '/api/agents/registry':{ok:true,agents:[]},
    '/api/experts/registry':{ok:true,experts:[]},
    '/api/auth/status':{ok:true,logged_in:false,auth_optional:true},
    '/api/mh/status':{ok:true},
    '/api/mh/projects':{ok:true,projects:[]},
    '/api/mh/templates':{ok:true,templates:[]},
    '/api/team/board':{ok:true,items:[]},
    '/api/teamgroup/snapshot':{ok:true},
    '/api/agent-status':{ok:true}
  };
  function pick(url){
    var path=String(url).split('?')[0];
    return DATA[path]||{ok:true};
  }
  window.fetch=function(url,opt){
    var path=String(url).split('?')[0];
    if(path==='/api/mode'){
      /* 回显请求里的 mode, 让「单一按钮循环切换」在演示页里真能点 */
      var m='chat';
      try{m=JSON.parse((opt&&opt.body)||'{}').mode||'chat';}catch(e){}
      return Promise.resolve(response({ok:true,mode:m},false));
    }
    if(path==='/api/chat'){
      var msg='';
      try{msg=JSON.parse((opt&&opt.body)||'{}').message||'';}catch(e){}
      var reply='这是**手机实操演示页**：当前不绑定任何底层 Agent，'
        +'也不会发起网络请求。\n\n'
        +'你刚才输入的是：'+(msg||'（空）')+'\n\n'
        +'可以继续试：点首屏示例卡、`@` 拉起文件引用、左上角展开会话栏、'
        +'切换深浅主题、横竖屏切换、弹出软键盘看输入框是否被挡。\n\n'
        +'真实工作台请在终端敲 `tuan web` 后访问。';
      return Promise.resolve(response(reply,true));
    }
    return Promise.resolve(response(pick(path),false));
  };
  window.open=function(){return null;};  /* 拦截 /api/share 跳转 */
})();
</script>
"""


def build_preview_html() -> str:
    """返回自包含、零网络请求的最新版工作台 HTML。"""
    css = TOKENS_CSS.read_text(encoding="utf-8")
    html = FRONTEND_HTML

    assert STYLESHEET_LINK in html, "前端外链样式表位置变了, 请同步本生成器"
    html = html.replace(STYLESHEET_LINK,
                        "<style>\n" + css + "\n</style>", 1)

    # 标题 / body 类: 强制启用移动端样式 + 明确「不绑定 Agent」状态
    html = html.replace("<title>TUAN · Web Workbench</title>",
                        "<title>TUAN · 手机实操预览（不绑定 Agent）</title>", 1)
    html = html.replace('<body data-view="chat">',
                        '<body data-view="chat" class="agent-demo mobile-ready">', 1)
    html = html.replace("未连接底层 Agent · 界面可离线预览",
                        "演示模式 · 不绑定底层 Agent", 1)

    # 动画视图里的媒体相对 URL 会在 file:// 下触发请求; 演示页里置空
    html = re.sub(
        r"(img|v)\.src = '/api/mh/media\?path='\+encodeURIComponent\([^;]+\);",
        r"\1.src = '';", html)

    # shim 必须在第一个业务 <script> 之前
    head_end = html.index("<script>", html.index("<head>"))
    html = html[:head_end] + DEMO_SHIM + "\n" + html[head_end:]
    return html


def self_check(html: str) -> None:
    """生成后自检: 自包含、零外链、fetch 已接管、移动端层在。"""
    assert STYLESHEET_LINK not in html, "样式表没内联"
    assert 'href="/assets/' not in html and 'src="/api/' not in html, "仍有本地外链"
    assert "window.__TUAN_DEMO__=true" in html, "演示 shim 没注入"
    assert "window.fetch=function(url,opt)" in html, "fetch 没被接管"
    assert "body.mobile-ready" in html and "pointer:coarse" in html, "移动端层缺失"
    assert "safe-area-inset-bottom" in html, "安全区缺失"
    assert 'class="agent-demo mobile-ready"' in html, "演示/移动端类没挂上"
    assert "不绑定底层 Agent" in html, "状态徽标缺失"
    # 原前端自带一个内联 <style>, 令牌表内联又加一个
    assert html.count("<style>") == 2 and html.count("</style>") == 2
    # 除 favicon 的 SVG 命名空间外, 不应有 http(s) 外链
    head = html.split("<head>", 1)[1].split("</head>", 1)[0]
    assert "https://" not in head.replace("https://www.w3.org/2000/svg", "")
    assert "http://" not in head.replace("http://www.w3.org/2000/svg", "")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="生成手机实操预览页（自包含 / 不绑定 Agent）")
    ap.add_argument("--output", "-o", help="输出 HTML 路径 (--check 时可省略)")
    ap.add_argument("--check", action="store_true", help="只做自检并打印摘要, 不写文件")
    args = ap.parse_args(argv)

    html = build_preview_html()
    self_check(html)
    if not args.check:
        if not args.output:
            ap.error("需要 --output 指定输出路径")
        out = Path(args.output).expanduser().resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(html, encoding="utf-8")
    print(f"预览页: {len(html.encode('utf-8')):,} B | 内联 CSS | fetch 已接管 | 零网络请求")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
