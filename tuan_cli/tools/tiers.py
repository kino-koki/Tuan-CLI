"""Tool exposure tiers (core/extended/deferred) and exposure-level resolution.

With 87+ tools, full exposure wastes context and confuses models.

Tiers:
- core     : minimal dev loop (read/write/search/execute/todo/ask/tool_search)
- extended : common enhancers (git/memory/skill/web/subagent/background/sandbox)
- deferred : long-tail (ext_*/codedev_*/pipeline_*/image/templates) —
  not in tools list by default, but callable by name via tool_search.

Exposure (--tools / config tools.exposure):
- minimal  : core only
- standard : core + extended (default)
- full     : all 87
- auto     : by model capability (weak → minimal, strong → standard)

Tiers affect what the model *sees*, not what it *can call* — dispatch
always resolves by name against the full registry.
"""

from __future__ import annotations

from typing import Dict, FrozenSet, Iterable, List, Optional, Tuple

# ---------------------------------------------------------------- 分层名单
# core: 最小开发闭环 (缺了就没法完成"读-改-跑-验"基本任务)
CORE_TOOLS: frozenset[str] = frozenset({
    # 读
    "read_file", "read_files", "list_dir", "glob", "search_files",
    "find",                                   # 合并自 find_references/find_symbol
    # 写
    "write_file", "edit_file", "edit_files", "diff_preview",
    # 跑
    "run_shell", "run_tests",
    # 协作 / 元
    "todo",                                   # 合并自 todo_write/read/list
    "ask_user", "tool_search",
    "enter_plan_mode", "exit_plan_mode",
})

# deferred: 长尾 / 低频 / 专用 —— 默认不暴露, 由 tool_search 按需检索
DEFERRED_TOOLS: frozenset[str] = frozenset({

    # ext_* 纯 Python 引擎 (18): 多数场景用不到, 按需检索
    "ext_ansi_strip", "ext_crypto_seal", "ext_crypto_unseal", "ext_diff",
    "ext_index_build", "ext_index_query", "ext_json_diff", "ext_json_merge",
    "ext_json_pointer", "ext_merge3", "ext_notify", "ext_patch",
    "ext_rules_check", "ext_rules_load", "ext_safety_score", "ext_search",
    # sandbox_* (4)
    "sandbox_run", "sandbox_snapshot", "sandbox_diff", "sandbox_cleanup",
    # codedev_* (4)
    "codedev_retrieve", "codedev_spec", "codedev_develop", "codedev_verify",
    # pipeline_* (2)
    "pipeline_list_tools", "pipeline_run",
    # 图像 / 产物 / 模板 (5)
    "image_generate", "image_list_generated", "create_artifact",
    "generate_from_template", "list_templates",
    # 代码分析 / 语言 (3)
    "code_dependency_graph", "codebase_map", "language_checks",
    # 长尾元工具 (6)
    "doctor", "claude_code_run", "workflow", "dispatch_tasks",
    "mcp__tool_search", "receive_messages", "send_message",
    # 深度融入委派桥: 四应用 CLI 委派 (与 claude_code_run 同为长尾委派工具)
    "zcode_run", "coze_run", "codearts_agent_run",
    # 笔记本 / 团队 / 浏览器 / 工作流状态等专用工具 (长尾, 按需检索)
    "notebook_edit", "notebook_read",
    "team_list_members", "team_post_update", "team_read_updates", "team_share_note",
    # ---- 合并后的复合工具 (成员已降级为隐藏别名, 只有复合入口需要分层) ----
    "ext_json", "ext_crypto", "ext_index", "ext_rules",
    "sandbox", "codedev", "image", "templates",
    # ---- 深度融入: 四个 Agent 应用参考能力 (长尾/专用, 按需检索) ----
    "android_devices",
    "android_install",
    "android_screenshot",
    "android_shell",
    "browser_cdp_back",
    "browser_cdp_click",
    "browser_cdp_close",
    "browser_cdp_connect",
    "browser_cdp_eval",
    "browser_cdp_fill",
    "browser_cdp_forward",
    "browser_cdp_navigate",
    "browser_cdp_new_tab",
    "browser_cdp_press",
    "browser_cdp_screenshot",
    "browser_cdp_tabs",
    "browser_cdp_text",
    "browser_cdp_title",
    "browser_cdp_type",
    "browser_cdp_url",
    "code_analyze",
    "code_comment",
    "code_debug",
    "code_detect_language",
    "code_diagram",
    "code_explain",
    "code_intel_agents",
    "code_optimize",
    "code_project",
    "code_symbols",
    "code_syntax_tree",
    "codearts_agent_capability",
    "codearts_agent_chat",
    "codearts_agent_code_review",
    "codearts_agent_list_tools",
    "connector_complete_reminder",
    "connector_create_contact",
    "connector_create_draft",
    "connector_create_event",
    "connector_create_note",
    "connector_create_reminder",
    "connector_delete_event",
    "connector_delete_reminder",
    "connector_get_contact",
    "connector_get_event_details",
    "connector_get_note",
    "connector_get_reminder",
    "connector_list_calendars",
    "connector_list_contacts",
    "connector_list_events",
    "connector_list_folders",
    "connector_list_groups",
    "connector_list_lists",
    "connector_list_mailboxes",
    "connector_list_notes",
    "connector_list_recent_messages",
    "connector_list_reminders",
    "connector_read_message",
    "connector_search_contacts",
    "connector_search_messages",
    "connector_search_notes",
    "convert_to_pdf",
    "coze_browser_capabilities",
    "coze_browser_cli_status",
    "coze_browser_step_build",
    "coze_browser_step_validate",
    "coze_capability_catalog",
    "coze_capability_group",
    "coze_chat",
    "coze_daemon_check_sandbox",
    "coze_daemon_diagnostics",
    "coze_daemon_start",
    "coze_daemon_status",
    "coze_daemon_stop",
    "coze_daemon_version",
    "coze_download_unique_path",
    "coze_download_validate",
    "coze_eval_catalog",
    "coze_eval_evaluators",
    "coze_eval_task",
    "coze_infra_catalog",
    "coze_knowledge_add",
    "coze_local_skills_validate",
    "coze_mcp_export",
    "coze_mcp_import",
    "coze_mcp_validate",
    "coze_plugin",
    "coze_sandbox_classify",
    "coze_sandbox_policy_analyze",
    "coze_sandbox_policy_catalog",
    "coze_sandbox_policy_validate",
    "coze_workflow",
    "create_docx",
    "create_pdf",
    "create_pptx",
    "create_xlsx",
    "cua_activate_window",
    "cua_check_permissions",
    "cua_click",
    "cua_drag",
    "cua_get_clipboard",
    "cua_get_window_text",
    "cua_hotkey",
    "cua_list_windows",
    "cua_move_mouse",
    "cua_open_app",
    "cua_paste_text",
    "cua_press_key",
    "cua_screenshot",
    "cua_scroll",
    "cua_scroll_line_down",
    "cua_scroll_line_up",
    "cua_scroll_page_down",
    "cua_scroll_page_up",
    "cua_select_text",
    "cua_set_clipboard",
    "cua_type_text",
    "cua_window_close",
    "cua_window_maximize",
    "cua_window_minimize",
    "cua_window_restore",
    "design_html_page",
    "design_skeleton",
    "device_status",
    "doc_check",
    "doc_read",
    "doc_read_docx",
    "doc_read_pptx",
    "doc_search",
    "edit_docx",
    "edit_pptx",
    "file_compare",
    "file_duplicates",
    "file_sync",
    "file_watch",
    "image_download",
    "image_info",
    "image_search",
    "image_to_base64",
    "ios_boot",
    "ios_devices",
    "ios_screenshot",
    "kb_add",
    "kb_context",
    "kb_index",
    "kb_persist",
    "kb_retrieve",
    "kb_stats",
    "node_eval",
    "node_run_file",
    "office_extract_images",
    "office_paper_prepare",
    "office_paper_reset",
    "office_paper_validate",
    "office_pdf_engine",
    "office_visualize_render",
    "office_xlsx_qa",
    "plugin_create",
    "pptx_add_table",
    "pptx_chart",
    "pptx_edit_text",
    "pptx_slides",
    "read_xlsx",
    "remotedev_connect",
    "remotedev_list",
    "remotedev_run",
    "rr_list",
    "rr_replay",
    "rr_start",
    "rr_status",
    "rr_stop",
    "sheet_calculate",
    "sheet_fill_formula",
    "sheet_ranges",
    "sheet_resolve",
    "sheet_search",
    "skill_create",
    "skill_scan",
    "skill_validate",
    "trae_chronicle_catalog",
    "trae_chronicle_cleanup",
    "trae_chronicle_validate_query",
    "trae_py_lint",
    "trae_py_test",
    "trae_py_venv",
    "ut_generate",
    "visualize_chart",
    "visualize_describe",
    "visualize_html",
    "web_check_element",
    "web_gui_test",
    "web_screenshot",
    "workflow_chat",
    "workflow_run",
    "workflow_schema",
    "workflow_validate",
    "zcode_cua_available",
    "zcode_cua_backend_catalog",
    "zcode_cua_backend_operation",
    "zcode_cua_backend_protocol",
    "zcode_cua_status",
    "zcode_plugin_info",
    "zcode_plugin_list",
})

# extended = 既不在 core 也不在 deferred 的所有已注册工具 (运行时派生, 无需手工维护)

# ---------------------------------------------------------------- 按组判 deferred
# 深度融入插件 (Coze/ZCode/Trae/CodeArts 参考能力) 注册时都带可识别的 group。
# 按"组名前缀/精确名"判 deferred, 而非逐个手补 DEFERRED_TOOLS 名单 —— 否则每加一个
# 深度融入工具都会漏进默认暴露面, 膨胀模型上下文。组名命中即 deferred, 一劳永逸。
DEFERRED_GROUP_PREFIXES: tuple[str, ...] = ("coze_", "zcode_", "trae_", "codearts_")
DEFERRED_GROUPS: frozenset[str] = frozenset({
    "native_runtime",        # 四应用原生运行时委派
    "codex_native",          # CodeX-CLI 原生工具 (能力直接暴露, 长尾按需)
    "orchestrate",           # 任务编排 (DAG + 故障恢复 + checkpoint, 长尾按需)
    "prompt_formats",        # CodeArts prompt-basics 文件格式约定
    "gitignore_templates",   # CodeArts codebot .gitignore 模板
    "gitstash",              # Trae git-stash 暂存工作流
    "media",                 # 视频生成/渲染/观看 (能力层长尾)
    "connectors",            # macOS 连接器 (Calendar/Mail/Notes…)
    "computer_use",          # CUA 计算机使用 (长尾, 按需)
    "browser_cdp",           # CDP 浏览器自动化 (长尾, 按需)
    "documents",             # office 文档引擎 (长尾, 按需)
})


def group_is_deferred(group: str) -> bool:
    """判断工具组是否属深度融入/长尾 (默认不暴露, 仅按名/经 tool_search 发现)。"""
    g = (group or "").strip().lower()
    if not g:
        return False
    if g in DEFERRED_GROUPS:
        return True
    return any(g.startswith(p) for p in DEFERRED_GROUP_PREFIXES)

# 暴露档位 → 允许出现的分层
EXPOSURE_MODES: dict[str, tuple[str, ...]] = {
    "minimal": ("core",),
    "standard": ("core", "extended"),
    "full": ("core", "extended", "deferred"),
}

DEFAULT_EXPOSURE = "standard"


def tier_of(name: str) -> str:
    """返回工具所属分层: core | extended | deferred。"""
    if name in CORE_TOOLS:
        return "core"
    if name in DEFERRED_TOOLS:
        return "deferred"
    return "extended"


def allowed_tiers(exposure: Optional[str]) -> tuple[str, ...]:
    """把暴露档位解析为允许的分层元组 (未知档位回退默认)。"""
    key = (exposure or DEFAULT_EXPOSURE).strip().lower()
    return EXPOSURE_MODES.get(key, EXPOSURE_MODES[DEFAULT_EXPOSURE])


def is_exposed(name: str, exposure: Optional[str]) -> bool:
    """给定档位下, 该工具是否应出现在模型可见的 tools 列表里。"""
    return tier_of(name) in allowed_tiers(exposure)


def filter_exposed(tools: Iterable, exposure: Optional[str]) -> list:
    """按档位过滤 Tool 对象列表 (保持原顺序)。

    判定用 effective tier: 名字分层 (core/extended/deferred) 与组分层
    (group_is_deferred) 取"更保守"者 —— 深度融入组的工具即便名字未进
    DEFERRED_TOOLS 名单, 也按 deferred 处理, 不进默认 schema。
    """
    tiers = allowed_tiers(exposure)
    out = []
    for t in tools:
        name = getattr(t, "name", "")
        tier = effective_tier(name, getattr(t, "group", ""))
        if tier in tiers:
            out.append(t)
    return out


def effective_tier(name: str, group: str = "") -> str:
    """工具的生效分层: 名字分层与组分层取更保守 (更靠 deferred) 者。

    core > extended > deferred 的"保守序"里 deferred 最保守。名字是 core
    则始终 core (核心闭环不被组连坐); 否则组命中 deferred 即 deferred。
    """
    base = tier_of(name)
    if base == "core":
        return "core"
    if base == "deferred":
        return "deferred"
    # base == extended: 组命中深度融入/长尾则降为 deferred
    return "deferred" if group_is_deferred(group) else "extended"


# ---------------------------------------------------------------- auto 档位
# 弱模型在长工具列表里更容易产出错格式调用, 且上下文预算小 —— 给最小集。
# 这里只按"是否明显属弱/小模型"做保守判断, 未知模型一律按 standard (不冒险降级)。
_WEAK_MODEL_HINTS: tuple[str, ...] = (
    "flash-lite", "flash_lite", "lite", "mini", "small", "tiny",
    "7b", "8b", "3b", "1.5b", "0.5b", "qwen2.5:7b", "phi", "gemma",
)
_STRONG_MODEL_HINTS: tuple[str, ...] = (
    "pro", "max", "opus", "gpt-5", "gpt-4", "o3", "o4", "r1",
    "deepseek-chat", "deepseek-reasoner", "sonnet", "gemini-2.5",
)


def resolve_auto_exposure(model: Optional[str]) -> str:
    """auto 档位: 按模型名启发式选择 minimal / standard。

    规则 (保守优先, 未知一律 standard):
      - 命中弱模型线索 (lite / mini / small / 7b…) → minimal
      - 其余 (含强模型与未知模型) → standard
    只降不升: auto 永不选 full (避免长尾工具回流污染上下文)。
    """
    if not model:
        return DEFAULT_EXPOSURE
    m = model.strip().lower()
    # 强模型线索优先 (如 "gpt-5-mini" 应视为强而非弱)
    if any(h in m for h in _STRONG_MODEL_HINTS):
        return "standard"
    if any(h in m for h in _WEAK_MODEL_HINTS):
        return "minimal"
    return DEFAULT_EXPOSURE


def resolve_exposure(raw: Optional[str], model: Optional[str] = None) -> str:
    """把 --tools / config 的原始值解析为具体档位 (minimal|standard|full)。"""
    if not raw:
        return DEFAULT_EXPOSURE
    key = raw.strip().lower()
    if key == "auto":
        return resolve_auto_exposure(model)
    if key in EXPOSURE_MODES:
        return key
    return DEFAULT_EXPOSURE


# ---------------------------------------------------------------- 统计 (供 CLI 展示)
def exposure_summary(registry_tools: Iterable) -> dict[str, int]:
    """统计各分层下的工具数量 (供 `tuan tools` 展示; 不含隐藏别名)。"""
    counts = {"core": 0, "extended": 0, "deferred": 0}
    for t in registry_tools:
        if getattr(t, "hidden", False):
            continue
        counts[tier_of(getattr(t, "name", ""))] += 1
    return counts
