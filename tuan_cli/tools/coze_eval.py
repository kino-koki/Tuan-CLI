"""深度融入 - Coze eval 任务目录 (Python 重写)。

能力参考: F:\\Tuan-CLI\\.decompiler\\src\\coze\\main\\290.js
  (src/main/eval/winarena/tasks.json —— WinArena 桌面评测任务注册表, 141 项)
  与 src/main/eval/eval-registry.ts / eval-dispatcher.ts (评测器分派)。

Coze 主进程的 eval 子系统是一个「桌面 Agent 评测」注册表: 每项任务带
snapshot (被测应用快照)、instruction (用户指令)、config (设置步骤)、
related_apps、evaluator (func + result + expected + postconfig) 与 category。
本模块把该注册表纯 Python 目录化, 供 Agent 了解「哪些桌面任务可被评测、
用哪些断言函数」——不依赖 Coze 运行时。

能力面 (从 290.js 提取, 141 任务 / 12 类别 / 47 断言函数):
  categories: chrome / clock / file_explorer / libreoffice_calc /
    libreoffice_writer / microsoft_paint / msedge / notepad / settings /
    vlc / vs_code / windows_calc
  evaluator funcs: exact_match / compare_table / compare_docx_files /
    check_json_settings / is_extension_installed / compare_images / ...
  config step types: launch / download / open / execute / sleep /
    activate_window / command / update_browse_history_edge / ...
"""

from __future__ import annotations

import json
import logging
from typing import Any, Callable, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

log = logging.getLogger(__name__)

# ---- 类别目录 (对齐 winarena tasks.json) ----
_CATEGORIES: dict[str, dict[str, Any]] = {
    "chrome": {"count": 17, "apps": ["chrome"], "description": "Google Chrome 桌面任务"},
    "msedge": {"count": 13, "apps": ["msedge", "edge"], "description": "Microsoft Edge 桌面任务"},
    "libreoffice_writer": {"count": 18, "apps": ["libreoffice_writer"], "description": "LibreOffice Writer 文档任务"},
    "libreoffice_calc": {"count": 24, "apps": ["libreoffice_calc"], "description": "LibreOffice Calc 电子表格任务"},
    "file_explorer": {"count": 19, "apps": ["file_explorer"], "description": "Windows 文件资源管理器任务"},
    "microsoft_paint": {"count": 3, "apps": ["microsoft_paint"], "description": "Microsoft Paint 画图任务"},
    "notepad": {"count": 2, "apps": ["notepad"], "description": "Notepad 记事本任务"},
    "vlc": {"count": 14, "apps": ["vlc"], "description": "VLC 播放器任务"},
    "vs_code": {"count": 19, "apps": ["vscode"], "description": "Visual Studio Code 任务"},
    "windows_calc": {"count": 3, "apps": ["windows_calc"], "description": "Windows 计算器任务"},
    "settings": {"count": 5, "apps": ["settings"], "description": "Windows 设置任务"},
    "clock": {"count": 4, "apps": ["clock"], "description": "Windows 时钟任务"},
}

# ---- 断言函数目录 (对齐 eval-dispatcher.ts / evaluators.ts) ----
_EVALUATOR_FUNCS: dict[str, str] = {
    "exact_match": "精确匹配 (深比较 result 与 expected.rules)",
    "compare_table": "比较电子表格表 (sheet 名/单元格深比较)",
    "compare_docx_files": "比较 Word 文档 (正文/样式)",
    "compare_text_file": "比较纯文本文件内容",
    "compare_images": "比较图像 (像素/尺寸)",
    "compare_pdfs": "比较 PDF (页数/文本)",
    "compare_videos": "比较视频 (时长/帧)",
    "compare_audios": "比较音频",
    "compare_zip_files": "比较压缩包条目",
    "compare_line_spacing": "比较段落行距",
    "compare_font_names": "比较字体名",
    "compare_highlighted_text": "比较高亮文本",
    "compare_subscript_contains": "检查下标文本包含",
    "compare_docx_tables": "比较 Word 表格",
    "check_json_settings": "校验 VS Code settings.json 键值",
    "check_json_keybindings": "校验 VS Code keybindings.json 键值",
    "check_direct_json_object": "直接校验 JSON 对象",
    "check_font_size": "校验字体大小",
    "check_edge_font_size": "校验 Edge 字体大小",
    "check_italic_font_size_14": "校验斜体字号 14",
    "check_history_deleted": "校验浏览器历史已删",
    "check_enabled_experiments": "校验启用实验开关",
    "check_global_key_play_pause": "校验全局播放/暂停键",
    "check_highlighted_words": "校验高亮词",
    "check_one_instance_when_started_from_file": "校验单实例播放",
    "check_qt_bgcone": "校验 VLC 背景锥",
    "check_qt_max_volume": "校验 VLC 最大音量",
    "check_qt_minimal_view": "校验 VLC 最小视图",
    "check_qt_slider_colours": "校验 VLC 滑块颜色",
    "check_qt_video_resize": "校验 VLC 视频自动缩放",
    "check_tabstops": "校验制表位",
    "find_default_font": "查找默认字体",
    "has_page_numbers_in_footers": "检查页脚页码",
    "evaluate_strike_through_last_paragraph": "评估最后一段删除线",
    "is_added_to_steam_cart": "检查加入 Steam 购物车",
    "is_cookie_deleted": "检查 Cookie 已删",
    "is_expected_active_tab": "检查激活标签页",
    "is_expected_bookmarks": "检查书签栏 URL",
    "is_expected_tabs": "检查打开标签页集合",
    "is_extension_installed": "检查扩展已装",
    "is_first_line_centered": "检查首行居中",
    "is_shortcut_on_desktop": "检查桌面快捷方式",
    "is_url_shortcut_on_desktop": "检查桌面 URL 快捷方式",
    "is_vlc_recordings_folder": "检查 VLC 录制目录",
}

# ---- 设置步骤类型 (对齐 tasks config) ----
_CONFIG_STEP_TYPES = (
    "launch", "download", "open", "execute", "sleep", "activate_window",
    "command", "update_browse_history_edge", "chrome_open_tabs", "chrome_close_tabs",
)


def _catalog() -> dict[str, Any]:
    return {
        "source": "F:\\Tuan-CLI\\.decompiler\\src\\coze\\main\\290.js (参考 winarena tasks.json)",
        "task_total": 141,
        "category_total": len(_CATEGORIES),
        "evaluator_total": len(_EVALUATOR_FUNCS),
        "categories": _CATEGORIES,
        "config_step_types": list(_CONFIG_STEP_TYPES),
        "evaluators": _EVALUATOR_FUNCS,
    }


# ---------------------------------------------------------------- 工具面

def coze_eval_catalog(ctx: ToolContext, verbose: bool = True) -> str:
    """Coze eval 任务目录 (参考 winarena tasks.json): 返回 141 任务/12 类别/47 断言。"""
    return json.dumps(_catalog(), ensure_ascii=False, indent=2 if verbose else None)


def coze_eval_task(ctx: ToolContext, category: str = "") -> str:
    """查询 Coze eval 某个类别的任务统计 (参考 winarena tasks.json)。"""
    if not category:
        return json.dumps({"categories": sorted(_CATEGORIES.keys())}, ensure_ascii=False)
    if category in _CATEGORIES:
        info = _CATEGORIES[category]
        return json.dumps({"category": category, **info}, ensure_ascii=False, indent=2)
    return json.dumps({"found": False, "category": category,
                       "known": sorted(_CATEGORIES.keys())}, ensure_ascii=False)


def coze_eval_evaluators(ctx: ToolContext, func: str = "") -> str:
    """查询 Coze eval 断言函数目录 (参考 eval-dispatcher.ts)。"""
    if not func:
        return json.dumps({"evaluators": _EVALUATOR_FUNCS}, ensure_ascii=False, indent=2)
    if func in _EVALUATOR_FUNCS:
        return json.dumps({"func": func, "description": _EVALUATOR_FUNCS[func]},
                          ensure_ascii=False, indent=2)
    return json.dumps({"found": False, "func": func,
                       "known": sorted(_EVALUATOR_FUNCS.keys())}, ensure_ascii=False)


# ---------------------------------------------------------------- 工具注册

# v70: 显式写出工具规格元组的真实形状, 让 handler 保持 Callable[..., str]
# 契约 (mypy 否则把混合签名的函数 join 成 "function" 而误报 26 项 arg-type)。
_TOOL_SPECS: list[tuple[str, Callable[..., str], str, dict[str, str]]] = [
    ("coze_eval_catalog", coze_eval_catalog,
     "Coze eval 任务目录 (参考 winarena tasks.json): 141 任务 / 12 类别 / 47 断言函数。",
     {"verbose": "是否缩进美化输出 (默认 true)"}),
    ("coze_eval_task", coze_eval_task,
     "Coze eval 类别查询 (参考 winarena tasks.json): 查询某类别 (chrome/vlc/vs_code/...) 的任务统计。",
     {"category": "类别名 (如 chrome / libreoffice_calc / vs_code)"}),
    ("coze_eval_evaluators", coze_eval_evaluators,
     "Coze eval 断言函数目录 (参考 eval-dispatcher.ts): 查询 exact_match/compare_table/... 描述。",
     {"func": "断言函数名 (空则返回全部)"}),
]


class CozeEvalPlugin(Plugin):
    """参考 Coze eval 任务目录 (Python 重写)。"""

    name = "deep_integration.coze_eval"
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
                handler=handler, group="coze_eval",
            ))


__all__ = [
    "CozeEvalPlugin",
    "coze_eval_catalog", "coze_eval_task", "coze_eval_evaluators",
]
