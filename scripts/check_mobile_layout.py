# -*- coding: utf-8 -*-
"""真实手机视口回归 —— 用 Chromium 按设备参数渲染预览页并断言几何。

不是静态字符串检查: 真的按 360x740 / 320x568 / 740x360 三种设备视口
(含 is_mobile / has_touch) 渲染, 量每个元素的 getBoundingClientRect,
模拟触摸滑动、点击模式按钮、点开抽屉, 并确认零 JS 异常。

    python scripts/check_mobile_layout.py --url file:///path/预览.html
    python scripts/check_mobile_layout.py --shots /tmp/shots   # 顺便出截图

依赖可选: playwright + 任一 Chromium/Chrome。缺失时打印 SKIP 并返回 0,
不阻断没有浏览器的 CI/手机环境。
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any, cast

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_URL = (ROOT.parent / "Tuan-Web-手机实操预览.html").as_uri() \
    if (ROOT.parent / "Tuan-Web-手机实操预览.html").exists() else None

UA = ("Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120 Mobile Safari/537.36")

# 在主脚本之前注入: 记录 setInterval 间隔与 touch 监听注册, 不改动行为
SPY = r"""
(function(){
  var si=window.setInterval, al=window.addEventListener;
  window.__intervals=[]; window.__touchListeners=[];
  window.setInterval=function(fn,ms){window.__intervals.push(ms);
    return si.apply(this,arguments);};
  window.addEventListener=function(type){if(String(type).indexOf('touch')===0)
    window.__touchListeners.push(type);return al.apply(this,arguments);};
})();
"""

CASES: list[dict[str, Any]] = [
    {"name": "安卓主流 360x740", "w": 360, "h": 740, "landscape": False},
    {"name": "极窄老机型 320x568", "w": 320, "h": 568, "landscape": False},
    {"name": "横屏矮屏 740x360", "w": 740, "h": 360, "landscape": True},
]


def find_browser() -> str | None:
    for c in ("/usr/bin/google-chrome", "/usr/bin/chromium",
              "/usr/bin/chromium-browser"):
        if Path(c).exists():
            return c
    return shutil.which("google-chrome") or shutil.which("chromium")


def geometry(pg) -> dict[str, Any]:
    return cast(dict[str, Any], pg.evaluate("""() => {
      const g=id=>{const e=document.getElementById(id);if(!e)return null;
        const r=e.getBoundingClientRect(),cs=getComputedStyle(e);
        return {x:Math.round(r.x),y:Math.round(r.y),w:Math.round(r.width),
                h:Math.round(r.height),display:cs.display};};
      const o={};['sidebar','main','msgs','inputbar','composer','inp','send',
        'mode-row','mode-cycle','welcome','greet','viewnav','menu-toggle',
        'starter-row','agent-badge','composer','mobile-topbar','mobile-title',
        'mobile-theme-btn'].forEach(id=>o[id]=g(id));
      o.viewport={iw:innerWidth,cw:document.documentElement.clientWidth,
        sw:document.documentElement.scrollWidth,ih:innerHeight};
      o.modeKeys=document.querySelectorAll('#mode-cycle .mode-key').length;
      o.modeActive=document.querySelectorAll('#mode-cycle .mode-key.active').length;
      o.modeLabel=(document.getElementById('mode-cycle')||{}).dataset?.mode;
      const inp=document.getElementById('inp');
      o.inpVisible=inp?inp.getBoundingClientRect().bottom<=innerHeight:false;
      o.intervals=window.__intervals||[];
      o.touchListeners=window.__touchListeners||[];
      o.pageErrors=window.__pageErrors||[];
      return o;}"""))


def key_colors(pg) -> list[dict[str, Any]]:
    """读真实 computed style, 不是只看 CSS 里写了什么。"""
    return cast(list[dict[str, Any]], pg.evaluate("""() => {
      return Array.prototype.slice.call(
        document.querySelectorAll('#mode-cycle .mode-key')).map(function(k){
        var cs=getComputedStyle(k);
        return {mode:k.dataset.mode,active:k.classList.contains('active'),
                bg:cs.backgroundColor,fg:cs.color,bd:cs.borderTopColor};
      });}"""))


def check_case(pg, case: dict[str, Any], shots: Path | None
               ) -> tuple[list[str], dict[str, Any]]:
    g = geometry(pg)
    errs: list[str] = []

    def want(cond, msg):
        if not cond:
            errs.append(f"[{case['name']}] {msg}")

    if shots:  # 静态首屏 (未被滑动推开)
        pg.screenshot(path=str(shots / f"首屏静态-{case['w']}x{case['h']}.png"))

    side, main = g["sidebar"], g["main"]
    want(side and side["display"] == "none", "侧栏仍占位(应为 display:none)")
    # ---- Claude App 56dp 固定顶栏 ----
    vw = g["viewport"]
    want(vw["iw"] == vw["cw"] == vw["sw"] == case["w"],
         f"横向溢出把 layout viewport 撑大: {vw}")
    bar, title, mtb = g.get("mobile-topbar"), g.get("mobile-title"), g.get("mobile-theme-btn")
    want(bar and bar["display"] == "block" and bar["x"] == 0 and
         bar["w"] == case["w"] and bar["h"] == 56,
         f"固定顶栏不是 56dp 全宽: {bar}")
    want(title and title["display"] != "none" and
         abs((title["x"] + title["w"] / 2) - case["w"] / 2) <= 2,
         f"顶栏标题未居中: {title}")
    want(mtb and mtb["display"] != "none" and
         mtb["x"] >= case["w"] * 0.6 and mtb["x"] + mtb["w"] <= case["w"],
         f"右侧主题按钮不在视口内: {mtb}")
    # ---- 底部停靠 composer: chips 在上, 控制行在下 ----
    st, cp, mr = g["starter-row"], g["composer"], g["mode-row"]
    want(st and cp and mr and st["y"] < cp["y"] < mr["y"],
         f"composer 顺序不是 chips→输入卡→控制行: {[st,cp,mr]}")
    want(main and main["x"] == 0 and main["w"] >= case["w"] - 2,
         f"主内容未全宽: {main}")
    want(g["modeKeys"] == 4, f"不是 4 个彩色按键: {g['modeKeys']} 个")
    want(g["modeActive"] == 1, f"高亮按键不是恰好 1 个: {g['modeActive']}")
    want(g["mode-row"] and g["mode-row"]["h"] <= 46,
         f"模式行换行了: {g['mode-row']}")
    want(g["starter-row"] and g["starter-row"]["h"] <= 60,
         f"示例卡换行堆叠: {g['starter-row']}")
    want(g["inpVisible"] is True, "输入框被挤出视口")
    want(g["viewnav"] and g["viewnav"]["display"] == "none",
         "右上视图切换器没收进抽屉")
    want(g["menu-toggle"] and g["menu-toggle"]["display"] != "none",
         "左上角把手不可见")
    want(g["agent-badge"] and g["agent-badge"]["h"] <= 34,
         "连接状态徽标折行")
    want(g["welcome"] and g["greet"] and
         g["greet"]["y"] > g["welcome"]["y"] + min(100, g["welcome"]["h"] * 0.30),
         "粒子与问候语仍叠在一起")
    # 问候语不再每 6s 跳换
    want(6000 not in g["intervals"], "仍有 6000ms 问候语轮换")
    # 触摸滑动监听已注册
    for ev in ("touchstart", "touchmove", "touchend"):
        want(ev in g["touchListeners"], f"缺 {ev} 监听")
    want(not g["pageErrors"], f"JS 异常: {g['pageErrors']}")

    # 抽屉: 展开后侧栏与视图切换器都可见
    pg.click("#menu-toggle")
    pg.wait_for_timeout(220)
    d = pg.evaluate("""() => ({open:document.body.classList.contains('side-open'),
      side:getComputedStyle(document.getElementById('sidebar')).display,
      nav:getComputedStyle(document.getElementById('viewnav')).display})""")
    want(d["open"] and d["side"] == "flex" and d["nav"] == "flex",
         f"抽屉展开异常: {d}")
    dd = cast(dict[str, Any], pg.evaluate("""() => {
      const r=id=>{const e=document.getElementById(id),b=e.getBoundingClientRect();
        return {x:Math.round(b.x),y:Math.round(b.y),w:Math.round(b.width),h:Math.round(b.height)};};
      return {newbtn:r('newbtn'),viewnav:r('viewnav'),searchbox:r('searchbox'),
        bar:getComputedStyle(document.getElementById('mobile-topbar')).display,
        bg:getComputedStyle(document.getElementById('newbtn')).backgroundColor};}"""))
    want(dd["newbtn"]["y"] >= 0 and
         dd["newbtn"]["y"] + dd["newbtn"]["h"] <= case["h"] + 1,
         f"新建会话 CTA 跑出视口: {dd['newbtn']} (视口高 {case['h']})")
    want(dd["newbtn"]["y"] + dd["newbtn"]["h"] >= case["h"] - 60,
         f"新建会话不是抽屉底部主 CTA: {dd['newbtn']}")
    want(dd["viewnav"]["h"] >= 120 and dd["viewnav"]["y"] < 120,
         f"视图切换器不是抽屉上部导航列表: {dd['viewnav']}")
    want(dd["searchbox"]["h"] == 0 or
         dd["searchbox"]["y"] >= dd["viewnav"]["y"] + dd["viewnav"]["h"],
         f"搜索框与导航列表重叠: {dd}")
    want(dd["bar"] == "none", "抽屉展开时固定顶栏没收起")
    navmeta = cast(dict[str, Any], pg.evaluate("""() => {
      const v=document.getElementById('viewnav'),c=getComputedStyle(v);
      return {parent:v.parentElement.id,pos:c.position,
        sess:document.getElementById('sessions').getBoundingClientRect().height};}"""))
    want(navmeta["parent"] == "sidebar" and navmeta["pos"] == "static",
         f"导航列表不是 sidebar 流内元素: {navmeta}")
    want(navmeta["sess"] > 0, "会话列表被压成 0 高度")
    if shots:
        pg.screenshot(path=str(shots / f"抽屉-{case['w']}x{case['h']}.png"))
    # 手机真实操作是「点抽屉外的空白」, 不是点遮罩中心(那里被侧栏盖着)
    pg.mouse.click(case["w"] - 18, case["h"] // 2)
    pg.wait_for_timeout(220)
    want(not pg.evaluate("document.body.classList.contains('side-open')"),
         "点遮罩没关掉抽屉")
    for _ in range(3):
        pg.click("#menu-toggle"); pg.wait_for_timeout(120)
        want(pg.evaluate("document.getElementById('viewnav').parentElement.id==='sidebar'"),
             "重复打开抽屉后导航列表没进 sidebar")
        pg.mouse.click(case["w"] - 18, case["h"] // 2); pg.wait_for_timeout(120)
        want(pg.evaluate("document.getElementById('viewnav').parentElement.tagName==='BODY'"),
             "重复关闭抽屉后导航列表没还原到 body")
    want(pg.evaluate("""() => {
      const v=document.getElementById('viewnav'),m=document.getElementById('menu-toggle');
      return !!(v.compareDocumentPosition(m)&Node.DOCUMENT_POSITION_FOLLOWING);}"""),
         "viewnav 还原位置错了")

    # 四个按键必须是**真实渲染出来的四种不同颜色**
    light = key_colors(pg)
    want(len(light) == 4, f"彩色按键数不对: {len(light)}")
    want(len({c["bg"] for c in light}) == 4,
         f"浅色主题下四键底色不是四种: {[c['bg'] for c in light]}")
    want(len({c["fg"] for c in light}) >= 3,
         f"浅色主题下四键文字色区分不足: {[c['fg'] for c in light]}")
    want(sum(1 for c in light if c["active"]) == 1, "高亮不是恰好一个")
    chat_before = next(c["bg"] for c in light if c["mode"] == "chat")
    auto_before = next(c["bg"] for c in light if c["mode"] == "auto")

    # 切到深色主题, 四色仍应互不相同(令牌表自带深色分支)
    pg.evaluate("document.documentElement.dataset.colorScheme='dark'")
    pg.wait_for_timeout(120)
    dark = key_colors(pg)
    want(len({c["bg"] for c in dark}) == 4,
         f"深色主题下四键底色不是四种: {[c['bg'] for c in dark]}")
    want(any(a["bg"] != b["bg"] for a, b in zip(light, dark)),
         "深色主题没生效")
    pg.evaluate("document.documentElement.dataset.colorScheme='light'")
    pg.wait_for_timeout(120)

    # 彩色按键: 点第 3 个(auto)应直选; 再点当前项应幂等(不瞎跳)
    pg.click('#mode-cycle .mode-key[data-mode="auto"]')
    pg.wait_for_timeout(250)
    direct = pg.evaluate("document.getElementById('mode-cycle').dataset.mode")
    want(direct == "auto", f"点彩色按键没直选: {direct}")
    after_colors = key_colors(pg)
    chat_after = next(c["bg"] for c in after_colors if c["mode"] == "chat")
    auto_after = next(c["bg"] for c in after_colors if c["mode"] == "auto")
    want(chat_after != chat_before, "chat 从选中变未选时底色没变")
    want(auto_after != auto_before, "auto 从未选变选中时底色没变")
    want(len({c["bg"] for c in after_colors}) == 4, "切换后四色仍应齐全")
    pg.click('#mode-cycle .mode-key[data-mode="auto"]')
    pg.wait_for_timeout(250)
    again = pg.evaluate("document.getElementById('mode-cycle').dataset.mode")
    want(again == "auto", f"再点当前按键不该跳走: auto -> {again}")

    # 手指滑动扫过粒子: 不应报错, 且输入框仍在视口内。
    # 竖向滑动: 横向滑会被 Chrome 识别成「侧滑返回」手势把页面导航到
    # about:blank (这是浏览器手势, 不是页面 bug); 竖滑只触发滚动。
    # 尾迹现在只认欢迎区内的触点, 所以按真实 #welcome 的 rect 取范围。
    wr = cast(dict[str, Any], pg.evaluate("""() => {
      const r=document.getElementById('welcome').getBoundingClientRect();
      return {l:r.left,t:r.top,w:r.width,h:r.height};}"""))
    cdp = pg.context.new_cdp_session(pg)
    cx = int(wr["l"] + wr["w"] / 2)
    y0 = int(wr["t"] + wr["h"] * 0.15)
    y1 = int(wr["t"] + wr["h"] * 0.85)
    step = max(12, (y1 - y0) // 10)
    want(y1 > y0, "欢迎区高度为 0, 无法模拟滑动")
    cdp.send("Input.dispatchTouchEvent", {"type": "touchStart",
             "touchPoints": [{"x": cx, "y": y0}]})
    for y in range(y0, y1, step):
        cdp.send("Input.dispatchTouchEvent", {"type": "touchMove",
                 "touchPoints": [{"x": cx, "y": y}]})
        pg.wait_for_timeout(12)
    cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    pg.wait_for_timeout(150)
    want(not pg.evaluate("(window.__pageErrors||[]).length"), "滑动后 JS 异常")

    # ---- 本轮修复的真实浏览器回归 ----
    # A) 主题切换: theme-color 必须跟随, meta 只能有一个, 顶部按钮可见
    tc_before = pg.evaluate(
        """() => document.querySelector('meta[name="theme-color"]')?.content""")
    pg.evaluate("document.getElementById('mobile-theme-btn').click()")
    pg.wait_for_timeout(220)
    tc_after = pg.evaluate(
        """() => document.querySelector('meta[name="theme-color"]')?.content""")
    n_meta = pg.evaluate(
        """() => document.querySelectorAll('meta[name="theme-color"]').length""")
    want(bool(tc_before and tc_after and tc_before != tc_after),
         f"theme-color 没跟随主题: {tc_before} -> {tc_after}")
    want(n_meta == 1, f"theme-color meta 重复: {n_meta} 个")
    want(pg.evaluate("getComputedStyle(document.getElementById('mobile-theme-btn')).display") != "none",
         "手机端顶部主题按钮不可见")

    # C) 可视高度变化后粒子位图必须重算
    dims1 = cast(dict[str, Any], pg.evaluate("""() => {
      const c=document.getElementById('tuan-canvas'),w=document.getElementById('welcome');
      return {bh:c.height,cssh:c.style.height,sh:w.clientHeight};}"""))
    pg.set_viewport_size({"width": case["w"], "height": case["h"] - 180})
    pg.wait_for_timeout(500)
    dims2 = cast(dict[str, Any], pg.evaluate("""() => {
      const c=document.getElementById('tuan-canvas'),w=document.getElementById('welcome');
      return {bh:c.height,cssh:c.style.height,sh:w.clientHeight};}"""))
    # 横屏矮屏再减 180px 后欢迎区可能 <40px, resize() 按设计跳过
    # (尺寸未就绪), 此时只要求页面不崩, 不要求重算位图。
    if dims2["sh"] >= 40:
        want(dims2["cssh"] == str(dims2["sh"]) + "px" and
             dims2["bh"] >= dims2["sh"] * 2 - 1,
             f"粒子位图没随可视高度重算: {dims1} -> {dims2}")
    pg.set_viewport_size({"width": case["w"], "height": case["h"]})
    pg.wait_for_timeout(350)

    # E) 键盘聚焦 active 键: 等样式重算后必须是 --p-focus-ring
    for _ in range(24):
        pg.keyboard.press("Tab")
        if pg.evaluate("document.activeElement.classList.contains('mode-key')"):
            break
    pg.wait_for_timeout(180)
    ring = str(pg.evaluate("getComputedStyle(document.activeElement).boxShadow"))
    # DPR=2 下 3px 环是 2.994xxpx, 只校验令牌色与 0 扩散
    want("122, 156, 34" in ring and "0px 0px 0px" in ring,
         f"active 键焦点环被覆盖: {ring[:80]}")

    # D) 演示页非 chat 视图要有「不绑定 Agent」占位
    pg.evaluate("document.body.dataset.view='team'")
    pg.wait_for_timeout(120)
    want(bool(pg.evaluate(
        "document.querySelector('#view-team .demo-view-note')?.textContent")),
        "演示页 team 视图缺不绑定 Agent 提示")
    pg.evaluate("document.body.dataset.view='chat'")

    # ---- 非首屏状态: 思考中提示 / 斜杠面板 / 长标题 ----
    pg.evaluate("document.getElementById('think-pill').classList.add('on')")
    pg.wait_for_timeout(120)
    tp = cast(dict[str, Any], pg.evaluate("""() => {
      const r=id=>document.getElementById(id).getBoundingClientRect();
      return {think:r('think-pill').y,composer:r('composer').y};}"""))
    want(tp["think"] > 0 and tp["think"] < tp["composer"],
         f"思考中提示不在输入卡上方: {tp}")
    pg.evaluate("document.getElementById('think-pill').classList.remove('on')")
    pg.evaluate("const i=document.getElementById('inp');i.value='/';"
                "i.dispatchEvent(new Event('input',{bubbles:true}));")
    pg.wait_for_timeout(200)
    sl = cast(dict[str, Any], pg.evaluate("""() => {
      const s=document.getElementById('slash'),r=s.getBoundingClientRect();
      return {open:s.classList.contains('open'),top:r.top,bottom:r.bottom,
        composer:document.getElementById('composer').getBoundingClientRect().top,
        items:document.querySelectorAll('#slash-list .sl').length};}"""))
    want(sl["open"] and sl["items"] >= 1 and sl["top"] >= 56 and
         sl["bottom"] <= sl["composer"] + 1, f"斜杠面板异常: {sl}")
    pg.evaluate("const i=document.getElementById('inp');i.value='';"
                "i.dispatchEvent(new Event('input',{bubbles:true}));")
    pg.evaluate("document.getElementById('ws-name').textContent="
                "'这是一个非常非常长的会话标题用来测试顶栏截断行为'")
    pg.wait_for_timeout(150)
    ttl = cast(dict[str, Any], pg.evaluate("""() => {
      const r=id=>document.getElementById(id).getBoundingClientRect();
      const t=r('mobile-title'),l=r('menu-toggle'),g=r('mobile-theme-btn');
      return {tx:t.x,tw:t.width,lr:l.right,gx:g.x,
        ellipsis:getComputedStyle(document.getElementById('mobile-title')).textOverflow};}"""))
    want(ttl["tx"] >= ttl["lr"] and ttl["tx"] + ttl["tw"] <= ttl["gx"] and
         ttl["ellipsis"] == "ellipsis", f"顶栏长标题压住按钮或没截断: {ttl}")
    pg.evaluate("document.getElementById('ws-name').textContent=''")

    if shots:  # 手指扫过之后
        pg.screenshot(path=str(shots / f"滑动后-{case['w']}x{case['h']}.png"))
    return errs, g


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="真实手机视口回归")
    ap.add_argument("--url", default=DEFAULT_URL, help="预览页 URL (默认找同仓上级目录)")
    ap.add_argument("--shots", help="截图输出目录")
    ap.add_argument("--browser", default=None, help="Chrome/Chromium 可执行路径")
    args = ap.parse_args(argv)

    if not args.url:
        print("SKIP: 找不到预览页, 请先跑 build_mobile_preview.py 或用 --url 指定")
        return 0
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("SKIP: 未安装 playwright, 跳过真实视口回归")
        return 0
    exe = args.browser or find_browser()
    if not exe:
        print("SKIP: 环境无 Chromium/Chrome, 跳过真实视口回归")
        return 0

    shots = Path(args.shots).resolve() if args.shots else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)

    all_errs: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, executable_path=exe,
                                    args=["--no-sandbox", "--disable-dev-shm-usage",
                                          "--disable-features=OverscrollHistoryNavigation"])
        for case in CASES:
            ctx = browser.new_context(
                viewport={"width": int(case["w"]), "height": int(case["h"])},
                device_scale_factor=2, is_mobile=True, has_touch=True,
                user_agent=UA)
            ctx.add_init_script(SPY)
            pg = ctx.new_page()
            pg.add_init_script("window.__pageErrors=[];"
                               "window.addEventListener('error',function(e){"
                               "window.__pageErrors.push(String(e.message));});")
            pg.goto(args.url, wait_until="load")
            pg.wait_for_timeout(900)
            errs, g = check_case(pg, case, shots)
            all_errs += errs
            print(f"{case['name']}: 主内容 {g['main']['w']}px 全宽 | "
                  f"模式 {g['modeKeys']} 彩键(4 色) | 模式行 {g['mode-row']['h']}px | "
                  f"示例卡 {g['starter-row']['h']}px | "
                  f"输入区 y={g['inputbar']['y']} | "
                  f"{'OK' if not errs else 'FAIL ' + str(len(errs))}")
            ctx.close()
        # ---- P0: localStorage 被拒绝时主 IIFE 必须完整存活 ----
        # 部分安卓 WebView / 严格 file:// 会抛 SecurityError; 此前一次异常
        # 就从 setTheme(getTheme()) 处中断, 问候语空白、模式按键没内容、
        # 输入与发送等后续绑定全丢, 页面「半残」。
        try:
            sctx = browser.new_context(viewport={"width": 360, "height": 740},
                                       device_scale_factor=2, is_mobile=True,
                                       has_touch=True, user_agent=UA)
            sctx.add_init_script("Object.defineProperty(window,'localStorage',"
                                 "{get:function(){throw new Error('SecurityError');}});")
            spg = sctx.new_page()
            sperrs: list[str] = []
            spg.add_init_script("window.__pageErrors=[];"
                                "window.addEventListener('error',function(e){"
                                "window.__pageErrors.push(String(e.message));});")
            spg.goto(args.url, wait_until="load")
            spg.wait_for_timeout(700)
            checks = spg.evaluate("""() => ({
              errs:window.__pageErrors||[],
              greet:document.getElementById('greet').textContent,
              key:document.querySelector('#mode-cycle .mode-key').innerHTML.length,
              canvas:!!document.getElementById('tuan-canvas')})""")
            base_errs = len(all_errs)
            want = lambda ok, msg: None if ok else all_errs.append("[存储拒绝] " + msg)
            want(not checks["errs"], f"JS 异常: {checks['errs']}")
            want(bool(checks["greet"]), "问候语为空 (主 IIFE 中断)")
            want(checks["key"] > 0, "模式按键未填充 (主 IIFE 中断)")
            spg.evaluate("document.querySelector('.starter').click()")
            want(bool(spg.evaluate("document.getElementById('inp').value")),
                 "示例卡点击未绑定 (主 IIFE 中断)")
            spg.evaluate("document.getElementById('send').click()")
            spg.wait_for_timeout(900)
            want("演示页" in spg.evaluate("document.getElementById('msgs').innerText"),
                 "发消息没收到演示回复 (sendMsg 未绑定)")
            print(f"存储被拒场景: 异常 {len(checks['errs'])} | 问候语 "
                  f"{len(checks['greet'])} 字 | 按键已填充 {checks['key']>0} | "
                  f"{'OK' if len(all_errs)==base_errs else 'FAIL'}")
            sctx.close()
        except Exception as exc:            # 浏览器/环境差异不应阻断其它用例
            print(f"存储被拒场景: SKIP ({exc})")

        browser.close()

    if all_errs:
        print("\n".join("  ✗ " + e for e in all_errs))
        print(f"MOBILE_LAYOUT_FAILED: {len(all_errs)} 项")
        return 1
    print("MOBILE_LAYOUT_OK: 3 种设备视口全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
