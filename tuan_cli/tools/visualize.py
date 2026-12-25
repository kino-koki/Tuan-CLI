"""深度融入 - 可视化工具 (Python 重写 ZCode 的 visualize-plugin 能力)。

从 ZCode (G:\\ZCODE) 的 visualize-plugin 参考提取, 用 Python 原生重写:
- 数据可视化: 柱状图/折线图/饼图/散点图 (PIL 生成 PNG)
- HTML 图表: 生成内嵌 SVG/Canvas 的 HTML 页面
- 数据统计: 描述性统计/相关性 (numpy + pandas)

依赖: PIL (Pillow), numpy, pandas (全部 DSH bundled 或已安装)。
"""

from __future__ import annotations

import base64
import io
import json
import math
import statistics
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

import logging
log = logging.getLogger(__name__)


def _has(pkg: str) -> bool:
    try:
        import importlib.util
        return importlib.util.find_spec(pkg) is not None
    except Exception:
        return False


# ---------------------------------------------------------------- 图表绘制

def _parse_data(data: str) -> list[list[Any]]:
    """解析数据输入 (JSON 或 CSV)。"""
    try:
        parsed = json.loads(data)
        if isinstance(parsed, list):
            return parsed
    except json.JSONDecodeError:
        pass
    rows = []
    for line in data.splitlines():
        line = line.strip()
        if line:
            rows.append([c.strip() for c in line.split(",")])
    return rows


def _draw_bar_chart(labels: list[str], values: list[float],
                    width: int = 800, height: int = 400,
                    title: str = "") -> bytes:
    """用 PIL 绘制柱状图。"""
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)

    # 边距
    margin_l, margin_r, margin_t, margin_b = 60, 20, 50, 60
    chart_w = width - margin_l - margin_r
    chart_h = height - margin_t - margin_b

    # 最大值
    max_val = max(values) if values else 1
    if max_val <= 0:
        max_val = 1

    # 网格线
    for i in range(6):
        y = margin_t + chart_h - (chart_h * i / 5)
        draw.line([(margin_l, y), (width - margin_r, y)], fill=(230, 230, 230), width=1)
        val_label = str(int(max_val * i / 5))
        draw.text((10, y - 7), val_label, fill=(100, 100, 100))

    # 柱子
    n = len(values)
    if n == 0:
        raw: bytes = img.tobytes()
        return raw
    bar_w = chart_w / n * 0.7
    gap = chart_w / n

    colors = [(66, 133, 244), (52, 168, 83), (251, 188, 5), (234, 67, 53),
              (156, 39, 176), (0, 188, 212), (255, 112, 67), (121, 85, 72)]

    for i, (label, val) in enumerate(zip(labels, values)):
        x0 = margin_l + gap * i + (gap - bar_w) / 2
        bar_h = chart_h * val / max_val
        x1 = x0 + bar_w
        y0 = margin_t + chart_h - bar_h
        y1 = margin_t + chart_h
        color = colors[i % len(colors)]
        draw.rectangle([x0, y0, x1, y1], fill=color)
        # 值标签
        draw.text((x0 + bar_w / 2 - 10, y0 - 14), str(val), fill=(50, 50, 50))
        # X 轴标签
        label_text = str(label)[:8]
        draw.text((x0 + bar_w / 2 - len(label_text) * 3, height - 30),
                  label_text, fill=(50, 50, 50))

    # 标题
    if title:
        draw.text((margin_l, 10), title, fill=(30, 30, 30))

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _draw_line_chart(labels: list[str], values: list[float],
                     width: int = 800, height: int = 400,
                     title: str = "") -> bytes:
    """用 PIL 绘制折线图。"""
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)

    margin_l, margin_r, margin_t, margin_b = 60, 20, 50, 60
    chart_w = width - margin_l - margin_r
    chart_h = height - margin_t - margin_b

    max_val = max(values) if values else 1
    if max_val <= 0:
        max_val = 1

    # 网格线
    for i in range(6):
        y = margin_t + chart_h - (chart_h * i / 5)
        draw.line([(margin_l, y), (width - margin_r, y)], fill=(230, 230, 230), width=1)
        draw.text((10, y - 7), str(int(max_val * i / 5)), fill=(100, 100, 100))

    # 折线
    n = len(values)
    if n >= 2:
        points = []
        for i, val in enumerate(values):
            x = margin_l + chart_w * i / (n - 1)
            y = margin_t + chart_h - chart_h * val / max_val
            points.append((x, y))
        draw.line(points, fill=(66, 133, 244), width=3)
        # 数据点
        for x, y in points:
            draw.ellipse([x - 4, y - 4, x + 4, y + 4], fill=(234, 67, 53))
        # 值标签
        for i, (x, y) in enumerate(points):
            draw.text((x - 10, y - 20), str(values[i]), fill=(50, 50, 50))
        # X 轴标签
        for i, label in enumerate(labels):
            x = margin_l + chart_w * i / max(n - 1, 1)
            draw.text((x - 15, height - 30), str(label)[:8], fill=(50, 50, 50))

    if title:
        draw.text((margin_l, 10), title, fill=(30, 30, 30))

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _draw_pie_chart(labels: list[str], values: list[float],
                    width: int = 600, height: int = 400,
                    title: str = "") -> bytes:
    """用 PIL 绘制饼图。"""
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)

    total = sum(values) if values else 0
    if total <= 0:
        total = 1

    cx, cy = width // 3, height // 2
    r = min(width, height) // 3

    colors = [(66, 133, 244), (52, 168, 83), (251, 188, 5), (234, 67, 53),
              (156, 39, 176), (0, 188, 212), (255, 112, 67), (121, 85, 72)]

    # v72: angle 是 360*val/total 的 float, 累加器旧写法被推成 int 而误报。
    start_angle: float = -90
    for i, (label, val) in enumerate(zip(labels, values)):
        angle = 360 * val / total
        color = colors[i % len(colors)]
        draw.pieslice([cx - r, cy - r, cx + r, cy + r],
                      start=start_angle, end=start_angle + angle, fill=color)
        # 图例
        legend_y = 30 + i * 25
        draw.rectangle([width - 200, legend_y, width - 180, legend_y + 15], fill=color)
        draw.text((width - 170, legend_y), f"{label} ({val})", fill=(50, 50, 50))
        start_angle += angle

    if title:
        draw.text((10, 10), title, fill=(30, 30, 30))

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


# ---------------------------------------------------------------- 核心操作

def create_chart(chart_type: str, data: str,
                 output: Optional[str] = None,
                 title: str = "") -> str:
    """创建图表 (柱状图/折线图/饼图)。

    Args:
        chart_type: bar / line / pie
        data: 数据 (JSON: {"labels": [...], "values": [...]} 或 CSV)
        output: 输出文件路径 (PNG)
        title: 图表标题
    """
    if not _has("PIL"):
        return "[错误] 需要 Pillow (pip install Pillow)"

    # 解析数据
    labels: list[str] = []
    values: list[float] = []
    try:
        parsed = json.loads(data)
        if isinstance(parsed, dict):
            labels = [str(x) for x in parsed.get("labels", [])]
            values = [float(x) for x in parsed.get("values", [])]
        elif isinstance(parsed, list):
            for item in parsed:
                if isinstance(item, list) and len(item) >= 2:
                    labels.append(str(item[0]))
                    values.append(float(item[1]))
    except (json.JSONDecodeError, ValueError, TypeError):
        rows = _parse_data(data)
        for row in rows:
            if len(row) >= 2:
                labels.append(str(row[0]))
                try:
                    values.append(float(row[1]))
                except ValueError:
                    continue

    if not values:
        return "[错误] 无有效数据"

    # 绘制
    if chart_type == "bar":
        png = _draw_bar_chart(labels, values, title=title)
    elif chart_type == "line":
        png = _draw_line_chart(labels, values, title=title)
    elif chart_type == "pie":
        png = _draw_pie_chart(labels, values, title=title)
    else:
        return f"[错误] 未知图表类型: {chart_type}"

    # 输出
    if output:
        out_path = Path(output).expanduser()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "wb") as f:
            f.write(png)
        return f"图表已生成: {out_path} ({len(png)} bytes)"

    # 返回 Base64
    b64 = base64.b64encode(png).decode()
    return f"data:image/png;base64,{b64}"


def create_html_visualization(data: str, chart_type: str = "bar",
                              title: str = "") -> str:
    """创建内嵌 SVG 图表的 HTML 页面 (可用于浏览器预览)。"""
    try:
        parsed = json.loads(data)
        labels = [str(x) for x in parsed.get("labels", [])] if isinstance(parsed, dict) else []
        values = [float(x) for x in parsed.get("values", [])] if isinstance(parsed, dict) else []
    except (json.JSONDecodeError, ValueError, TypeError):
        rows = _parse_data(data)
        labels = [str(r[0]) for r in rows if len(r) >= 2]
        values = []
        for r in rows:
            try:
                values.append(float(r[1]))
            except (ValueError, IndexError):
                continue

    if not values:
        return "[错误] 无有效数据"

    max_val = max(values) if values else 1
    if max_val <= 0:
        max_val = 1

    bars = ""
    n = len(values)
    chart_w = 700
    chart_h = 300
    bar_w = (chart_w / n) * 0.7

    for i, val in enumerate(values):
        bar_h = (chart_h - 60) * val / max_val
        x = 50 + (chart_w / n) * i + (chart_w / n - bar_w) / 2
        y = chart_h - bar_h
        color = ["#4285f4", "#34a853", "#fbbc05", "#ea4335"][i % 4]
        bars += f'<rect x="{x}" y="{y}" width="{bar_w}" height="{bar_h}" fill="{color}"/>'
        bars += f'<text x="{x + bar_w/2}" y="{y - 5}" font-size="12" text-anchor="middle">{val}</text>'
        bars += f'<text x="{x + bar_w/2}" y="{chart_h + 20}" font-size="10" text-anchor="middle">{labels[i]}</text>'

    html = f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8"><title>{title or '图表'}</title>
<style>body {{ font-family: sans-serif; background: #f5f5f5; display: flex; justify-content: center; padding: 40px; }}
.card {{ background: white; border-radius: 8px; padding: 20px; box-shadow: 0 2px 8px rgba(0,0,0,0.1); }}</style>
</head>
<body>
<div class="card">
<h2>{title or '数据可视化'}</h2>
<svg width="{chart_w + 100}" height="{chart_h + 50}" viewBox="0 0 {chart_w + 100} {chart_h + 50}">
<line x1="50" y1="{chart_h}" x2="{chart_w + 50}" y2="{chart_h}" stroke="#333" stroke-width="2"/>
<line x1="50" y1="10" x2="50" y2="{chart_h}" stroke="#333" stroke-width="2"/>
{bars}
</svg>
</div>
</body></html>"""
    return html


def describe_data(data: str) -> str:
    """数据描述性统计 (numpy + pandas 或 stdlib statistics)。"""
    values: list[float] = []
    try:
        parsed = json.loads(data)
        if isinstance(parsed, dict):
            values = [float(x) for x in parsed.get("values", [])]
        elif isinstance(parsed, list):
            values = [float(x) for x in parsed]
    except (json.JSONDecodeError, ValueError, TypeError):
        rows = _parse_data(data)
        values = []
        for r in rows:
            try:
                values.append(float(r[-1]))
            except (ValueError, IndexError):
                continue

    if not values:
        return "[错误] 无有效数据"

    if _has("numpy"):
        import numpy as np
        arr = np.array(values)
        result = {
            "count": int(len(arr)),
            "mean": float(arr.mean()),
            "std": float(arr.std()),
            "min": float(arr.min()),
            "max": float(arr.max()),
            "median": float(np.median(arr)),
            "p25": float(np.percentile(arr, 25)),
            "p75": float(np.percentile(arr, 75)),
        }
    else:
        result = {
            "count": len(values),
            "mean": round(statistics.mean(values), 4),
            "std": round(statistics.stdev(values), 4) if len(values) > 1 else 0,
            "min": min(values),
            "max": max(values),
            "median": round(statistics.median(values), 4),
        }
    return json.dumps(result, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- 工具注册

# v70: 显式写出工具规格元组的真实形状, 让 handler 保持 Callable[..., str]
# 契约 (mypy 否则把混合签名的函数 join 成 "function" 而误报 26 项 arg-type)。
_TOOL_SPECS: list[tuple[str, Callable[..., str], str, dict[str, str]]] = [
    ("visualize_chart", create_chart,
     "创建数据可视化图表 (柱状图/折线图/饼图)。",
     {"chart_type": "图表类型 (bar/line/pie)", "data": "数据 (JSON: labels+values 或 CSV)",
      "output": "输出路径 (PNG, 可选)", "title": "图表标题"}),
    ("visualize_html", create_html_visualization,
     "创建内嵌 SVG 图表的 HTML 页面。",
     {"data": "数据 (JSON: labels+values)", "chart_type": "图表类型",
      "title": "图表标题"}),
    ("visualize_describe", describe_data,
     "数据描述性统计 (count/mean/std/min/max/median)。",
     {"data": "数据 (JSON 或 CSV)"}),
]


class VisualizePlugin(Plugin):
    """可视化插件: 从 ZCode visualize-plugin 参考能力, Python 原生重写。"""

    name = "deep_integration.visualize"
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
                handler=handler, group="visualize",
            ))


__all__ = [
    "VisualizePlugin",
    "create_chart", "create_html_visualization", "describe_data",
]
