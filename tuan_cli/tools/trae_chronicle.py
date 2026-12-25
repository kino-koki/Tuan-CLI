"""深度融入 - Trae CN chronicle 记忆仓库模型 (Python 重写)。

能力参考: F:\\Trae CN\\resources\\app\\extensions\\byted-solo.builtin-mcp\\dist\\chronicle\\
  types.js (命令常量) + repository.js (ChronicleRepository 边界守卫)
  + registration.js (工具注册) + server.js (MCP server) + legacy-skill-cleanup.js。

Trae 的 chronicle 是「技能/记忆史」查询仓库 (MCP provider):
  - status()              -> icube.common.commands.chronicle.status
  - recent({since,until}) -> icube.common.commands.chronicle.recent   (上限 12 条)
  - search({query,...})   -> icube.common.commands.chronicle.search   (上限 20 条)
  - getMemory({memoryId}) -> icube.common.commands.chronicle.getMemory
  守卫: recent 上限 12 / search 上限 20 / query ≤ 512 字符 / 结果 ≤ 64KB /
        memoryId = ^[a-zA-Z0-9_-]{1,160}$ / ISO-8601 时间范围校验。

本模块把该仓库模型与边界守卫纯 Python 重写, 供 Agent 做「记忆史查询参数
校验 / 命令面目录」——不依赖 Trae 运行时。
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from typing import Any, Callable, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

log = logging.getLogger(__name__)

# ---- 命令常量 (对齐 types.js) ----
CHRONICLE_STATUS_COMMAND = "icube.common.commands.chronicle.status"
CHRONICLE_RECENT_COMMAND = "icube.common.commands.chronicle.recent"
CHRONICLE_SEARCH_COMMAND = "icube.common.commands.chronicle.search"
CHRONICLE_GET_MEMORY_COMMAND = "icube.common.commands.chronicle.getMemory"
CHRONICLE_PROVIDER_ID = "chronicle"
CHRONICLE_PROVIDER_LABEL = "Chronicle"
CHRONICLE_FEATURE_FLAG = "chronicle"

# ---- 边界守卫 (对齐 repository.js) ----
MAX_RECENT_LIMIT = 12
MAX_SEARCH_LIMIT = 20
MAX_QUERY_LENGTH = 512
MAX_RESULT_CHARACTERS = 64 * 1024
_MEMORY_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,160}$")


class ChronicleError(ValueError):
    """Chronicle 参数校验失败 (对应 repository.js 的 throw new Error)。"""


def _optional_iso_time(value: Any) -> Optional[str]:
    """校验并归一化 ISO-8601 时间 (可选)。"""
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ChronicleError("time range values must be ISO-8601 timestamps")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ChronicleError("time range values must be ISO-8601 timestamps") from None
    return parsed.isoformat().replace("+00:00", "Z")


def _normalized_range(since: Any = None, until: Any = None) -> dict[str, Optional[str]]:
    since_iso = _optional_iso_time(since)
    until_iso = _optional_iso_time(until)
    if since_iso and until_iso and since_iso > until_iso:
        raise ChronicleError("since must not be later than until")
    return {"since": since_iso, "until": until_iso}


def _bounded_limit(value: Any, max_limit: int, default: int = 10) -> int:
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return max(1, min(max_limit, value))
    return default


def validate_recent_query(since: Any = None, until: Any = None,
                          limit: Any = None) -> dict[str, Any]:
    """校验 recent 查询 (参考 repository.recent): 返回归一化参数。"""
    rng = _normalized_range(since, until)
    return {**rng, "limit": _bounded_limit(limit, MAX_RECENT_LIMIT)}


def validate_search_query(query: Any = None, since: Any = None, until: Any = None,
                          limit: Any = None) -> dict[str, Any]:
    """校验 search 查询 (参考 repository.search): 返回归一化参数。"""
    q = query.strip() if isinstance(query, str) else ""
    if not q or len(q) > MAX_QUERY_LENGTH:
        raise ChronicleError(f"query must contain between 1 and {MAX_QUERY_LENGTH} characters")
    rng = _normalized_range(since, until)
    return {"query": q, **rng, "limit": _bounded_limit(limit, MAX_SEARCH_LIMIT)}


def validate_memory_id(memory_id: Any = None) -> str:
    """校验 memoryId (参考 repository.getMemory): 返回规范化 id。"""
    mid = memory_id if isinstance(memory_id, str) else ""
    if not _MEMORY_ID_RE.match(mid):
        raise ChronicleError("memoryId must be an opaque Chronicle identifier")
    return mid


def validate_result(result: Any) -> Any:
    """校验 Chronicle 结果长度守卫 (参考 repository.call)。"""
    serialized = json.dumps(result, ensure_ascii=False)
    if len(serialized) > MAX_RESULT_CHARACTERS:
        raise ChronicleError("Chronicle result exceeded the safe MCP response limit")
    return result


# ---------------------------------------------------------------- 工具面

def trae_chronicle_catalog(ctx: ToolContext, verbose: bool = True) -> str:
    """Trae chronicle 记忆史仓库能力目录 (参考 chronicle dist): 命令面 + 边界守卫。"""
    return json.dumps({
        "source": "F:\\Trae CN\\resources\\app\\extensions\\byted-solo.builtin-mcp\\dist\\chronicle (参考)",
        "provider": {"id": CHRONICLE_PROVIDER_ID, "label": CHRONICLE_PROVIDER_LABEL,
                     "feature_flag": CHRONICLE_FEATURE_FLAG},
        "commands": {
            "status": CHRONICLE_STATUS_COMMAND,
            "recent": CHRONICLE_RECENT_COMMAND,
            "search": CHRONICLE_SEARCH_COMMAND,
            "getMemory": CHRONICLE_GET_MEMORY_COMMAND,
        },
        "guards": {
            "max_recent_limit": MAX_RECENT_LIMIT,
            "max_search_limit": MAX_SEARCH_LIMIT,
            "max_query_length": MAX_QUERY_LENGTH,
            "max_result_characters": MAX_RESULT_CHARACTERS,
            "memory_id_pattern": "^[a-zA-Z0-9_-]{1,160}$",
        },
    }, ensure_ascii=False, indent=2 if verbose else None)


def trae_chronicle_validate_query(
    ctx: ToolContext, command: str = "recent", query: str = "{}",
) -> str:
    """校验 Trae chronicle 查询参数 (参考 repository.js 边界守卫)。

    command: status | recent | search | getMemory。返回 {valid, normalized?, error?}。
    """
    try:
        params = json.loads(query)
        if not isinstance(params, dict):
            params = {}
    except (TypeError, json.JSONDecodeError) as exc:
        return json.dumps({"valid": False, "error": f"JSON 解析失败: {exc}"},
                          ensure_ascii=False, indent=2)
    try:
        if command == "status":
            normalized: Any = {}
        elif command == "recent":
            normalized = validate_recent_query(
                params.get("since"), params.get("until"), params.get("limit"))
        elif command == "search":
            normalized = validate_search_query(
                params.get("query"), params.get("since"), params.get("until"),
                params.get("limit"))
        elif command == "getMemory":
            normalized = validate_memory_id(params.get("memoryId"))
        else:
            return json.dumps({"valid": False,
                               "error": f"未知 command: {command} (status/recent/search/getMemory)"},
                              ensure_ascii=False, indent=2)
        return json.dumps({"valid": True, "normalized": normalized},
                          ensure_ascii=False, indent=2)
    except ChronicleError as exc:
        return json.dumps({"valid": False, "error": str(exc)}, ensure_ascii=False, indent=2)


def trae_chronicle_cleanup(
    ctx: ToolContext, max_skill_age_days: int = 30,
    max_skills: int = 200,
) -> str:
    """Trae legacy-skill-cleanup 语义 (参考 legacy-skill-cleanup.js): 报告清理面。

    Trae 的 legacy-skill-cleanup 负责清除超过 N 天的旧技能文件与超限技能目录。
    本工具给出该清理器的可调参数面 (纯目录, 不实际删文件)。
    """
    if not isinstance(max_skill_age_days, int) or max_skill_age_days < 0:
        return json.dumps({"error": "max_skill_age_days 必须是非负整数"}, ensure_ascii=False)
    if not isinstance(max_skills, int) or max_skills <= 0:
        return json.dumps({"error": "max_skills 必须为正整数"}, ensure_ascii=False)
    return json.dumps({
        "cleanup": "legacy-skill-cleanup",
        "max_skill_age_days": max_skill_age_days,
        "max_skills": max_skills,
        "semantics": "清理超过 max_skill_age_days 天的旧技能文件, 并限制技能总数不超过 max_skills",
        "dry_run": True,
    }, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- 工具注册

# v70: 显式写出工具规格元组的真实形状, 让 handler 保持 Callable[..., str]
# 契约 (mypy 否则把混合签名的函数 join 成 "function" 而误报 26 项 arg-type)。
_TOOL_SPECS: list[tuple[str, Callable[..., str], str, dict[str, str]]] = [
    ("trae_chronicle_catalog", trae_chronicle_catalog,
     "Trae chronicle 记忆史仓库能力目录 (参考 chronicle dist): 命令面 + 边界守卫。",
     {"verbose": "是否缩进美化输出 (默认 true)"}),
    ("trae_chronicle_validate_query", trae_chronicle_validate_query,
     "Trae chronicle 查询参数校验 (参考 repository.js): status/recent/search/getMemory。",
     {"command": "status|recent|search|getMemory", "query": "参数 JSON (since/until/limit/query/memoryId)"}),
    ("trae_chronicle_cleanup", trae_chronicle_cleanup,
     "Trae legacy-skill-cleanup 语义 (参考 legacy-skill-cleanup.js): 报告旧技能清理面 (dry-run)。",
     {"max_skill_age_days": "旧技能天数阈值 (默认 30)", "max_skills": "技能总数上限 (默认 200)"}),
]


class TraeChroniclePlugin(Plugin):
    """参考 Trae chronicle 记忆仓库模型 (Python 重写)。"""

    name = "deep_integration.trae_chronicle"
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
                handler=handler, group="trae_chronicle",
            ))


__all__ = [
    "TraeChroniclePlugin",
    "ChronicleError",
    "validate_recent_query", "validate_search_query",
    "validate_memory_id", "validate_result",
    "trae_chronicle_catalog", "trae_chronicle_validate_query",
    "trae_chronicle_cleanup",
]
