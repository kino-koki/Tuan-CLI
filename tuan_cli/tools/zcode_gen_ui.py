"""Gen UI 交互沙箱 —— 实时 HTML/JS 图表渲染面 (d3 + vendor 目录)。

能力面 (纯目录/模板, 可离线):
1. **vendor 目录**: d3 7.9.0 / lucide 1.17.0 / @floating-ui/core 1.7.3 /
   @floating-ui/dom 1.7.4, 各带 sha256 / npm integrity / license。
2. **交互渲染面**: gen-ui.js + visualize.css + visualize.html + calendar.js
   —— 实时 HTML/JS 图表与组件 (扩展 tuan ``visualize.py`` 静态 PNG bar/line/pie)。
3. **HTML 沙箱模板**: 组装 vendor script 标签 + 图表挂载点, 生成可打开的 HTML。

工具: ``zcode_gen_ui_vendor`` / ``zcode_gen_ui_surface`` /
``zcode_gen_ui_render`` (生成 HTML 模板)。

沙箱资源目录通过环境变量 ``TUAN_GEN_UI_SANDBOX`` 指定; 未设置或目录不存在时,
vendor/surface 探测优雅降级 (返回空/不可用), ``render`` 仍可生成自包含 HTML 模板。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop


def _sandbox_dir() -> Optional[Path]:
    """解析 Gen UI 沙箱资源目录 (环境变量指定, 不存在则 None)。"""
    raw = os.environ.get("TUAN_GEN_UI_SANDBOX", "").strip()
    if not raw:
        return None
    p = Path(raw)
    return p if p.is_dir() else None


_SANDBOX_ENV = "TUAN_GEN_UI_SANDBOX"


def _read_json(p: Path) -> Optional[dict[str, Any]]:
    try:
        data: Optional[dict[str, Any]] = json.loads(p.read_text(encoding="utf-8"))
        return data
    except (OSError, json.JSONDecodeError):
        return None


def _vendor_catalog() -> dict[str, Any]:
    sandbox = _sandbox_dir()
    if sandbox is None:
        return {"version": None, "resource_count": 0, "resources": [],
                "sandbox_dir": None, "note": f"未设置 {_SANDBOX_ENV} 或目录不存在"}
    data = _read_json(sandbox / "vendor" / "manifest.json") or {}
    resources = data.get("resources", [])
    return {
        "version": data.get("version"),
        "resource_count": len(resources),
        "sandbox_dir": str(sandbox),
        "resources": [
            {"package": r.get("package"), "version": r.get("version"),
             "file": r.get("file"), "sha256": r.get("sha256"),
             "license": r.get("license"), "integrity": r.get("integrity")}
            for r in resources
        ],
    }


def _surface_catalog() -> dict[str, Any]:
    sandbox = _sandbox_dir()
    if sandbox is None:
        return {"files": {}, "gen_ui_js_size": 0, "interactive": True,
                "available": False,
                "note": f"未设置 {_SANDBOX_ENV} 或目录不存在; render 仍可生成模板"}
    gen_ui_js = sandbox / "gen-ui.js"
    return {
        "files": {
            "gen_ui_js": gen_ui_js.exists(),
            "visualize_css": (sandbox / "visualize.css").exists(),
            "visualize_html": (sandbox / "visualize.html").exists(),
            "calendar_js": (sandbox / "calendar.js").exists(),
            "vendor_manifest": (sandbox / "vendor" / "manifest.json").exists(),
        },
        "gen_ui_js_size": gen_ui_js.stat().st_size if gen_ui_js.exists() else 0,
        "interactive": True,
        "available": True,
        "note": "实时 HTML/JS 图表与组件 (扩展 visualize.py 静态 PNG)。",
    }


def zcode_gen_ui_vendor(ctx: ToolContext) -> str:
    """Gen UI vendor 目录 (d3/lucide/floating-ui 资源清单 + sha256/integrity)。"""
    return json.dumps(_vendor_catalog(), ensure_ascii=False, indent=2)


def zcode_gen_ui_surface(ctx: ToolContext) -> str:
    """Gen UI 交互渲染面状态 (探测 gen-ui.js/css/html + calendar)。"""
    return json.dumps(_surface_catalog(), ensure_ascii=False, indent=2)


def zcode_gen_ui_render(ctx: ToolContext, title: str = "ZCode Gen UI",
                        body_html: str = "", chart_type: str = "line",
                        data_json: str = "") -> str:
    """生成 Gen UI 交互 HTML 模板 (d3 数据可视化 + 挂载点)。"""
    title = (title or "ZCode Gen UI").strip()
    body = body_html or ""
    if data_json:
        try:
            data = json.loads(data_json)
        except (json.JSONDecodeError, TypeError):
            data = None
    else:
        data = None
    safe_type = chart_type if chart_type in ("line", "bar", "pie", "scatter") else "line"
    vendor = _vendor_catalog()
    scripts = "\n".join(
        f'<script src="{r["file"]}"></script>' for r in vendor.get("resources", []))
    d3_data = json.dumps(data) if data is not None else "null"
    html = f"""<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="utf-8">
<title>{title}</title>
<link rel="stylesheet" href="visualize.css">
{scripts}
</head>
<body>
<div id="app"><h1>{title}</h1>{body}<div id="chart"></div></div>
<script>
const __TUAN_DATA = {d3_data};
(function () {{
  if (typeof d3 === "undefined" || !__TUAN_DATA) return;
  const svg = d3.select("#chart").append("svg").attr("width", 720).attr("height", 360);
  const data = Array.isArray(__TUAN_DATA) ? __TUAN_DATA.map((v, i) => ({{x: i, y: +v}})) : [];
  const x = d3.scaleLinear().domain([0, Math.max(1, data.length - 1)]).range([40, 700]);
  const y = d3.scaleLinear().domain([0, d3.max(data, d => d.y) || 1]).range([320, 40]);
  svg.append("g").selectAll("circle").data(data).enter().append("circle")
     .attr("cx", d => x(d.x)).attr("cy", d => y(d.y)).attr("r", 3).attr("fill", "#3b82f6");
  svg.append("path").datum(data).attr("fill", "none").attr("stroke", "#3b82f6")
     .attr("d", d3.line().x(d => x(d.x)).y(d => y(d.y)));
}})();
</script>
</body>
</html>
"""
    return json.dumps({
        "title": title,
        "chart_type": safe_type,
        "data_points": len(data) if isinstance(data, list) else 0,
        "html": html,
        "html_bytes": len(html.encode("utf-8")),
        "vendor_files": [r["file"] for r in vendor.get("resources", [])],
    }, ensure_ascii=False, indent=2)


_TOOL_SPECS = [
    ("zcode_gen_ui_vendor", zcode_gen_ui_vendor,
     "Gen UI vendor 目录 (d3/lucide/floating-ui 资源清单): 带 sha256 + npm integrity。", {}),
    ("zcode_gen_ui_surface", zcode_gen_ui_surface,
     "Gen UI 交互渲染面状态 (探测 gen-ui.js/css/html + calendar.js)。", {}),
    ("zcode_gen_ui_render", zcode_gen_ui_render,
     "生成 Gen UI 交互 HTML 模板 (d3 数据可视化 + 挂载点)。",
     {"title": "页面标题", "body_html": "自定义 body HTML",
      "chart_type": "line|bar|pie|scatter", "data_json": "数据 JSON 数组"}),
]


class ZCodeGenUiPlugin(Plugin):
    """Gen UI 交互沙箱 (vendor 目录 + HTML 渲染面)。"""

    name = "deep_integration.zcode_gen_ui"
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
                    "required": [],
                },
                handler=handler, group="zcode_gen_ui",
            ))


__all__ = [
    "ZCodeGenUiPlugin",
    "zcode_gen_ui_vendor", "zcode_gen_ui_surface", "zcode_gen_ui_render",
]
