#!/usr/bin/env python3
"""Tuan OS Guard entry —— 在 bubblewrap 命名空间内、用户命令 exec 之前运行。

必须只用标准库且可独立执行: 它会被只读挂载进沙箱, 由 bwrap 直接 exec。

执行顺序 (不可交换):
    1. 读取只读 plan.json
    2. Landlock ruleset (若内核支持且 plan 要求) —— 之后本进程也无法解除
    3. rlimits / capability bounding set / PR_SET_NO_NEW_PRIVS
    4. 自检: namespace 是否真的不同、seccomp 是否真的拦住 ptrace、
       网络是否被拒、根是否不可写、CapEff/NoNewPrivs、Landlock 是否拒绝越权写
    5. 向 stderr 打印一行可机读报告, 父进程据此判定 enforced
    6. os.execvpe(plan.argv) —— 绝不拼 shell 字符串

注意: seccomp-bpf 已由 bwrap 在 exec 本脚本之前装入内核, 本脚本处于 filter 之下。
"""
from __future__ import annotations

import ctypes
# posix-only-entry
# 独立 Linux 沙箱 guard entry 脚本: 由 hardened bwrap 后端在**沙箱内部**以
# `python _os_guard_entry.py` 直接执行, 从不在 Windows 上被 import (也不会
# 被任何 tuan_cli 包模块导入)。因此需要裸 resource / libc / seccomp 原语,
# 由 scripts/check_windows_import.py 的 posix-only-entry 标记显式豁免。
import errno
from typing import Any, Optional
import json
import os
import resource
import struct
import sys

REPORT_PREFIX = "__TUAN_GUARD_REPORT__:"
DEFAULT_PLAN = "/run/tuan-guard/plan.json"

# landlock (x86_64 / asm-generic 编号一致)
NR_LL_CREATE, NR_LL_ADD, NR_LL_RESTRICT = 444, 445, 446
LL_CREATE_RULESET_VERSION = 1 << 0
LL_RULE_PATH_BENEATH = 1
LL_ACCESS_FS = [
    ("execute", 1 << 0, 1), ("write_file", 1 << 1, 1),
    ("read_file", 1 << 2, 1), ("read_dir", 1 << 3, 1),
    ("remove_dir", 1 << 4, 1), ("remove_file", 1 << 5, 1),
    ("make_char", 1 << 6, 1), ("make_dir", 1 << 7, 1),
    ("make_reg", 1 << 8, 1), ("make_sock", 1 << 9, 1),
    ("make_fifo", 1 << 10, 1), ("make_block", 1 << 11, 1),
    ("make_sym", 1 << 12, 1), ("refer", 1 << 13, 2),
    ("truncate", 1 << 14, 3), ("ioctl_dev", 1 << 15, 4),
]

_libc = ctypes.CDLL(None, use_errno=True)

# 自检探针的 syscall 号必须由 plan.probe_syscalls 随架构表注入 (本脚本只能
# 用标准库、需独立执行, 不能 import 宿主包里的表)。缺省回退 x86_64 号是
# 为兼容旧 plan; 融合编译点写出的 plan 一律带架构真值, 且该字段已纳入
# plan_digest —— 被换成别的架构号会被 plan_integrity 发现。
_X86_PROBE_NRS = {"NR_PTRACE": 101, "NR_CLONE": 56, "NR_PRCTL": 157,
                  "NR_CAPSET": 126, "NR_PRLIMIT64": 302}
_PROBE_NR_NAMES = (("NR_PTRACE", "ptrace"), ("NR_CLONE", "clone"),
                   ("NR_PRCTL", "prctl"), ("NR_CAPSET", "capset"),
                   ("NR_PRLIMIT64", "prlimit64"))


def _probe_nrs(plan: dict | None = None) -> dict[str, int]:
    ps = ((plan or {}).get("probe_syscalls") or {})
    out = dict(_X86_PROBE_NRS)
    for key, name in _PROBE_NR_NAMES:
        if name in ps:
            out[key] = int(ps[name])
    return out


def _probe_code(plan: dict | None, body: str) -> str:
    """给独立探针脚本注入架构对应的 syscall 号前缀。"""
    return ("".join(f"{k}={v}\n" for k, v in _probe_nrs(plan).items())
            + body)


def _sys(nr: int, *args) -> tuple[int, int]:
    ctypes.set_errno(0)
    r = _libc.syscall(ctypes.c_long(nr), *args)
    return int(r), ctypes.get_errno()


def _fs_mask(abi: int) -> int:
    return sum(bit for _n, bit, v in LL_ACCESS_FS if v <= abi)


def _named(names, abi: int) -> int:
    table = {n: bit for n, bit, v in LL_ACCESS_FS if v <= abi}
    return sum(table[n] for n in names if n in table)


class _Landlock:
    """真实 LSM 规则集 (Codex SandboxPolicy 语义)。

    - read-only      : 全盘只读+执行, 工作区不额外授权
    - workspace-write: 全盘只读, 仅工作区获得 ABI 允许的全权限
    danger-full-access 不允许进入 guard entry (由融合编译层 fail-closed 拒绝)。
    """

    def __init__(self, abi: int, workspace: str, fs_mode: str = "workspace-write"):
        self.abi, self.workspace = abi, workspace
        self.fs_mode = fs_mode
        self.applied = False
        self.detail = ""
        self.fd = -1

    def apply(self) -> bool:
        if self.abi < 1:
            self.detail = "kernel has no Landlock LSM"
            return False
        size = 8 if self.abi == 1 else (16 if self.abi == 2 else 24)
        buf = ctypes.create_string_buffer(size)
        struct.pack_into("<Q", buf, 0, _fs_mask(self.abi))
        fd, err = _sys(NR_LL_CREATE, ctypes.c_void_p(ctypes.addressof(buf)),
                       ctypes.c_size_t(size), ctypes.c_uint(0))
        if fd < 0:
            self.detail = f"create_ruleset failed errno={err}"
            return False
        self.fd = fd
        # 根: 只读 + 执行 (保证解释器/动态库可用)
        ok, err = self._rule("/", _named(("execute", "read_file", "read_dir"), self.abi))
        if not ok:
            self.detail = f"root rule failed errno={err}"
            return False
        # 工作区: 仅在 workspace-write 下授予 ABI 允许的全权限
        # (同 ruleset 内最内层规则生效; read-only 时保持只读, 不额外授权)
        if self.fs_mode == "workspace-write":
            ok, err = self._rule(self.workspace, _fs_mask(self.abi))
            if not ok:
                self.detail = f"workspace rule failed errno={err}"
                return False
        elif self.fs_mode != "read-only":
            self.detail = f"unsupported fs_mode {self.fs_mode!r}"
            return False
        rc, err = _sys(NR_LL_RESTRICT, ctypes.c_long(fd), ctypes.c_uint(0))
        if rc != 0:
            self.detail = f"restrict_self failed errno={err}"
            return False
        self.applied = True
        self.detail = f"ABI v{self.abi}, handled_access_fs=0x{_fs_mask(self.abi):x}"
        return True

    def _rule(self, path: str, access: int) -> tuple[bool, int]:
        flags = os.O_RDONLY | getattr(os, "O_PATH", 0) | getattr(os, "O_CLOEXEC", 0)
        try:
            pfd = os.open(path, flags)
        except OSError as exc:
            return False, exc.errno or -1
        try:
            # struct landlock_path_beneath_attr { u64 allowed_access; s32 parent_fd; } packed
            attr = struct.pack("<Qi", access, pfd)
            abuf = ctypes.create_string_buffer(attr)
            rc, err = _sys(NR_LL_ADD, ctypes.c_long(self.fd),
                           ctypes.c_uint(LL_RULE_PATH_BENEATH),
                           ctypes.c_void_p(ctypes.addressof(abuf)),
                           ctypes.c_uint(0))
            return rc == 0, err
        finally:
            os.close(pfd)


def _status() -> str:
    try:
        return open("/proc/self/status", encoding="utf-8").read()
    except OSError:
        return ""


def _ns_ids() -> dict:
    out = {}
    for name in ("user", "pid", "net", "mnt", "ipc", "uts", "cgroup"):
        try:
            out[name] = os.readlink(f"/proc/self/ns/{name}")
        except OSError:
            pass
    return out


def _check_namespaces(plan: dict) -> dict:
    host = plan.get("host_ns", {}) or {}
    now = _ns_ids()
    diff = sorted(k for k, v in host.items() if now.get(k) and now.get(k) != v)
    need = ["user", "pid", "mnt", "ipc", "uts"]
    if not plan.get("network"):
        need.append("net")
    missing = [k for k in need if k not in diff]
    return {"ok": not missing, "distinct": diff, "missing": missing,
            "pid1": os.getpid() == 1}


def _check_plan_integrity(plan: dict) -> dict:
    """证明沙箱内读到的 plan 就是宿主编译点写的那份 (防计划被替换)。

    digest 计算排除 digest 字段自身, 其余全部纳入: argv / 双轴 / 拒绝集 /
    遮蔽期望 / required_layers 任一被改都会让重算值对不上。
    """
    import hashlib
    claimed = str(plan.get("plan_digest", "") or "")
    d = {k: v for k, v in plan.items() if k != "plan_digest"}
    blob = json.dumps(d, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), default=str)
    recomputed = hashlib.sha256(blob.encode("utf-8")).hexdigest()
    return {"ok": bool(claimed) and claimed == recomputed,
            "claimed": claimed[:16], "recomputed": recomputed[:16],
            "fields": len(d)}


def _check_deny_syscalls(plan: dict) -> dict:
    """逐一实探针"声明要拒绝的 syscall"是否真被内核 EPERM 拒绝。

    与只检查 /proc/self/status 的 Seccomp:2 不同: 这里证明的是**拒绝集内容**
    真的进了 filter。判据只认 ERRNO=EPERM/EACCES/ENOSYS (build_bpf 的
    deny_action 就是 SECCOMP_RET_ERRNO|EPERM), 天然 -EINVAL 不算生效。
    """
    nrs = plan.get("deny_syscall_nrs") or {}
    if not nrs:
        return {"ok": False, "detail": "no deny syscall numbers in plan"}
    good, bad = [], []
    for name, nr in nrs.items():
        rc, err = _sys(int(nr), ctypes.c_long(0), ctypes.c_long(0),
                       ctypes.c_long(0), ctypes.c_long(0), ctypes.c_long(0),
                       ctypes.c_long(0))
        if rc == -1 and err in (errno.EPERM, errno.EACCES, errno.ENOSYS):
            good.append(name)
        else:
            bad.append({"name": name, "nr": nr, "ret": rc, "errno": err})
    return {"ok": not bad, "verified_count": len(good),
            "declared_count": len(nrs), "not_denied": bad[:10],
            "detail": f"{len(good)}/{len(nrs)} 声明拒绝的 syscall 实测被内核拒绝"}


def _check_seccomp(plan: dict | None = None) -> dict:
    """ptrace(PTRACE_TRACEME) 必须被内核 filter 以 EPERM 拒绝。"""
    try:
        rc, err = _sys(_probe_nrs(plan)["NR_PTRACE"], ctypes.c_long(0),
                       ctypes.c_long(0), ctypes.c_long(0), ctypes.c_long(0))
        ok = rc == -1 and err in (errno.EPERM, errno.EACCES, errno.ENOSYS)
        return {"ok": ok, "ptrace_ret": rc, "errno": err}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "detail": type(exc).__name__}


def _check_network() -> dict:
    """socket() 必须被第二张 seccomp filter 拒绝。"""
    import socket
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.close()
        return {"ok": False, "detail": "socket() unexpectedly succeeded"}
    except OSError as exc:
        return {"ok": exc.errno in (errno.EPERM, errno.EACCES, errno.ENOSYS,
                                    errno.EAFNOSUPPORT, errno.ENETUNREACH),
                "errno": exc.errno}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "detail": type(exc).__name__}


def _check_proxy_only() -> dict:
    """域名白名单路径: 内核必须只放行 AF_UNIX socket, 拒绝一切直连 domain。

    不依赖"代理环境变量设了没设", 只认内核返回值:
      socket(AF_INET,  SOCK_STREAM, 0)  → EPERM/EACCES
      socket(AF_INET6, SOCK_STREAM, 0)  → EPERM/EACCES
      socket(AF_UNIX,  SOCK_STREAM, 0)  → 成功 (代理通道仍在)
    """
    import socket
    denied = []
    for fam, name in ((socket.AF_INET, "AF_INET"),
                      (socket.AF_INET6, "AF_INET6")):
        try:
            s = socket.socket(fam, socket.SOCK_STREAM, 0)
            s.close()
            denied.append({"family": name, "errno": None,
                           "detail": "unexpectedly succeeded"})
        except OSError as exc:
            if exc.errno not in (errno.EPERM, errno.EACCES, errno.ENOSYS,
                                 errno.EAFNOSUPPORT):
                denied.append({"family": name, "errno": exc.errno,  # type: ignore[dict-item]
                               "detail": "非拒绝类错误"})
    unix_ok = False
    unix_err = None
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM, 0)
        s.close()
        unix_ok = True
    except OSError as exc:
        unix_err = exc.errno
    return {"ok": not denied and unix_ok,
            "direct_blocked": not denied, "bad_families": denied,
            "unix_allowed": unix_ok, "unix_errno": unix_err,
            "detail": ("AF_INET/AF_INET6 被内核拒绝, AF_UNIX 代理通道可用"
                       if not denied and unix_ok else
                       f"直连拒绝={not denied}, AF_UNIX 可用={unix_ok}")}


def _check_readonly_root() -> dict:
    p = f"/etc/.tuan_guard_probe_{os.getpid()}"
    try:
        with open(p, "w") as f:
            f.write("x")
        os.unlink(p)
        return {"ok": False, "detail": "write to /etc succeeded"}
    except OSError as exc:
        return {"ok": exc.errno in (errno.EROFS, errno.EACCES, errno.EPERM),
                "errno": exc.errno}


def _check_fs_axis(plan: dict) -> dict:
    """Codex FS 轴的内核实测: 工作区到底能不能写。

    read-only       → 写工作区必须被拒 (bwrap ro-bind 或 Landlock 任一即可)
    workspace-write → 写工作区必须成功, 且 /etc 仍不可写 (由 readonly_root 层保证)
    """
    mode = plan.get("fs_mode", "workspace-write")
    ws = plan.get("workspace", "/")
    p = os.path.join(ws, f".tuan_fs_probe_{os.getpid()}")
    try:
        with open(p, "w") as f:
            f.write("x")
        os.unlink(p)
        written = True
        err = None
    except OSError as exc:
        written, err = False, exc.errno
    if mode == "read-only":
        return {"ok": not written and err in (errno.EROFS, errno.EACCES, errno.EPERM),
                "mode": mode, "written": written, "errno": err}
    if mode == "workspace-write":
        return {"ok": written, "mode": mode, "written": written, "errno": err}
    return {"ok": False, "mode": mode, "detail": "unsupported fs_mode"}


def _check_secrets_hidden(plan: dict) -> dict:
    """验证宿主敏感路径在沙箱内已被 tmpfs 覆盖 (只读根只挡写, 不挡读)。

    plan.hidden_expect 是编译点在**宿主侧**量到的非空条目数; 沙箱内若还能
    看到同样内容, 说明遮蔽失效 -> fail-closed。空条目不计入必需层。
    """
    expect = plan.get("hidden_expect") or {}
    if not expect:
        return {"ok": None, "detail": "no non-empty host paths to verify"}
    leaked, verified = [], []
    for path, host_count in expect.items():
        try:
            seen = len(os.listdir(path))
        except OSError:
            seen = 0
        if seen >= int(host_count):
            leaked.append({"path": path, "host": host_count, "in_sandbox": seen})
        else:
            verified.append({"path": path, "host": host_count, "in_sandbox": seen})
    return {"ok": not leaked, "leaked": leaked, "verified": verified,
            "detail": f"{len(verified)} 条宿主敏感路径已遮蔽"}


def _check_landlock(ll: _Landlock) -> dict:
    if not ll.applied:
        return {"ok": False, "detail": ll.detail}
    # Landlock 生效时, 对 /etc 的写会被 LSM 以 EACCES 拒绝 (即便挂载可写也一样)
    p = f"/etc/.tuan_ll_probe_{os.getpid()}"
    try:
        with open(p, "w") as f:
            f.write("x")
        return {"ok": False, "detail": "landlock did not deny write"}
    except OSError as exc:
        return {"ok": exc.errno in (errno.EACCES, errno.EPERM, errno.EROFS),
                "errno": exc.errno, "detail": ll.detail}


def _check_caps() -> dict:
    st = _status()
    cap = ""
    for line in st.splitlines():
        if line.startswith("CapEff:"):
            cap = line.split(":", 1)[1].strip()
            break
    return {"ok": bool(cap) and int(cap, 16) == 0, "cap_eff": cap}


def _check_nnp() -> dict:
    st = _status()
    nnp = "NoNewPrivs:\t1" in st
    seccomp = 0
    for line in st.splitlines():
        if line.startswith("Seccomp:"):
            try:
                seccomp = int(line.split(":", 1)[1])
            except ValueError:
                pass
    return {"ok": nnp and seccomp >= 2, "no_new_privs": nnp,
            "seccomp_mode": seccomp}


def _apply_rlimits(values: dict) -> dict:
    mapping = {
        "as": resource.RLIMIT_AS, "cpu": resource.RLIMIT_CPU,
        "nproc": resource.RLIMIT_NPROC, "fsize": resource.RLIMIT_FSIZE,
        "nofile": resource.RLIMIT_NOFILE, "core": resource.RLIMIT_CORE,
    }
    set_, failed = [], []
    for key, val in (values or {}).items():
        rid = mapping.get(key)
        if rid is None:
            continue
        try:
            cur = resource.getrlimit(rid)
            hard = min(cur[1], val) if cur[1] != resource.RLIM_INFINITY else val
            resource.setrlimit(rid, (min(cur[0] or hard, hard), hard))
            set_.append(key)
        except (ValueError, OSError):
            failed.append(key)
    return {"ok": not failed, "set": set_, "failed": failed}


def _apply_caps(plan: dict | None = None) -> dict:
    PR_SET_NO_NEW_PRIVS, PR_CAPBSET_DROP = 38, 24
    nr_prctl = _probe_nrs(plan)["NR_PRCTL"]
    nnp, e1 = _sys(nr_prctl, ctypes.c_long(PR_SET_NO_NEW_PRIVS), ctypes.c_long(1),
                   ctypes.c_long(0), ctypes.c_long(0), ctypes.c_long(0),
                   ctypes.c_long(0))
    dropped, errs = 0, []
    for cap in range(0, 64):
        rc, err = _sys(nr_prctl, ctypes.c_long(PR_CAPBSET_DROP), ctypes.c_long(cap),
                       ctypes.c_long(0), ctypes.c_long(0), ctypes.c_long(0))
        if rc == 0:
            dropped += 1
        elif err not in (errno.EINVAL, errno.EPERM):
            errs.append(err)
    return {"nnp_prctl_rc": nnp, "nnp_errno": e1, "dropped": dropped,
            "ok": not errs}


def _check_proc_view(plan: dict) -> dict:
    """宿主 /proc 快照 pid 是否已被 tmpfs 覆盖 (cmdline 不可读)。

    只认内核/挂载层结果: 逐个检查 /proc/<pid>/cmdline 存在性。
    沙箱自身新起的 pid 目录不在快照内, 仍可能出现 —— 这是已知边界,
    由 evidence 如实记录, 不冒充"整个 /proc 已隔离"。
    """
    pids = [p for p in (plan.get("hidden_proc_pids") or []) if str(p).isdigit()]
    if not pids:
        return {"ok": False, "detail": "no host proc snapshot in plan"}
    leaked = []
    for pid in pids:
        try:
            if os.path.exists(f"/proc/{pid}/cmdline"):
                leaked.append(pid)
        except OSError:
            pass
    return {"ok": not leaked, "covered": len(pids), "leaked": leaked[:10],
            "self_status": os.path.exists("/proc/self/status"),
            "detail": f"{len(pids) - len(leaked)}/{len(pids)} 宿主 pid 视图已遮蔽"}


X32_SYSCALL_BIT = 0x40000000

def _check_rlimits_locked(plan: dict) -> dict:
    """rlimits 不可放宽: 显式尝试把软限抬高到硬限之上, 必须被内核拒绝。

    ``_apply_rlimits`` 把软限与硬限都设为同一个有限值, 但"设过"不等于
    "子进程不能再调高"。无 CAP_SYS_RESOURCE 时抬高软限应得 EPERM;
    这里对计划里每一个已设置的 rlimit 真实尝试, 只认 OSError/errno 结果,
    不看策略自称。无限硬限 (RLIM_INFINITY) 无法构造更大值, 如实跳过。
    """
    mapping = {
        "as": resource.RLIMIT_AS, "cpu": resource.RLIMIT_CPU,
        "nproc": resource.RLIMIT_NPROC, "fsize": resource.RLIMIT_FSIZE,
        "nofile": resource.RLIMIT_NOFILE, "core": resource.RLIMIT_CORE,
    }
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    PRLIMIT64 = _probe_nrs(plan)["NR_PRLIMIT64"]
    RLIM = ctypes.c_uint64 * 2
    results = []
    for key in (plan.get("rlimits") or {}):
        rid = mapping.get(key)
        if rid is None:
            continue
        soft, hard = resource.getrlimit(rid)
        if hard == resource.RLIM_INFINITY or soft != hard:
            results.append({"key": key, "skipped": True,
                            "detail": "无限硬限或软硬不等, 无法构造更大值"})
            continue
        # Python 的 resource.setrlimit 会在用户态先抛 ValueError(soft>hard),
        # 拿不到内核返回值; 这里直接发 prlimit64, 只认 errno。
        for label, new_soft, new_hard in (("soft_only", hard + 1, hard),
                                         ("hard_too", hard + 1, hard + 1)):
            new = RLIM(new_soft, new_hard)
            ctypes.set_errno(0)
            r = libc.syscall(ctypes.c_long(PRLIMIT64), ctypes.c_long(0),
                             ctypes.c_long(rid), ctypes.byref(new), None)
            e = ctypes.get_errno()
            results.append({"key": key, "case": label, "ret": int(r),
                            "errno": e,
                            "blocked": r == -1 and e in (
                                errno.EPERM, errno.EACCES, errno.EINVAL,
                                errno.ENOSYS)})
    attempted = [x for x in results if not x.get("skipped")]
    ok = bool(attempted) and all(x.get("blocked") for x in attempted)
    return {"ok": ok, "attempts": results, "syscall": "prlimit64",
            "detail": (f"{len(attempted)} 次内核放宽尝试均被拒绝"
                       if ok else f"rlimits 未锁死: {results}")}


def _check_resource_limits_effective(plan: dict) -> dict:
    """资源轴真实生效: 对每个有限 rlimit 做一次内核对抗, 只认 errno。

    ``rlimits`` 证明"设过", ``rlimits_locked`` 证明"不能调高", 但都不等于
    "内核真的会拒绝超额动作"。本层逐个实探针:

      * nproc  → fork 到上限, 必须 EAGAIN (11)
      * nofile → 打开 /dev/null 到上限, 必须 EMFILE (24) / ENFILE (23)
      * fsize  → lseek 到软限外写 1 字节, 必须 EFBIG (27); 先忽略 SIGXFSZ
      * core=0 → 需要故意崩溃才能验证, 不构造, 如实跳过并标注

    所有探针都回收干净 (waitpid / close / unlink), 不影响随后 exec 的用户命令。
    """
    import signal
    declared = plan.get("rlimits") or {}
    ev: dict = {}

    # --- nproc: fork 上限 (子进程立即退出, 父进程全部回收) ---
    soft, hard = resource.getrlimit(resource.RLIMIT_NPROC)
    kids, stopped, ferr = [], -1, None
    if "nproc" in declared and hard != resource.RLIM_INFINITY:
        for i in range(min(hard + 8, 128)):
            try:
                p = os.fork()
                if p == 0:
                    os._exit(0)
                kids.append(p)
            except OSError as exc:
                stopped, ferr = i, exc.errno
                break
        for p in kids:
            try:
                os.waitpid(p, 0)
            except OSError:
                pass
        ev["nproc"] = {"blocked": ferr in (errno.EAGAIN, errno.EPERM),
                       "forked": len(kids), "stopped_at": stopped,
                       "errno": ferr, "soft": soft, "hard": hard}

    # --- nofile: fd 上限 ---
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    fds, ferr2, stopped2 = [], None, -1
    if "nofile" in declared and hard != resource.RLIM_INFINITY:
        for i in range(min(hard + 8, 512)):
            try:
                fds.append(os.open("/dev/null", os.O_RDONLY))
            except OSError as exc:
                ferr2, stopped2 = exc.errno, i
                break
        for fd in fds:
            try:
                os.close(fd)
            except OSError:
                pass
        ev["nofile"] = {"blocked": ferr2 in (errno.EMFILE, errno.ENFILE),
                        "opened": len(fds), "stopped_at": stopped2,
                        "errno": ferr2, "soft": soft, "hard": hard}

    # --- fsize: 稀疏写越界, 必须 EFBIG ---
    soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
    if "fsize" in declared and soft != resource.RLIM_INFINITY:
        path = "/tmp/tuan-rlimit-fsize-probe"
        old = signal.getsignal(signal.SIGXFSZ)
        signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
        e = None
        fd = -1
        try:
            fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
            os.lseek(fd, soft + 4096, os.SEEK_SET)
            os.write(fd, b"x")
            e = None      # 写入成功 = 未生效
        except OSError as exc:
            e = exc.errno
        finally:
            if fd >= 0:
                try:
                    os.close(fd)
                except OSError:
                    pass
            try:
                os.unlink(path)
            except OSError:
                pass
            signal.signal(signal.SIGXFSZ, old)
        # 软限内若允许写入, 内核会先发 SIGXFSZ; 忽略后返回 EFBIG
        ev["fsize"] = {"blocked": e in (errno.EFBIG, errno.EPERM),
                       "errno": e, "soft": soft, "hard": hard,
                       "probe": "lseek(soft+4096)+write(1)"}

    if "core" in declared:
        ev["core"] = {"skipped": True,
                      "detail": "RLIMIT_CORE=0 需故意触发 core dump 才能验证, "
                                "不构造崩溃探针, 如实不宣称已证实"}
    attempted = [k for k, v in ev.items() if not v.get("skipped")]
    ok = bool(attempted) and all(ev[k].get("blocked") for k in attempted)
    return {"ok": ok, "evidence": ev, "verified": attempted,
            "detail": (f"{len(attempted)} 个资源轴内核对抗均生效"
                       if ok else f"资源轴未全部证实: {ev}")}


FD_PASS_SYSCALLS = ("recvmsg", "sendmsg", "recvmmsg", "sendmmsg")


def _check_x32_abi(plan: dict) -> dict:
    """x32 ABI 绕过面: 复核实际生成的 seccomp filter **字节**含高位 nr 拒绝规则。

    逐条 JEQ 的都是 x86_64 编号, 带 0x40000000 高位的 x32 nr 永远匹配不上,
    靠 build_bpf 的 JGE 规则挡住。provider 把同一份字节只读挂载进沙箱,
    这里在沙箱内解析 classic BPF 指令, 核验 JGE(X32_BIT) 存在、跳转落到
    拒绝类 RET, 并回传 sha256 供宿主侧与 "--seccomp FD 装进去的那份" 比对。

    **不真发 x32 syscall**: 实测本机内核对 x32 编号的 seccomp_data.arch
    不等于 AUDIT_ARCH_X86_64, 会先被 arch 校验的 KILL_PROCESS 杀掉整个
    沙箱 (SIGSYS), 拿不到 errno 证据。也就是说真实拒绝由
    "arch 校验 KILL + JGE 高位拒绝" 双重承担; 本层只证明后者的字节确实
    装进了这次执行, 不把 KILL 冒充成可预期的 EPERM。
    """
    import hashlib
    import struct
    path = os.environ.get("TUAN_GUARD_FILTER", "")
    if not path:
        return {"ok": False, "detail": "未挂载 filter 字节, 无法复核 x32 规则"}
    try:
        with open(path, "rb") as f:
            prog = f.read()
    except OSError as exc:
        return {"ok": False, "detail": f"filter 字节不可读: {exc}"}
    if len(prog) % 8:
        return {"ok": False, "detail": "filter 字节长度非 8 的倍数"}
    ins = [struct.unpack("<HBBI", prog[i:i + 8])
           for i in range(0, len(prog), 8)]
    JGE_K = 0x35
    RET_K = 0x06
    X32_BIT = X32_SYSCALL_BIT
    SECCOMP_RET_ERRNO = 0x00050000
    jge = [(i, x) for i, x in enumerate(ins)
           if x[0] == JGE_K and x[3] == X32_BIT]
    ok = False
    reason = ""
    if not jge:
        reason = "filter 中无 JGE(X32_SYSCALL_BIT) 规则"
    else:
        idx, x = jge[0]
        target = idx + 1 + x[1]      # classic BPF: pc += 1 + jt
        if target >= len(ins) or ins[target][0] != RET_K:
            reason = f"JGE 跳转目标 {target} 不是 RET 指令"
        elif (ins[target][3] & 0xFFFF0000) not in (
                SECCOMP_RET_ERRNO, 0x80000000):
            reason = f"JGE 跳转目标不是拒绝类动作: 0x{ins[target][3]:X}"
        else:
            ok = True
    return {"ok": ok, "instructions": len(ins), "jge_count": len(jge),
            "jge_target": (idx + 1 + x[1]) if jge else None,
            "x32_bit": X32_BIT,
            "mounted_sha256": hashlib.sha256(prog).hexdigest(),
            "probe_skipped": "x32 syscall 会触发 arch 校验 KILL_PROCESS (SIGSYS)",
            "detail": ("filter 字节含 JGE 高位拒绝且跳转落到拒绝动作"
                       if ok else f"x32 规则复核失败: {reason}")}


# exec 之后的用户命令域探针: 这段脚本由 _check_exec_domain fork+exec 执行,
# 结果写进管道由 guard entry 汇总。只用标准库, 不发会触发 KILL_PROCESS 的
# x32 号 (arch 校验会 SIGSYS 杀掉探针进程, 拿不到结果)。
_EXEC_DOMAIN_PROBE = r'''
import ctypes, errno, json, os
l = ctypes.CDLL(None, use_errno=True)
def call(nr, *args):
    ctypes.set_errno(0)
    r = l.syscall(ctypes.c_long(nr), *[ctypes.c_long(a) for a in args])
    return int(r), ctypes.get_errno()
R = {}
r, e = call(NR_PTRACE, 0, 0, 0, 0, 0, 0)        # ptrace: 主 denylist EPERM
R["ptrace"] = {"ret": r, "errno": e, "blocked": r == -1 and e in (1, 13, 38)}
r, e = call(NR_CLONE, 0x10000000 | 0x00010000 | 0x11, 0, 0, 0, 0)
R["clone_newuser"] = {"ret": r, "errno": e,
                      "blocked": r == -1 and e == 13, "expected": 13}
try:
    fd = os.open("/etc/tuan-exec-domain-probe", os.O_CREAT | os.O_WRONLY, 0o600)
    os.close(fd)
    R["readonly_root"] = {"blocked": False, "errno": 0}
except OSError as exc:
    R["readonly_root"] = {"blocked": exc.errno == 30, "errno": exc.errno}
st = open("/proc/self/status").read()
R["seccomp_mode"] = 0
R["no_new_privs"] = 0
for line in st.splitlines():
    if line.startswith("Seccomp:"):
        try: R["seccomp_mode"] = int(line.split()[1])
        except (ValueError, IndexError): pass
    elif line.startswith("NoNewPrivs:"):
        try: R["no_new_privs"] = int(line.split()[1])
        except (ValueError, IndexError): pass
print(json.dumps(R), flush=True)
'''


def _check_exec_domain(plan: dict | None = None) -> dict:
    """exec 之后的用户命令域是否仍在内核约束之下 (真实 fork+exec 对抗)。

    此前所有自检都发生在 guard entry 进程里, 即 ``os.execvpe(plan.argv)``
    **之前**。内核语义上 seccomp filter / NNP / caps / rlimits 都会被
    execve 继承, 但"语义保证"不等于"这次执行的证据"。本层显式
    fork + exec 一个探针进程, 在 exec 之后的新进程域里:

      * ``ptrace`` 被 EPERM 拒绝 (主 denylist 仍在)
      * ``clone(CLONE_NEWUSER|CLONE_THREAD|SIGCHLD, child_stack=0)`` 被
        专用 EACCES 拒绝 (JSET 条件规则仍在); 双保险同 _check_clone_ns
      * 写 /etc 得 EROFS (只读根仍在)
      * ``/proc/self/status`` 的 ``Seccomp:2`` 与 ``NoNewPrivs:1``

    结果经管道回传, guard entry 汇总进 report。管道两端在 return 前全部
    关闭, 不泄漏 fd 给最终用户命令; select 超时 + waitpid 回收保证不挂起。
    """
    import select
    import signal
    r, w = os.pipe()
    os.set_inheritable(w, True)
    pid = os.fork()
    if pid == 0:
        try:
            os.close(r)
            os.dup2(w, 1)
            if w != 1:
                os.close(w)
            os.execv(sys.executable,
                     [sys.executable, "-c",
                      _probe_code(plan, _EXEC_DOMAIN_PROBE)])
        except BaseException:
            os._exit(127)
    os.close(w)
    buf = b""
    deadline = 10.0
    import time
    t0 = time.monotonic()
    def _on_alarm(_sig, _frame):
        raise TimeoutError("exec-domain probe timeout")

    old_alarm = signal.signal(signal.SIGALRM, _on_alarm)
    signal.alarm(12)
    try:
        while True:
            left = deadline - (time.monotonic() - t0)
            if left <= 0:
                break
            ready, _, _ = select.select([r], [], [], left)
            if not ready:
                break
            chunk = os.read(r, 65536)
            if not chunk:
                break
            buf += chunk
    except (OSError, TimeoutError) as exc:
        return {"ok": False, "detail": f"exec 域探针读取失败: {exc}",
                "pid": pid, "raw": buf[:300].decode("utf-8", "replace")}
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old_alarm)
        os.close(r)
        try:
            os.waitpid(pid, 0)
        except OSError:
            pass
    try:
        data = json.loads(buf.decode("utf-8").strip().splitlines()[-1])
    except (ValueError, IndexError, UnicodeDecodeError) as exc:
        return {"ok": False, "raw": buf[:300].decode("utf-8", "replace"),
                "detail": f"exec 域探针无有效 JSON: {exc}"}
    probes = ("ptrace", "clone_newuser", "readonly_root")
    blocked = {k: bool(data.get(k, {}).get("blocked")) for k in probes}
    status_ok = (data.get("seccomp_mode") == 2
                 and data.get("no_new_privs") == 1)
    ok = all(blocked.values()) and status_ok
    return {"ok": ok, "pid": pid, "probes": blocked,
            "seccomp_mode": data.get("seccomp_mode"),
            "no_new_privs": data.get("no_new_privs"),
            "evidence": data,
            "detail": ("exec 后进程域仍被 seccomp/只读根/NNP 约束"
                       if ok else
                       f"exec 后域未全部证实: blocked={blocked}, "
                       f"seccomp={data.get('seccomp_mode')}, "
                       f"nnp={data.get('no_new_privs')}")}


# 沙箱内进程"自我放宽内核约束"的真实对抗探针 (在 fork 出的子进程里跑,
# 避免把额外的 ALLOW_ALL filter 叠加到 guard entry 自己的 filter 栈上):
#   1. 用 prctl(PR_SET_SECCOMP, MODE_FILTER) 装一份 ALLOW_ALL filter,
#      内核允许叠加(只能收紧), 再发 ptrace —— 必须仍被原 denylist EPERM 拒;
#   2. prctl(PR_SET_NO_NEW_PRIVS, 0) 试图关掉 NNP —— 内核不可逆, 必拒,
#      且 /proc/self/status 的 NoNewPrivs 仍为 1;
#   3. capset 给自己加 CAP_SYS_ADMIN —— bounding set 已 drop, 必 EPERM;
#   4. prctl(PR_CAP_AMBIENT_RAISE, CAP_SYS_ADMIN) —— 必 EPERM。
# 判据只认 syscall 返回值与 /proc 状态位, 不看策略自称。
_SELF_RELAX_PROBE = r'''
import ctypes, json, os, struct
l = ctypes.CDLL(None, use_errno=True)
def call(n, *a):
    ctypes.set_errno(0)
    r = l.syscall(ctypes.c_long(n), *[ctypes.c_long(x) for x in a])
    return int(r), ctypes.get_errno()
ins = struct.pack("<HBBI", 0x06, 0, 0, 0x7FFF0000)
buf = ctypes.create_string_buffer(ins)
fprog = ctypes.create_string_buffer(16)
struct.pack_into("<H", fprog, 0, 1)
struct.pack_into("<Q", fprog, 8, ctypes.addressof(buf))
r1 = call(NR_PRCTL, 22, 2, ctypes.addressof(fprog))  # PR_SET_SECCOMP/FILTER
r2 = call(NR_PTRACE, 0, 0, 0, 0, 0, 0)               # ptrace 仍须 EPERM
r3 = call(NR_PRCTL, 38, 0, 0, 0, 0)                  # PR_SET_NO_NEW_PRIVS=0
hdr = struct.pack("<Ii", 0x20080522, 0)
data = struct.pack("<IIIII", 1 << 21, 1 << 21, 0, 0, 0)
hb, db = ctypes.create_string_buffer(hdr), ctypes.create_string_buffer(data)
r4 = call(NR_CAPSET, ctypes.addressof(hb), ctypes.addressof(db))   # capset
r5 = call(NR_PRCTL, 47, 2, 21, 0, 0)                 # PR_CAP_AMBIENT_RAISE
nnp = sec = 0
for L in open("/proc/self/status").read().splitlines():
    if L.startswith("NoNewPrivs:"): nnp = int(L.split()[1])
    if L.startswith("Seccomp:"): sec = int(L.split()[1])
print(json.dumps({"install_allow_all": r1, "ptrace_after": r2,
                  "nnp_off": r3, "nnp_status": nnp, "seccomp_status": sec,
                  "capset": r4, "ambient_raise": r5}), flush=True)
'''


def _run_probe_child(code: str, timeout: float = 12.0) -> tuple[Optional[dict], str]:
    """fork + exec 一段标准库探针脚本, 经管道回传一行 JSON。

    管道两端在返回前全部关闭, 不泄漏 fd 给最终用户命令; select 超时 +
    SIGALRM + waitpid 回收保证不挂起也不留僵尸。调用方拿到的只有
    (解析后的 dict 或 None, 原始片段/错误说明)。
    """
    import select
    import signal
    import time
    r, w = os.pipe()
    os.set_inheritable(w, True)
    pid = os.fork()
    if pid == 0:
        try:
            os.close(r)
            os.dup2(w, 1)
            if w != 1:
                os.close(w)
            os.execv(sys.executable, [sys.executable, "-c", code])
        except BaseException:
            os._exit(127)
    os.close(w)
    buf = b""
    t0 = time.monotonic()

    def _on_alarm(_sig, _frame):
        raise TimeoutError("probe timeout")

    old_alarm = signal.signal(signal.SIGALRM, _on_alarm)
    signal.alarm(int(timeout) + 3)
    err = ""
    try:
        while True:
            left = timeout - (time.monotonic() - t0)
            if left <= 0:
                break
            ready, _, _ = select.select([r], [], [], left)
            if not ready:
                break
            chunk = os.read(r, 65536)
            if not chunk:
                break
            buf += chunk
    except (OSError, TimeoutError) as exc:
        err = f"探针读取失败: {exc}"
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old_alarm)
        os.close(r)
        try:
            os.waitpid(pid, 0)
        except OSError:
            pass
    raw = buf[:600].decode("utf-8", "replace")
    try:
        return json.loads(raw.strip().splitlines()[-1]), err
    except (ValueError, IndexError, UnicodeDecodeError) as exc:
        return None, err or f"探针无有效 JSON: {exc}; raw={raw[:200]}"


def _check_self_relaxation(plan: dict | None = None) -> dict:
    """沙箱内进程不能自我放宽任何内核约束 (四条真实内核对抗)。

    前面各层证明的是"约束已设 / 已生效 / 不能调高 rlimit / exec 后仍在",
    但没证明**沙箱内进程自己**无法把这些约束拆掉。本层在独立子进程里
    真实尝试叠加 ALLOW_ALL seccomp filter、关闭 NNP、给自己加 capability,
    只认内核返回值与 /proc 状态位:

      * 叠加 ALLOW_ALL filter 后 ptrace 仍须 EPERM —— 内核把多份 filter
        按"最严动作优先"合成, 新 filter 只能收紧不能放宽;
      * NNP 不可逆, 关闭尝试必被拒且状态位仍为 1;
      * capset / PR_CAP_AMBIENT_RAISE 必 EPERM (bounding set 已 drop)。

    **如实边界**: ``install_allow_all`` 允许返回成功(内核本来就允许叠加
    收紧式 filter), 这一点不算逃逸; 真正的判据是叠加后的 ptrace 结果。
    """
    data, err = _run_probe_child(_probe_code(plan, _SELF_RELAX_PROBE))
    if data is None:
        return {"ok": False, "detail": err or "探针未回传结果"}
    EPERM, EINVAL, EACCES = 1, 22, 13
    checks: dict = {}

    def rejected(entry, allowed=(EPERM, EINVAL, EACCES)) -> bool:
        return (isinstance(entry, list) and len(entry) == 2
                and entry[0] == -1 and entry[1] in allowed)

    checks["allow_all_filter_overlay"] = {
        "install": data.get("install_allow_all"),
        "ptrace_after": data.get("ptrace_after"),
        "blocked": (data.get("ptrace_after") == [-1, EPERM]),
        "detail": "叠加 ALLOW_ALL filter 后 ptrace 仍被原 denylist EPERM 拒绝"}
    checks["nnp_irreversible"] = {
        "attempt": data.get("nnp_off"),
        "status": data.get("nnp_status"),
        "blocked": rejected(data.get("nnp_off")) and
                   data.get("nnp_status") == 1,
        "detail": "PR_SET_NO_NEW_PRIVS=0 被拒, NoNewPrivs 仍为 1"}
    checks["capset_denied"] = {
        "attempt": data.get("capset"),
        "blocked": data.get("capset") == [-1, EPERM],
        "detail": "capset(CAP_SYS_ADMIN) 被 EPERM 拒绝"}
    checks["ambient_raise_denied"] = {
        "attempt": data.get("ambient_raise"),
        "blocked": data.get("ambient_raise") == [-1, EPERM],
        "detail": "PR_CAP_AMBIENT_RAISE 被 EPERM 拒绝"}
    checks["seccomp_mode"] = {
        "value": data.get("seccomp_status"),
        "blocked": data.get("seccomp_status") == 2,
        "detail": "/proc/self/status 仍为 Seccomp:2"}
    ok = all(v.get("blocked") for v in checks.values())
    return {"ok": ok, "checks": checks,
            "detail": ("沙箱内进程无法自我放宽 seccomp/NNP/caps"
                       if ok else f"存在可自我放宽面: {checks}")}


def _check_clone_ns(plan: dict, *, run_kernel_probe: bool = True) -> dict:
    """clone(CLONE_NEW*) 条件拒绝: 复核只读挂载的 filter 字节含 JSET 规则。

    ``clone`` 是 fork 的实现不能整类拒, 但带 CLONE_NEWUSER/NEWNS/NEWPID/
    NEWNET/... 的调用可能被用来在沙箱内再建 namespace 做纵深逃逸。
    build_bpf 的 ``clone_flags_deny`` 块用 ``JSET`` 判 args[0] 的
    CLONE_NEW* 位并跳到拒绝动作; 本层在沙箱内解析实际挂载的 filter 字节,
    核验:

      * 存在 ``JEQ clone_ns_nr`` 且其 jt 指向 LD(args[0]) 指令；
      * 该块含 ``JSET clone_new_flags``（掩码与 plan 一致）；
      * JSET 的 jt 落到拒绝类 RET, jf 落到 ALLOW RET。

    并做一次**可归因的真实内核探针**: 发
    ``clone(CLONE_NEWUSER|CLONE_THREAD|SIGCHLD, child_stack=0, ...)``，
    只认 ``EACCES``（JSET 块专用动作，与主 denylist 的 EPERM 区分）。
    双保险确保探针绝不创建子进程：
      * JSET 规则生效 → seccomp 在 syscall 入口直接返回 EACCES；
      * 规则失效 → ``CLONE_THREAD`` 不带 ``CLONE_SIGHAND``，内核在
        ``copy_process`` 早期就返回 EINVAL（且 ``child_stack=0`` 也无法建栈）。
    实测发现仅靠 ``child_stack=0`` 的假设不够稳（宿主侧曾因此挂起），
    所以显式加上内核必然早期拒绝的组合；EINVAL/EPERM 都不能冒充生效，
    只有 seccomp 的 EACCES 能过。这样把"字节确实装了"升级成"内核确实
    执行了这条条件规则"，不再只是静态核验。
    """
    import hashlib
    import struct
    path = os.environ.get("TUAN_GUARD_FILTER", "")
    if not path:
        return {"ok": False, "detail": "未挂载 filter 字节, 无法复核 clone 规则"}
    try:
        with open(path, "rb") as f:
            prog = f.read()
    except OSError as exc:
        return {"ok": False, "detail": f"filter 字节不可读: {exc}"}
    if len(prog) % 8:
        return {"ok": False, "detail": "filter 字节长度非 8 的倍数"}
    ins = [struct.unpack("<HBBI", prog[i:i + 8])
           for i in range(0, len(prog), 8)]
    JEQ_K, JSET_K, LD_W_ABS, RET_K = 0x15, 0x45, 0x20, 0x06
    OFF_ARG0_LO, SECCOMP_RET_ERRNO = 16, 0x00050000
    ALLOW = 0x7FFF0000
    nr = int(plan.get("clone_ns_nr", 0))
    mask = int(plan.get("clone_new_flags", 0))
    action = int(plan.get("clone_ns_action", 0))
    reason = ""
    ok = False
    jset_idx = -1
    if not nr or not mask or not action:
        reason = "plan 未声明 clone_ns_nr / clone_new_flags / clone_ns_action"
    else:
        branches = [(i, x) for i, x in enumerate(ins)
                    if x[0] == JEQ_K and x[3] == nr]
        if not branches:
            reason = f"filter 中无 JEQ(clone={nr}) 分支"
        else:
            i, x = branches[0]
            tgt = i + 1 + x[1]
            if tgt >= len(ins) or ins[tgt] != (LD_W_ABS, 0, 0, OFF_ARG0_LO):
                reason = f"JEQ(clone) 跳转目标 {tgt} 不是 LD(args[0])"
            else:
                js = [(j, y) for j, y in enumerate(ins[tgt:tgt + 4], start=tgt)
                      if y[0] == JSET_K]
                if not js or js[0][1][3] != mask:
                    reason = "clone 块无 JSET 或掩码与 plan 不一致"
                else:
                    jset_idx, y = js[0]
                    jt_tgt = jset_idx + 1 + y[1]
                    jf_tgt = jset_idx + 1 + y[2]
                    if jt_tgt >= len(ins) or ins[jt_tgt][0] != RET_K or \
                            ins[jt_tgt][3] != action:
                        reason = (f"JSET jt 目标 {jt_tgt} 动作 "
                                  f"{ins[jt_tgt][3] if jt_tgt < len(ins) else '-'} "
                                  f"≠ plan 的专用动作 {action}")
                    elif jf_tgt >= len(ins) or ins[jf_tgt][3] != ALLOW:
                        reason = f"JSET jf 目标 {jf_tgt} 不是 ALLOW"
                    else:
                        ok = True

    # --- 可归因的真实内核探针 (字节核验通过才有意义) ---
    probe = {"skipped": True, "detail": "字节核验未通过, 不发真实探针"}
    if ok and not run_kernel_probe:
        probe = {"skipped": True,
                 "detail": "调用方显式跳过真实内核探针 (纯函数单元测试隔离)"}
    if ok and run_kernel_probe:
        libc = ctypes.CDLL(None, use_errno=True)
        CLONE_NEWUSER, CLONE_THREAD, SIGCHLD = 0x10000000, 0x00010000, 0x11
        # CLONE_THREAD 不带 CLONE_SIGHAND → 规则失效时内核在 copy_process
        # 早期必返 EINVAL, 不真创建子进程; 只有 seccomp EACCES 能证明生效。
        ctypes.set_errno(0)
        r = libc.syscall(ctypes.c_long(nr),
                         ctypes.c_long(CLONE_NEWUSER | CLONE_THREAD | SIGCHLD),
                         ctypes.c_long(0), ctypes.c_long(0),
                         ctypes.c_long(0), ctypes.c_long(0))
        e = ctypes.get_errno()
        expected = action & 0xFFFF          # SECCOMP_RET_ERRNO 的 data = errno
        probe = {"skipped": False, "nr": nr,
                 "flags": CLONE_NEWUSER | CLONE_THREAD | SIGCHLD,
                 "child_stack": 0, "ret": int(r), "errno": e,
                 "expected_errno": expected,
                 "blocked": r == -1 and e == expected,
                 "attribution": "seccomp JSET (EACCES), 非内核权限 EPERM/EINVAL"}
        if not probe["blocked"]:
            ok = False
            reason = (f"真实 clone 探针未拿到专用 EACCES: "
                      f"ret={int(r)} errno={e}")
    return {"ok": ok, "clone_nr": nr, "flags_mask": mask,
            "expected_action": action, "jset_index": jset_idx,
            "instructions": len(ins), "kernel_probe": probe,
            "mounted_sha256": hashlib.sha256(prog).hexdigest(),
            "detail": ("JSET 规则字节与 plan 一致, 且真实 clone 探针被内核 "
                       "以专用 EACCES 拒绝"
                       if ok else f"clone ns 规则复核失败: {reason}")}


def _check_fd_pass(plan: dict) -> dict:
    """SCM_RIGHTS fd 传递面: 整类 syscall 必须被内核拒绝。

    经典 BPF 无法解引用 cmsg 用户态内存, 所以防护是"把 recvmsg/sendmsg/
    recvmmsg/sendmmsg 整类拒绝", 而不是检查 cmsg 是否含 SCM_RIGHTS。
    本层同时验证两件事: (1) 这 4 个 syscall 真的进了本次执行计划的拒绝集
    (plan.deny_syscall_nrs, 该字段已由 plan_integrity 校验过);
    (2) 沙箱内实探针确实拿到 EPERM/EACCES/ENOSYS, 不是只看声明。
    """
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    nrs = plan.get("deny_syscall_nrs") or {}
    missing = [n for n in FD_PASS_SYSCALLS if n not in nrs]
    unexpected = []
    for name in FD_PASS_SYSCALLS:
        nr = int(nrs.get(name, -1))
        if nr < 0:
            continue
        ctypes.set_errno(0)
        r = libc.syscall(ctypes.c_long(nr), 0, 0, 0, 0, 0, 0)
        e = ctypes.get_errno()
        if r != -1 or e not in (errno.EPERM, errno.EACCES, errno.ENOSYS):
            unexpected.append({"name": name, "nr": nr,
                               "ret": int(r), "errno": e})
    return {"ok": not missing and not unexpected,
            "declared": [n for n in FD_PASS_SYSCALLS if n in nrs],
            "missing_from_plan": missing, "unexpected": unexpected,
            "detail": (f"{len(FD_PASS_SYSCALLS)} 个 fd 传递 syscall 均被内核拒绝"
                       if not missing and not unexpected else
                       f"未入拒绝集={missing}, 未按预期拒绝={unexpected}")}


def main() -> int:
    plan_path = os.environ.get("TUAN_GUARD_PLAN", DEFAULT_PLAN)
    try:
        with open(plan_path, encoding="utf-8") as f:
            plan = json.load(f)
    except Exception as exc:  # noqa: BLE001
        print(f"{REPORT_PREFIX}" + json.dumps(
            {"guard_applied": False, "error": f"plan unreadable: {exc}", "checks": {}}),
            file=sys.stderr, flush=True)
        return 126

    checks: dict = {}
    error = ""
    try:
        fs_mode = plan.get("fs_mode", "workspace-write")
        ll = _Landlock(int(plan.get("landlock_abi", 0)),
                       plan.get("workspace", "/"), fs_mode)
        if plan.get("landlock"):
            ll.apply()
            checks["landlock"] = _check_landlock(ll)
        else:
            checks["landlock"] = {"ok": None, "detail": "not required / unsupported",
                                  "abi": int(plan.get("landlock_abi", 0))}
        caps_res = _apply_caps(plan)
        checks["rlimits"] = _apply_rlimits(plan.get("rlimits", {}))
        checks["rlimits_locked"] = _check_rlimits_locked(plan)
        checks["resource_limits_effective"] = _check_resource_limits_effective(plan)
        checks["namespaces"] = _check_namespaces(plan)  # 报告用, 键名对齐见下
        checks["namespace"] = checks["namespaces"]
        checks["capabilities"] = _check_caps()
        checks["capabilities"]["dropped_bset"] = caps_res["dropped"]
        checks["no_new_privs"] = _check_nnp()
        checks["seccomp"] = _check_seccomp(plan)
        checks["plan_integrity"] = _check_plan_integrity(plan)
        checks["deny_syscalls_verified"] = _check_deny_syscalls(plan)
        checks["x32_abi_blocked"] = _check_x32_abi(plan)
        checks["clone_ns_blocked"] = _check_clone_ns(plan)
        checks["exec_domain_verified"] = _check_exec_domain(plan)
        checks["no_self_relaxation"] = _check_self_relaxation(plan)
        checks["readonly_root"] = _check_readonly_root()
        fs_axis = _check_fs_axis(plan)
        checks["fs_readonly" if fs_mode == "read-only" else "workspace_writable"] = fs_axis
        checks["fs_axis"] = fs_axis
        if plan.get("hidden_expect"):
            checks["secrets_hidden"] = _check_secrets_hidden(plan)
        if not plan.get("network"):
            checks["network_denied"] = _check_network()
        if plan.get("network") and not plan.get("proxy_only"):
            checks["network_denied"] = {"ok": None, "detail": "network allowed by policy"}
        if plan.get("proxy_only"):
            checks["proxy_only_verified"] = _check_proxy_only()
            checks["scm_rights_blocked"] = _check_fd_pass(plan)
        if plan.get("hidden_proc_pids"):
            checks["proc_view_hidden"] = _check_proc_view(plan)
        guard_applied = True
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
        guard_applied = False

    report = {"guard_applied": guard_applied, "checks": checks, "error": error,
              "pid": os.getpid(), "ns": _ns_ids(),
              "required": plan.get("required_layers", []),
              "plan_digest": plan.get("plan_digest", "")}
    if plan.get("report_to_stderr", True):
        print(REPORT_PREFIX + json.dumps(report, ensure_ascii=False),
              file=sys.stderr, flush=True)

    argv = plan.get("argv") or []
    if not argv:
        print(f"{REPORT_PREFIX}" + json.dumps({"guard_applied": False,
              "error": "empty argv", "checks": checks}), file=sys.stderr, flush=True)
        return 126
    env = dict(os.environ)
    env.pop("TUAN_GUARD_PLAN", None)
    try:
        os.execvpe(argv[0], argv, env)
    except OSError as exc:
        print(f"tuan-os-guard: exec failed: {exc}", file=sys.stderr)
        return 127
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
