"""隔离后端自动选择: bwrap-hardened(内核强制) → docker → seatbelt → jobobject → local。

与旧版的区别: 旧版 ``_bwrap_available()`` 只跑 ``bwrap --ro-bind / / true``,
一个空壳 bwrap 也会被列为 "landlock 强后端", 上层从而相信隔离已生效。
现在强后端的选择依据是一次**真实内核自检**: 起沙箱, 逐层验证
namespace / seccomp / caps / no_new_privs / 只读根 / rlimits / 网络禁断
是否真的被内核强制 (见 core/os_guard.py 与 core/sandbox_provider.py)。

强度降序: 内核强制多重沙箱 > 容器 > macOS Seatbelt > Windows Job Object > 裸跑。
全部缺失时仍有 local 兜底, 但由 HardIsolationFilter 的 enforce_required 决定是否
fail-closed 拒绝 —— 绝不把兜底伪装成强后端。
"""
from __future__ import annotations

import logging
import shutil
import subprocess
import sys
from typing import Callable, Dict, List, Optional, Tuple

log = logging.getLogger(__name__)


def _sh_ok(args: list[str], timeout: float = 5.0) -> bool:
    try:
        proc = subprocess.run(args, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=timeout)
        return proc.returncode == 0
    except Exception as exc:  # pragma: no cover
        log.debug("沙箱后端探测/执行异常(设计内降级): %s", exc)
        return False


def _hardened_available() -> bool:
    """真实内核强制自检 (不可用即不列为强后端)。"""
    if not sys.platform.startswith("linux"):
        return False
    try:
        from ..core.sandbox_provider import HardenedBwrapSandbox
        hc = HardenedBwrapSandbox().healthcheck()
        if not hc.get("available"):
            log.warning("内核强制后端自检未通过: %s", hc.get("detail"))
        return bool(hc.get("available"))
    except Exception as exc:  # noqa: BLE001
        log.debug("内核强制后端探测异常: %s", exc)
        return False


def _microvm_available() -> bool:
    """可选 MicroVM 档位: 只认真实能力探测, 拿不到证据即不可用。"""
    try:
        from ..core.microvm_probe import microvm_available
        return bool(microvm_available())
    except Exception as exc:  # noqa: BLE001
        log.debug("MicroVM 档位探测异常: %s", exc)
        return False


def _docker_available() -> bool:
    return _sh_ok(["docker", "info"])


def _bwrap_available() -> bool:
    """旧名 landlock 的兼容探针: 不再单独宣称可用, 统一并入硬化后端自检。"""
    return False


def _seatbelt_available() -> bool:
    if sys.platform != "darwin":
        return False
    try:
        from ..core.sandbox_provider import SeatbeltSandbox
        return bool(SeatbeltSandbox().healthcheck().get("available"))
    except Exception:  # noqa: BLE001
        return shutil.which("sandbox-exec") is not None


def _jobobject_available() -> bool:
    """E3: 真实能力探测 —— 旧实现只判断 ``sys.platform == "win32"``,
    于是"Windows 上就一定宣称可用", 实际 CreateJobObjectW / 配额设置可能失败
    (权限受限、策略禁用、远程会话)。探测失败时不能把 jobobject 列为强后端。
    """
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        job = k32.CreateJobObjectW(None, None)
        if not job:
            return False
        try:
            class _JOBOBJECT_BASIC_ACCOUNTING_INFORMATION(ctypes.Structure):
                _fields_ = [("TotalUserTime", ctypes.c_longlong),
                            ("TotalKernelTime", ctypes.c_longlong),
                            ("ThisPeriodTotalUserTime", ctypes.c_longlong),
                            ("ThisPeriodTotalKernelTime", ctypes.c_longlong),
                            ("TotalPageFaultCount", ctypes.c_ulong),
                            ("TotalProcesses", ctypes.c_ulong),
                            ("ActiveProcesses", ctypes.c_ulong),
                            ("TotalTerminatedProcesses", ctypes.c_ulong)]
            info = _JOBOBJECT_BASIC_ACCOUNTING_INFORMATION()
            ok = k32.QueryInformationJobObject(
                job, 1, ctypes.byref(info), ctypes.sizeof(info), None)
            return bool(ok)
        finally:
            k32.CloseHandle(job)
    except Exception as exc:  # noqa: BLE001
        log.debug("沙箱后端探测/执行异常(设计内降级): %s", exc)
        return False


def _token_acl_available() -> bool:
    """受限令牌后端无可核验强制保证, 不再列为可用 (旧实现只看是否管理员)。"""
    return False


def _nanogate_available() -> bool:
    """官方可选插件 tuan-nanogate: 只认插件 doctor() 的真实能力自检。

    插件未安装 / lsm=bpf 缺失 / pinned links 不全 / 构建产物缺失, 一律不可用。
    绝不因为 "pip 装上了" 就宣称强后端可用 —— 与 _hardened_available 同口径。
    """
    try:
        import tuan_nanogate  # noqa: WPS433  (optional, discovered at runtime)
        return bool(tuan_nanogate.doctor().get("available"))
    except Exception as exc:  # noqa: BLE001
        log.debug("NANOGATE 可选插件探测异常 (设计内不可用): %s", exc)
        return False


# 强度降序
_BACKENDS: list[tuple[str, Callable[[], bool]]] = [
    ("microvm", _microvm_available),        # 可选最强档; 本机无能力则如实不可用
    ("bwrap-hardened", _hardened_available),
    ("docker", _docker_available),
    ("landlock", _bwrap_available),      # 历史别名, 保留在探测列表里如实标注不可用
    ("seatbelt", _seatbelt_available),
    ("token-acl", _token_acl_available),
    ("jobobject", _jobobject_available),
]

# 可选插件后端: 仅在调用方显式指定时参与选择, 不进入 auto 强度降序,
# 因此安装插件不会改变任何现有用户的默认隔离层级 ("可选" 的准确语义)。
_OPTIONAL_BACKENDS: list[tuple[str, Callable[[], bool]]] = [
    ("nanogate", _nanogate_available),
]

_ALIASES: dict[str, str] = {"landlock": "bwrap-hardened"}

# 探测结果缓存 (进程级): 后端可用性是 OS 属性, 进程内不变。
_PROBE_CACHE: dict[str, bool] = {}
_DETECTED: Optional[list[dict[str, object]]] = None


def detect_backends() -> list[dict[str, object]]:
    global _DETECTED
    if _DETECTED is not None:
        return list(_DETECTED)
    out: list[dict[str, object]] = []
    for name, probe in (*_BACKENDS, *_OPTIONAL_BACKENDS):
        ok = _probe_cached(name, probe)
        out.append({"name": name, "available": ok,
                    "detail": _probe_detail(name, ok)})
    out.append({"name": "local", "available": True, "detail": "本地执行(无 OS 级隔离, 兜底)"})
    _DETECTED = out
    return list(_DETECTED)


def _probe_cached(name: str, probe: Callable[[], bool]) -> bool:
    if name in _PROBE_CACHE:
        return _PROBE_CACHE[name]
    try:
        ok = bool(probe())
    except Exception as exc:  # pragma: no cover
        log.debug("安全路径 fallback 降级: %s", exc)
        ok = False
    _PROBE_CACHE[name] = ok
    return ok


def _probe_detail(name: str, ok: bool) -> str:
    hint = {
        "microvm": "可选 MicroVM 档位 (KVM + VMM 真实探测, 未通过不宣称可用)",
        "bwrap-hardened": "Linux 内核强制多重沙箱 (namespaces/seccomp-bpf/landlock/caps/rlimits)",
        "docker": "Docker 容器",
        "landlock": "旧名, 已并入 bwrap-hardened (不再单独宣称可用)",
        "seatbelt": "macOS sandbox-exec (deny-default)",
        "token-acl": "Windows 受限令牌 (无可核验强制, 不宣称可用)",
        "jobobject": "Windows Job Object(资源/进程隔离)",
        "nanogate": "官方可选插件 tuan-nanogate (BPF LSM + seccomp + 代理 + 审计环; "
                    "需 doctor() 全项自检通过)",
    }.get(name, "")
    base = f"{hint} {'可用' if ok else '不可用'}"
    if name == "microvm":
        try:
            from ..core.microvm_probe import probe_microvm
            p = probe_microvm(run_healthcheck=False)
            base += (f" (kvm={'有' if p['kvm_present'] else '无'}, "
                     f"vmm={p['vmm'] or '无'}, {p['reason']})")
        except Exception as exc:  # noqa: BLE001
            base += f" (探测异常: {type(exc).__name__})"
    return base


def pick_backend(prefer: str = "auto") -> tuple[str, bool]:
    """选择要用的后端, 返回 (name, available)。

    - 'local' → 强制 local (总有兜底).
    - 具体名 (含旧名 landlock) → 该后端真实自检通过则用; 否则 (name, False), 不回落.
    - 'auto' → 按强度降序返回首个自检通过的; local 永远兜底.
    """
    if prefer == "local":
        return "local", True

    if prefer and prefer != "auto":
        canonical = _ALIASES.get(prefer, prefer)
        probe = dict((*_BACKENDS, *_OPTIONAL_BACKENDS)).get(canonical)
        if probe is not None and _probe_cached(canonical, probe):
            # 返回调用方指定的名字, 便于 manager / provider 按原名路由
            return prefer, True
        log.warning("指定的沙箱后端 %r 自检不可用; 不回落, 交由上层 fail-closed 裁决", prefer)
        return prefer, False

    for name, probe in _BACKENDS:
        if _probe_cached(name, probe):
            return name, True
    return "local", True
