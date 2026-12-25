"""深度融入 - 设计工具 (Python 重写 ZCode 的 design-plugin 能力)。

从 ZCode (G:\\ZCODE) 的 design-plugin 参考提取, 用 Python 原生重写:
- HTML 设计骨架生成 (基于 ZCode 74 个设计骨架)
- 设计系统 CSS 生成 (颜色/字体/间距)
- 前端页面原型 (响应式布局/卡片/导航)
- HTML 幻灯片 (deck 模式)

输出: 纯 HTML/CSS/JS 文件, 浏览器可直接预览。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

import logging
log = logging.getLogger(__name__)

# 常见设计骨架名称
_DESIGN_SKELETONS = [
    "dashboard", "landing-page", "blog-post", "pricing-page",
    "portfolio", "admin-panel", "e-commerce", "portfolio",
    "saas-landing", "mobile-app", "kanban-board", "wireframe-sketch",
]

# 设计系统 (从 ZCode design 资源提取)
_DESIGN_SYSTEMS = {
    "modern": {
        "primary": "#3B82F6", "secondary": "#10B981",
        "background": "#F8FAFC", "text": "#1E293B",
        "font": "Inter, system-ui, sans-serif",
        "radius": "8px", "shadow": "0 2px 8px rgba(0,0,0,0.1)",
    },
    "dark": {
        "primary": "#8B5CF6", "secondary": "#06B6D4",
        "background": "#0F172A", "text": "#E2E8F0",
        "font": "system-ui, sans-serif",
        "radius": "12px", "shadow": "0 4px 16px rgba(0,0,0,0.3)",
    },
    "brutalist": {
        "primary": "#FF5722", "secondary": "#03A9F4",
        "background": "#FFFFFF", "text": "#000000",
        "font": "Courier New, monospace",
        "radius": "0px", "shadow": "4px 4px 0 #000",
    },
    "minimal": {
        "primary": "#111111", "secondary": "#666666",
        "background": "#FFFFFF", "text": "#111111",
        "font": "Georgia, serif",
        "radius": "2px", "shadow": "none",
    },
}


def _resolve_output(ctx: ToolContext, output: str, default_name: str) -> Path:
    """解析输出路径 (工作区内)。"""
    out = Path(output).expanduser()
    if not out.is_absolute():
        ws = getattr(ctx, "workspace", None) or Path.cwd()
        out = Path(ws) / out
    out.parent.mkdir(parents=True, exist_ok=True)
    return out


def create_html_page(title: str, sections: str,
                     design: str = "modern",
                     output: str = "page.html") -> str:
    """创建 HTML 页面 (响应式布局)。

    Args:
        title: 页面标题
        sections: 章节内容 (JSON 数组 或 文本)
        design: 设计系统 (modern/dark/brutalist/minimal)
        output: 输出文件路径
    """
    if design not in _DESIGN_SYSTEMS:
        return f"[错误] 未知设计系统: {design} (可选: {', '.join(_DESIGN_SYSTEMS)})"

    ds = _DESIGN_SYSTEMS[design]

    # 解析章节
    section_list: List[Dict[str, str]] = []
    try:
        parsed = json.loads(sections)
        if isinstance(parsed, list):
            for item in parsed:
                if isinstance(item, dict):
                    section_list.append({
                        "title": str(item.get("title", "")),
                        "body": str(item.get("body", item.get("content", ""))),
                    })
                else:
                    section_list.append({"title": str(item), "body": ""})
        elif isinstance(parsed, dict):
            section_list = [{"title": str(parsed.get("title", "")),
                             "body": str(parsed.get("body", ""))}]
    except json.JSONDecodeError:
        # 文本格式: 每行 "标题|内容"
        for line in sections.splitlines():
            line = line.strip()
            if not line:
                continue
            if "|" in line:
                t, _, b = line.partition("|")
                section_list.append({"title": t.strip(), "body": b.strip()})
            else:
                section_list.append({"title": line, "body": ""})

    # 构建 HTML
    sections_html = ""
    for i, sec in enumerate(section_list):
        sections_html += f"""
<section id="sec-{i+1}" style="padding: 40px 20px; max-width: 960px; margin: 0 auto;">
  <h2 style="color: {ds['primary']}; font-size: 1.5rem; margin-bottom: 16px;">{sec['title']}</h2>
  <p style="color: {ds['text']}; line-height: 1.7;">{sec['body']}</p>
</section>"""

    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title}</title>
<style>
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
body {{ font-family: {ds['font']}; background: {ds['background']}; color: {ds['text']}; }}
nav {{ background: {ds['primary']}; padding: 16px 24px; color: white; display: flex; justify-content: space-between; align-items: center; }}
nav .logo {{ font-weight: bold; font-size: 1.2rem; }}
nav .links a {{ color: rgba(255,255,255,0.85); text-decoration: none; margin-left: 16px; }}
nav .links a:hover {{ color: white; }}
.hero {{ background: linear-gradient(135deg, {ds['primary']}, {ds['secondary']}); color: white; padding: 80px 24px; text-align: center; }}
.hero h1 {{ font-size: 2.5rem; margin-bottom: 16px; }}
.hero p {{ font-size: 1.1rem; opacity: 0.9; }}
.card {{ background: white; border-radius: {ds['radius']}; box-shadow: {ds['shadow']}; padding: 24px; margin: 16px 0; }}
.card h3 {{ color: {ds['primary']}; margin-bottom: 8px; }}
.btn {{ display: inline-block; background: {ds['primary']}; color: white; padding: 10px 24px; border-radius: {ds['radius']}; text-decoration: none; }}
.btn:hover {{ opacity: 0.9; }}
footer {{ background: {ds['text']}; color: rgba(255,255,255,0.8); padding: 24px; text-align: center; }}
</style>
</head>
<body>
<nav>
  <div class="logo">{title}</div>
  <div class="links">
    {"".join(f'<a href="#sec-{i+1}">{s["title"]}</a>' for i, s in enumerate(section_list[:5]))}
  </div>
</nav>
<div class="hero">
  <h1>{title}</h1>
  <p>{section_list[0]['body'][:100] if section_list else ''}</p>
  <a href="#sec-1" class="btn" style="background: white; color: {ds['primary']}; margin-top: 20px;">开始阅读</a>
</div>
{sections_html}
<footer>© 2026 {title} · 由 Tuan-CLI 深度融入设计工具生成</footer>
</body>
</html>"""

    return html


def create_design_skeleton(skeleton: str, title: str,
                           output: str = "skeleton.html") -> str:
    """创建设计骨架页面 (从 ZCode 设计骨架模式)。

    Args:
        skeleton: 骨架名称 (dashboard/landing/blog/pricing/portfolio)
        title: 页面标题
        output: 输出文件路径
    """
    skeleton = skeleton.lower().strip()

    if skeleton == "dashboard":
        html = f"""<!DOCTYPE html>
<html><head><meta charset="UTF-8"><title>{title}</title>
<style>
* {{ margin:0; padding:0; box-sizing:border-box; font-family:system-ui,sans-serif; }}
body {{ background:#F1F5F9; display:flex; min-height:100vh; }}
.sidebar {{ width:240px; background:#0F172A; color:#E2E8F0; padding:24px; }}
.sidebar h2 {{ margin-bottom:24px; font-size:1.2rem; }}
.sidebar a {{ display:block; color:#94A3B8; text-decoration:none; padding:10px 0; border-left:3px solid transparent; }}
.sidebar a.active {{ color:white; border-left-color:#3B82F6; padding-left:12px; }}
.main {{ flex:1; padding:32px; }}
.header {{ display:flex; justify-content:space-between; margin-bottom:24px; }}
.cards {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(200px,1fr)); gap:16px; }}
.card {{ background:white; border-radius:12px; padding:20px; box-shadow:0 2px 8px rgba(0,0,0,0.06); }}
.card h4 {{ color:#64748B; font-size:0.85rem; margin-bottom:8px; }}
.card .value {{ font-size:2rem; font-weight:bold; color:#0F172A; }}
.card .trend.up {{ color:#10B981; font-size:0.85rem; }}
.card .trend.down {{ color:#EF4444; font-size:0.85rem; }}
</style></head><body>
<div class="sidebar">
<h2>{title}</h2>
<a class="active" href="#">📊 仪表盘</a><a href="#">📈 分析</a><a href="#">👥 团队</a><a href="#">⚙️ 设置</a>
</div>
<div class="main">
<div class="header"><h1>仪表盘</h1><button style="padding:8px 16px;background:#3B82F6;color:white;border:none;border-radius:8px;">+ 新建</button></div>
<div class="cards">
<div class="card"><h4>总用户</h4><div class="value">1,234</div><div class="trend up">↑ 12%</div></div>
<div class="card"><h4>营收</h4><div class="value">¥89.5k</div><div class="trend up">↑ 8%</div></div>
<div class="card"><h4>转化率</h4><div class="value">3.2%</div><div class="trend down">↓ 2%</div></div>
<div class="card"><h4>活跃会话</h4><div class="value">567</div><div class="trend up">↑ 25%</div></div>
</div>
</div></body></html>"""
    elif skeleton == "landing":
        html = f"""<!DOCTYPE html>
<html><head><meta charset="UTF-8"><title>{title}</title>
<style>
* {{ margin:0; padding:0; box-sizing:border-box; font-family:system-ui,sans-serif; }}
.hero {{ background:linear-gradient(135deg,#3B82F6,#8B5CF6); color:white; padding:100px 24px; text-align:center; }}
.hero h1 {{ font-size:3rem; margin-bottom:16px; }}
.hero p {{ font-size:1.2rem; opacity:0.9; margin-bottom:32px; }}
.btn {{ background:white; color:#3B82F6; padding:12px 32px; border-radius:8px; text-decoration:none; font-weight:bold; }}
.features {{ padding:64px 24px; max-width:960px; margin:0 auto; display:grid; grid-template-columns:repeat(auto-fit,minmax(250px,1fr)); gap:24px; }}
.feature {{ background:#F8FAFC; border-radius:12px; padding:24px; }}
.feature h3 {{ color:#0F172A; margin-bottom:8px; }}
.feature p {{ color:#64748B; }}
</style></head><body>
<div class="hero">
<h1>{title}</h1>
<p>用现代设计快速构建你的下一个产品</p>
<a href="#" class="btn">立即开始</a>
</div>
<div class="features">
<div class="feature"><h3>⚡ 快速</h3><p>秒级启动, 无需复杂配置</p></div>
<div class="feature"><h3>🎨 美观</h3><p>现代设计系统, 开箱即用</p></div>
<div class="feature"><h3>📱 响应式</h3><p>桌面/平板/手机完美适配</p></div>
</div></body></html>"""
    elif skeleton == "blog":
        html = f"""<!DOCTYPE html>
<html><head><meta charset="UTF-8"><title>{title}</title>
<style>
* {{ margin:0; padding:0; box-sizing:border-box; font-family:system-ui,sans-serif; }}
header {{ background:#0F172A; color:white; padding:24px; text-align:center; }}
.posts {{ max-width:720px; margin:32px auto; padding:0 16px; }}
.post {{ border-bottom:1px solid #E2E8F0; padding:24px 0; }}
.post h2 {{ color:#0F172A; margin-bottom:8px; }}
.post .meta {{ color:#64748B; font-size:0.85rem; margin-bottom:12px; }}
.post p {{ color:#475569; line-height:1.7; }}
</style></head><body>
<header><h1>{title}</h1></header>
<div class="posts">
<div class="post"><h2>文章标题一</h2><div class="meta">2026-12-02 · 作者</div><p>文章摘要内容...</p></div>
<div class="post"><h2>文章标题二</h2><div class="meta">2026-11-30 · 作者</div><p>文章摘要内容...</p></div>
<div class="post"><h2>文章标题三</h2><div class="meta">2026-11-28 · 作者</div><p>文章摘要内容...</p></div>
</div></body></html>"""
    elif skeleton == "pricing":
        html = f"""<!DOCTYPE html>
<html><head><meta charset="UTF-8"><title>{title}</title>
<style>
* {{ margin:0; padding:0; box-sizing:border-box; font-family:system-ui,sans-serif; }}
body {{ background:#F8FAFC; }}
header {{ text-align:center; padding:48px 24px; }}
.plans {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(250px,1fr)); gap:24px; max-width:960px; margin:0 auto; padding:0 24px 64px; }}
.plan {{ background:white; border-radius:16px; padding:32px; text-align:center; box-shadow:0 4px 16px rgba(0,0,0,0.08); }}
.plan.featured {{ border:2px solid #3B82F6; position:relative; }}
.plan.featured::before {{ content:'热门'; position:absolute; top:-12px; left:50%; transform:translateX(-50%); background:#3B82F6; color:white; padding:4px 16px; border-radius:20px; font-size:0.8rem; }}
.plan h3 {{ color:#0F172A; margin-bottom:8px; }}
.plan .price {{ font-size:2.5rem; font-weight:bold; color:#3B82F6; margin:16px 0; }}
.plan ul {{ list-style:none; color:#64748B; margin:16px 0 24px; text-align:left; }}
.plan li {{ padding:8px 0; border-bottom:1px solid #F1F5F9; }}
.btn {{ display:block; background:#0F172A; color:white; padding:12px; border-radius:8px; text-decoration:none; }}
.featured .btn {{ background:#3B82F6; }}
</style></head><body>
<header><h1>{title}</h1></header>
<div class="plans">
<div class="plan"><h3>基础版</h3><div class="price">¥0</div><ul><li>10 个项目</li><li>社区支持</li></ul><a class="btn" href="#">开始使用</a></div>
<div class="plan featured"><h3>专业版</h3><div class="price">¥99/月</div><ul><li>无限项目</li><li>优先支持</li><li>团队协作</li></ul><a class="btn" href="#">开始使用</a></div>
<div class="plan"><h3>企业版</h3><div class="price">¥299/月</div><ul><li>无限项目</li><li>专属支持</li><li>SSO 登录</li></ul><a class="btn" href="#">联系我们</a></div>
</div></body></html>"""
    elif skeleton == "portfolio":
        html = f"""<!DOCTYPE html>
<html><head><meta charset="UTF-8"><title>{title}</title>
<style>
* {{ margin:0; padding:0; box-sizing:border-box; font-family:system-ui,sans-serif; }}
body {{ background:#0F172A; color:#E2E8F0; }}
header {{ padding:80px 24px; text-align:center; }}
header h1 {{ font-size:2.5rem; margin-bottom:16px; }}
header p {{ color:#94A3B8; }}
.projects {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(280px,1fr)); gap:24px; max-width:960px; margin:0 auto; padding:0 24px 64px; }}
.project {{ background:#1E293B; border-radius:12px; overflow:hidden; }}
.project .img {{ height:160px; background:linear-gradient(135deg,#3B82F6,#8B5CF6); }}
.project .info {{ padding:16px; }}
.project h3 {{ margin-bottom:8px; }}
.project p {{ color:#94A3B8; font-size:0.9rem; }}
</style></head><body>
<header><h1>{title}</h1><p>产品设计师 / 开发者</p></header>
<div class="projects">
<div class="project"><div class="img"></div><div class="info"><h3>项目一</h3><p>描述...</p></div></div>
<div class="project"><div class="img" style="background:linear-gradient(135deg,#10B981,#06B6D4)"></div><div class="info"><h3>项目二</h3><p>描述...</p></div></div>
<div class="project"><div class="img" style="background:linear-gradient(135deg,#F59E0B,#EF4444)"></div><div class="info"><h3>项目三</h3><p>描述...</p></div></div>
</div></body></html>"""
    else:
        return (f"[错误] 未知骨架: {skeleton} "
                f"(可选: {', '.join(_DESIGN_SKELETONS[:8])})")

    return html


def save_html(html: str, output: str, ctx: Optional[ToolContext] = None) -> str:
    """保存 HTML 到文件。"""
    out = Path(output).expanduser()
    if not out.is_absolute():
        ws = getattr(ctx, "workspace", None) if ctx else None
        out = Path(ws or Path.cwd()) / out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    return f"HTML 已保存: {out} ({len(html)} bytes)"


# ---------------------------------------------------------------- 工具注册

# v70: 显式写出工具规格元组的真实形状, 让 handler 保持 Callable[..., str]
# 契约 (mypy 否则把混合签名的函数 join 成 "function" 而误报 26 项 arg-type)。
_TOOL_SPECS: list[tuple[str, Callable[..., str], str, dict[str, str]]] = [
    ("design_html_page", create_html_page,
     "创建 HTML 页面 (响应式布局, 设计系统)。",
     {"title": "页面标题", "sections": "章节内容 (JSON 或 '标题|内容')",
      "design": "设计系统 (modern/dark/brutalist/minimal)",
      "output": "输出路径 (默认 page.html)"}),
    ("design_skeleton", create_design_skeleton,
     "创建设计骨架页面 (dashboard/landing/blog/pricing/portfolio)。",
     {"skeleton": "骨架名称", "title": "页面标题",
      "output": "输出路径 (默认 skeleton.html)"}),
]


class DesignPlugin(Plugin):
    """设计插件: 从 ZCode design-plugin 参考能力, Python 原生重写。"""

    name = "deep_integration.design"
    requires = ["tool_registry"]

    def activate(self, kernel: Kernel) -> None:
        registry = kernel.require("tool_registry")
        for tool_name, handler, desc, props in _TOOL_SPECS:
            registry.register(Tool(
                name=tool_name,
                description=desc,
                parameters={
                    "type": "object",
                    "properties": {k: string_prop(v) for k, v in props.items()},
                    "required": list(props.keys())[:2],
                },
                handler=handler, group="design",
            ))


__all__ = [
    "DesignPlugin",
    "create_html_page", "create_design_skeleton", "save_html",
]
