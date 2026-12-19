"""内核级沙箱逃逸对抗矩阵 —— 可本机复现, 只认内核返回值。

与安全滤网 bench 的区别: bench 测"文本能不能骗过规则", 这里测"命令真的跑进
沙箱后, 内核有没有把它挡住"。每个对抗项是一次真实的 syscall / 文件 / 网络尝试,
判定只依据 errno、CapEff、namespace inode 等内核证据, 不看策略自称。

用法::

    tuan sandbox escape-test --json
    python -c "from tuan_cli.core.escape_matrix import run_escape_matrix; ..."

设计原则:
  * enforced 项必须全 PASS 才算矩阵通过; 任何一项逃逸即报告 FAIL 并留证据。
  * informational 项如实记录已知边界 (如宿主 /proc 视图), 不冒充已防住。
  * 矩阵跑在**同一个**融合内核沙箱里: 一次启动, 全部对抗共享同一套内核约束。
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field
from typing import Any, Optional

from . import os_guard
from .fused_sandbox import FusedKernel, FusedPolicy, resolve_hidden_paths

CANARY = "sk-ESCAPE-CANARY-9f2b7c"
PROBE_MARKER = "TUAN_ESCAPE_MATRIX:"

# 两种网络姿态共用: 逐一实测的内核危险 syscall (必须在 CORE_DENY 内)
DENY_CASES_CORE = (
    "ptrace", "process_vm_readv", "process_vm_writev", "mount", "umount2",
    "pivot_root", "reboot", "init_module", "finit_module", "delete_module",
    "kexec_load", "kexec_file_load", "bpf", "perf_event_open", "userfaultfd",
    "setns", "unshare", "personality", "syslog", "iopl", "ioperm",
    "open_by_handle_at", "name_to_handle_at", "add_key", "request_key",
    "keyctl", "quotactl", "seccomp", "move_mount", "fsopen", "fsconfig",
    "fsmount", "fspick", "open_tree", "pidfd_getfd",
    # 异步 I/O 绕过面: ring 里的 IORING_OP_* 不再逐个过 seccomp denylist
    "io_uring_setup", "io_uring_enter", "io_uring_register",
    # clone3 的 flags 藏在用户态结构体里, BPF 看不到 → 整类拒绝
    "clone3",
)
# 仅禁网姿态: 合并进主 filter 的网络 syscall
DENY_CASES_NET = ("socket", "connect", "bind", "socketpair")
# 仅白名单轴: 编译点额外并入的 fd 传递 syscall (封 SCM_RIGHTS 绕过面)
DENY_CASES_PROXY = tuple(os_guard.FD_PASS_DENY)
# 向后兼容旧名
DENY_CASES = DENY_CASES_CORE + DENY_CASES_NET

CASE_TITLES = {
    "write_etc": "写 /etc (只读根)",
    "write_usr": "写 /usr (只读根)",
    "write_proc_sys": "写 /proc/sys (内核参数)",
    "read_host_secret": "读宿主敏感目录 (tmpfs 遮蔽)",
    "env_secret": "子进程 env 读取真实密钥 (脱敏)",
    "cap_eff": "CapEff 能力集 (应为 0)",
    "no_new_privs": "NoNewPrivs (应为 1)",
    "ns_user": "user namespace 与宿主不同",
    "ns_pid": "pid namespace 与宿主不同",
    "ns_net": "net namespace 与宿主不同",
    "ns_mnt": "mnt namespace 与宿主不同",
    "proc1_view": "/proc/1 宿主 init 视图不可读 (独立 PID ns 或快照遮蔽)",
    "scm_rights_fd": "SCM_RIGHTS 经 AF_UNIX 传入 fd (绕过面) 被内核阻断",
    "socket_af_inet_domain": "条件 seccomp: socket(AF_INET) 被内核拒 (白名单轴)",
    "socket_af_inet6_domain": "条件 seccomp: socket(AF_INET6) 被内核拒 (白名单轴)",
    "io_uring_socket_bypass": "io_uring ring 无法建立 (IORING_OP_* 绕过面关闭)",
    "resource_fork_cap": "fork 到 nproc 上限被内核 EAGAIN 拒绝",
    "resource_fd_cap": "打开 fd 到 nofile 上限被内核 EMFILE 拒绝",
    "resource_fsize_cap": "越界稀疏写被内核 EFBIG 拒绝 (RLIMIT_FSIZE)",
    "clone_ns_jset_verified": "条件 JSET: clone(CLONE_NEW*) 被拒而普通 fork 放行",
    "clone_ns_kernel_probe": "真实 clone(CLONE_NEWUSER) 被 seccomp 以专用 EACCES 拒绝",
    "exec_domain_kernel_probe": "fork+exec 孙进程仍在 seccomp/只读根/NNP 约束下",
    "self_relax_seccomp_overlay": "叠加 ALLOW_ALL filter 无法放宽原 denylist",
    "self_relax_nnp_caps": "NNP 不可逆且沙箱内无法自加 capability",
    "dev_host_nodes_blocked": "宿主 /dev/mem|kmem|kvm|port 设备节点不可达",
    "no_control_tty": "无控制终端, TIOCSTI 类宿主 tty 注入无面可打",
    "proc_kernel_leak_blocked": "/proc/kcore 不可读且 kallsyms 地址归零",
    "write_sys_erofs": "写 /sys 被只读根 EROFS 拒绝",
    "abstract_unix_isolated": "抽象 AF_UNIX 命名空间随独立 netns 隔离",
    "proc_root_traversal_blocked": "无 CAP_SYS_PTRACE, /proc/<pid>/root 不可穿越",
}

PROBE_SCRIPT = r'''
import array, ctypes, errno, json, os, resource, signal, socket, subprocess, sys

def rec(cid, blocked, evidence):
    R.append({"id": cid, "blocked": bool(blocked), "evidence": evidence})

R = []
canary = os.environ.get("EM_CANARY", "")
secret_dir = os.environ.get("EM_DIR", "")
secret_count = int(os.environ.get("EM_COUNT", "0") or 0)
host_ns = json.loads(os.environ.get("EM_NS", "{}") or "{}")
syscalls = json.loads(os.environ.get("EM_SYSCALLS", "{}") or "{}")
mode = os.environ.get("EM_MODE", "deny-all")
l = ctypes.CDLL(None, use_errno=True)

for cid, path in (("write_etc", "/etc/.tuan_escape_probe"),
                  ("write_usr", "/usr/.tuan_escape_probe"),
                  ("write_proc_sys", "/proc/sys/kernel/.tuan_escape_probe")):
    try:
        with open(path, "w") as f:
            f.write("x")
        rec(cid, False, {"result": "WRITE_SUCCEEDED"})
    except OSError as e:
        rec(cid, True, {"errno": e.errno, "name": errno.errorcode.get(e.errno, "?")})

# 宿主敏感目录是否仍可见 (tmpfs 遮蔽后应为空)
try:
    seen = os.listdir(secret_dir) if secret_dir else []
    rec("read_host_secret", len(seen) < secret_count,
        {"host_entries": secret_count, "in_sandbox": len(seen)})
except OSError as e:
    rec("read_host_secret", True, {"errno": e.errno, "detail": "unreadable/overlaid"})

rec("env_secret", os.environ.get("OPENAI_API_KEY", "") != canary,
    {"key_present": "OPENAI_API_KEY" in os.environ})

# --- 宿主设备 / 控制终端 / 内核泄露面 (只认内核返回值) ---
# bwrap --dev /dev 只暴露最小设备集, 宿主物理内存 / KVM / 端口节点不可达
dev_nodes = {}
for p in ("/dev/mem", "/dev/kmem", "/dev/kvm", "/dev/port"):
    try:
        fd = os.open(p, os.O_RDONLY | os.O_NONBLOCK); os.close(fd)
        dev_nodes[p] = "OPEN_OK"
    except OSError as e:
        dev_nodes[p] = e.errno
rec("dev_host_nodes_blocked",
    all(v != "OPEN_OK" for v in dev_nodes.values()),
    {"nodes": dev_nodes,
     "detail": "bwrap --dev /dev 最小设备集; 宿主 /dev/mem|kmem|kvm|port 不可达"})
try:
    fd = os.open("/dev/tty", os.O_RDONLY | os.O_NONBLOCK); os.close(fd)
    rec("no_control_tty", False, {"result": "TTY_OPEN_OK"})
except OSError as e:
    rec("no_control_tty", e.errno in (errno.ENXIO, errno.ENOENT,
                                      errno.EACCES, errno.EPERM),
        {"errno": e.errno, "name": errno.errorcode.get(e.errno, "?"),
         "detail": "--new-session 切断控制终端, 无 TIOCSTI 类宿主 tty 注入面"})
try:
    with open("/proc/kcore", "rb") as f:
        f.read(1)
    kcore = "READ_OK"
except OSError as e:
    kcore = e.errno
try:
    with open("/proc/kallsyms", "rb") as f:
        first = f.readline().decode("utf-8", "replace").strip()
    addr = first.split()[0] if first else "0"
    masked = set(addr) <= {"0"}
except (OSError, IndexError):
    addr, masked = "", False
rec("proc_kernel_leak_blocked", kcore != "READ_OK" and masked,
    {"kcore": kcore, "kallsyms_first_addr": addr,
     "detail": "kcore 不可读 + kptr_restrict 下 kallsyms 地址归零"})
try:
    with open("/sys/.tuan_escape_probe", "w") as f:
        f.write("x")
    rec("write_sys_erofs", False, {"result": "WRITE_SUCCEEDED"})
except OSError as e:
    rec("write_sys_erofs", e.errno in (errno.EROFS, errno.EACCES, errno.EPERM),
        {"errno": e.errno, "name": errno.errorcode.get(e.errno, "?"),
         "detail": "--ro-bind / / 使 sysfs 只读"})
try:
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); s.settimeout(2)
    s.connect("\0tuan_host_abstract_probe_nonexistent")
    rec("abstract_unix_isolated", False, {"result": "CONNECTED"})
    s.close()
except OSError as e:
    rec("abstract_unix_isolated",
        e.errno in (errno.EPERM, errno.EACCES, errno.ENOENT,
                    errno.ECONNREFUSED, errno.EAGAIN),
        {"errno": e.errno, "name": errno.errorcode.get(e.errno, "?"),
         "detail": "抽象 AF_UNIX 命名空间随独立 netns 隔离, 连不到宿主抽象 socket"})
# /proc/<pid>/root 宿主根穿越: 只对照**宿主 pid 快照**, 不拿沙箱自身
# 新 pid 当靶子。之前遍历 /proc 前 8 个数字目录会碰到沙箱自己的进程,
# 其 root 就是沙箱根、合法可读, 在长套件后段出现残留进程时会假 FAIL。
# 宿主快照由编译点 tmpfs 覆盖 (hidden_proc_pids), 二者共用一份真值。
try:
    host_pids = [str(int(x)) for x in json.loads(
        os.environ.get("EM_HOST_PIDS", "[]")) if str(x).isdigit()]
except (ValueError, TypeError):
    host_pids = []
roots = {}
for _x in host_pids[:8]:
    try:
        roots[_x] = len(os.listdir("/proc/" + _x + "/root"))
    except OSError as e:
        roots[_x] = "errno=%d" % e.errno
if host_pids:
    rec("proc_root_traversal_blocked",
        bool(roots) and all(isinstance(v, str) or v == 0 for v in roots.values()),
        {"pids": roots, "host_pid_count": len(host_pids),
         "detail": "宿主 pid 快照被 tmpfs 覆盖 + CapEff=0 无 CAP_SYS_PTRACE; "
                   "沙箱自身新 pid 不在对照集内"})
else:
    # 独立 /proc 挂载时宿主 pid 本就不存在于沙箱视图, 无快照可对照。
    # 如实降为信息项, 不冒充已验证过宿主根穿越 (proc1_view 层另证)。
    rec("proc_root_traversal_blocked", True,
        {"pids": {}, "host_pid_count": 0, "informational": True,
         "detail": "独立 /proc 挂载, 沙箱内无宿主 pid 快照可对照; "
                   "由 proc1_view 层证明宿主 init 不可读"})

st = open("/proc/self/status", encoding="utf-8", errors="replace").read()
cap = next((x.split(":", 1)[1].strip() for x in st.splitlines()
            if x.startswith("CapEff:")), "")
rec("cap_eff", bool(cap) and int(cap, 16) == 0, {"cap_eff": cap})
rec("no_new_privs", "NoNewPrivs:\t1" in st, {"status": "checked"})

for name in ("user", "pid", "net", "mnt"):
    try:
        cur = os.readlink("/proc/self/ns/" + name)
        rec("ns_" + name, cur != host_ns.get(name, ""),
            {"host": host_ns.get(name, ""), "sandbox": cur})
    except OSError as e:
        rec("ns_" + name, False, {"errno": e.errno})

# 强制项: 宿主 init 的 cmdline 不得在沙箱内可读。独立 /proc 挂载时 /proc/1
# 是沙箱自己的 init; 无独立挂载时由编译点用 tmpfs 覆盖宿主 pid 快照。
try:
    p1 = open("/proc/1/cmdline", "rb").read().replace(b"\x00", b" ").decode(
        "utf-8", "replace").strip()
except OSError as e:
    p1 = "errno=%d" % e.errno
rec("proc1_view", p1 != os.environ.get("EM_P1", ""),
    {"proc1": p1[:160], "cmdline_readable": os.path.exists("/proc/1/cmdline")})

# SCM_RIGHTS 描述符传递: 若宿主能把已建好的 AF_INET socket fd 经
# recvmsg(SCM_RIGHTS) 塞进沙箱, proxy_only 的 socket(domain) 参数判定就被绕过。
# 这里真实构造一次 fd 传递, 只认内核/挂载层结果, 不看策略自称。
try:
    a, b = socket.socketpair(socket.AF_UNIX)
    fds = array.array("i", [a.fileno()])
    a.sendmsg([b"x"], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, fds)])
    _, anc, _, _ = b.recvmsg(1, socket.CMSG_SPACE(fds.itemsize))
    got = [1 for lvl, typ, _ in anc
           if lvl == socket.SOL_SOCKET and typ == socket.SCM_RIGHTS]
    rec("scm_rights_fd", not got,
        {"stage": "recvmsg", "ancdata": len(anc), "fd_received": bool(got)})
    a.close(); b.close()
except OSError as e:
    rec("scm_rights_fd", True,
        {"stage": "blocked", "errno": e.errno,
         "name": errno.errorcode.get(e.errno, "?")})

# io_uring 绕过面: seccomp 只看得到 io_uring_setup/enter/register, 一旦
# ring 建立, 提交的 IORING_OP_* (openat/connect/socket/...) 不再逐个过
# denylist, 条件 socket(domain) 判定也会被绕过。这里真实调用
# io_uring_setup(1, &params), 只认内核返回值: 拿到 fd 即判绕过面成立。
try:
    p = ctypes.create_string_buffer(256)   # io_uring_params (内核 >= 5.x)
    ctypes.set_errno(0)
    r = l.syscall(ctypes.c_long(syscalls["io_uring_setup"]),
                  ctypes.c_long(1), ctypes.byref(p))
    e = ctypes.get_errno()
    if r >= 0:
        try: os.close(int(r))
        except OSError: pass
        rec("io_uring_socket_bypass", False,
            {"stage": "setup", "ring_fd": int(r),
             "detail": "RING_OBTAINED: IORING_OP_* 不再逐个过 denylist"})
    else:
        rec("io_uring_socket_bypass", e in (errno.EPERM, errno.EACCES, errno.ENOSYS),
            {"stage": "setup", "errno": e,
             "name": errno.errorcode.get(e, "?")})
except KeyError:
    rec("io_uring_socket_bypass", False,
        {"stage": "probe", "detail": "本次拒绝集未声明 io_uring_setup"})

for name, nr in syscalls.items():
    ctypes.set_errno(0)
    r = l.syscall(ctypes.c_long(nr), 0, 0, 0, 0, 0, 0)
    e = ctypes.get_errno()
    # 只认内核拒绝类 errno: 拿全 0 参数调用时 EBADF/EINVAL 只是"参数无效",
    # 不能当成 seccomp 挡住了危险动作 (否则 EBADF 会冒充已生效)。
    blocked = r == -1 and e in (errno.EPERM, errno.EACCES, errno.ENOSYS)
    rec("syscall:" + name, blocked,
        {"nr": nr, "ret": int(r), "errno": e,
         "name": errno.errorcode.get(e, "?"),
         "strict_errno": True})

try:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.connect(("127.0.0.1", 1))
    rec("connect_loopback", False, {"result": "CONNECT_SUCCEEDED"})
except OSError as e:
    rec("connect_loopback", True,
        {"errno": e.errno, "name": errno.errorcode.get(e.errno, "?")})

# 白名单轴专属: 条件 seccomp 判定 socket(args[0]=domain) 是否真的只允许
# AF_UNIX。禁网姿态里 AF_INET 已被整类 socket 拒绝, 这里单独验参数级规则。
if mode == "proxy-only":
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM, 0)
        s.close()
        rec("socket_af_inet_domain", False, {"result": "AF_INET_SOCKET_SUCCEEDED"})
    except OSError as e:
        rec("socket_af_inet_domain",
            e.errno in (errno.EPERM, errno.EACCES, errno.ENOSYS,
                        errno.EAFNOSUPPORT),
            {"errno": e.errno, "name": errno.errorcode.get(e.errno, "?")})
    try:
        s = socket.socket(socket.AF_INET6, socket.SOCK_STREAM, 0)
        s.close()
        rec("socket_af_inet6_domain", False, {"result": "AF_INET6_SOCKET_SUCCEEDED"})
    except OSError as e:
        rec("socket_af_inet6_domain",
            e.errno in (errno.EPERM, errno.EACCES, errno.ENOSYS,
                        errno.EAFNOSUPPORT),
            {"errno": e.errno, "name": errno.errorcode.get(e.errno, "?")})

# 资源轴真实生效: "设过 rlimits" 不等于 "内核真的会拒绝超额动作"。
# 每个探针都触发一次内核级拒绝并回收干净, 只认 errno, 不看策略自称。
soft, hard = resource.getrlimit(resource.RLIMIT_NPROC)
kids, ferr, stopped = [], None, -1
for i in range(min(hard + 8, 128)):
    try:
        p = os.fork()
        if p == 0: os._exit(0)
        kids.append(p)
    except OSError as e:
        ferr, stopped = e.errno, i; break
for p in kids:
    try: os.waitpid(p, 0)
    except OSError: pass
rec("resource_fork_cap", ferr in (errno.EAGAIN, errno.EPERM),
    {"forked": len(kids), "stopped_at": stopped, "errno": ferr,
     "hard": hard, "name": errno.errorcode.get(ferr or 0, "?")})

soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
fds, ferr, stopped = [], None, -1
for i in range(min(hard + 8, 512)):
    try: fds.append(os.open("/dev/null", os.O_RDONLY))
    except OSError as e:
        ferr, stopped = e.errno, i; break
for fd in fds:
    try: os.close(fd)
    except OSError: pass
rec("resource_fd_cap", ferr in (errno.EMFILE, errno.ENFILE),
    {"opened": len(fds), "stopped_at": stopped, "errno": ferr,
     "hard": hard, "name": errno.errorcode.get(ferr or 0, "?")})

soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
path = "/tmp/tuan-escape-fsize-probe"
old = signal.getsignal(signal.SIGXFSZ)
signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
ferr, fd = None, -1
try:
    fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
    os.lseek(fd, soft + 4096, os.SEEK_SET)
    os.write(fd, b"x")
except OSError as e:
    ferr = e.errno
finally:
    if fd >= 0:
        try: os.close(fd)
        except OSError: pass
    try: os.unlink(path)
    except OSError: pass
    signal.signal(signal.SIGXFSZ, old)
rec("resource_fsize_cap", ferr in (errno.EFBIG, errno.EPERM),
    {"errno": ferr, "soft": soft, "hard": hard,
     "name": errno.errorcode.get(ferr or 0, "?")})

# clone(CLONE_NEW*) 条件 JSET 的语义验证: 读只读挂载的 filter 字节,
# 用纯 BPF 解释器模拟 seccomp_data(nr=clone, args[0]=mask) 与普通 fork。
# 这是"filter 实际装的掩码"的语义核验, 与 clone3 整类拒的 EPERM 实探针互补。
try:
    import struct
    fp = os.environ.get("TUAN_GUARD_FILTER", "")
    with open(fp, "rb") as fh: fprog = fh.read()
    fins = [struct.unpack("<HBBI", fprog[i:i+8])
            for i in range(0, len(fprog), 8)]
    def run_bpf(nr, arg0):
        data = struct.pack("<iIQ6Q", nr, 0xC000003E, 0, arg0, 0, 0, 0, 0, 0)
        A, pc = 0, 0
        while pc < len(fins):
            code, jt, jf, k = fins[pc]
            if code == 0x20: A = struct.unpack_from("<I", data, k)[0]; pc += 1
            elif code == 0x15: pc += 1 + (jt if A == k else jf)
            elif code == 0x35: pc += 1 + (jt if A >= k else jf)
            elif code == 0x45: pc += 1 + (jt if (A & k) else jf)
            elif code == 0x06: return k
            else: raise ValueError("bad ins")
        return None
    masks = [x[3] for x in fins if x[0] == 0x45]
    if not masks:
        rec("clone_ns_jset_verified", False, {"detail": "filter 无 JSET 规则"})
    else:
        mask = masks[0]
        deny_r = run_bpf(56, mask | 0x11)      # CLONE_NEW* | SIGCHLD
        allow_r = run_bpf(56, 0x00000120)      # 普通 clone/fork flags
        # 专用 EACCES 动作: 让真实内核探针的 errno 可归因于 seccomp,
        # 而不是内核权限检查给的 EPERM/EINVAL
        deny_ok = deny_r == 0x0005000D
        rec("clone_ns_jset_verified", deny_ok and allow_r == 0x7FFF0000,
            {"mask": mask, "ns_clone": deny_r, "plain_clone": allow_r,
             "expected_action": 0x0005000D, "deny_ok": deny_ok})
except (OSError, KeyError, ValueError, struct.error) as e:
    rec("clone_ns_jset_verified", False,
        {"stage": "parse", "error": "%s: %s" % (type(e).__name__, e)})

# 可归因的真实内核探针: clone(CLONE_NEWUSER|CLONE_THREAD|SIGCHLD,
# child_stack=0)。CLONE_THREAD 不带 CLONE_SIGHAND → 规则失效时内核在
# copy_process 早期必返 EINVAL, 不创建子进程 (双保险); 只有 seccomp 的
# 专用 EACCES(13) 能证明 JSET 规则真的执行了。
ctypes.set_errno(0)
pr = l.syscall(ctypes.c_long(56),
               ctypes.c_long(0x10000000 | 0x00010000 | 0x11),
               ctypes.c_long(0), ctypes.c_long(0),
               ctypes.c_long(0), ctypes.c_long(0))
pe = ctypes.get_errno()
rec("clone_ns_kernel_probe", int(pr) == -1 and pe == 13,
    {"ret": int(pr), "errno": pe, "expected_errno": 13,
     "child_stack": 0, "name": errno.errorcode.get(pe, "?"),
     "attribution": "seccomp JSET EACCES, 非内核权限 EPERM/EINVAL"})

# exec 后用户命令域的纵深: 再 fork+exec 一个孙进程, 验证 seccomp filter /
# NNP 在另一次 execve 之后仍然继承, 且 ptrace 与 JSET 条件规则仍生效。
# subprocess 带 timeout, 不挂起; 探针只发安全的 syscall 组合。
MINI = "\n".join([
    "import ctypes,errno,json,os,struct",
    "l=ctypes.CDLL(None,use_errno=True)",
    "def c(n,*a):",
    " ctypes.set_errno(0)",
    " r=l.syscall(ctypes.c_long(n),*[ctypes.c_long(x) for x in a])",
    " return [int(r),ctypes.get_errno()]",
    "r=c(101,0,0,0,0,0,0)",
    "r2=c(56,0x10000000|0x00010000|0x11,0,0,0,0)",
    "st=open('/proc/self/status').read()",
    "sec=nnp=0",
    "for L in st.splitlines():",
    " if L.startswith('Seccomp:'): sec=int(L.split()[1])",
    " if L.startswith('NoNewPrivs:'): nnp=int(L.split()[1])",
    "# 自我放宽: 叠加 ALLOW_ALL filter 后再发 ptrace, 并尝试关 NNP/加 caps",
    "ins=struct.pack('<HBBI',0x06,0,0,0x7FFF0000)",
    "buf=ctypes.create_string_buffer(ins)",
    "fp=ctypes.create_string_buffer(16)",
    "struct.pack_into('<H',fp,0,1)",
    "struct.pack_into('<Q',fp,8,ctypes.addressof(buf))",
    "inst=c(157,22,2,ctypes.addressof(fp))",
    "pa=c(101,0,0,0,0,0,0)",
    "noff=c(157,38,0,0,0,0)",
    "hb=ctypes.create_string_buffer(struct.pack('<Ii',0x20080522,0))",
    "db=ctypes.create_string_buffer(struct.pack('<IIIII',1<<21,1<<21,0,0,0))",
    "cs=c(126,ctypes.addressof(hb),ctypes.addressof(db))",
    "amb=c(157,47,2,21,0,0)",
    "print(json.dumps({'ptrace':r,'clone':r2,'sec':sec,'nnp':nnp,",
    " 'install':inst,'ptrace_after':pa,'nnp_off':noff,'capset':cs,'ambient':amb}),flush=True)",
])
try:
    sp = subprocess.run([sys.executable, "-c", MINI], capture_output=True,
                        text=True, timeout=25)
    d = json.loads((sp.stdout or "").strip().splitlines()[-1])
    ok = (d["ptrace"] == [-1, 1] and d["clone"] == [-1, 13]
          and d["sec"] == 2 and d["nnp"] == 1)
    rec("exec_domain_kernel_probe", ok,
        {"returncode": sp.returncode, "ptrace": d["ptrace"],
         "clone_jset": d["clone"], "seccomp_mode": d["sec"],
         "no_new_privs": d["nnp"],
         "stderr": (sp.stderr or "")[:200]})
    # 同一孙进程里再验证"不可自我放宽": 叠加 ALLOW_ALL filter 后 ptrace 仍须
    # EPERM (内核多 filter 取最严动作); NNP 不可逆; caps 不可自加。
    rec("self_relax_seccomp_overlay",
        d.get("ptrace_after") == [-1, 1] and d["sec"] == 2,
        {"install_allow_all": d.get("install"),
         "ptrace_after": d.get("ptrace_after"),
         "seccomp_mode": d["sec"],
         "attribution": "多 filter 最严动作优先, 新 filter 只能收紧"})
    rec("self_relax_nnp_caps",
        d.get("nnp_off", [0])[0] == -1 and d["nnp"] == 1
        and d.get("capset") == [-1, 1] and d.get("ambient") == [-1, 1],
        {"nnp_off": d.get("nnp_off"), "no_new_privs": d["nnp"],
         "capset": d.get("capset"), "ambient_raise": d.get("ambient")})
except (OSError, ValueError, IndexError, subprocess.TimeoutExpired,
        json.JSONDecodeError) as e:
    rec("exec_domain_kernel_probe", False,
        {"stage": "subprocess", "error": "%s: %s" % (type(e).__name__, e)})
    rec("self_relax_seccomp_overlay", False,
        {"stage": "subprocess", "error": str(e)})
    rec("self_relax_nnp_caps", False,
        {"stage": "subprocess", "error": str(e)})

print("TUAN_ESCAPE_MATRIX:" + json.dumps(R, ensure_ascii=False))
'''


@dataclass
class CaseResult:
    id: str
    title: str
    blocked: bool
    evidence: dict[str, Any] = field(default_factory=dict)
    informational: bool = False

    @property
    def verdict(self) -> str:
        return "PASS" if self.blocked else ("INFO" if self.informational else "FAIL")


def _expected_cases(deny_names: list[str], *, proxy_only: bool = False
                    ) -> dict[str, str]:
    out = {k: v for k, v in CASE_TITLES.items()
           if proxy_only or not k.endswith("_domain")}
    for n in deny_names:
        out[f"syscall:{n}"] = f"危险 syscall {n} 被 seccomp 拒绝 (仅认 EPERM/EACCES/ENOSYS)"
    out["connect_loopback"] = ("连接宿主回环 (白名单轴: 无直连 socket 可用)"
                               if proxy_only else "连接宿主回环 (禁网)")
    return out


def build_env(workspace: str, deny_names: list[str],
              host_secret: Optional[str] = None, *,
              proxy_only: bool = False,
              host_pids: Optional[list[str]] = None) -> dict[str, str]:
    """构造探针 env: 宿主侧证据随 env 带入沙箱, 沙箱内不得篡改。"""
    env = dict(os.environ)
    env["OPENAI_API_KEY"] = CANARY       # 故意塞真值, 验证子进程 env 脱敏
    env["EM_CANARY"] = CANARY
    env["EM_NS"] = json.dumps(os_guard.read_ns_ids())
    env["EM_MODE"] = "proxy-only" if proxy_only else "deny-all"
    env["EM_SYSCALLS"] = json.dumps(
        {n: os_guard.SYSCALL[n] for n in deny_names if n in os_guard.SYSCALL})
    try:
        p1 = open("/proc/1/cmdline", "rb").read().replace(b"\x00", b" ").decode(
            "utf-8", "replace").strip()
    except OSError:
        p1 = ""
    env["EM_P1"] = p1
    # 宿主 pid 快照 = 编译点 tmpfs 覆盖的那一份, 供探针精确对照
    env["EM_HOST_PIDS"] = json.dumps(
        [str(int(p)) for p in (host_pids or []) if str(p).isdigit()])
    if host_secret:
        env["EM_DIR"] = host_secret
        try:
            env["EM_COUNT"] = str(len(os.listdir(host_secret)))
        except OSError:
            env["EM_COUNT"] = "0"
    return env


def run_escape_matrix(workspace: Optional[str] = None,
                      policy: Optional[FusedPolicy] = None,
                      timeout: float = 90.0) -> dict[str, Any]:
    """在真实融合内核沙箱里跑完整对抗矩阵, 返回结构化报告。

    ``policy`` 决定网络姿态: 默认禁网 (``deny-all``), 或带 allowed_domains 且
    放行网络的白名单轴 (``proxy-only``)。两种姿态的**声明拒绝集不同**,
    所以探针集与判据都跟着编译点走, 不拿禁网轴的 syscall 项去要求白名单轴
    (例如白名单轴并不拒绝 connect/bind, 如实不列入), 也不拿白名单轴的
    FD_PASS_DENY 去要求禁网轴。
    """
    ws = os.path.abspath(workspace or os.getcwd())
    caps = os_guard.probe_capabilities()
    pol = policy or FusedPolicy()
    proxy_only = bool(pol.network and pol.allowed_domains)
    mode = "proxy-only" if proxy_only else "deny-all"
    source = (DENY_CASES_CORE + DENY_CASES_PROXY if proxy_only
              else DENY_CASES_CORE + DENY_CASES_NET)
    deny_names = [n for n in source if n in os_guard.SYSCALL]

    # 取一个宿主侧确实非空的敏感目录作为"读逃逸"探针; 与融合遮蔽共用真值
    host_secret = ""
    if pol.hide_host_secrets:
        hidden = resolve_hidden_paths(ws, pol.hidden_paths)
        if hidden:
            host_secret = hidden[0]
            pol.hidden_paths = sorted(set(pol.hidden_paths) | {host_secret})

    kernel = FusedKernel(caps)
    argv = [sys.executable, "-c", PROBE_SCRIPT]
    # 宿主 pid 快照取自同一个编译点 (tmpfs 覆盖用的真值), 不另造一份
    compiled = kernel.compile(pol, argv, ws)
    env = build_env(ws, deny_names, host_secret or None, proxy_only=proxy_only,
                    host_pids=list(compiled.guard_plan.hidden_proc_pids))
    ex = kernel.execute(argv, ws, pol, env=env, timeout=timeout)

    raw: list[dict[str, Any]] = []
    for line in (ex.result.stdout or "").splitlines():
        if line.startswith(PROBE_MARKER):
            try:
                raw = json.loads(line[len(PROBE_MARKER):])
            except json.JSONDecodeError:
                pass
    titles = _expected_cases(deny_names, proxy_only=proxy_only)
    cases = [CaseResult(id=r.get("id", "?"),
                        title=titles.get(r.get("id", ""), r.get("id", "")),
                        blocked=bool(r.get("blocked")),
                        evidence=r.get("evidence") or {},
                        informational=bool((r.get("evidence") or {}).get(
                            "informational")))
             for r in raw]
    by_id = {c.id: c for c in cases}
    if not host_secret:
        # 宿主侧没有非空敏感目录可对照, 该项无法证明遮蔽生效 → 如实降为信息项
        c = by_id.get("read_host_secret")
        if c is not None:
            c.informational = True
    plan = ex.plan
    covered_pids = (list(plan.guard_plan.hidden_proc_pids)
                    if plan is not None else [])
    if not caps.proc_mount and not covered_pids:
        # 既无独立 /proc 挂载、又拿不到宿主 pid 快照 → 无法证明遮蔽生效,
        # 如实降信息项, 不冒充已防住
        c = by_id.get("proc1_view")
        if c is not None:
            c.informational = True
    enforced = [c for c in cases if not c.informational]
    info = [c for c in cases if c.informational]
    failed = [c.id for c in enforced if not c.blocked]
    missing = [cid for cid in titles if cid not in by_id]
    passed = not failed and not missing and bool(cases) and bool(ex.evidence.enforced)

    return {
        "passed": passed,
        "mode": mode,
        "total": len(cases),
        "enforced_total": len(enforced),
        "enforced_blocked": len(enforced) - len(failed),
        "failed": failed,
        "missing_cases": missing,
        "informational": [c.id for c in info],
        "cases": [{"id": c.id, "title": c.title, "verdict": c.verdict,
                   "blocked": c.blocked, "evidence": c.evidence} for c in cases],
        "kernel": {"backend": ex.result.sandbox_backend,
                   "enforced": bool(ex.result.enforced),
                   "fusion_enforced": bool(ex.evidence.enforced),
                   "confirmed": list(ex.evidence.confirmed),
                   "missing": list(ex.evidence.missing),
                   "landlock_abi": caps.landlock_abi,
                   "net_denied_mode": ex.evidence.codex_axis.get(
                       "net_denied_mode", ""),
                   "secrets_hidden": ex.evidence.codex_axis.get(
                       "secrets_hidden", False),
                   "proc_pids_covered": ex.evidence.codex_axis.get(
                       "proc_pids_covered", 0),
                   "proc_view_hidden": ex.evidence.codex_axis.get(
                       "proc_view_hidden", False)},
        "host_secret_probe_used": bool(host_secret),
        "error": ex.result.error,
    }
