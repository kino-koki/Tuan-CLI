# -*- coding: utf-8 -*-
"""生成「手机实操预览页」—— 当前竖屏工作台的自包含单文件副本。

用途: 不启动 ``tuan webphone``、不配置任何模型/Agent、不连任何后端, 把本
脚本产出的 HTML 直接拷到手机浏览器 (Chrome / 微信 / 系统 WebView) 打开,
就能实操检验移动端布局、44px 触摸目标、侧栏抽屉、示例卡、深浅主题、
四向安全区与软键盘留白等。

做法:
- 逐字取 ``tuan_cli/web/_frontend_phone.py`` 的 ``PHONE_FRONTEND_HTML``
  (与 ``tuan webphone`` / TUI ``/webphone`` 同一份页面);
- 新版页面本就**内联全部 CSS/JS、零网络请求、自带离线演示流**, 因此不再
  注入 fetch shim、不再内联外挂令牌表 (初版 ``assets/tuan-web.css`` 已下线);
- 仅替换标题与「离线预览」徽标文案, 明确「不绑定底层 Agent」。

    python scripts/build_mobile_preview.py --output /path/预览.html
    python scripts/build_mobile_preview.py --check
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tuan_cli.web.frontend import PHONE_FRONTEND_HTML  # noqa: E402

TITLE = "<title>TUAN · 手机实操预览（不绑定 Agent）</title>"
DEMO_BADGE = "演示模式 · 不绑定底层 Agent"


def build_preview_html() -> str:
    """返回自包含、零网络请求的竖屏工作台 HTML。"""
    html = PHONE_FRONTEND_HTML

    # 标题: 用正则替换, 不依赖旧版固定标题串
    import re
    html, n = re.subn(r"<title>[^<]*</title>", TITLE, html, count=1)
    assert n == 1, "未找到 <title>"

    # 唯一可见状态文案: 新版自带「离线预览」徽标, 换成更明确的演示态
    assert "离线预览" in html, "新版前端的离线徽标缺失, 请同步本生成器"
    html = html.replace("离线预览", DEMO_BADGE, 1)
    return html


def self_check(html: str) -> None:
    """生成后自检: 自包含、零外链、竖屏层在、演示态明确。"""
    assert "<title>" in html and TITLE in html, "标题未替换"
    assert 'href="/assets/' not in html and 'src="/api/' not in html, "仍有本地外链"
    assert "PHONE · 竖屏专用层" in html, "竖屏专用层缺失"
    assert "v13 · 桌面端再优化" in html and "v14 · 减法" in html, "设计语言层缺失"
    assert "--tuan-logo-raw" in html and 'id="tuan-canvas"' in html, "品牌字标丢失"
    assert 'class="wordmark"' not in html and "v18 · 只有粒子" in html, \
        "字标应为 TUAN 粒子点阵, 不应有徽章或背后光效"
    assert '<div class="flux"' not in html and 'window.__flux' not in html, \
        "背景光效应在 v14/v18 减法后下线"
    assert "--r-brand:3px" in html, "3px 方框语言缺失"
    assert DEMO_BADGE in html, "演示态徽标缺失"
    assert "@media (max-height:520px) and (orientation:landscape)" not in html, \
        "竖屏版不应带横屏特化规则"
    # 新版只有一个内联 <style>; 初版「再内联一份令牌表」的形态已下线
    assert html.count("<style>") == 1 and html.count("</style>") == 1
    # 除 SVG 命名空间外, 不应有 http(s) 外链
    import re
    assert not re.findall(r'(?:src|href)="(https?://[^"]+)"', html)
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
    print(f"预览页: {len(html.encode('utf-8')):,} B | 内联 CSS/JS | 零网络请求 | 演示态")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
