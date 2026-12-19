"""可选 MicroVM 档位的能力探测 (强度高于 bwrap-hardened 的候选后端)。

诚实口径: **能力探测 ≠ 已实现隔离**。本模块只回答"本机是否具备运行
MicroVM 后端的先决条件", 并在能力齐备时尝试一次真实 VMM 自检; 任何一环
拿不到证据都是 ``available=False`` 且带可读 reason, 绝不因目录里有
``/dev/kvm`` 或 PATH 里有某个二进制就宣称后端可用。

强度排序上 MicroVM 排在 bwrap-hardened 之前, 但 ``auto`` 只会跳过
``available=False`` 的档位, 不会把"探测过"当成"跑过了"。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from typing import Any

# 候选 VMM: (名字, 可执行文件名, 版本探测参数)
_VMMS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("firecracker", "firecracker", ("--version",)),
    ("cloud-hypervisor", "cloud-hypervisor", ("--version",)),
    ("qemu-kvm", "qemu-system-x86_64", ("--version",)),
)


def probe_microvm(*, run_healthcheck: bool = True) -> dict[str, Any]:
    """真实探测本机 MicroVM 先决条件, 返回结构化结论 (不抛异常)。

    检查链: Linux 平台 → /dev/kvm 存在且可读写 → 候选 VMM 可执行 →
    VMM 版本探测成功 → (可选) 一次真实 VMM 启动自检。
    任一环失败立即返回, reason 写明卡在哪, 不做"换台机器就好了"的假设。
    """
    out: dict[str, Any] = {
        "available": False, "backend": "microvm",
        "platform": sys.platform, "kvm_node": "/dev/kvm",
        "kvm_present": False, "kvm_rw": False,
        "vmm": "", "vmm_path": "", "vmm_version": "",
        "healthcheck": "未执行", "reason": "",
    }
    if not sys.platform.startswith("linux"):
        out["reason"] = "非 Linux 平台, MicroVM 档位不适用"
        return out
    node = "/dev/kvm"
    if not os.path.exists(node):
        out["reason"] = "无 /dev/kvm (内核未暴露 KVM 或容器未透传)"
        return out
    out["kvm_present"] = True
    if not (os.access(node, os.R_OK) and os.access(node, os.W_OK)):
        out["reason"] = "/dev/kvm 存在但当前用户不可读写"
        return out
    out["kvm_rw"] = True
    for name, exe, ver_args in _VMMS:
        path = shutil.which(exe)
        if path:
            out["vmm"], out["vmm_path"] = name, path
            break
    if not out["vmm"]:
        out["reason"] = "无可用 VMM (firecracker/cloud-hypervisor/qemu-system-x86_64)"
        return out
    try:
        p = subprocess.run([out["vmm_path"], *ver_args],
                           capture_output=True, text=True, timeout=8)
        if p.returncode != 0:
            out["reason"] = f"VMM 版本探测失败 rc={p.returncode}"
            return out
        out["vmm_version"] = (p.stdout or p.stderr or "").strip()[:160]
    except (OSError, subprocess.TimeoutExpired) as exc:
        out["reason"] = f"VMM 版本探测异常: {type(exc).__name__}"
        return out
    if run_healthcheck:
        out["healthcheck"] = "VMM 版本自检通过; 未做 MicroVM 启动自检"
        # 如实边界: 版本可执行只证明二进制能跑, 不证明能起 VM、镜像/根文件系统
        # 可用、或隔离语义达到 MicroVM 档位。故到此仍不置 available=True,
        # 需要专门的启动自检实现后才会放开 (当前保持 fail-closed)。
        out["reason"] = ("VMM 可执行且 /dev/kvm 可用, 但 MicroVM 启动自检"
                         "尚未实现, 不宣称后端可用 (fail-closed)")
        return out
    out["healthcheck"] = "按调用方要求跳过"
    out["reason"] = "调用方跳过健康自检, 不宣称可用"
    return out


def microvm_available() -> bool:
    """后端探测入口: 只有真实自检通过才可能返回 True。"""
    return bool(probe_microvm().get("available"))


def microvm_detail() -> str:
    """给 detect_backends 的 detail 列: 如实写出卡在哪一环。"""
    p = probe_microvm(run_healthcheck=False)
    bits = [f"kvm={'有' if p['kvm_present'] else '无'}"]
    if p["vmm"]:
        bits.append(f"vmm={p['vmm']}")
    bits.append(p["reason"] or "未知")
    return " | ".join(bits)
