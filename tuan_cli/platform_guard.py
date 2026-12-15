"""全平台 OS 级强制能力探测与配置生成 (零编译、纯 stdlib + ctypes)。

为什么不编译 Rust / C sidecar
----------------------------
用户明确要求"越简单越好, 太繁琐的安装会劝退开箱即用的人"。三个平台的
强制机制都能**用系统自带能力 + Python 编排**达到, 不需要分发二进制:

=========  ==========================================================
平台       机制 (全部零编译)
=========  ==========================================================
Windows    受限 token (CreateRestrictedToken) / AppContainer / Job Object
           + NTFS ACL (icacls, 需一次 UAC 授权)
Linux      bwrap 挂载命名空间 + seccomp-bpf + Landlock LSM (内核原语)
macOS      sandbox-exec (Seatbelt) 文本 profile + 系统自带沙箱守护
=========  ==========================================================

Python 通过 ``ctypes`` 直接调 libc / kernel32 的自检原语 (如 Landlock ABI
探测), 通过文本 profile 描述 macOS 边界, 通过生成 PowerShell 脚本描述
Windows ACL —— **没有需要编译/签名/安装运行时的一层**。这也避开了用
C/C++ 写安全边界代码时内存安全漏洞反噬边界的风险。

如实边界 (决定 doctor 的 enforced 字段)
-------------------------------------
- 这里报的是**能力可用性**, 不是"已经拦住了"。真正拦得住要由
  ``sandbox/`` 的融合执行层把子进程放进对应机制里 (已有实现)。
- Windows ACL 需要一次 UAC 授权; 未授权时生成脚本但不执行, 明确写
  ``pending_user_action``, 不冒充已生效。
- 非 x86_64 Linux 的 Landlock syscall 号不做错配推断 (前几轮抓过
  aarch64 用 x86 编号表静默放行的问题), 一律标"未验证"。
- 以管理员/root 运行会削弱大半机制, 这是前提不是缺陷, 会在姿态里写明。
"""
from __future__ import annotations

import ctypes
import ctypes.util
import logging
import os
import platform
import shutil
import sys
from pathlib import Path
from typing import Any, Optional

log = logging.getLogger(__name__)

# Landlock: LANDLOCK_CREATE_RULESET_VERSION = (1 << 0)
_LANDLOCK_CREATE_RULESET_VERSION = 1
_SYSCALL_NR = {"x86_64": 322, "amd64": 322}   # 其它架构明确不猜
_LINUX_MECHANISMS = ("bwrap", "seccomp", "landlock", "user_namespaces")


def _which(name: str) -> Optional[str]:
    try:
        return shutil.which(name)
    except (OSError, ValueError):
        return None


def current_platform() -> str:
    if os.name == "nt" or sys.platform.startswith("win"):
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    if sys.platform.startswith("linux"):
        return "linux"
    return sys.platform or "unknown"


def _linux_landlock_abi() -> tuple[int, str]:
    """用 ctypes 调 landlock_create_ruleset 取 ABI; 错配架构一律不猜。"""
    machine = platform.machine().lower()
    nr = _SYSCALL_NR.get(machine)
    if nr is None:
        return 0, f"架构 {machine} 无已验证的 syscall 编号表, 不猜测"
    try:
        libc = ctypes.CDLL(ctypes.util.find_library("c") or "libc.so.6", use_errno=True)
        libc.syscall.restype = ctypes.c_long
        # syscall(long number, ...) —— 通过 argtypes 只固定第一个参数
        libc.syscall.argtypes = [ctypes.c_long]
        rc = libc.syscall(ctypes.c_long(nr), ctypes.c_void_p(None),
                          ctypes.c_size_t(0),
                          ctypes.c_uint(_LANDLOCK_CREATE_RULESET_VERSION))
        if rc < 0:
            err = ctypes.get_errno()
            return 0, f"内核未启用 Landlock (errno={err}, ENOSYS=未编译)"
        return int(rc), f"ABI v{rc} (x86_64 编号 {nr})"
    except (OSError, AttributeError, ValueError) as exc:
        return 0, f"Landlock 探测不可用: {type(exc).__name__}"


def _linux_seccomp() -> tuple[bool, str]:
    try:
        text = Path("/proc/self/status").read_text(encoding="utf-8")
        for line in text.splitlines():
            if line.startswith("Seccomp:"):
                return True, f"Seccomp 字段 = {line.split(':', 1)[1].strip()}"
        return False, "/proc/self/status 无 Seccomp 字段"
    except OSError as exc:
        return False, f"/proc 不可读: {type(exc).__name__}"


def _linux_userns() -> tuple[bool, str]:
    p = Path("/proc/sys/user/max_user_namespaces")
    try:
        n = int(p.read_text(encoding="utf-8").strip())
        return n > 0, f"max_user_namespaces={n}"
    except (OSError, ValueError):
        return False, "user namespace 上限不可读"


def _windows_api() -> list[dict[str, Any]]:
    """ctypes 自检 kernel32 上的隔离 API 可用性 (不调用, 只看符号存在)。"""
    out: list[dict[str, Any]] = []
    if current_platform() != "windows":
        return out
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
        for name, desc in (
            ("CreateRestrictedToken", "受限 token (禁管理员特权/ SID 拒绝)"),
            ("CreateAppContainerProfile", "AppContainer 文件系统/网络 capability"),
            ("CreateJobObjectW", "Job Object 进程约束"),
            ("IsProcessInJob", "Job Object 自检"),
        ):
            out.append({"name": name, "available": hasattr(k32, name),
                        "note": desc, "enforced": False})
    except (OSError, AttributeError) as exc:
        out.append({"name": "kernel32", "available": False,
                    "note": f"不可加载: {type(exc).__name__}", "enforced": False})
    icacls = _which("icacls")
    out.append({"name": "icacls/ACL", "available": icacls is not None,
                "note": "NTFS ACL (需一次 UAC 授权, 授权后内核强制)",
                "enforced": False})
    return out


def detect() -> dict[str, Any]:
    """探测当前平台的 OS 级强制能力。纯只读, 不创建目录、不申请权限。"""
    plat = current_platform()
    mech: list[dict[str, Any]] = []
    notes: list[str] = []

    if plat == "linux":
        bw = _which("bwrap")
        mech.append({"name": "bwrap", "available": bw is not None,
                     "note": bw or "未安装", "enforced": bw is not None})
        sc, scn = _linux_seccomp()
        mech.append({"name": "seccomp", "available": sc, "note": scn,
                     "enforced": sc})
        abi, abin = _linux_landlock_abi()
        mech.append({"name": "landlock", "available": abi > 0, "note": abin,
                     "enforced": abi > 0, "abi": abi})
        un, unn = _linux_userns()
        mech.append({"name": "user_namespaces", "available": un, "note": unn,
                     "enforced": un})
        if abi == 0:
            notes.append("Landlock 不可用: 内核未编译 CONFIG_SECURITY_LANDLOCK "
                         "或架构未验证; 由 bwrap 挂载层 + seccomp 等价承担")
    elif plat == "macos":
        se = _which("sandbox-exec")
        mech.append({"name": "sandbox-exec", "available": se is not None,
                     "note": se or "未找到", "enforced": se is not None})
        codesign = _which("codesign")
        mech.append({"name": "codesign", "available": codesign is not None,
                     "note": codesign or "未找到", "enforced": False})
    elif plat == "windows":
        mech = _windows_api()
        if not any(m["available"] for m in mech if m["name"].startswith("Create")):
            notes.append("未检测到可用的隔离 API (老版本 Windows?)")
    else:
        notes.append(f"平台 {plat} 无已实现的 OS 强制机制, 仅 Python 闸门")

    available = [m["name"] for m in mech if m["available"]]
    # enforced 只认**内核/平台级**机制, 不把 ctypes 符号存在算作生效
    kernel = [m["name"] for m in mech if m.get("enforced")]
    is_admin = False
    try:
        if plat == "windows":
            import ctypes as _c
            is_admin = bool(_c.windll.shell32.IsUserAnAdmin())  # type: ignore[attr-defined]
        else:
            is_admin = os.geteuid() == 0  # type: ignore[attr-defined]
    except (AttributeError, OSError):
        pass
    if is_admin:
        notes.append("以管理员/root 运行: OS 强制会被削弱, 建议普通用户 + 隔离运行")
    return {
        "platform": plat,
        "machine": platform.machine(),
        "mechanisms": mech,
        "available": available,
        "kernel_mechanisms": kernel,
        "enforced": bool(kernel) and not is_admin,
        "is_admin": is_admin,
        "notes": notes,
    }


# ------------------------------------------------------------------ 配置生成
def seatbelt_profile(allowed: list[str], *, allow_network: bool = False) -> str:
    """生成 macOS Seatbelt 文本 profile (系统自带机制, 零编译)。"""
    lines = [
        "(version 1)",
        "(deny default)",
        "(allow process*)",
        "(allow sysctl-read)",
        "(allow mach-lookup)",
        "(allow file-read* (literal \"/dev/null\"))",
    ]
    for p in allowed:
        safe = str(p).replace('"', '\\"')
        lines.append(f'(allow file-read* file-write* (subpath "{safe}"))')
    if allow_network:
        lines.append("(allow network*)")
    else:
        lines.append("(deny network*)")
        lines.append("(allow network* (local ip \"localhost:*\"))")
        lines.append("(allow network* (remote ip \"localhost:*\"))")
    return "\n".join(lines) + "\n"


def windows_acl_script(downloads: str, workspace: str,
                       *, account: str = "") -> str:
    """生成一次性 UAC 授权脚本文本 (只生成, 不自动执行)。"""
    acct = account or "%USERNAME%"
    return "\n".join([
        "# tuan 安全姿态: 一次性初始化 NTFS ACL (需以管理员身份运行一次)",
        "# 作用: C 盘用户目录对 tuan 运行账户拒读; D 盘专用目录授完全控制",
        '# 由 `tuan security-setup` 生成; 可先通读再执行, 不静默改权限。',
        "$ErrorActionPreference = 'Stop'",
        f'$acct = "{acct}"',
        f'$dl = "{downloads}"',
        f'$ws = "{workspace}"',
        "New-Item -ItemType Directory -Force -Path $dl,$ws | Out-Null",
        "icacls $dl /grant \"${acct}:(OI)(CI)F\" /inheritance:r",
        "icacls $ws /grant \"${acct}:(OI)(CI)F\" /inheritance:r",
        "# 仅对已知用户隐私目录加拒读 (不整盘拒绝, 避免破坏系统)",
        "$priv = @('Desktop','Documents','Downloads','Pictures','.ssh','.aws','.config')",
        "foreach ($d in $priv) {",
        "  $p = Join-Path $env:USERPROFILE $d",
        "  if (Test-Path $p) { icacls $p /deny \"${acct}:(OI)(CI)RX\" }",
        "}",
        'Write-Host "tuan ACL 初始化完成"',
        "",
    ])


def ensure_generated_config(home: Optional[Path] = None) -> dict[str, Any]:
    """把平台原生配置文本落到 ``<home>/sandbox/`` (幂等, 不申请权限)。

    Windows 只写脚本不执行; 执行需用户显式跑一次 (向导里会问)。
    """
    from . import storage_paths
    base = (Path(home) if home else storage_paths._fallback_root()) / "sandbox"
    out: dict[str, Any] = {"dir": str(base), "written": [], "errors": [],
                           "pending_user_action": []}
    d = detect()
    try:
        base.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        out["errors"].append(f"sandbox 目录不可建: {type(exc).__name__}")
        return out
    try:
        if d["platform"] == "macos":
            p = base / "tuan.sb"
            p.write_text(seatbelt_profile(
                [str(storage_paths.downloads_dir()), str(storage_paths.workspace_dir())]),
                encoding="utf-8")
            out["written"].append(str(p))
        elif d["platform"] == "windows":
            p = base / "tuan-acl-init.ps1"
            p.write_text(windows_acl_script(
                str(storage_paths.downloads_dir()), str(storage_paths.workspace_dir())),
                encoding="utf-8")
            out["written"].append(str(p))
            out["pending_user_action"].append(
                f"以管理员运行一次: powershell -ExecutionPolicy Bypass -File {p}")
        elif d["platform"] == "linux":
            p = base / "runtime.json"
            import json
            p.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n",
                         encoding="utf-8")
            out["written"].append(str(p))
    except OSError as exc:
        out["errors"].append(f"配置生成失败: {type(exc).__name__}")
    return out


def posture_lines() -> list[str]:
    """doctor --compact 的纯文本姿态行 (无 ANSI)。"""
    d = detect()
    lines = [
        "os enforcement: " + (f"{d['platform']}/{d['machine']} | "
                              f"kernel=[{','.join(d['kernel_mechanisms']) or 'none'}] | "
                              f"enforced={'true' if d['enforced'] else 'false'}"),
    ]
    missing = [m["name"] for m in d["mechanisms"] if not m["available"]]
    if missing:
        lines.append("os layers unavailable: " + ", ".join(missing)
                     + " (如实标注, 不冒充已生效)")
    for n in d["notes"]:
        lines.append("os note: " + n)
    return lines


def capability_summary() -> str:
    """给首次启动向导的一行能力摘要。"""
    d = detect()
    avail = ", ".join(d["available"]) or "未检测到"
    return (f"{d['platform']} / {d['machine']}: 可用 [{avail}]; "
            f"内核级强制 {'可用' if d['enforced'] else '不可用'}")


__all__ = ["current_platform", "detect", "seatbelt_profile",
           "windows_acl_script", "ensure_generated_config", "posture_lines",
           "capability_summary"]
