# -*- coding: utf-8 -*-
"""真实手机视口回归 —— 用 Chromium 按设备参数渲染竖屏工作台并断言几何。

针对**当前实现** (``tuan webphone`` / TUI ``/webphone`` / ``build_mobile_preview.py``
产出的自包含页), 不再检查初版前端的专属 id 与类名。

真的按 360x740 / 320x568 / 740x360 三种设备视口 (含 is_mobile / has_touch)
渲染, 量 getBoundingClientRect 与 computed style, 校验触摸卫生声明,
模拟触摸滑动、点开/关闭抽屉、切换主题、发送消息, 并确认零 JS 异常。

    python scripts/check_mobile_layout.py --url file:///path/预览.html
    python scripts/check_mobile_layout.py --shots /tmp/shots   # 顺便出截图

依赖可选: playwright + 任一 Chromium/Chrome。缺失时打印 SKIP 并返回 0,
不阻断没有浏览器的 CI/手机环境。
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path
from typing import Any, cast

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_URL = (ROOT.parent / "Tuan-Web-手机实操预览.html").as_uri() \
    if (ROOT.parent / "Tuan-Web-手机实操预览.html").exists() else None

UA = ("Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120 Mobile Safari/537.36")

# 在主脚本之前注入: 记录 touch 监听注册与页面异常, 不改动行为
SPY = r"""
(function(){
  var al=window.addEventListener;
  window.__touchListeners=[];
  window.addEventListener=function(type){if(String(type).indexOf('touch')===0)
    window.__touchListeners.push(type);return al.apply(this,arguments);};
})();
"""

CASES: list[dict[str, Any]] = [
    {"name": "安卓主流 360x740", "w": 360, "h": 740},
    {"name": "极窄老机型 320x568", "w": 320, "h": 568},
    {"name": "矮视口 740x360", "w": 740, "h": 360},
]


def find_browser() -> str | None:
    for c in ("/usr/bin/google-chrome", "/usr/bin/chromium",
              "/usr/bin/chromium-browser", "/usr/local/bin/chromium"):
        if Path(c).exists():
            return c
    return shutil.which("google-chrome") or shutil.which("chromium")


def geometry(pg) -> dict[str, Any]:
    return cast(dict[str, Any], pg.evaluate("""() => {
      const g=s=>{const e=document.querySelector(s);if(!e)return null;
        const r=e.getBoundingClientRect(),cs=getComputedStyle(e);
        return {x:Math.round(r.x),y:Math.round(r.y),w:Math.round(r.width),
                h:Math.round(r.height),display:cs.display,fs:cs.fontSize};};
      const o={};[['sidebar','.sidebar'],['topbar','.topbar'],['convo','.convo'],
        ['inp','#inp'],['send','#send'],['hamb','#hamb'],['welcome','#welcome'],
        ['starter','.starter-row'],['composer','.composer-wrap'],['cbox','.cbox'],
        ['cbar','.cbar'],['title','#tbTitle']].forEach(([k,s])=>o[k]=g(s));
      o.viewport={iw:innerWidth,cw:document.documentElement.clientWidth,
        sw:document.documentElement.scrollWidth,ih:innerHeight};
      o.inpVisible=o.inp?o.inp.y+o.inp.h<=innerHeight:false;
      o.touchListeners=window.__touchListeners||[];
      o.touchAction=getComputedStyle(document.querySelector('#send')).touchAction;
      o.overscroll=getComputedStyle(document.querySelector('.convo')).overscrollBehaviorY;
      o.tapHighlight=getComputedStyle(document.documentElement).webkitTapHighlightColor;
      o.pageErrors=window.__pageErrors||[];
      o.phoneLayer=document.documentElement.outerHTML.includes('PHONE · 竖屏专用层');
      o.landscapeRule=document.documentElement.outerHTML.includes(
        '@media (max-height:520px) and (orientation:landscape)');
      o.scheme=document.documentElement.getAttribute('data-scheme');
      o.drawer=document.body.classList.contains('drawer-open');
      return o;}"""))


def check_case(pg, case: dict[str, Any], shots: Path | None
               ) -> tuple[list[str], dict[str, Any]]:
    g = geometry(pg)
    errs: list[str] = []

    def want(cond, msg):
        if not cond:
            errs.append(f"[{case['name']}] {msg}")

    if shots:
        pg.screenshot(path=str(shots / f"首屏-{case['w']}x{case['h']}.png"))

    vw = g["viewport"]
    want(vw["iw"] == vw["cw"] == vw["sw"] == case["w"],
         f"横向溢出把 layout viewport 撑大: {vw}")
    want(g["phoneLayer"] and not g["landscapeRule"],
         "不是竖屏专用页 / 混入了横屏特化规则")
    want(g["topbar"] and g["topbar"]["x"] == 0 and
         g["topbar"]["w"] == case["w"] and g["topbar"]["h"] <= 58,
         f"顶栏不是全宽收窄的手机顶栏: {g['topbar']}")
    # 16px 输入框: iOS Safari 聚焦不缩放; 44px 触摸目标
    want(g["inp"] and g["inp"]["fs"] == "16px",
         f"输入框不是 16px (iOS 会缩放): {g['inp']}")
    want(g["send"] and g["send"]["w"] >= 44 and g["send"]["h"] >= 44,
         f"发送键未达 44px 触摸目标: {g['send']}")
    want(g["hamb"] and g["hamb"]["display"] != "none" and
         g["hamb"]["w"] >= 44, f"抽屉把手不可见或过小: {g['hamb']}")
    want(g["inpVisible"] is True, "输入框被挤出视口")
    want(g["cbox"] and g["cbar"] and g["cbox"]["y"] < g["cbar"]["y"],
         "composer 结构顺序异常")
    want(g["starter"] and g["starter"]["h"] <= 140,
         f"示例卡堆叠过高: {g['starter']}")
    # v15 后粒子手势监听已随减法下线; 触摸卫生改由 CSS 声明守护,
    # 不再要求只为粒子存在的 touchstart/move/end 监听。
    want(g["touchAction"] == "manipulation",
         f"控件未声明 touch-action:manipulation: {g['touchAction']}")
    want(g["overscroll"] == "contain",
         f"滚动容器未声明 overscroll-behavior:contain: {g['overscroll']}")
    want(not g["pageErrors"], f"JS 异常: {g['pageErrors']}")

    # 抽屉: 点把手展开, 点遮罩关闭
    pg.locator("#hamb").click()
    pg.wait_for_timeout(280)
    opened = pg.evaluate("""() => ({open:document.body.classList.contains('drawer-open'),
      x:Math.round(document.querySelector('.sidebar').getBoundingClientRect().x),
      w:Math.round(document.querySelector('.sidebar').getBoundingClientRect().width)})""")
    want(opened["open"] and opened["x"] == 0 and opened["w"] > 200,
         f"抽屉展开异常: {opened}")
    if shots:
        pg.screenshot(path=str(shots / f"抽屉-{case['w']}x{case['h']}.png"))
    pg.mouse.click(case["w"] - 12, case["h"] // 2)
    pg.wait_for_timeout(280)
    want(not pg.evaluate("document.body.classList.contains('drawer-open')"),
         "点遮罩没关掉抽屉")

    # 主题切换真实生效
    before = pg.evaluate("document.documentElement.getAttribute('data-scheme')")
    if pg.locator("#themeBtn").count():
        pg.locator("#themeBtn").click()
        pg.wait_for_timeout(320)
    after = pg.evaluate("document.documentElement.getAttribute('data-scheme')")
    want(before != after, f"主题没切换: {before} -> {after}")

    # 发送消息: 新版自带离线演示流, 不发起任何网络请求
    pg.locator("#inp").fill("手机视口回归")
    pg.locator("#send").click()
    pg.wait_for_timeout(900)
    msgs = pg.evaluate("document.querySelectorAll('.msg').length")
    want(msgs >= 2, f"发送后没有演示回复: msgs={msgs}")
    want(not pg.evaluate("(window.__pageErrors||[]).length"), "交互后 JS 异常")

    # 触摸滑动: 不应报错, 输入框仍在视口内
    wr = cast(dict[str, Any], pg.evaluate("""() => {
      const r=document.querySelector('#welcome')?.getBoundingClientRect();
      return r?{l:r.left,t:r.top,w:r.width,h:r.height}:null;}"""))
    if wr and wr["h"] > 40:
        cdp = pg.context.new_cdp_session(pg)
        cx = int(wr["l"] + wr["w"] / 2)
        y0, y1 = int(wr["t"] + wr["h"] * .2), int(wr["t"] + wr["h"] * .8)
        step = max(12, (y1 - y0) // 8)
        cdp.send("Input.dispatchTouchEvent",
                 {"type": "touchStart", "touchPoints": [{"x": cx, "y": y0}]})
        for y in range(y0, y1, step):
            cdp.send("Input.dispatchTouchEvent",
                     {"type": "touchMove", "touchPoints": [{"x": cx, "y": y}]})
            pg.wait_for_timeout(12)
        cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        pg.wait_for_timeout(180)
        want(not pg.evaluate("(window.__pageErrors||[]).length"), "滑动后 JS 异常")
        want(geometry(pg)["inpVisible"] is True, "滑动后输入框被挤出视口")

    if shots:
        pg.screenshot(path=str(shots / f"交互后-{case['w']}x{case['h']}.png"))
    return errs, g


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="真实手机视口回归 (竖屏工作台)")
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
            print(f"{case['name']}: 视口 {g['viewport']['sw']}px | "
                  f"顶栏 {g['topbar']['h']}px | 输入 {g['inp']['fs']} | "
                  f"发送键 {g['send']['w']}px | "
                  f"{'OK' if not errs else 'FAIL ' + str(len(errs))}")
            ctx.close()
        browser.close()

    if all_errs:
        print("\n".join("  ✗ " + e for e in all_errs))
        print(f"MOBILE_LAYOUT_FAILED: {len(all_errs)} 项")
        return 1
    print("MOBILE_LAYOUT_OK: 3 种设备视口全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
