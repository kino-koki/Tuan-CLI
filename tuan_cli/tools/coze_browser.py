"""深度融入 - Coze 浏览器语义引擎协议 (Python 重写)。

能力参考:
  H:\\Coze\\versions\\1.1.46\\resources\\app.asar.unpacked\\main\\browser-runtime\\
    coze-browser-cli.js      (命令行面: inspect/act/wait/goto/screenshot/tab/status/capabilities)
  H:\\Coze\\versions\\1.1.46\\resources\\app.asar -> main/main.js
    (../../packages/coze-browser-protocol/src/step.ts —— 版本化 Step wire 类型与校验器)

Coze 的内置浏览器 (Playwright 语义引擎) 面向 Agent 暴露一套 observe/act/wait
协议: 语义定位 (role/text/label/placeholder/test-id/css) 与视觉定位 (viewport 点),
动作分 semantic engine (ref 引用) 与 visual engine (point 坐标)。本模块纯 Python
重写该协议模型与校验器, 并暴露 CLI 能力面目录。

能力面:
  - OBSERVATION_KINDS: semantic | visible-dom
  - ACT_AFTER_KINDS: semantic | dom | none
  - LOCATOR_KINDS: role | text | label | placeholder | test-id | css
  - semantic actions: click/double-click/hover/check/fill/type/press/select/scroll/upload
  - visual actions:  click/double-click/move/drag/scroll/type/keypress
  - wait conditions: url/title/text/ref-state/query-count/navigation/new-tab/dialog/download
  - 错误策略: request/authorization/target/execution/availability/internal
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any, Callable, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

log = logging.getLogger(__name__)

# ---- 协议常量 (对齐 step.ts) ----
COZE_BROWSER_STEP_SCHEMA_VERSION = 1
COZE_BROWSER_MAX_RPC_TIMEOUT_MS = 30000
COZE_BROWSER_STEP_GATEWAY_RESPONSE_GRACE_MS = 1000
COZE_BROWSER_STEP_TRANSPORT_GRACE_MS = 2000
COZE_BROWSER_MAX_STEP_EXECUTION_TIMEOUT_MS = (
    COZE_BROWSER_MAX_RPC_TIMEOUT_MS - COZE_BROWSER_STEP_TRANSPORT_GRACE_MS
)
COZE_BROWSER_MAX_DRAG_PATH_POINTS = 8

OBSERVATION_KINDS = ("semantic", "visible-dom")
ACT_AFTER_KINDS = ("semantic", "dom", "none")
LOCATOR_KINDS = ("role", "text", "label", "placeholder", "test-id", "css")
MODIFIER_KEYS = ("Alt", "Control", "ControlOrMeta", "Ctrl", "Meta", "Command", "Shift")
DOWNLOAD_STATUSES = ("awaiting-destination", "progressing", "completed",
                     "cancelled", "interrupted")
ACTION_OUTCOMES = ("not-dispatched", "dispatched", "unknown")
STEP_PHASE_NAMES = ("queue", "resolve-target", "preflight", "act", "settle", "observe")
STEP_PHASE_STATUSES = ("settled", "busy", "blocked", "skipped")
TRACE_STATUSES = ("success", "error", "cancelled")
ERROR_CATEGORIES = ("request", "authorization", "target", "execution",
                    "availability", "internal")
ERROR_RECOVERIES = ("none", "observe-again", "retry-read", "retry-later")

# semantic action 名
_SEMANTIC_ACTIONS = ("click", "double-click", "hover", "check", "fill", "type",
                     "press", "select", "scroll", "upload")
# visual action 名
_VISUAL_ACTIONS = ("click", "double-click", "move", "drag", "scroll", "type", "keypress")

# ---- CLI 能力面 (对齐 coze-browser-cli.js commander 注册) ----
_CLI_COMMANDS: dict[str, dict[str, Any]] = {
    "inspect": {
        "description": "Observe the selected tab",
        "subcommands": {
            "aria": {"observation": "semantic", "options": ["--tab", "--timeout", "--text"]},
            "dom": {"observation": "visible-dom", "options": ["--tab", "--timeout", "--text"]},
        },
    },
    "act": {
        "description": "Perform one browser action",
        "subcommands": {
            "click": {"engine": "semantic|visual", "options": ["--ref", "--at", "--button", "--modifier"]},
            "double-click": {"engine": "semantic|visual", "options": ["--ref", "--at", "--modifier"]},
            "hover": {"engine": "semantic|visual", "options": ["--ref", "--at", "--modifier"]},
            "fill": {"engine": "semantic", "options": ["--ref", "--value"]},
            "type": {"engine": "semantic|visual", "options": ["--ref", "--value"]},
            "press": {"engine": "semantic", "options": ["--ref", "--keys"]},
            "scroll": {"engine": "semantic|visual", "options": ["--ref", "--at", "--delta"]},
            "check": {"engine": "semantic", "options": ["--ref"]},
            "select": {"engine": "semantic", "options": ["--ref", "--values"]},
            "upload": {"engine": "semantic", "options": ["--ref", "--path"]},
            "drag": {"engine": "visual", "options": ["--path"]},
            "move": {"engine": "visual", "options": ["--at"]},
        },
    },
    "wait": {
        "description": "Wait for a browser condition",
        "subcommands": {
            "url": {"kind": "url", "options": ["--operator", "--value"]},
            "title": {"kind": "title", "options": ["--operator", "--value"]},
            "text": {"kind": "text", "options": ["--state"]},
            "ref-state": {"kind": "ref-state", "options": ["--state"]},
            "query-count": {"kind": "query-count", "options": ["--operator", "--value"]},
            "navigation": {"kind": "navigation", "options": ["--since"]},
            "new-tab": {"kind": "new-tab", "options": ["--since"]},
            "dialog": {"kind": "dialog", "options": ["--since", "--state"]},
            "download": {"kind": "download", "options": ["--since", "--state"]},
        },
    },
    "goto": {"description": "Navigate the selected tab to a URL", "options": ["--tab"]},
    "screenshot": {"description": "Capture the selected tab", "options": ["--tab", "--path"]},
    "status": {"description": "Report browser runtime status"},
    "capabilities": {"description": "Report browser runtime capabilities"},
    "tab": {
        "description": "Manage browser tabs",
        "subcommands": {
            "list": {}, "new": {"options": ["--url"]}, "get": {},
            "selected": {}, "attach": {"options": ["--tab"]},
            "detach": {"options": ["--all"]}, "activate": {}, "close": {},
        },
    },
    "dialog": {
        "description": "Handle a page dialog",
        "subcommands": {
            "accept": {"options": ["--tab", "--prompt-text"]},
            "dismiss": {"options": ["--tab"]},
        },
    },
    "doc": {"description": "Read packaged coze-browser documentation",
            "subcommands": {"api": {}, "list": {}, "get": {}}},
    "dev-session": {
        "description": "Manage an explicit local electron:dev browser session",
        "subcommands": {"list": {"options": ["--bootstrap"]}, "start": {}, "stop": {}},
    },
}

# 默认 Coze browser-runtime 目录 (探测路径)。
_DEFAULT_BROWSER_RUNTIME = Path(
    r"H:\Coze\versions\1.1.46\resources\app.asar.unpacked\main\browser-runtime"
)


def _browser_runtime_dir() -> Optional[Path]:
    """定位 Coze browser-runtime 目录 (环境变量优先, 再探测默认路径)。"""
    env = os.environ.get("TUAN_COZE_BROWSER_RUNTIME")
    if env:
        p = Path(env).expanduser()
        if p.exists():
            return p
    if _DEFAULT_BROWSER_RUNTIME.exists():
        return _DEFAULT_BROWSER_RUNTIME
    return None


# ---------------------------------------------------------------- 协议校验

def _is_non_empty_str(v: Any) -> bool:
    return isinstance(v, str) and bool(v.strip())


def _is_point(v: Any) -> bool:
    return (isinstance(v, dict) and set(v) == {"x", "y"}
            and isinstance(v.get("x"), (int, float)) and v["x"] >= 0
            and isinstance(v.get("y"), (int, float)) and v["y"] >= 0)


def is_locator_descriptor(v: Any) -> bool:
    """校验定位符描述 (role/text/label/placeholder/test-id/css + frames)。"""
    if not isinstance(v, dict) or not _is_non_empty_str(v.get("kind")):
        return False
    if v.get("kind") not in LOCATOR_KINDS or not _is_non_empty_str(v.get("value")):
        return False
    if "name" in v and v["name"] is not None and not isinstance(v["name"], str):
        return False
    if "exact" in v and not isinstance(v["exact"], bool):
        return False
    frames = v.get("frames")
    if frames is not None:
        if not isinstance(frames, list) or not frames:
            return False
        if not all(is_locator_descriptor(f) for f in frames):
            return False
    return True


def _has_only_fields(v: dict[str, Any], fields: list[str]) -> bool:
    """参考 hasOnlyFields: 对象键必须是 fields 的子集 (允许省略可选字段)。"""
    return set(v).issubset(set(fields))


def is_semantic_action(v: Any) -> bool:
    """校验 semantic engine 动作 (ref 引用)。"""
    if not isinstance(v, dict) or v.get("engine") != "semantic" or not _is_non_empty_str(v.get("ref")):
        return False
    name = v.get("name")
    if name in ("click", "double-click", "hover", "check"):
        return _has_only_fields(v, ["engine", "name", "ref"])
    if name in ("fill", "type"):
        return (_has_only_fields(v, ["engine", "name", "ref", "text"])
                and isinstance(v.get("text"), str))
    if name == "press":
        return (_has_only_fields(v, ["engine", "name", "ref", "key"])
                and _is_non_empty_str(v.get("key")))
    if name == "select":
        values = v.get("values")
        # v73: `and values` 会让这个声明为 bool 的函数返回 list 本身;
        # 显式 bool(values) 保持短路语义, 契约才诚实。
        return (_has_only_fields(v, ["engine", "name", "ref", "values"])
                and isinstance(values, list) and bool(values)
                and all(isinstance(x, str) for x in values))
    if name == "scroll":
        return (_has_only_fields(v, ["engine", "name", "ref", "deltaX", "deltaY"])
                and isinstance(v.get("deltaX"), (int, float))
                and isinstance(v.get("deltaY"), (int, float)))
    if name == "upload":
        return (_has_only_fields(v, ["engine", "name", "ref", "path"])
                and _is_non_empty_str(v.get("path")))
    return False


def is_visual_action(v: Any) -> bool:
    """校验 visual engine 动作 (viewport 点)。"""
    if not isinstance(v, dict) or v.get("engine") != "visual":
        return False
    name = v.get("name")
    if name == "click":
        return (_has_only_fields(v, ["engine", "name", "point", "button", "modifiers"])
                and _is_point(v.get("point")))
    if name in ("double-click", "move"):
        return (_has_only_fields(v, ["engine", "name", "point", "modifiers"])
                and _is_point(v.get("point")))
    if name == "drag":
        path = v.get("path")
        return (_has_only_fields(v, ["engine", "name", "path", "modifiers"])
                and isinstance(path, list)
                and 2 <= len(path) <= COZE_BROWSER_MAX_DRAG_PATH_POINTS
                and all(_is_point(p) for p in path))
    if name == "scroll":
        return (_has_only_fields(v, ["engine", "name", "point", "deltaX", "deltaY", "modifiers"])
                and (v.get("point") is None or _is_point(v.get("point")))
                and isinstance(v.get("deltaX"), (int, float))
                and isinstance(v.get("deltaY"), (int, float)))
    if name == "type":
        return (_has_only_fields(v, ["engine", "name", "text"])
                and isinstance(v.get("text"), str))
    if name == "keypress":
        keys = v.get("keys")
        return (_has_only_fields(v, ["engine", "name", "keys"])
                # v73: 同 select 分支 —— `and keys` 在空 list 时短路返回 [] 本身,
                # 让声明为 bool 的函数返回 list; bool(keys) 保持短路语义且契约诚实。
                and isinstance(keys, list) and bool(keys)
                and all(_is_non_empty_str(k) for k in keys))
    return False


def is_step_action(v: Any) -> bool:
    """校验 step action (semantic 或 visual)。"""
    if not isinstance(v, dict):
        return False
    if v.get("engine") == "semantic":
        return is_semantic_action(v)
    return v.get("engine") == "visual" and is_visual_action(v)


def is_wait_condition(v: Any) -> bool:
    """校验 wait 条件。"""
    if not isinstance(v, dict):
        return False
    kind = v.get("kind")
    if kind in ("url", "title"):
        m = v.get("matcher")
        return (_has_only_fields(v, ["kind", "matcher"]) and isinstance(m, dict)
                and m.get("operator") in ("equals", "contains")
                and _is_non_empty_str(m.get("value")))
    if kind == "text":
        return (_has_only_fields(v, ["kind", "value", "state"])
                and _is_non_empty_str(v.get("value"))
                and v.get("state") in ("visible", "hidden"))
    if kind == "ref-state":
        return (_has_only_fields(v, ["kind", "ref", "state"])
                and _is_non_empty_str(v.get("ref"))
                and v.get("state") in ("attached", "detached", "visible", "hidden",
                                       "enabled", "disabled", "checked", "unchecked"))
    if kind == "query-count":
        m = v.get("matcher")
        return (_has_only_fields(v, ["kind", "query", "matcher"])
                and is_locator_descriptor(v.get("query")) and isinstance(m, dict)
                and m.get("operator") in ("eq", "gte", "lte")
                and isinstance(m.get("value"), int) and int(m["value"]) >= 0)
    if kind == "navigation":
        return _has_only_fields(v, ["kind", "since"])
    if kind == "new-tab":
        return (_has_only_fields(v, ["kind", "since", "state"])
                and v.get("state") == "opened")
    if kind == "dialog":
        return (_has_only_fields(v, ["kind", "since", "state"])
                and v.get("state") in ("opened", "closed"))
    if kind == "download":
        return (_has_only_fields(v, ["kind", "since", "state"])
                and v.get("state") in ("started", "completed", "cancelled", "interrupted"))
    return False


def is_step_request(v: Any) -> bool:
    """校验一个 Coze browser step request (observe/act/wait)。

    语义对应参考 step.ts isBrowserStepRequest + hasValidRequestBase:
      对象键必须是已知字段的子集; 若提供 tabId/executionTimeoutMs 须合法。
    """
    if not isinstance(v, dict):
        return False
    if not _is_non_empty_str(v.get("traceId")):
        return False
    if "tabId" in v and v["tabId"] is not None and not _is_non_empty_str(v["tabId"]):
        return False
    et = v.get("executionTimeoutMs")
    if et is not None and (not isinstance(et, (int, float)) or et <= 0
                           or et > COZE_BROWSER_MAX_STEP_EXECUTION_TIMEOUT_MS):
        return False
    kind = v.get("kind")
    if kind == "observe":
        return (_has_only_fields(v, ["kind", "tabId", "traceId",
                                     "executionTimeoutMs", "observation"])
                and v.get("observation") in OBSERVATION_KINDS)
    if kind == "act":
        return (_has_only_fields(v, ["kind", "tabId", "traceId",
                                     "executionTimeoutMs", "action", "after"])
                and is_step_action(v.get("action"))
                and (v.get("after") is None or v.get("after") in ACT_AFTER_KINDS))
    if kind == "wait":
        return (_has_only_fields(v, ["kind", "tabId", "traceId",
                                     "executionTimeoutMs", "condition"])
                and is_wait_condition(v.get("condition")))
    return False


# ---------------------------------------------------------------- 请求构造

def build_observe(observation: str = "semantic", trace_id: str = "tuan-observe",
                  tab_id: Optional[str] = None,
                  timeout_ms: Optional[int] = None) -> dict[str, Any]:
    """构造 observe step request。"""
    if observation not in OBSERVATION_KINDS:
        raise ValueError(f"observation 必须是 {'/'.join(OBSERVATION_KINDS)}")
    req: dict[str, Any] = {"kind": "observe", "traceId": trace_id, "observation": observation}
    if tab_id:
        req["tabId"] = tab_id
    if timeout_ms:
        req["executionTimeoutMs"] = timeout_ms
    return req


def build_act_semantic(name: str, ref: str, trace_id: str = "tuan-act",
                       tab_id: Optional[str] = None, **extra: Any) -> dict[str, Any]:
    """构造 semantic act step request (click/fill/press/select/scroll/upload/...)。"""
    action: dict[str, Any] = {"engine": "semantic", "name": name, "ref": ref}
    action.update({k: v for k, v in extra.items() if v is not None})
    req: dict[str, Any] = {"kind": "act", "traceId": trace_id, "action": action}
    if tab_id:
        req["tabId"] = tab_id
    if not is_step_request(req):
        raise ValueError(f"非法 semantic action: {name} {extra}")
    return req


def build_act_visual(name: str, point: Optional[tuple[float, float]] = None,
                     trace_id: str = "tuan-act", tab_id: Optional[str] = None,
                     **extra: Any) -> dict[str, Any]:
    """构造 visual act step request (click/move/drag/scroll/type/keypress)。"""
    action: dict[str, Any] = {"engine": "visual", "name": name}
    if point:
        action["point"] = {"x": point[0], "y": point[1]}
    action.update({k: v for k, v in extra.items() if v is not None})
    req: dict[str, Any] = {"kind": "act", "traceId": trace_id, "action": action}
    if tab_id:
        req["tabId"] = tab_id
    if not is_step_request(req):
        raise ValueError(f"非法 visual action: {name} {extra}")
    return req


def build_wait(condition: dict[str, Any], trace_id: str = "tuan-wait",
               tab_id: Optional[str] = None) -> dict[str, Any]:
    """构造 wait step request。"""
    req: dict[str, Any] = {"kind": "wait", "traceId": trace_id, "condition": condition}
    if tab_id:
        req["tabId"] = tab_id
    if not is_step_request(req):
        raise ValueError(f"非法 wait condition: {condition}")
    return req


# ---------------------------------------------------------------- 工具面

def coze_browser_capabilities(ctx: ToolContext, verbose: bool = True) -> str:
    """Coze 浏览器语义引擎能力目录 (参考 coze-browser-cli + step 协议)。"""
    return json.dumps({
        "source": "H:\\Coze\\versions\\1.1.46\\resources\\app.asar.unpacked\\main\\browser-runtime (参考)",
        "protocol_version": COZE_BROWSER_STEP_SCHEMA_VERSION,
        "constants": {
            "observation_kinds": list(OBSERVATION_KINDS),
            "act_after_kinds": list(ACT_AFTER_KINDS),
            "locator_kinds": list(LOCATOR_KINDS),
            "modifier_keys": list(MODIFIER_KEYS),
            "download_statuses": list(DOWNLOAD_STATUSES),
            "action_outcomes": list(ACTION_OUTCOMES),
            "max_rpc_timeout_ms": COZE_BROWSER_MAX_RPC_TIMEOUT_MS,
            "max_step_execution_timeout_ms": COZE_BROWSER_MAX_STEP_EXECUTION_TIMEOUT_MS,
        },
        "semantic_actions": list(_SEMANTIC_ACTIONS),
        "visual_actions": list(_VISUAL_ACTIONS),
        "cli_commands": _CLI_COMMANDS,
    }, ensure_ascii=False, indent=2 if verbose else None)


def coze_browser_step_validate(ctx: ToolContext, request: str = "{}") -> str:
    """校验一个 Coze browser step request (参考 step.ts 校验器): {valid, errors}。"""
    try:
        data = json.loads(request)
    except (TypeError, json.JSONDecodeError) as exc:
        return json.dumps({"valid": False, "errors": [f"JSON 解析失败: {exc}"]},
                          ensure_ascii=False, indent=2)
    if is_step_request(data):
        return json.dumps({"valid": True, "errors": [], "kind": data.get("kind")},
                          ensure_ascii=False, indent=2)
    # 细分错误原因。
    reasons: list[str] = []
    if not isinstance(data, dict):
        reasons.append("request 必须是对象")
    else:
        if not _is_non_empty_str(data.get("traceId")):
            reasons.append("缺少非空 traceId")
        if data.get("kind") not in ("observe", "act", "wait"):
            reasons.append("kind 必须是 observe/act/wait")
        if data.get("kind") == "observe" and data.get("observation") not in OBSERVATION_KINDS:
            reasons.append("observe.observation 必须是 semantic/visible-dom")
        if data.get("kind") == "act" and not is_step_action(data.get("action")):
            reasons.append("act.action 不是合法 semantic/visual 动作")
        if data.get("kind") == "wait" and not is_wait_condition(data.get("condition")):
            reasons.append("wait.condition 不是合法条件")
    return json.dumps({"valid": False, "errors": reasons}, ensure_ascii=False, indent=2)


def coze_browser_step_build(
    ctx: ToolContext, kind: str = "observe",
    action: str = "", ref: str = "", point: str = "",
    observation: str = "semantic", trace_id: str = "tuan-step",
) -> str:
    """构造一个 Coze browser step request (参考协议): 返回 JSON 请求。"""
    try:
        if kind == "observe":
            req = build_observe(observation=observation, trace_id=trace_id)
        elif kind == "act":
            if action == "click" and point:
                xy = [float(x) for x in point.split(",")]
                req = build_act_visual("click", point=(xy[0], xy[1]), trace_id=trace_id)
            elif ref:
                req = build_act_semantic(action, ref, trace_id=trace_id)
            else:
                raise ValueError("act 需要 --ref (semantic) 或 --action click --point (visual)")
        elif kind == "wait":
            raise ValueError("wait 需要显式 condition JSON")
        else:
            raise ValueError("kind 必须是 observe/act/wait")
        return json.dumps({"valid": True, "request": req}, ensure_ascii=False, indent=2)
    except (ValueError, IndexError) as exc:
        return json.dumps({"valid": False, "error": str(exc)}, ensure_ascii=False, indent=2)


def coze_browser_cli_status(ctx: ToolContext, verbose: bool = True) -> str:
    """Coze browser-runtime CLI 位置与版本 (参考 coze-browser-cli.js)。"""
    root = _browser_runtime_dir()
    if root is None:
        return json.dumps({"available": False, "reason": "browser-runtime 目录未找到"},
                          ensure_ascii=False, indent=2 if verbose else None)
    cli = root / "coze-browser-cli.js"
    worker = root / "browser-runtime-worker.js"
    injected = root / "coze-browser-injected.js"
    manifest = root / "engine-manifest.json"
    report: dict[str, Any] = {"root": str(root), "available": bool(cli.exists())}
    report["cli"] = str(cli) if cli.exists() else None
    report["worker"] = str(worker) if worker.exists() else None
    report["injected"] = str(injected) if injected.exists() else None
    report["manifest"] = str(manifest) if manifest.exists() else None
    report["cli_exists"] = cli.exists()
    report["worker_exists"] = worker.exists()
    if manifest.exists():
        try:
            report["engine"] = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
    if verbose:
        return json.dumps(report, ensure_ascii=False, indent=2)
    return json.dumps(report, ensure_ascii=False)


# ---------------------------------------------------------------- 工具注册

# v70: 显式写出工具规格元组的真实形状, 让 handler 保持 Callable[..., str]
# 契约 (mypy 否则把混合签名的函数 join 成 "function" 而误报 26 项 arg-type)。
_TOOL_SPECS: list[tuple[str, Callable[..., str], str, dict[str, str]]] = [
    ("coze_browser_capabilities", coze_browser_capabilities,
     "Coze 浏览器语义引擎能力目录 (参考 coze-browser-cli + step 协议): observe/act/wait 面。",
     {"verbose": "是否缩进美化输出 (默认 true)"}),
    ("coze_browser_step_validate", coze_browser_step_validate,
     "Coze 浏览器 step request 校验 (参考 step.ts): 校验 observe/act/wait 请求。",
     {"request": "step request JSON"}),
    ("coze_browser_step_build", coze_browser_step_build,
     "Coze 浏览器 step request 构造 (参考协议): 生成 observe/act 请求 JSON。",
     {"kind": "observe|act|wait", "action": "动作名 (click/fill/press/...)",
      "ref": "semantic 引用 ref", "point": "视觉点 x,y (visual click)",
      "observation": "semantic|visible-dom", "trace_id": "traceId (默认 tuan-step)"}),
    ("coze_browser_cli_status", coze_browser_cli_status,
     "Coze browser-runtime CLI 位置与版本 (参考 coze-browser-cli.js): 报告 CLI 可用状态。",
     {"verbose": "是否缩进美化输出 (默认 true)"}),
]


class CozeBrowserPlugin(Plugin):
    """参考 Coze 浏览器语义引擎协议 (Python 重写)。"""

    name = "deep_integration.coze_browser"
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
                handler=handler, group="coze_browser",
            ))


__all__ = [
    "CozeBrowserPlugin",
    "is_step_request", "is_step_action", "is_wait_condition",
    "build_observe", "build_act_semantic", "build_act_visual", "build_wait",
    "coze_browser_capabilities", "coze_browser_step_validate",
    "coze_browser_step_build", "coze_browser_cli_status",
]
