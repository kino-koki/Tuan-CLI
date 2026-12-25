"""内核强制层 (Kernel Guard) —— 真正的 OS 级沙箱原语, 纯标准库实现。

与 ``core.sandbox_provider`` 里的"策略外壳"不同, 本模块直接操作内核接口:

    L4-a  namespace  : user / pid / ipc / uts / net / cgroup / mount (bubblewrap)
    L4-b  seccomp-bpf: 自构造 classic BPF, 经 bwrap --seccomp FD 装入内核
    L4-c  seccomp-bpf: 第二张网络禁断 filter, 经 bwrap --add-seccomp FD 叠加
    L4-d  landlock   : landlock_create_ruleset / add_rule / restrict_self (ABI 探测)
    L4-e  caps       : PR_CAPBSET_DROP + PR_SET_NO_NEW_PRIVS + CapEff=0 校验
    L4-f  rlimits    : AS / CPU / NPROC / FSIZE / NOFILE / CORE
    L4-g  mount      : 只读根 + 白名单可写 + /proc + /dev + tmpfs

设计铁律 (与项目既有 fail-closed 语义一致):
1. **能力探测与能力宣称分离**: 内核不支持 Landlock 时如实返回 abi=0,
   绝不把 bwrap 挂个名字就叫 "landlock"。
2. **enforced 由子进程自检报告反推**: 只有 guard entry 在沙箱内实际验证过
   每一层 (ptrace 被 EPERM / socket 被拒 / CapEff=0 / NoNewPrivs=1 / 根不可写),
   父进程才允许把 ``enforced`` 置 True。任何层未证实 = False + 原因。
3. **不可放宽**: bwrap 的两张 seccomp filter 是叠加的, 内核只允许收紧;
   Landlock ruleset 一旦 restrict_self 无法解除。

仅在 Linux 有实际强制力; 其它平台 probe 返回 available=False, 交由上层裁决。
"""
from __future__ import annotations

import ctypes
import errno
import json
import logging
import os
import platform
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field, asdict
from typing import Any, Iterable, Optional

from .syscall_tables import ASM_GENERIC_SYSCALLS, uapi_consistency

log = logging.getLogger(__name__)

REPORT_PREFIX = "__TUAN_GUARD_REPORT__:"
PLAN_MOUNT = "/run/tuan-guard/plan.json"

# ---------------------------------------------------------------- 常量: seccomp
# classic BPF (struct sock_filter: u16 code, u8 jt, u8 jf, u32 k)
_BPF_LD, _BPF_JMP, _BPF_RET = 0x00, 0x05, 0x06
_BPF_W, _BPF_ABS, _BPF_JEQ, _BPF_K = 0x00, 0x20, 0x10, 0x00
_BPF_JGE, _BPF_JSET = 0x30, 0x40
_LD_W_ABS = _BPF_LD | _BPF_W | _BPF_ABS          # 0x20
_JEQ_K = _BPF_JMP | _BPF_JEQ | _BPF_K             # 0x15
_JGE_K = _BPF_JMP | _BPF_JGE | _BPF_K             # 0x35
_JSET_K = _BPF_JMP | _BPF_JSET | _BPF_K            # 0x45
_RET_K = _BPF_RET | _BPF_K                        # 0x06

# x32 ABI: seccomp_data.nr 会带 __X32_SYSCALL_BIT (0x40000000)。经典 BPF
# 逐条 JEQ 的都是 x86_64 编号, 任何带该位的 nr 都匹配不上 → 直接 ALLOW,
# 等于绕开整个 denylist。必须显式把所有高位 nr 挡掉 (也覆盖负 nr 的 u32 读法)。
X32_SYSCALL_BIT = 0x40000000

# clone/clone3 再建 namespace 的纵深防御:
#   - clone(56) 的 flags 在 args[0], classic BPF 可用 JSET 判 CLONE_NEW* 位;
#   - clone3(435) 的 flags 在用户态 struct clone_args* 里, BPF 只看到指针,
#     无法判定位 → 必须整类拒绝 (Docker/containerd 默认 seccomp 同样处理)。
CLONE_NEW_FLAGS = (
    0x00020000 |  # CLONE_NEWNS
    0x02000000 |  # CLONE_NEWCGROUP
    0x04000000 |  # CLONE_NEWUTS
    0x08000000 |  # CLONE_NEWIPC
    0x10000000 |  # CLONE_NEWUSER
    0x20000000 |  # CLONE_NEWPID
    0x40000000    # CLONE_NEWNET
)

# JSET(clone CLONE_NEW*) 块专用拒绝动作: 与主 denylist 的 EPERM 区分开。
# 这样沙箱内真实发一次 clone(CLONE_NEWUSER) 拿到 EACCES 就能明确归因于
# seccomp 的 JSET 规则, 而不是内核自身权限检查给的 EPERM/EINVAL —— 后者
# 会让"只认 errno"的自检把"规则根本没生效"误判成"生效"。
CLONE_NS_DENY_ACTION = 0x0005000D  # SECCOMP_RET_ERRNO | EACCES(13)

SECCOMP_RET_ALLOW = 0x7FFF0000
SECCOMP_RET_KILL_PROCESS = 0x80000000
SECCOMP_RET_ERRNO = 0x00050000
EPERM, EACCES = 1, 13
AUDIT_ARCH_X86_64 = 0xC000003E
AUDIT_ARCH_AARCH64 = 0xC00000B7

# seccomp_data: {int nr; u32 arch; u64 instruction_pointer; u64 args[6];}
_OFF_NR, _OFF_ARCH = 0, 4
_OFF_ARG0_LO = 16        # args[0] 低 32 位; 高 32 位在 20 (小整数 domain 用不到)
AF_UNIX, AF_INET, AF_INET6 = 1, 2, 10

# seccomp filter 的架构单一真值: BPF 的 AUDIT_ARCH 常量与 syscall 编号表必须
# 成对匹配。只有"运行机器架构 == 本次进程加载的编号表架构"且表存在, 才允许
# 装 denylist filter —— 否则拿 x86_64 的号去 aarch64 上装, 要么被 arch 校验
# KILL_PROCESS 全杀, 要么 (改了 arch_const 没改编号表) 静默放行危险 syscall。
AUDIT_ARCH_BY_MACHINE: dict[str, int] = {
    "x86_64": AUDIT_ARCH_X86_64, "amd64": AUDIT_ARCH_X86_64,
    "aarch64": AUDIT_ARCH_AARCH64, "arm64": AUDIT_ARCH_AARCH64,
}


def audit_arch_for(machine: str) -> tuple[int, bool, str]:
    """返回 (audit_arch_const, arch_supported, detail)。

    ``arch_supported`` 只有在两个条件同时成立时才为 True:
      * 该架构在 ``SYSCALL_TABLES`` 里有配对编号表 (x86_64 / aarch64);
      * **本次进程加载的表** (``SYSCALL_ARCH``, 模块导入时按真实 machine 选定)
        与 ``machine`` 属于同一架构 —— 防的是"探测出一个架构、filter 却用
        另一套号"这种模拟/迁移场景下的静默错配。
    """
    m = (machine or "").strip().lower()
    const = AUDIT_ARCH_BY_MACHINE.get(m, 0)
    key = ("aarch64" if m in ("aarch64", "arm64")
           else "x86_64" if m in ("x86_64", "amd64") else "")
    if key and key == SYSCALL_ARCH and key in SYSCALL_TABLES:
        table = SYSCALL_TABLES[key]
        return const, True, (
            f"{m}: BPF arch=0x{const:X}, {key} syscall 编号表可用 "
            f"({len(table)} 项, 与本次进程加载的表一致)")
    if key in ("aarch64", "x86_64"):
        return const, False, (
            f"{m}: AUDIT_ARCH=0x{const:X} 与 {key} 编号表已备, 但本次进程"
            f"加载的是 {SYSCALL_ARCH} 编号表; 混用会静默错配, "
            f"内核强制后端不可用 (fail-closed)")
    if not const:
        return 0, False, f"未知架构 {machine!r}: 无 AUDIT_ARCH 常量, 内核强制后端不可用"
    return const, False, f"{m}: 缺 {m} syscall 编号表, 内核强制后端不可用"


# x86_64 syscall 表 (与 /usr/include/x86_64-linux-gnu/asm/unistd_64.h 一致)
_SYSCALL_X86_64: dict[str, int] = {
    "ptrace": 101, "syslog": 103, "personality": 135, "pivot_root": 155,
    "mount": 165, "umount2": 166, "swapon": 167, "swapoff": 168,
    "reboot": 169, "sethostname": 170, "setdomainname": 171, "iopl": 172,
    "ioperm": 173, "create_module": 174, "init_module": 175,
    "delete_module": 176, "get_kernel_syms": 177, "quotactl": 179,
    "nfsservctl": 180, "settimeofday": 164, "acct": 163,
    "socket": 41, "connect": 42, "accept": 43, "sendto": 44,
    "recvfrom": 45, "bind": 49, "listen": 50, "socketpair": 53,
    "clock_settime": 227, "kexec_load": 246, "add_key": 248,
    "request_key": 249, "keyctl": 250, "accept4": 288,
    "perf_event_open": 298, "name_to_handle_at": 303,
    "open_by_handle_at": 304, "setns": 308, "finit_module": 313,
    "seccomp": 317, "kexec_file_load": 320, "bpf": 321,
    "userfaultfd": 323, "unshare": 272,
    "landlock_create_ruleset": 444, "landlock_add_rule": 445,
    "landlock_restrict_self": 446,
    # 跨进程读内存 / 新挂载 API / 跨进程取 fd: 常见的 namespace 逃逸手法
    "process_vm_readv": 310, "process_vm_writev": 311,
    "move_mount": 429, "fsopen": 430, "fsconfig": 431,
    "fsmount": 432, "fspick": 433, "open_tree": 437,
    "pidfd_getfd": 438,
    # SCM_RIGHTS 描述符传递: 经典 BPF 看不到 cmsg 内容, 只能在 syscall 层
    # 整类拒绝, 否则宿主侧可把已建好的 AF_INET socket fd 经 recvmsg 塞进沙箱,
    # 绕过 proxy_only 的 socket(domain) 参数判定。
    "recvmsg": 47, "sendmsg": 46, "recvmmsg": 299, "sendmmsg": 307,
    # io_uring: seccomp 只看得到 io_uring_setup/enter/register 三个 syscall,
    # ring 里提交的 IORING_OP_* (openat/connect/socket/...) 不再逐个过 filter,
    # 是经典的"以异步 I/O 绕过 syscall denylist"面, 必须整类在入口拒绝。
    "io_uring_setup": 425, "io_uring_enter": 426,
    "io_uring_register": 427,
    # clone 只用于条件 JSET 块 (不进 CORE_DENY, 否则普通 fork 会被拒);
    # clone3 的 flags 藏在用户态结构体里, BPF 看不到 → 整类拒。
    "clone": 56, "clone3": 435,
    # guard entry 自检探针用的辅助 syscall (号必须随架构表走, 不硬编码):
    # prctl=NNP/capbset/ambient 探针, capset=自加 capability 探针,
    # prlimit64=资源轴"不能放宽"探针
    "prctl": 157, "capset": 126, "prlimit64": 302,
}

# 架构 → 编号表 (与 AUDIT_ARCH_BY_MACHINE 一一配对)。aarch64 表由内核 UAPI
# 头 /usr/include/asm-generic/unistd.h 生成, 可用 uapi_consistency() 复算。
# guard entry 自检探针需要的 syscall 名; make_plan 从当前架构表取号写进
# GuardPlan.probe_syscalls, 沙箱内探针不再硬编码 x86_64 编号。
PROBE_SYSCALLS: tuple[str, ...] = (
    "ptrace", "clone", "prctl", "capset", "prlimit64",
)

SYSCALL_TABLES: dict[str, dict[str, int]] = {
    "x86_64": _SYSCALL_X86_64,
    "aarch64": ASM_GENERIC_SYSCALLS,
}
_HOST_MACHINE = (platform.machine() or "").strip().lower()
SYSCALL_ARCH = ("aarch64" if _HOST_MACHINE in ("aarch64", "arm64")
                else "x86_64")
# 本次进程实际使用的表: 所有 SYSCALL[...] 引用与 build_bpf 的 arch_const
# 都从这里取真值, 保证"探测架构 / 编号表 / BPF arch 常量"三者同源。
SYSCALL: dict[str, int] = SYSCALL_TABLES[SYSCALL_ARCH]


def syscall_table_posture() -> dict[str, Any]:
    """跨架构编号表的可复算证据: 本机 UAPI 头与内嵌 aarch64 表逐项比对。"""
    d = uapi_consistency()
    return {"host_machine": _HOST_MACHINE, "syscall_arch": SYSCALL_ARCH,
            "table_entries": len(SYSCALL), "tables": sorted(SYSCALL_TABLES),
            "uapi_checked": bool(d["available"]),
            "uapi_entries": int(d["header_entries"]),
            "uapi_matches": bool(d["ok"]),
            "uapi_mismatches": d["mismatches"]}


# 默认内核危险 syscall 拒绝集 (可用配置收紧/放宽, 但只能往"更多拒绝"方向)
CORE_DENY: tuple[str, ...] = (
    "ptrace", "process_vm_readv", "process_vm_writev",
    "mount", "umount2", "pivot_root", "reboot", "swapon", "swapoff",
    "sethostname", "setdomainname", "settimeofday", "clock_settime",
    "init_module", "finit_module", "delete_module", "create_module",
    "get_kernel_syms", "kexec_load", "kexec_file_load", "bpf",
    "perf_event_open", "userfaultfd", "setns", "unshare", "personality",
    "syslog", "acct", "iopl", "ioperm", "open_by_handle_at",
    "name_to_handle_at", "add_key", "request_key", "keyctl", "quotactl",
    "nfsservctl", "seccomp",
    "move_mount", "fsopen", "fsconfig", "fsmount", "fspick",
    "open_tree", "pidfd_getfd",
    "io_uring_setup", "io_uring_enter", "io_uring_register",
    "clone3",
)
NET_DENY: tuple[str, ...] = (
    "socket", "connect", "bind", "listen", "accept", "accept4",
    "sendto", "recvfrom", "socketpair",
)
# 仅 proxy_only 轴追加: 封住 SCM_RIGHTS fd 传递面。经典 BPF 无法解引用
# cmsg 用户态内存, 所以不试图"只拦带 SCM_RIGHTS 的 recvmsg", 而是整类拒绝;
# AF_UNIX 通道仍可用 read/write/send/recv/sendto/recvfrom, 不受影响。
FD_PASS_DENY: tuple[str, ...] = (
    "recvmsg", "sendmsg", "recvmmsg", "sendmmsg",
)

# ---------------------------------------------------------------- 常量: landlock
LL_CREATE_RULESET_VERSION = 1 << 0
LL_RULE_PATH_BENEATH = 1
LL_ACCESS_FS: list[tuple[str, int, int]] = [
    # (name, bit, 引入的 ABI 版本)
    ("execute", 1 << 0, 1), ("write_file", 1 << 1, 1),
    ("read_file", 1 << 2, 1), ("read_dir", 1 << 3, 1),
    ("remove_dir", 1 << 4, 1), ("remove_file", 1 << 5, 1),
    ("make_char", 1 << 6, 1), ("make_dir", 1 << 7, 1),
    ("make_reg", 1 << 8, 1), ("make_sock", 1 << 9, 1),
    ("make_fifo", 1 << 10, 1), ("make_block", 1 << 11, 1),
    ("make_sym", 1 << 12, 1), ("refer", 1 << 13, 2),
    ("truncate", 1 << 14, 3), ("ioctl_dev", 1 << 15, 4),
]
LL_READ_BITS = {"execute", "read_file", "read_dir"}


def fs_access_mask(abi: int) -> int:
    return sum(bit for _n, bit, v in LL_ACCESS_FS if v <= abi)


def named_fs_access(names: Iterable[str], abi: int) -> int:
    allowed = {n: bit for n, bit, v in LL_ACCESS_FS if v <= abi}
    return sum(allowed[n] for n in names if n in allowed)


# ---------------------------------------------------------------- 能力探测
@dataclass
class KernelCapabilities:
    platform: str = ""
    kernel: str = ""
    arch: str = ""
    bwrap: str = ""
    bwrap_version: str = ""
    seccomp_fd: bool = False          # bwrap 是否支持 --seccomp FD
    add_seccomp_fd: bool = False      # 是否支持 --add-seccomp FD (多 filter 叠加)
    proc_mount: bool = False          # 是否允许在 userns 内挂载独立 /proc
    user_namespaces: bool = False
    seccomp_mode: int = 0
    no_new_privs: bool = False
    cap_eff: str = ""
    landlock_abi: int = 0            # 0 = 内核未实现/未编译
    landlock_detail: str = ""
    lsm: str = ""
    audit_arch: int = 0              # seccomp_data.arch 的期望常量
    arch_supported: bool = False     # 该架构是否有匹配的 syscall 编号表
    arch_detail: str = ""

    @property
    def landlock(self) -> bool:
        return self.landlock_abi >= 1

    @property
    def available(self) -> bool:
        # 架构不匹配时绝不宣称可用: 否则会装一张错配的 denylist filter
        return bool(self.bwrap and self.user_namespaces and self.seccomp_fd
                    and self.arch_supported and self.audit_arch)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["landlock"] = self.landlock
        d["available"] = self.available
        return d


def _syscall(nr: int, *args: Any) -> tuple[int, int]:
    """直接发起 syscall, 返回 (ret, errno)。"""
    libc = ctypes.CDLL(None, use_errno=True)
    ctypes.set_errno(0)
    r = libc.syscall(ctypes.c_long(nr), *[ctypes.c_long(a) for a in args])
    return int(r), ctypes.get_errno()


def probe_landlock_abi() -> tuple[int, str]:
    """真实探测 Landlock LSM: 用 create_ruleset(..., VERSION) 取 ABI。"""
    if not sys.platform.startswith("linux"):
        return 0, "非 Linux"
    try:
        abi, err = _syscall(SYSCALL["landlock_create_ruleset"], 0, 0,
                            LL_CREATE_RULESET_VERSION)
        if abi >= 1:
            return int(abi), f"Landlock ABI v{abi} 可用"
        return 0, {errno.ENOSYS: "内核未编译 CONFIG_SECURITY_LANDLOCK (ENOSYS)",
                   errno.EOPNOTSUPP: "Landlock 被内核/启动参数禁用 (EOPNOTSUPP)",
                   errno.EPERM: "无权限探测 Landlock (EPERM)"}.get(
                       err, f"探测失败 errno={err}")
    except Exception as exc:  # noqa: BLE001
        return 0, f"探测异常: {type(exc).__name__}"


def _probe_bwrap_seccomp(bwrap: str, *,
                         audit_arch: int = AUDIT_ARCH_X86_64) -> tuple[bool, bool, bool]:
    """实际起一次 bwrap 验证 --seccomp FD / --add-seccomp FD 是否被二进制接受。"""
    f, fd = open_bpf_file([], arch_const=audit_arch)
    base = [bwrap, "--ro-bind", "/", "/", "--tmpfs", "/tmp", "--dev", "/dev",
            "--unshare-all", "--die-with-parent"]
    ok_one = ok_add = ok_proc = False
    try:
        r = subprocess.run(base + ["--proc", "/proc", "/bin/true"],
                           capture_output=True, timeout=10)
        ok_proc = r.returncode == 0
    except Exception:  # noqa: BLE001
        pass
    try:
        r = subprocess.run(base + ["--seccomp", str(fd), "/bin/true"],
                           pass_fds=(fd,), capture_output=True, timeout=10)
        ok_one = r.returncode == 0 and "Unknown option" not in (r.stderr or "")
    except Exception:  # noqa: BLE001
        pass
    try:
        f.seek(0)
        r = subprocess.run(base + ["--add-seccomp", str(fd), "/bin/true"],
                           pass_fds=(fd,), capture_output=True, timeout=10)
        ok_add = r.returncode == 0 and "Unknown option" not in (r.stderr or "")
    except Exception:  # noqa: BLE001
        pass
    finally:
        f.close()
    return ok_one, ok_add, ok_proc


def probe_capabilities(*, force: bool = False) -> KernelCapabilities:
    """探测本机真实内核强制能力 (结果进程级缓存, 后端可用性属 OS 属性)。"""
    global _CAP_CACHE
    if _CAP_CACHE is not None and not force:
        return _CAP_CACHE
    machine = platform.machine()
    audit_arch, arch_supported, arch_detail = audit_arch_for(machine)
    c = KernelCapabilities(platform=sys.platform, kernel=platform.release(),
                           arch=machine, audit_arch=audit_arch,
                           arch_supported=arch_supported, arch_detail=arch_detail)
    try:
        st = open("/proc/self/status", encoding="utf-8").read()
        c.seccomp_mode = int((re.search(r"^Seccomp:\s*(\d+)", st, re.M) or [0, 0])[1])
        c.no_new_privs = "NoNewPrivs:\t1" in st
        # v74: 旧写法把 Match 与 list 混在一个 `or` 里再取 [1], mypy 只能
        # 推成 Any|object; 显式分支, 缺失时 "" 的语义不变。
        m_cap = re.search(r"^CapEff:\s*([0-9a-fA-F]+)", st, re.M)
        c.cap_eff = m_cap.group(1) if m_cap else ""
    except OSError:
        pass
    for p in ("/sys/kernel/security/lsm", "/proc/self/attr/current"):
        try:
            c.lsm = open(p, encoding="utf-8").read().strip()
            if c.lsm:
                break
        except OSError:
            continue
    try:
        c.user_namespaces = int(open("/proc/sys/user/max_user_namespaces").read()) > 0
    except (OSError, ValueError):
        c.user_namespaces = False
    if arch_supported:
        c.landlock_abi, c.landlock_detail = probe_landlock_abi()
    else:
        # 没有匹配编号表时, 连 Landlock ABI 探测用的 syscall 号也是错配的,
        # 不做这次探测, 如实把原因写进 detail。
        c.landlock_abi, c.landlock_detail = 0, f"未探测: {arch_detail}"
    bwrap = shutil.which("bwrap")
    if bwrap:
        try:
            out = subprocess.run([bwrap, "--version"], capture_output=True,
                                 text=True, timeout=5)
            c.bwrap_version = (out.stdout or out.stderr).strip()
        except Exception:  # noqa: BLE001
            pass
        # 真实能力探测: bwrap 0.6.1 的 --help 会列出 --add-seccomp FD,
        # 但二进制实际报 "Unknown option" —— 只看帮助文本会把拿不到的能力
        # 当成可用, 进而让 auto 选出一个随后必然降级的后端。必须实跑探针。
        c.seccomp_fd, c.add_seccomp_fd, c.proc_mount = _probe_bwrap_seccomp(
            bwrap, audit_arch=audit_arch)
        c.bwrap = bwrap
    _CAP_CACHE = c
    return c


_CAP_CACHE: Optional[KernelCapabilities] = None


# ---------------------------------------------------------------- seccomp BPF
def build_bpf(blocked: Iterable[int], *, arch_const: int = AUDIT_ARCH_X86_64,
              deny_action: int = SECCOMP_RET_ERRNO | EPERM,
              socket_domain_deny: bool = False,
              x32_abi_deny: bool = True,
              clone_flags_deny: bool = False,
              clone_flags_action: int = CLONE_NS_DENY_ACTION) -> bytes:
    """构造 classic BPF: arch 校验 → x32/高位 nr 拒绝 → 条件/逐条 denylist → ALLOW。

    指令布局 (跳转偏移相对下一条指令), ``n`` = 拒绝集数量::

        0  LD  arch
        1  JEQ arch_const, jt=1(跳过 KILL), jf=0(落到 KILL)
        2  RET KILL_PROCESS
        3  LD  nr
        4  JGE X32_SYSCALL_BIT, jt=n+1(到 DENY), jf=0   [x32_abi_deny]
        5..4+n  JEQ <nr>, jt=<到 DENY / ARGCHK 的距离>
        5+n  RET ALLOW
        6+n  RET deny_action
        --- 仅 socket_domain_deny=True 且 socket 在 denylist 时 (A) ---
        A+0 LD  args[0] 低 32 位 (socket 的 domain)
        A+1 JEQ AF_UNIX, jt=0(到 ALLOW2), jf=1(跳到 DENY2)
        A+2 RET ALLOW
        A+3 RET deny_action
        --- 仅 clone_flags_deny=True 且 clone 在传入编号集时 (C) ---
        C+0 LD  args[0] 低 32 位 (clone 的 flags)
        C+1 JSET CLONE_NEW_FLAGS, jt=1(到 DENY3), jf=0(到 ALLOW3)
        C+2 RET ALLOW
        C+3 RET deny_action

    ``x32_abi_deny`` 封住 x32 ABI 绕过面: x32 系统调用的 ``seccomp_data.nr``
    带 ``0x40000000`` 高位, 逐条 JEQ 的 x86_64 编号永远匹配不上, 若不显式
    拒绝就会直接落到 ALLOW, 让 ptrace/bpf/socket 等从另一套 ABI 绕开整个
    denylist。JGE 是无符号比较, 顺带覆盖负 nr 的 u32 读法 (>=0x80000000)。

    ``socket_domain_deny`` 把"域名白名单"从用户态约定抬到内核强制:
    沙箱内只能建 AF_UNIX socket (连本地代理), AF_INET/AF_INET6 以及其它
    domain 一律被内核拒绝, 直连出网在 syscall 层就不可能。BPF 跳转只能向后,
    所以 ALLOW 必须在参数检查块之前再补一条, 不能回跳。

    ``clone_flags_deny`` 拒绝 ``clone(CLONE_NEW*)`` 再建 namespace: 已有
    userns/caps drop/NNP 与 seccomp 拒 unshare/setns, 但 clone 本身是 fork
    的实现不能整类拒。JSET 只判 args[0] 的 CLONE_NEW* 位, 普通 fork/clone
    仍放行, 带建 namespace 意图的调用被内核拒绝（纵深防御）。
    """
    nums = sorted({int(n) for n in blocked})
    n = len(nums)

    def ins(code: int, jt: int, jf: int, k: int) -> bytes:
        return struct.pack("<HBBI", code, jt, jf, k)

    socket_nr = SYSCALL.get("socket")
    clone_nr = SYSCALL.get("clone")
    argchk = bool(socket_domain_deny and socket_nr is not None
                  and socket_nr in nums)
    # clone 只在调用方显式把它放进编号集时启用条件块 (不能进 CORE_DENY,
    # 否则普通 fork 会被整类拒, 资源轴探针也会失效)。
    clonechk = bool(clone_flags_deny and clone_nr is not None
                    and clone_nr in nums)
    # v74: 显式写出 argchk/clonechk 已蕴含的条件, 便于类型检查理解;
    # 语义逐字等价 (不满足条件时仍回落 -1)。
    s = nums.index(socket_nr) if argchk and socket_nr is not None else -1
    c = nums.index(clone_nr) if clonechk and clone_nr is not None else -1
    x32 = bool(x32_abi_deny)
    prog = [
        ins(_LD_W_ABS, 0, 0, _OFF_ARCH),
        ins(_JEQ_K, 1, 0, arch_const),
        ins(_RET_K, 0, 0, SECCOMP_RET_KILL_PROCESS),
        ins(_LD_W_ABS, 0, 0, _OFF_NR),
    ]
    base = 4 + (1 if x32 else 0)   # 第一条 JEQ nr 的下标
    deny_idx = base + n + 1
    arg_idx = base + n + 2         # ARGCHK 起点
    clone_idx = arg_idx + (4 if argchk else 0)
    if x32:
        prog.append(ins(_JGE_K, deny_idx - 5, 0, X32_SYSCALL_BIT))  # idx 4
    for i, nr in enumerate(nums):
        # 当前指令在 base+i, 下一条 base+i+1 → 偏移 = 目标 - (base+i+1)
        if argchk and i == s:
            jt = arg_idx - (base + i + 1)
        elif clonechk and i == c:
            jt = clone_idx - (base + i + 1)
        else:
            jt = n - i
        prog.append(ins(_JEQ_K, jt, 0, nr))
    prog.append(ins(_RET_K, 0, 0, SECCOMP_RET_ALLOW))     # base+n
    prog.append(ins(_RET_K, 0, 0, deny_action))           # base+n+1
    if argchk:
        prog.append(ins(_LD_W_ABS, 0, 0, _OFF_ARG0_LO))
        prog.append(ins(_JEQ_K, 0, 1, AF_UNIX))
        prog.append(ins(_RET_K, 0, 0, SECCOMP_RET_ALLOW))
        prog.append(ins(_RET_K, 0, 0, deny_action))
    if clonechk:
        prog.append(ins(_LD_W_ABS, 0, 0, _OFF_ARG0_LO))
        prog.append(ins(_JSET_K, 1, 0, CLONE_NEW_FLAGS))
        prog.append(ins(_RET_K, 0, 0, SECCOMP_RET_ALLOW))
        prog.append(ins(_RET_K, 0, 0, clone_flags_action))
    return b"".join(prog)


def verify_bpf_layout(prog: bytes) -> dict[str, Any]:
    """静态核验 filter 字节: 架构 KILL / x32 JGE / denylist / 末条动作。

    沙箱内看不到已安装的 filter 字节, 所以这条在**宿主侧**对实际生成的
    filter 做结构核验, 由 provider 写进 evidence, 并由单测锁住指令布局。
    与 guard entry 的沙箱内实探针互补, 不构成"只看声明"的冒充。
    """
    import hashlib
    ins = [struct.unpack("<HBBI", prog[i:i + 8])
           for i in range(0, len(prog), 8)]
    codes = [x[0] for x in ins]
    jge = [x for x in ins if x[0] == _JGE_K and x[3] == X32_SYSCALL_BIT]
    jset = [x for x in ins if x[0] == _JSET_K and x[3] == CLONE_NEW_FLAGS]
    # JEQ 总数里扣: 1 条 arch 校验、每个条件块的"编号 JEQ"(跳到参数块,
    # 不是拒绝项)、以及 ARGCHK 块里那条内部的 AF_UNIX 比较。
    has_argchk = any(x[0] == _JEQ_K and x[3] == AF_UNIX for x in ins)
    n_blocks = (1 if has_argchk else 0) + (1 if jset else 0)
    cond = n_blocks + (1 if has_argchk else 0)
    return {"instructions": len(ins),
            "arch_kill": any(x[0] == _RET_K and
                             x[3] == SECCOMP_RET_KILL_PROCESS for x in ins),
            "x32_jge": len(jge),
            "x32_bit": X32_SYSCALL_BIT,
            "clone_jset": len(jset),
            "clone_new_flags": CLONE_NEW_FLAGS,
            "clone_jset_action": (
                next((x[3] for x in ins
                      if x[0] == _RET_K and x[3] == CLONE_NS_DENY_ACTION), 0)),
            "deny_comparisons": sum(1 for c in codes if c == _JEQ_K) - 1
                                - cond,
            "allow_ret": sum(1 for x in ins if x[0] == _RET_K and
                             x[3] == SECCOMP_RET_ALLOW),
            "sha256": hashlib.sha256(prog).hexdigest()}


def names_to_numbers(names: Iterable[str]) -> list[int]:
    return [SYSCALL[n] for n in names if n in SYSCALL]


def open_bpf_file(blocked: Iterable[int], *, arch_const: int = AUDIT_ARCH_X86_64,
                  deny_action: int = SECCOMP_RET_ERRNO | EPERM,
                  socket_domain_deny: bool = False,
                  clone_flags_deny: bool = False,
                  prog: Optional[bytes] = None):
    """把 BPF 程序写进临时文件并返回 (file object, fd) —— 供 bwrap --seccomp FD 使用。

    ``prog`` 允许调用方传入**已生成并做过结构核验**的同一份字节, 保证
    "--seccomp FD 装进去的" 与 "只读挂载给 guard entry 复核的" 是同一份真值。
    """
    f = tempfile.TemporaryFile()
    f.write(prog if prog is not None else
            build_bpf(blocked, arch_const=arch_const, deny_action=deny_action,
                      socket_domain_deny=socket_domain_deny,
                      clone_flags_deny=clone_flags_deny))
    f.flush()
    f.seek(0)
    return f, f.fileno()


# ---------------------------------------------------------------- guard plan
@dataclass
class GuardPlan:
    """传给沙箱内 guard entry 的完整强制计划 (只读挂载, 不可被子进程篡改)。"""
    argv: list[str]
    workspace: str
    cwd: str
    network: bool = False
    landlock: bool = False
    landlock_abi: int = 0
    deny_syscalls: list[str] = field(default_factory=lambda: list(CORE_DENY))
    rlimits: dict[str, int] = field(default_factory=dict)
    required_layers: list[str] = field(default_factory=list)
    selftest: bool = True
    report_to_stderr: bool = True
    chmod_workspace: bool = False
    host_ns: dict[str, str] = field(default_factory=dict)
    # Codex SandboxPolicy 的 FS 轴: read-only | workspace-write | danger-full-access
    # 由 fused_sandbox 单一编译点写入, guard entry 与 bwrap 挂载层共同消费。
    fs_mode: str = "workspace-write"
    # 宿主敏感路径遮蔽: 编译点在宿主侧看到的条目数, guard entry 在沙箱内
    # 复核该路径已变成空 tmpfs (只读根只挡写, 不挡读宿主密钥)。
    hidden_paths: list[str] = field(default_factory=list)
    hidden_expect: dict[str, int] = field(default_factory=dict)
    # 计划完整性: 宿主侧算出的规范化摘要, guard entry 读后重算比对,
    # verify_report 再把报告带回的摘要与宿主 plan 核对 (三方闭环)。
    plan_digest: str = ""
    # 拒绝集的数字真值: guard entry 不复制 syscall 表, 直接用它做实探针,
    # 证明"声明要拒绝的 syscall 确实被内核 EPERM 拒绝", 而非只看 Seccomp:2。
    deny_syscall_nrs: dict[str, int] = field(default_factory=dict)
    # 宿主 /proc 快照 pid: 外层容器禁止 --proc 时用 tmpfs 逐个覆盖,
    # guard entry 在沙箱内复核 /proc/<pid>/cmdline 不可读。
    hidden_proc_pids: list[str] = field(default_factory=list)
    # 域名白名单 → 内核只允许 AF_UNIX socket, 阻断一切 AF_INET/AF_INET6 直连。
    # 纳入 digest: 计划被换成"全通网络"必须能被自检发现。
    proxy_only: bool = False
    # clone(CLONE_NEW*) 条件拒绝: 计划里记录 clone 编号与标志掩码,
    # guard entry 用它复核只读挂载的 filter 字节里确有 JSET 规则。
    # 纳入 digest: filter 被换成"任意 clone 放行"必须能被自检发现。
    clone_ns_nr: int = 0
    clone_new_flags: int = 0
    # JSET 块专用拒绝动作 (EACCES), 与 EPERM 主拒绝集区分, 让真实内核探针
    # 的 errno 可以明确归因于 seccomp 规则而非内核权限检查
    clone_ns_action: int = 0
    # guard entry 自检探针用的辅助 syscall 号 (随 SYSCALL_ARCH 表走),
    # 纳入 digest: 探针号被换成别的架构必须能被计划完整性发现
    probe_syscalls: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def write(self, path: str) -> None:
        d = self.to_dict()
        d["plan_digest"] = self.plan_digest or compute_plan_digest(d)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        os.replace(tmp, path)


def compute_plan_digest(plan: dict[str, Any]) -> str:
    """规范化摘要: 排除 digest 字段自身, 其余全部纳入 (含 argv/挂载轴/拒绝集)。

    sort_keys + 紧凑分隔符保证 dict 顺序变化不影响摘要; 只用于完整性比对,
    不承担加密认证 (plan 已由内核 ro-bind + 0444 保证不可被子进程改写)。
    """
    import hashlib
    d = {k: v for k, v in plan.items() if k != "plan_digest"}
    blob = json.dumps(d, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


NS_NAMES = ("user", "pid", "net", "mnt", "ipc", "uts", "cgroup")


def read_ns_ids() -> dict[str, str]:
    """读取当前进程的 namespace inode id, 形如 {"user": "user:[4026531837]"}。"""
    out: dict[str, str] = {}
    for name in NS_NAMES:
        try:
            out[name] = os.readlink(f"/proc/self/ns/{name}")
        except OSError:
            pass
    return out


def default_required_layers(caps: KernelCapabilities, *, network: bool,
                            fs_mode: str = "workspace-write",
                            proxy_only: bool = False) -> list[str]:
    """本机"必须被自检证实"的层 —— 只列真正拿得到的, 不列拿不到的。

    fs_mode 是 Codex 轴的语义要求: read-only 必须证明工作区也不可写,
    workspace-write 必须证明工作区可写且别处不可写。两个都是内核级探针,
    不靠策略文本自称。
    """
    layers = ["namespace", "seccomp", "capabilities", "no_new_privs",
              "readonly_root", "rlimits", "rlimits_locked",
              # "设过 + 不能放宽" 仍不等于 "内核真的会拒绝"; 这一层对每个
              # 有限资源轴做真实对抗, 只认 EAGAIN/EMFILE/EFBIG 等内核 errno
              "resource_limits_effective",
              # 只读根上仍要证明"读到的就是宿主写的那份", 防计划被替换
              "plan_integrity",
              # Seccomp:2 只证明有 filter; 这一层实探针证明声明的拒绝集真的生效
              "deny_syscalls_verified",
              # x32 ABI 的 nr 带 0x40000000 高位, 不会匹配任何 x86_64 编号;
              # 必须证实 filter 显式挡掉, 否则整套 denylist 可从另一套 ABI 绕过
              "x32_abi_blocked",
              # clone(CLONE_NEW*) 可能被用来再建 namespace; 证实 filter 字节
              # 里的 JSET 规则真的与 plan 的掩码一致
              "clone_ns_blocked",
              # 所有自检都在 exec 用户命令之前; 这一层 fork+exec 一个探针,
              # 证明 exec 之后的进程域仍被 seccomp/只读根/NNP 约束
              "exec_domain_verified",
              # 沙箱内进程自己尝试拆约束: 叠加 ALLOW_ALL filter 后 ptrace
              # 仍须被拒、NNP 不可逆、capset/ambient 必 EPERM。证明约束
              # 不只"设过/生效", 而是不可从内部放宽
              "no_self_relaxation"]
    if not network:
        layers.append("network_denied")
    elif proxy_only:
        # 域名白名单路径: 内核层必须证实"直连被挡、AF_UNIX 代理通道仍在"
        layers.append("proxy_only_verified")
        # AF_UNIX 放行后, fd 传递是剩下的唯一绕过面 (宿主把已建好的
        # AF_INET socket fd 经 SCM_RIGHTS 塞进来)。必须证实整类 syscall 被拒。
        layers.append("scm_rights_blocked")
    if caps.landlock:
        layers.append("landlock")
    layers.append("fs_readonly" if fs_mode == "read-only" else "workspace_writable")
    return layers


def stable_host_proc_pids() -> list[str]:
    """可稳定覆盖的宿主 /proc pid 目录 (仅在不能挂独立 /proc 时使用)。

    外层容器禁止 ``bwrap --proc`` 时, 沙箱内 /proc 是宿主只读视图。实测一次
    ``/proc`` 全量 pid 快照逐个 ``--tmpfs`` 会因**短命 pid 目录在挂载前消失**
    而让整个 bwrap 启动失败 ("Can't mkdir /proc/<pid>: No such file"), 且沙箱
    自身新起的 pid 目录仍会出现 —— 全量快照既脆弱又不能证明彻底隐藏。

    因此只覆盖常驻的宿主 init ``/proc/1``: 它是宿主视图里最有价值也最稳定的
    目标, 由 guard entry 在沙箱内复核 cmdline 不可读。其余宿主 pid 与沙箱新
    pid 目录仍可见, 如实记为边界, 不冒充"整个 /proc 已隔离"。
    """
    if not sys.platform.startswith("linux"):
        return []
    try:
        return ["1"] if os.path.exists("/proc/1/cmdline") else []
    except OSError:
        return []


def make_plan(argv: list[str], workspace: str, *, network: bool,
              caps: Optional[KernelCapabilities] = None,
              max_memory_mb: int = 0, max_cpu_seconds: int = 0,
              deny_syscalls: Optional[list[str]] = None,
              extra_required: Optional[list[str]] = None,
              selftest: bool = True,
              fs_mode: str = "workspace-write",
              hidden_paths: Optional[list[str]] = None,
              proxy_only: bool = False,
              hidden_proc_pids: Optional[list[str]] = None) -> GuardPlan:
    caps = caps or probe_capabilities()
    # 显式声明资源轴真值: 原先 fsize 只靠宿主继承的 1GB 硬限"碰巧生效",
    # 换个宿主没有该限制就等于没有文件尺寸上限。现在由计划单一决定,
    # 并由 resource_limits_effective 层在沙箱内用内核 errno 证实。
    rl: dict[str, int] = {"core": 0, "nofile": 256, "nproc": 64,
                          "fsize": 256 * 1024 * 1024}
    if max_memory_mb > 0:
        rl["as"] = max_memory_mb * 1024 * 1024
    if max_cpu_seconds > 0:
        rl["cpu"] = max_cpu_seconds
    # domain-allowlist 只在真的放行网络时才有意义; 禁网时维持 network_denied
    proxy_only = bool(proxy_only and network)
    req = default_required_layers(caps, network=network, fs_mode=fs_mode,
                                  proxy_only=proxy_only)
    if extra_required:
        req = sorted(set(req) | set(extra_required))
    # 宿主侧先量一次: 只把"确实非空"的敏感路径列为必须证实层,
    # 空目录无法证明遮蔽生效, 如实不计入 (不冒充已验证)。
    hidden_expect: dict[str, int] = {}
    for p in (hidden_paths or []):
        try:
            n = len(os.listdir(p))
        except OSError:
            continue
        if n > 0:
            hidden_expect[os.path.abspath(p)] = n
    if hidden_expect:
        req = sorted(set(req) | {"secrets_hidden"})
    # 只有在"确实不能挂独立 /proc"且宿主侧拿到快照时才要求证实,
    # 避免在没有宿主视图的内核上凭空多一层无法核验的要求。
    proc_pids = ([p for p in (hidden_proc_pids or []) if str(p).isdigit()]
                 if not caps.proc_mount else [])
    if proc_pids:
        req = sorted(set(req) | {"proc_view_hidden"})
    deny_names = list(deny_syscalls or CORE_DENY)
    plan = GuardPlan(
        argv=list(argv), workspace=os.path.abspath(workspace),
        cwd=os.path.abspath(workspace), network=bool(network),
        landlock=bool(caps.landlock and "landlock" in req),
        landlock_abi=caps.landlock_abi,
        deny_syscalls=deny_names,
        rlimits=rl,
        required_layers=req, selftest=selftest,
        host_ns=read_ns_ids(), fs_mode=fs_mode,
        hidden_paths=sorted(hidden_expect),
        hidden_expect=hidden_expect,
        deny_syscall_nrs={n: SYSCALL[n] for n in deny_names if n in SYSCALL},
        proxy_only=proxy_only,
        hidden_proc_pids=sorted(set(proc_pids), key=lambda x: int(x)),
        clone_ns_nr=SYSCALL.get("clone", 0),
        clone_new_flags=CLONE_NEW_FLAGS,
        clone_ns_action=CLONE_NS_DENY_ACTION,
        probe_syscalls={n: SYSCALL[n] for n in PROBE_SYSCALLS if n in SYSCALL},
    )
    # digest 对"未含 digest"的规范化 plan 计算, 与 write() 口径一致
    plan.plan_digest = compute_plan_digest(plan.to_dict())
    return plan


# ---------------------------------------------------------------- 报告核验
def parse_report(stderr: str) -> tuple[Optional[dict[str, Any]], str]:
    """从 stderr 抽出 guard 自检报告, 返回 (report, 剥离后的 stderr)。"""
    out_lines, report = [], None
    for line in (stderr or "").splitlines(keepends=True):
        s = line.strip()
        if s.startswith(REPORT_PREFIX):
            try:
                report = json.loads(s[len(REPORT_PREFIX):])
            except json.JSONDecodeError:
                report = {"parse_error": s[:400]}
        else:
            out_lines.append(line)
    return report, "".join(out_lines)


def verify_report(report: Optional[dict[str, Any]], plan: GuardPlan,
                  caps: KernelCapabilities) -> tuple[bool, dict[str, Any]]:
    """父进程只信子进程自检报告: 每个 required layer 都必须 confirmed。

    返回 (enforced, evidence)。绝不因为"bwrap 退出码为 0"就宣称强制生效。
    """
    ev: dict[str, Any] = {
        "required": list(plan.required_layers), "confirmed": [], "missing": [],
        "failed": [], "caps": caps.to_dict(), "report_present": report is not None,
    }
    if not report:
        ev["missing"] = list(plan.required_layers)
        return False, ev
    checks = report.get("checks", {}) or {}
    # 把"真实内核对抗"的结论带进对外证据, 而不只是 confirmed 层名:
    # 用户/CLI 应能看到 JSET 探针的 errno 归因、x32 filter 字节核验等。
    keep = ("clone_ns_blocked", "x32_abi_blocked",
            "deny_syscalls_verified", "resource_limits_effective",
            "exec_domain_verified", "no_self_relaxation")
    ev["probe_details"] = {
        k: {kk: vv for kk, vv in checks[k].items()
            if kk in ("ok", "detail", "kernel_probe", "mounted_sha256",
                      "jge_count", "jset_index", "instructions",
                      "verified", "evidence", "confirmed", "count",
                      "probes", "seccomp_mode", "no_new_privs", "pid",
                      "checks")}
        for k in keep if isinstance(checks.get(k), dict)}
    for layer in plan.required_layers:
        item = checks.get(layer)
        if isinstance(item, dict) and item.get("ok"):
            ev["confirmed"].append(layer)
        elif isinstance(item, dict) and item.get("ok") is False:
            ev["failed"].append({"layer": layer, "detail": item.get("detail", "")})
        else:
            ev["missing"].append(layer)
    # 三方 digest 闭环: 宿主 plan / 沙箱内重算 / 报告回传 必须一致。
    # 即使所有 check 都为 ok, 报告来自另一份 plan 也不得宣称强制生效。
    host_digest = plan.plan_digest or compute_plan_digest(plan.to_dict())
    report_digest = str(report.get("plan_digest", "") or "")
    ev["plan_digest_match"] = bool(host_digest) and report_digest == host_digest
    if not ev["plan_digest_match"]:
        ev["failed"].append({"layer": "plan_integrity",
                             "detail": "报告 digest 与宿主 plan 不一致 (计划可能被替换)"})
    ok = (not ev["missing"] and not ev["failed"]
          and bool(report.get("guard_applied")) and ev["plan_digest_match"])
    if not ok:
        ev["guard_applied"] = report.get("guard_applied")
        ev["error"] = report.get("error", "")
    return bool(ok), ev


def hardening_summary(caps: KernelCapabilities, *, network: bool) -> dict[str, Any]:
    """对外展示的多重安全系统能力矩阵 (供 CLI / doctor 使用)。"""
    layers = [
        {"layer": "L4-a namespace", "name": "user/pid/ipc/uts/net/cgroup/mount",
         "state": "available" if caps.available else "unavailable", "kernel": True},
        {"layer": "L4-b seccomp-bpf", "name": "危险 syscall 拒绝集",
         "state": "available" if caps.seccomp_fd else "unavailable", "kernel": True},
        {"layer": "L4-c seccomp-bpf", "name": "网络 syscall 禁断 (叠加 filter)",
         "state": "available" if caps.add_seccomp_fd and not network else "unavailable",
         "kernel": True},
        {"layer": "L4-d landlock", "name": "文件系统 LSM 规则集",
         "state": f"available (ABI v{caps.landlock_abi})" if caps.landlock else "unavailable",
         "kernel": True, "detail": caps.landlock_detail},
        {"layer": "L4-e capabilities", "name": "CapEff=0 / PR_CAPBSET_DROP / NNP",
         "state": "available" if caps.available else "unavailable", "kernel": True},
        {"layer": "L4-f rlimits", "name": "AS/CPU/NPROC/NOFILE/CORE",
         "state": "available", "kernel": True},
        {"layer": "L4-g mount", "name": "只读根 + 白名单可写 + /proc + /dev",
         "state": "available" if caps.bwrap else "unavailable", "kernel": True},
    ]
    # 架构姿态作为顶层附加面, 不挤进既有 7 层 layers 契约
    # (tests/test_os_guard.py::test_hardening_summary_lists_all_layers 锁死该集合)。
    return {"capabilities": caps.to_dict(), "layers": layers,
            "arch": {"machine": caps.arch, "audit_arch": f"0x{caps.audit_arch:X}",
                     "syscall_arch": SYSCALL_ARCH,
                     "supported": caps.arch_supported,
                     "detail": caps.arch_detail},
            "syscall_tables": syscall_table_posture(),
            "strongest_available": caps.available,
            "required_layers": default_required_layers(caps, network=network),
            "fs_modes_supported": ["read-only", "workspace-write"]}
