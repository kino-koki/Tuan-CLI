"""深度融入 - Coze sandbox-exec 沙箱策略引擎 (Python 重写)。

能力参考: H:\\Coze\\versions\\1.1.46\\resources\\app.asar -> main/main.js
  (../../packages/sandbox-exec/src/protocol/*.ts 与 sandboxing/hardcoded-deny.ts)。

Coze 的 sandbox-exec 包定义了一套结构化沙箱策略协议 (zod schema) 与硬编码
拒绝路径守卫。本模块把该策略模型与守卫逻辑纯 Python 重写, 供 Agent 做
「策略校验 / 命令分类 / 拒绝路径重叠检测」——不依赖 Coze 运行时。

能力面 (从协议提取):
  - filesystem 策略: mode = readOnly | workspaceWrite | dangerFullAccess,
    writableRoots[{path, readOnlySubpaths[]}], readableRoots[], unreadableRoots?,
    unreadableGlobs?, includePlatformDefaults?
  - network 策略: mode = restricted | open, allowedHosts?, proxy{port,httpPort,socksPort}?,
    strict?, allowLocalBinding?, allowUnixSockets?, dangerouslyAllowAllUnixSockets?
  - process 策略: allowExec?, deniedExecutables?
  - 沙箱后端类型: macosSeatbelt | linuxBubblewrap | windowsRestrictedToken |
    windowsElevated | none
  - user command: {argv[], env?, cwd?}
  - HARDCODED_DENY_PATHS (绝不可写): .git / .ssh / .codex / .gnupg /
    .aws/credentials / .config/gcloud / .kube/config
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any, Callable, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

log = logging.getLogger(__name__)

# ---- 协议枚举 (对齐 sandbox-exec/src/protocol/*.ts) ----
_FS_MODES = ("readOnly", "workspaceWrite", "dangerFullAccess")
_NET_MODES = ("restricted", "open")
_SANDBOX_TYPES = ("macosSeatbelt", "linuxBubblewrap",
                  "windowsRestrictedToken", "windowsElevated", "none")

# ---- 硬编码拒绝路径 (sandboxing/hardcoded-deny.ts) ----
# 相对用户主目录或 cwd 解析, 沙箱进程绝不可写。
_HARDCODED_DENY_PATHS = (
    ".git", ".ssh", ".codex", ".gnupg",
    ".aws/credentials", ".config/gcloud", ".kube/config",
)

# 各后端平台支持度 (platforms.py 探测出的能力目录)。
_SANDBOX_BACKENDS: dict[str, dict[str, Any]] = {
    "macosSeatbelt": {
        "platform": "darwin",
        "binary": "/usr/bin/sandbox-exec",
        "profile": "SBPL (Seatbelt profile)",
        "description": "macOS Seatbelt sandbox-exec 后端",
    },
    "linuxBubblewrap": {
        "platform": "linux",
        "binary": "bwrap",
        "profile": "Bubblewrap namespace + seccomp",
        "description": "Linux Bubblewrap 命名空间后端",
    },
    "windowsRestrictedToken": {
        "platform": "win32",
        "binary": "None (用户态 restricted token)",
        "profile": "Restricted token + Job Object + ACL 编辑",
        "description": "Windows 受限令牌 + 作业对象后端",
    },
    "windowsElevated": {
        "platform": "win32",
        "binary": "None (提权 logon-user)",
        "profile": "提权子进程 + netsh 防火墙",
        "description": "Windows 提权后端 (elevated logon-user)",
    },
    "none": {
        "platform": "any",
        "binary": "None",
        "profile": "无隔离",
        "description": "关闭沙箱 (仅静态策略)",
    },
}


# ---------------------------------------------------------------- 纯逻辑

def _is_non_empty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def validate_sandbox_policy(policy: Any) -> tuple[bool, list[str]]:
    """校验一份 sandbox-policy (参考 zod schema 语义)。

    返回 (ok, errors)。errors 为空表示结构合法; 非空给出逐条原因。
    """
    errors: list[str] = []
    if not isinstance(policy, dict):
        return False, ["policy 必须是对象"]
    for section in ("filesystem", "network"):
        if section not in policy:
            errors.append(f"缺少必需字段: {section}")
    if "filesystem" in policy and not isinstance(policy["filesystem"], dict):
        errors.append("filesystem 必须是对象")
    if "network" in policy and not isinstance(policy["network"], dict):
        errors.append("network 必须是对象")

    fs = policy.get("filesystem")
    if isinstance(fs, dict):
        mode = fs.get("mode")
        if mode not in _FS_MODES:
            errors.append(f"filesystem.mode 必须是 {'/'.join(_FS_MODES)} (得到 {mode!r})")
        roots = fs.get("writableRoots", [])
        if not isinstance(roots, list):
            errors.append("filesystem.writableRoots 必须是数组")
        else:
            for i, root in enumerate(roots):
                if not isinstance(root, dict) or not _is_non_empty_str(root.get("path")):
                    errors.append(f"filesystem.writableRoots[{i}] 缺少 path")
                elif "readOnlySubpaths" in root:
                    subs = root["readOnlySubpaths"]
                    if not isinstance(subs, list) or not all(_is_non_empty_str(s) for s in subs):
                        errors.append(f"filesystem.writableRoots[{i}].readOnlySubpaths 必须是字符串数组")
        for key in ("readableRoots", "unreadableRoots", "unreadableGlobs"):
            if key in fs and not isinstance(fs[key], list):
                errors.append(f"filesystem.{key} 必须是数组")
        if "includePlatformDefaults" in fs and not isinstance(fs["includePlatformDefaults"], bool):
            errors.append("filesystem.includePlatformDefaults 必须是布尔")

    net = policy.get("network")
    if isinstance(net, dict):
        mode = net.get("mode")
        if mode not in _NET_MODES:
            errors.append(f"network.mode 必须是 {'/'.join(_NET_MODES)} (得到 {mode!r})")
        if "allowedHosts" in net and not isinstance(net["allowedHosts"], list):
            errors.append("network.allowedHosts 必须是数组")
        if "proxy" in net and not isinstance(net["proxy"], dict):
            errors.append("network.proxy 必须是对象")

    proc = policy.get("process")
    if proc is not None:
        if not isinstance(proc, dict):
            errors.append("process 必须是对象或省略")
        else:
            if "allowExec" in proc and not isinstance(proc["allowExec"], bool):
                errors.append("process.allowExec 必须是布尔")
            if "deniedExecutables" in proc:
                de = proc["deniedExecutables"]
                if not isinstance(de, list) or not all(_is_non_empty_str(x) for x in de):
                    errors.append("process.deniedExecutables 必须是字符串数组")
    return len(errors) == 0, errors


def _resolve_anchors(deny_relative: str, home: str, cwd: str) -> list[str]:
    """把 deny 相对路径同时锚定到 home 与 cwd, 返回全部绝对变体。"""
    anchors = [os.path.normpath(os.path.join(home, deny_relative))]
    from_cwd = os.path.normpath(os.path.join(cwd, deny_relative))
    if from_cwd not in anchors:
        anchors.append(from_cwd)
    return anchors


def check_hardcoded_deny_overlap(
    writable_roots: list[Any], home: str, cwd: str
) -> list[str]:
    """检测 writableRoots 是否覆盖任一硬编码拒绝路径 (返回命中的 deny 列表)。"""
    overlaps: list[str] = []
    resolved_roots = [
        os.path.normpath(r["path"]) if isinstance(r, dict) and isinstance(r.get("path"), str) else str(r)
        for r in writable_roots
    ]
    for deny in _HARDCODED_DENY_PATHS:
        for abs_anchor in _resolve_anchors(deny, home, cwd):
            covered = any(
                abs_anchor == root or abs_anchor.startswith(root.rstrip("\\/") + os.sep)
                for root in resolved_roots
            )
            if covered:
                overlaps.append(deny)
                break
    return overlaps


def check_path_against_deny(paths: list[str], home: str, cwd: str) -> list[str]:
    """检测任意输入路径是否命中硬编码拒绝路径 (返回命中的 deny 列表)。"""
    hits: list[str] = []
    for deny in _HARDCODED_DENY_PATHS:
        anchors = _resolve_anchors(deny, home, cwd)
        for input_path in paths:
            resolved = os.path.normpath(os.path.abspath(input_path))
            if any(resolved == a or resolved.startswith(a.rstrip("\\/") + os.sep) for a in anchors):
                hits.append(deny)
                break
    return hits


def classify_user_command(
    command: dict[str, Any],
    policy: dict[str, Any],
    home: Optional[str] = None,
    cwd: Optional[str] = None,
) -> dict[str, Any]:
    """按沙箱策略分类一条 user command (参考 userCommandSchema 语义)。

    检查: argv 可执行白名单/黑名单、cwd 与 argv 路径的硬编码拒绝命中、
    以及 writableRoots 对 cwd 的覆盖。返回结构化分类结果。
    """
    home = home or os.path.expanduser("~")
    cwd = cwd or os.getcwd()
    argv = command.get("argv", []) if isinstance(command, dict) else []
    if not isinstance(argv, list) or not argv:
        return {"verdict": "invalid", "reasons": ["argv 必须是非空字符串数组"]}
    argv = [str(a) for a in argv]
    exec_path = argv[0]
    verdict = "allow"
    reasons: list[str] = []

    proc = policy.get("process") if isinstance(policy, dict) else None
    if isinstance(proc, dict):
        if proc.get("allowExec") is False:
            verdict = "block"
            reasons.append("process.allowExec=false 禁止一切执行")
        denied = proc.get("deniedExecutables", [])
        if isinstance(denied, list):
            norm_exec = exec_path.replace("\\", "/").lower()
            for d in denied:
                if isinstance(d, str):
                    norm_d = d.replace("\\", "/").lower()
                    if norm_exec == norm_d or norm_exec.endswith("/" + norm_d):
                        verdict = "block"
                        reasons.append(f"可执行文件被 deny: {d}")
                        break

    # 硬编码拒绝路径命中 (argv 与 cwd)。
    deny_hits = check_path_against_deny(argv + [cwd], home, cwd)
    if deny_hits:
        verdict = "block"
        reasons.append(f"命中硬编码拒绝路径: {', '.join(deny_hits)}")

    # writableRoots 覆盖 cwd 分析。
    fs = policy.get("filesystem") if isinstance(policy, dict) else None
    cwd_covered = False
    writable_roots: list[str] = []
    if isinstance(fs, dict):
        roots = fs.get("writableRoots", [])
        if isinstance(roots, list):
            for r in roots:
                if isinstance(r, dict) and isinstance(r.get("path"), str):
                    writable_roots.append(r["path"])
            norm_cwd = os.path.normpath(os.path.abspath(cwd))
            cwd_covered = any(
                norm_cwd == os.path.normpath(os.path.abspath(w))
                or norm_cwd.startswith(os.path.normpath(os.path.abspath(w)).rstrip("\\/") + os.sep)
                for w in writable_roots
            )

    return {
        "verdict": verdict,
        "reasons": reasons,
        "exec_path": exec_path,
        "argv": argv,
        "cwd": cwd,
        "cwd_writable": cwd_covered,
        "writable_roots": writable_roots,
        "deny_hits": deny_hits,
    }


# ---------------------------------------------------------------- 工具面

def coze_sandbox_policy_validate(ctx: ToolContext, policy: str = "{}") -> str:
    """校验一份 Coze sandbox-policy (参考 zod schema 语义): 返回 {valid, errors}。"""
    try:
        data = json.loads(policy)
    except (TypeError, json.JSONDecodeError) as exc:
        return json.dumps({"valid": False, "errors": [f"policy JSON 解析失败: {exc}"]},
                          ensure_ascii=False, indent=2)
    ok, errors = validate_sandbox_policy(data)
    return json.dumps({"valid": ok, "errors": errors}, ensure_ascii=False, indent=2)


def coze_sandbox_policy_analyze(
    ctx: ToolContext, policy: str = "{}",
    home: str = "", cwd: str = "",
) -> str:
    """分析 Coze sandbox-policy 的拒绝路径重叠与结构 (参考 hardcoded-deny)。"""
    try:
        data = json.loads(policy)
    except (TypeError, json.JSONDecodeError) as exc:
        return json.dumps({"error": f"policy JSON 解析失败: {exc}"}, ensure_ascii=False)
    home = home or os.path.expanduser("~")
    cwd = cwd or os.getcwd()
    fs = data.get("filesystem") if isinstance(data, dict) else None
    roots = fs.get("writableRoots", []) if isinstance(fs, dict) else []
    overlaps = check_hardcoded_deny_overlap(roots, home, cwd)
    return json.dumps({
        "valid": validate_sandbox_policy(data)[0],
        "deny_overlaps": overlaps,
        "deny_overlap_count": len(overlaps),
        "hardcoded_deny_paths": list(_HARDCODED_DENY_PATHS),
        "home": home,
        "cwd": cwd,
        "writable_roots": [
            r.get("path") if isinstance(r, dict) else r for r in roots
        ],
    }, ensure_ascii=False, indent=2)


def coze_sandbox_policy_catalog(ctx: ToolContext, verbose: bool = True) -> str:
    """Coze sandbox-exec 沙箱策略能力目录 (参考 protocol + 后端类型)。"""
    return json.dumps({
        "source": "H:\\Coze\\versions\\1.1.46\\resources\\app.asar (参考 packages/sandbox-exec)",
        "fs_modes": list(_FS_MODES),
        "net_modes": list(_NET_MODES),
        "sandbox_types": list(_SANDBOX_TYPES),
        "backends": _SANDBOX_BACKENDS,
        "hardcoded_deny_paths": list(_HARDCODED_DENY_PATHS),
        "policy_shape": {
            "filesystem": {
                "mode": "readOnly|workspaceWrite|dangerFullAccess",
                "writableRoots": [{"path": "str", "readOnlySubpaths": ["str"]}],
                "readableRoots": ["str"],
                "unreadableRoots": ["str?"],
                "unreadableGlobs": ["str?"],
                "includePlatformDefaults": "bool?",
            },
            "network": {
                "mode": "restricted|open",
                "allowedHosts": ["str?"],
                "proxy": {"port": "int?", "httpPort": "int?", "socksPort": "int?"},
                "strict": "bool?", "allowLocalBinding": "bool?",
                "allowUnixSockets": ["str?"],
                "dangerouslyAllowAllUnixSockets": "bool?",
            },
            "process": {"allowExec": "bool?", "deniedExecutables": ["str?"]},
        },
        "user_command_shape": {"argv": ["str"], "env": {"str": "str"}, "cwd": "str?"},
    }, ensure_ascii=False, indent=2 if verbose else None)


def coze_sandbox_classify(
    ctx: ToolContext, command: str = "{}",
    policy: str = "{}",
    home: str = "", cwd: str = "",
) -> str:
    """按 Coze 沙箱策略分类一条 user command (参考 userCommandSchema)。"""
    try:
        cmd = json.loads(command)
        pol = json.loads(policy)
    except (TypeError, json.JSONDecodeError) as exc:
        return json.dumps({"error": f"JSON 解析失败: {exc}"}, ensure_ascii=False)
    home = home or os.path.expanduser("~")
    cwd = cwd or os.getcwd()
    return json.dumps(classify_user_command(cmd, pol, home, cwd),
                      ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- 工具注册

# v70: 显式写出工具规格元组的真实形状, 让 handler 保持 Callable[..., str]
# 契约 (mypy 否则把混合签名的函数 join 成 "function" 而误报 26 项 arg-type)。
_TOOL_SPECS: list[tuple[str, Callable[..., str], str, dict[str, str]]] = [
    ("coze_sandbox_policy_validate", coze_sandbox_policy_validate,
     "Coze sandbox-policy 校验 (参考 zod schema): 校验 filesystem/network/process 策略结构。",
     {"policy": "sandbox-policy JSON 字符串 (默认 {})"}),
    ("coze_sandbox_policy_analyze", coze_sandbox_policy_analyze,
     "Coze sandbox-policy 分析 (参考 hardcoded-deny): 检测 writableRoots 与硬编码拒绝路径重叠。",
     {"policy": "sandbox-policy JSON", "home": "主目录 (默认 ~)", "cwd": "工作目录 (默认进程 cwd)"}),
    ("coze_sandbox_policy_catalog", coze_sandbox_policy_catalog,
     "Coze sandbox-exec 策略能力目录 (参考 protocol): 返回后端/枚举/拒绝路径目录。",
     {"verbose": "是否缩进美化输出 (默认 true)"}),
    ("coze_sandbox_classify", coze_sandbox_classify,
     "Coze 沙箱策略命令分类 (参考 userCommandSchema): 按策略对 user command 判定 allow/block。",
     {"command": "user command JSON {argv,env?,cwd?}", "policy": "sandbox-policy JSON",
      "home": "主目录 (默认 ~)", "cwd": "工作目录 (默认进程 cwd)"}),
]


class CozeSandboxPlugin(Plugin):
    """参考 Coze sandbox-exec 沙箱策略引擎 (Python 重写)。"""

    name = "deep_integration.coze_sandbox"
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
                handler=handler, group="coze_sandbox",
            ))


__all__ = [
    "CozeSandboxPlugin",
    "validate_sandbox_policy", "check_hardcoded_deny_overlap",
    "check_path_against_deny", "classify_user_command",
    "coze_sandbox_policy_validate", "coze_sandbox_policy_analyze",
    "coze_sandbox_policy_catalog", "coze_sandbox_classify",
]
