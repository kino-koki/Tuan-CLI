# -*- coding: utf-8 -*-
"""MH 项目模板库 —— 开箱即用的 project_json 预设。

每个模板返回一份 code_anim_render.validate_project 兼容的 project_json
(width/height/fps/duration/nodes)。模板可经 ``/api/mh/project`` 创建时传入
``template`` 参数直接使用, 或经 ``/api/mh/templates`` 列出供前端选择。

设计要点:
* 所有颜色走暗色主题 (与 mh 编辑器/数据流图主题一致)。
* 节点类型仅使用 code_anim_render 已支持的基础 + Phase 11 媒体节点。
* 时间轴严格不重叠 (除背景铺满全片), 避免 fail-closed 的重叠校验拒绝。
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List

# 暗色主题调色板 (与 /web/graph 和 mh 编辑器保持一致)
_BG_MAIN = "#0d1117"
_BG_ACCENT = "#1a1d2e"
_FG = "#e6edf3"
_FG_MUTED = "#8b949e"
_ACCENT = "#7aa2f7"
_ACCENT_WARM = "#f7768e"
_ACCENT_GREEN = "#9ece6a"


def _tpl_product_intro(name: str) -> dict[str, Any]:
    """产品介绍片: Logo + 标题 + 3 个特性柱 + 结尾 logo。"""
    return {
        "width": 1280,
        "height": 720,
        "fps": 30,
        "duration": 8.0,
        "nodes": [
            {"type": "bg", "start": 0.0, "end": 8.0,
             "color": _BG_MAIN, "color2": _BG_ACCENT},
            {"type": "logo", "start": 0.2, "end": 1.8,
             "props": {"text": name or "Tuan", "position": "center",
                       "font_size": 72, "badge": True, "opacity": 1.0}},
            {"type": "title", "start": 2.0, "end": 3.5,
             "text": name or "产品介绍", "color": _FG, "size": 56},
            {"type": "chart", "start": 3.8, "end": 6.5,
             "props": {"chart_type": "bar",
                       "data": [{"label": "速度", "value": 95},
                                {"label": "稳定", "value": 88},
                                {"label": "扩展", "value": 92}],
                       "x": 200, "y": 150, "w": 880, "h": 420,
                       "accent": _ACCENT}},
            {"type": "caption", "start": 6.8, "end": 8.0,
             "props": {"text": "立即开始使用 →", "effect": "fade",
                       "font_size": 32, "bg_opacity": 0.3}},
        ],
    }


def _tpl_code_showcase(name: str) -> dict[str, Any]:
    """代码展示片: 代码打字机 + 高亮 + 步骤说明。"""
    return {
        "width": 1280,
        "height": 720,
        "fps": 30,
        "duration": 6.0,
        "nodes": [
            {"type": "bg", "start": 0.0, "end": 6.0,
             "color": _BG_MAIN, "color2": "#0f1420"},
            {"type": "title", "start": 0.0, "end": 1.0,
             "text": "代码演示", "color": _FG_MUTED, "size": 36},
            {"type": "code", "start": 1.0, "end": 5.0,
             "props": {"code": "def greet(name):\n    return f\"Hello, {name}!\"\n\nprint(greet('Tuan'))",
                       "lang": "python"}},
            {"type": "caption", "start": 5.2, "end": 6.0,
             "props": {"text": "简洁 · 优雅 · 强大", "effect": "slide",
                       "font_size": 28}},
        ],
    }


def _tpl_data_report(name: str) -> dict[str, Any]:
    """数据报告片: 折线图 + 关键指标柱 + 字幕说明。"""
    return {
        "width": 1280,
        "height": 720,
        "fps": 30,
        "duration": 7.0,
        "nodes": [
            {"type": "bg", "start": 0.0, "end": 7.0,
             "color": _BG_MAIN, "color2": "#141824"},
            {"type": "title", "start": 0.2, "end": 1.2,
             "text": "季度数据报告", "color": _FG, "size": 48},
            {"type": "chart", "start": 1.5, "end": 4.5,
             "props": {"chart_type": "line",
                       "data": [{"label": "Q1", "value": 40},
                                {"label": "Q2", "value": 55},
                                {"label": "Q3", "value": 68},
                                {"label": "Q4", "value": 82}],
                       "x": 120, "y": 160, "w": 1000, "h": 380,
                       "accent": _ACCENT_GREEN}},
            {"type": "chart", "start": 4.8, "end": 6.5,
             "props": {"chart_type": "bar",
                       "data": [{"label": "营收", "value": 78},
                                {"label": "利润", "value": 45},
                                {"label": "用户", "value": 90}],
                       "x": 120, "y": 160, "w": 1000, "h": 380,
                       "accent": _ACCENT_WARM}},
            {"type": "caption", "start": 6.6, "end": 7.0,
             "props": {"text": "持续增长 ↑", "effect": "fade",
                       "font_size": 28}},
        ],
    }


def _tpl_youtube_short(name: str) -> dict[str, Any]:
    """YouTube Shorts 竖屏片: 大字标题 + 逐条字幕 + 品牌 logo。"""
    return {
        "width": 1080,
        "height": 1920,
        "fps": 30,
        "duration": 10.0,
        "nodes": [
            {"type": "bg", "start": 0.0, "end": 10.0,
             "color": _BG_ACCENT, "color2": _BG_MAIN},
            {"type": "title", "start": 0.3, "end": 2.5,
             "text": name or "震惊!", "color": _FG, "size": 96},
            {"type": "caption", "start": 2.8, "end": 4.8,
             "props": {"text": "你可能不知道\n这 3 个技巧", "effect": "typewriter",
                       "char_rate": 15, "font_size": 48}},
            {"type": "caption", "start": 5.0, "end": 7.0,
             "props": {"text": "1. 先关注再点赞", "effect": "slide",
                       "font_size": 42}},
            {"type": "caption", "start": 7.2, "end": 9.0,
             "props": {"text": "2. 学会这套工作流", "effect": "slide",
                       "font_size": 42}},
            {"type": "logo", "start": 0.0, "end": 10.0,
             "props": {"text": "@TuanCLI", "position": "top_right",
                       "font_size": 24, "opacity": 0.6}},
        ],
    }


def _tpl_demo_reel(name: str) -> dict[str, Any]:
    """产品演示片: 多段 caption + 数据可视化 + 结束卡。"""
    return {
        "width": 1920,
        "height": 1080,
        "fps": 30,
        "duration": 12.0,
        "nodes": [
            {"type": "bg", "start": 0.0, "end": 12.0,
             "color": _BG_MAIN, "color2": _BG_ACCENT},
            {"type": "title", "start": 0.5, "end": 2.0,
             "text": name or "产品演示", "color": _FG, "size": 72},
            {"type": "caption", "start": 2.2, "end": 4.0,
             "props": {"text": "第一步: 准备数据", "effect": "fade",
                       "font_size": 36, "bg_opacity": 0.4}},
            {"type": "chart", "start": 4.2, "end": 7.0,
             "props": {"chart_type": "bar",
                       "data": [{"label": "输入", "value": 100},
                                {"label": "处理", "value": 75},
                                {"label": "输出", "value": 90}],
                       "x": 400, "y": 250, "w": 1100, "h": 500,
                       "accent": _ACCENT}},
            {"type": "caption", "start": 7.2, "end": 9.5,
             "props": {"text": "第二步: 一键生成", "effect": "slide",
                       "font_size": 36}},
            {"type": "logo", "start": 9.8, "end": 12.0,
             "props": {"text": name or "Tuan-CLI", "position": "center",
                       "font_size": 96, "badge": True}},
        ],
    }


_TEMPLATES: dict[str, dict[str, Any]] = {
    "product_intro": {
        "name": "产品介绍",
        "description": "Logo 开场 + 标题 + 特性柱状图 + 结尾字幕",
        "resolution": "1280x720",
        "duration": 8.0,
        "build": _tpl_product_intro,
    },
    "code_showcase": {
        "name": "代码展示",
        "description": "打字机代码块 + 语言高亮 + 结尾 slogan",
        "resolution": "1280x720",
        "duration": 6.0,
        "build": _tpl_code_showcase,
    },
    "data_report": {
        "name": "数据报告",
        "description": "折线趋势图 + 指标柱图 + 结论字幕",
        "resolution": "1280x720",
        "duration": 7.0,
        "build": _tpl_data_report,
    },
    "youtube_short": {
        "name": "竖屏短视频",
        "description": "9:16 竖屏 + 大字标题 + 逐条字幕 + 品牌 logo",
        "resolution": "1080x1920",
        "duration": 10.0,
        "build": _tpl_youtube_short,
    },
    "demo_reel": {
        "name": "产品演示",
        "description": "1920x1080 + 多段字幕 + 可视化 + 结束卡",
        "resolution": "1920x1080",
        "duration": 12.0,
        "build": _tpl_demo_reel,
    },
}


def list_templates() -> list[dict[str, Any]]:
    """列出所有模板 (元信息, 不含完整 project_json)。"""
    return [
        {"id": tid, "name": meta["name"], "description": meta["description"],
         "resolution": meta["resolution"], "duration": meta["duration"]}
        for tid, meta in _TEMPLATES.items()
    ]


def get_template(template_id: str, name: str = "") -> dict[str, Any]:
    """按 id 取模板, 返回完整 project_json (name 用于覆盖标题/logo 文案)。"""
    meta = _TEMPLATES.get(template_id)
    if meta is None:
        raise ValueError(f"未知模板: {template_id} (可用: {', '.join(_TEMPLATES)})")
    project_json: dict[str, Any] = meta["build"](name)
    return project_json
