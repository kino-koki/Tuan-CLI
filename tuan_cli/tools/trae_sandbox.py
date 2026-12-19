"""深度融入 - Trae CN 原生沙箱执行器 (参考 modules/sandbox)。

能力参考: ``F:\\Trae CN\\resources\\app\\modules\\sandbox\\trae-sandbox.exe``
("A lightweight terminal sandbox executor", Rust CLI), 同族原生件:
``aiep_ipc.dll`` / ``aiep_sbox.dll`` / ``aiep_vm.dll`` / ``run_helper.exe`` /
``sbox_sdk.dll`` / ``vm_sdk.dll`` (AI 进程隔离 VM, FFI 实现 ``sandbox_impl.json``)。

CLI 面 (实测 --help):
  trae-sandbox environment-check  --storage-path <p> --config-name <n>
      检查沙箱环境配置。
  trae-sandbox install-dependency --storage-path <p> [--password <p>]
      安装沙箱依赖。
  trae-sandbox upsert-config --storage-path <p> --config-name <n> [--file-perm-inherit-user]
      [--file-perm-readonly] [--file-perm] [--password] [--check-and-recovery-env]
      [--directly-delete-path] [--process-whitelist]
      生成/更新沙箱配置并编译沙箱。
  trae-sandbox exec --storage-path <p> --config-name <n> --shell-path <s>
      --command-line <c> [--dry-run] [--sandbox-impl ffi]
      在沙箱内执行命令 (FFI 沙箱实现)。

工具: ``trae_sandbox_status`` / ``trae_sandbox_exec`` / ``trae_sandbox_config`` /
``trae_sandbox_install_dependency`` / ``trae_sandbox_cli``。
真实进程委派 (参数数组, 不经 shell), 沙箱内执行标记 dangerous。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

_DEFAULT_SANDBOX = Path(r"F:\Trae CN\resources\app\modules\sandbox\trae-sandbox.exe")
_MAX_OUTPUT = 6000
_DEFAULT_TIMEOUT = 120.0

_TRAE_SANDBOX_SURFACE = {
    "binary": "trae-sandbox.exe",
    "commands": {
        "environment-check": ["--storage-path", "--config-name"],
        "install-dependency": ["--storage-path", "--password"],
        "upsert-config": ["--storage-path", "--config-name", "--file-perm-inherit-user",
                           "--file-perm-readonly", "--file-perm", "--password",
                           "--check-and-recovery-env", "--directly-delete-path",
                           "--process-whitelist"],
        "exec": ["--storage-path", "--config-name", "--shell-path", "--command-line",
                 "--dry-run", "--sandbox-impl"],
    },
    "sandbox_impl_values": ["ffi"],
    "native_modules": ["aiep_ipc.dll", "aiep_sbox.dll", "aiep_vm.dll",
                       "sbox_sdk.dll", "vm_sdk.dll", "run_helper.exe"],
    "description": "AI 进程隔离 VM (aiep), FFI 沙箱执行器 (Rust)。",
}


def _sandbox_exe() -> Optional[Path]:
    env = os.environ.get("TUAN_TRAE_SANDBOX")
    if env:
        p = Path(env).expanduser()
        if p.exists():
            return p
    return _DEFAULT_SANDBOX if _DEFAULT_SANDBOX.exists() else None


def _run(args: list[str], timeout: float) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            args, capture_output=True, text=True, timeout=max(5, min(timeout, 600)),
            encoding="utf-8", errors="replace",
        )
    except subprocess.TimeoutExpired:
        return 124, f"[超时] 执行超过 {timeout}s"
    except OSError as exc:
        return 1, f"[错误] 无法启动沙箱执行器: {exc}"
    return proc.returncode, ((proc.stdout or "") + (proc.stderr or "")).strip()


def trae_sandbox_status(ctx: ToolContext) -> str:
    """Trae 原生沙箱执行器状态 (探测 trae-sandbox.exe + aiep 原生件)。"""
    exe = _sandbox_exe()
    module_dir = exe.parent if exe else _DEFAULT_SANDBOX.parent
    natives = [m for m in _TRAE_SANDBOX_SURFACE["native_modules"]
               if (module_dir / m).exists() or (module_dir / "x64" / "unified" / "x64" / m).exists()]
    return json.dumps({
        "available": bool(exe),
        "executable": str(exe) if exe else None,
        "native_modules": natives,
        "sandbox_impl": _TRAE_SANDBOX_SURFACE["sandbox_impl_values"],
    }, ensure_ascii=False)


def trae_sandbox_exec(ctx: ToolContext, command_line: str = "", shell_path: str = "",
                      storage_path: str = "", config_name: str = "trae-sandbox",
                      dry_run: bool = True, sandbox_impl: str = "ffi",
                      timeout: float = 120.0) -> str:
    """在 Trae 原生沙箱 (aiep/FFI) 内执行命令 (真实进程委派)。

    command_line: 要执行的命令行; shell_path: 沙箱内 shell (如 powershell / /bin/bash);
    storage_path: 沙箱配置文件目录; config_name: 配置名; dry_run: 只记录不执行 (默认 true)。
    """
    # 参数校验优先于二进制探测: 先反馈输入问题, 而非用「二进制未检测到」掩盖。
    if not command_line:
        return "[错误] 请提供 command_line。"
    exe = _sandbox_exe()
    if not exe:
        return "[不可用] 未检测到 trae-sandbox.exe (设置 TUAN_TRAE_SANDBOX)。"
    args = [str(exe), "exec", "--storage-path", storage_path or str(exe.parent),
            "--config-name", config_name,
            "--shell-path", shell_path or r"C:\Windows\System32\cmd.exe",
            "--command-line", command_line]
    if dry_run:
        args.append("--dry-run")
    if sandbox_impl:
        args += ["--sandbox-impl", sandbox_impl]
    code, out = _run(args, timeout=timeout)
    return out[:_MAX_OUTPUT] or (f"[退出码 {code}]" if code else "")


def trae_sandbox_config(ctx: ToolContext, storage_path: str = "",
                        config_name: str = "trae-sandbox", file_perm: str = "",
                        file_perm_inherit_user: str = "", file_perm_readonly: str = "",
                        check_and_recovery: bool = False, timeout: float = 120.0) -> str:
    """生成/更新 Trae 原生沙箱配置并编译 (upsert-config)。"""
    exe = _sandbox_exe()
    if not exe:
        return "[不可用] 未检测到 trae-sandbox.exe (设置 TUAN_TRAE_SANDBOX)。"
    args = [str(exe), "upsert-config", "--storage-path", storage_path or str(exe.parent),
            "--config-name", config_name]
    if file_perm:
        args += ["--file-perm", file_perm]
    if file_perm_inherit_user:
        args += ["--file-perm-inherit-user", file_perm_inherit_user]
    if file_perm_readonly:
        args += ["--file-perm-readonly", file_perm_readonly]
    if check_and_recovery:
        args.append("--check-and-recovery-env")
    code, out = _run(args, timeout=timeout)
    return out[:_MAX_OUTPUT] or (f"[退出码 {code}]" if code else "")


def trae_sandbox_install_dependency(ctx: ToolContext, storage_path: str = "",
                                   timeout: float = 120.0) -> str:
    """安装 Trae 原生沙箱依赖 (install-dependency)。"""
    exe = _sandbox_exe()
    if not exe:
        return "[不可用] 未检测到 trae-sandbox.exe (设置 TUAN_TRAE_SANDBOX)。"
    args = [str(exe), "install-dependency",
            "--storage-path", storage_path or str(exe.parent)]
    code, out = _run(args, timeout=timeout)
    return out[:_MAX_OUTPUT] or (f"[退出码 {code}]" if code else "")


def trae_sandbox_environment_check(ctx: ToolContext, storage_path: str = "",
                                  config_name: str = "trae-sandbox",
                                  timeout: float = 120.0) -> str:
    """检查 Trae 原生沙箱环境配置 (environment-check)。"""
    exe = _sandbox_exe()
    if not exe:
        return "[不可用] 未检测到 trae-sandbox.exe (设置 TUAN_TRAE_SANDBOX)。"
    args = [str(exe), "environment-check",
            "--storage-path", storage_path or str(exe.parent),
            "--config-name", config_name]
    code, out = _run(args, timeout=timeout)
    return out[:_MAX_OUTPUT] or (f"[退出码 {code}]" if code else "")


def trae_sandbox_cli(ctx: ToolContext) -> str:
    """Trae 原生沙箱执行器 CLI 面目录 (参考 --help)。"""
    return json.dumps(_TRAE_SANDBOX_SURFACE, ensure_ascii=False, indent=2)


_TOOL_SPECS = [
    ("trae_sandbox_status", trae_sandbox_status,
     "Trae 原生沙箱执行器状态 (参考 trae-sandbox.exe + aiep 原生件探测)。", {}),
    ("trae_sandbox_exec", trae_sandbox_exec,
     "在 Trae 原生沙箱 (aiep/FFI) 内执行命令 (真实进程委派, 默认 dry-run)。",
     {"command_line": "要执行的命令行", "shell_path": "沙箱内 shell 路径",
      "storage_path": "沙箱配置目录", "config_name": "配置名 (默认 trae-sandbox)",
      "dry_run": "是否 dry-run 只记录不执行 (默认 true)",
      "sandbox_impl": "沙箱实现 (ffi)", "timeout": "超时秒数 (默认 120)"}),
    ("trae_sandbox_config", trae_sandbox_config,
     "生成/更新 Trae 原生沙箱配置并编译 (upsert-config)。",
     {"storage_path": "配置目录", "config_name": "配置名",
      "file_perm": "沙箱内文件或只读权限路径", "file_perm_inherit_user": "继承用户权限路径",
      "file_perm_readonly": "只读路径", "check_and_recovery": "是否 --check-and-recovery-env"}),
    ("trae_sandbox_install_dependency", trae_sandbox_install_dependency,
     "安装 Trae 原生沙箱依赖 (install-dependency)。",
     {"storage_path": "配置目录", "timeout": "超时秒数"}),
    ("trae_sandbox_environment_check", trae_sandbox_environment_check,
     "检查 Trae 原生沙箱环境配置 (environment-check)。",
     {"storage_path": "配置目录", "config_name": "配置名", "timeout": "超时秒数"}),
    ("trae_sandbox_cli", trae_sandbox_cli,
     "Trae 原生沙箱执行器 CLI 面目录 (参考 --help)。", {}),
]


class TraeSandboxPlugin(Plugin):
    """参考 Trae CN 原生沙箱执行器 (trae-sandbox.exe, aiep/FFI 进程隔离)。"""

    name = "deep_integration.trae_sandbox"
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
                handler=handler, group="trae_sandbox",
                dangerous=(tool_name in ("trae_sandbox_exec",
                                         "trae_sandbox_install_dependency")),
            ))


__all__ = [
    "TraeSandboxPlugin",
    "trae_sandbox_status", "trae_sandbox_exec", "trae_sandbox_config",
    "trae_sandbox_install_dependency", "trae_sandbox_environment_check",
    "trae_sandbox_cli",
]
