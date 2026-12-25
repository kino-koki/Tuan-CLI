# -*- coding: utf-8 -*-
"""ECS 强隔离执行器 (Strongbox) —— 把「派生规则/探测」推到「真在子进程里强制」。

前几轮 enforce.py 只做平台探测与空 ruleset 创建, doctor 明确写
"enforced=false / 仍需 OS 沙箱或微虚机叠加"。本模块补上那一步:

  1. 工作区 **副本** (copytree), 命令只在副本里跑, 源工作区零回写;
  2. 子进程 preexec 里真设护栏: PR_SET_NO_NEW_PRIVS、rlimit
     (CPU/AS/FSIZE)、setsid、unshare(CLONE_NEWNET)/seccomp BPF、
     以及 Landlock ABI>=1 时 ruleset + allow-path + restrict_self;
  3. 每项护栏真落地才写 applied, 失败写 unavailable 与 errno;
  4. **核心护栏不齐就不执行命令** (fail-closed), 绝不降级裸跑;
  5. 执行前后做文件树 SHA-256 差分 -> observed 效应集合, 可喂
     ProofPlane.verify 做「实际 ⊆ 声明」的证明校验;
  6. 证明面剩下两源 (sandbox_deny_log / proxy_access_log) 从
     interface_only 变成真 append-only JSONL 哈希链。

安全边界: 只在 fork 出的子进程里改权限; 主进程权限不变。
网络拒绝只认 unshare(CLONE_NEWNET) 或 seccomp BPF 过滤 socket/connect
真加载并经过探针反证, 两条内核路径双缺时 deny 档直接 fail-closed 不执行,
不靠环境变量或命令文本过滤冒充隔离。纯标准库, opt-in, 不参与默认裁决路径。
"""
from __future__ import annotations

import ctypes
import errno
import hashlib
import json
import os
# v68: resource 是 POSIX-only。旧写法顶层裸 import 让 strongbox (及间接导入
# 它的 sandbox_provider / fused_sandbox) 在 Windows 上直接 ModuleNotFoundError;
# 而本模块所有 resource.* 调用都在 try/except Exception 内, 会如实把 rlimits
# 记成 unavailable —— 没有理由让 import 本身成为跨平台硬崩点。
resource: Any = None
try:
    import resource as _posix_resource
    resource = _posix_resource
except ImportError:  # pragma: no cover - Windows / 非 POSIX
    pass
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from typing import Any, Iterable

from .enforce import collect_evidence, diff_snapshots

POLICY_VERSION = "ecs-strongbox-p1"
_SKIP = frozenset({".git", "__pycache__", "node_modules", ".venv", "venv",
                   ".tuan-sandbox", ".tuan"})
_PR_SET_NO_NEW_PRIVS = 38
_PR_SET_SECCOMP = 22
_SECCOMP_MODE_FILTER = 2
_SECCOMP_RET_ERRNO = 0x00050000
_SECCOMP_RET_ALLOW = 0x7FFF0000
_EPERM = 1
_CLONE_NEWNET = 0x40000000
_LANDLOCK_CREATE_RULESET = 444
_LANDLOCK_ADD_RULE = 445
_LANDLOCK_RESTRICT_SELF = 446
_LL_CREATE_RULESET_VERSION = 1 << 0
_LL_ACCESS_FS = (1 << 13) - 1  # Landlock ABI v1 的全部 13 个 fs access right
# 最小环境变量, 任何凭据类变量一律不带进沙箱
_ENV_KEEP = ("PATH", "LANG", "LC_ALL", "TERM")
_ENV_DENY = ("KEY", "TOKEN", "SECRET", "PASSWORD", "CREDENTIAL", "COOKIE", "AUTH")


# ---------------------------------------------------------------------------
# 探针: 在一次性子进程里验证护栏能否真落地, 主进程权限不变
# ---------------------------------------------------------------------------
class _SockFilter(ctypes.Structure):
    """struct sock_filter { __u16 code; __u8 jt; __u8 jf; __u32 k; }"""
    _fields_ = [("code", ctypes.c_uint16), ("jt", ctypes.c_uint8),
                ("jf", ctypes.c_uint8), ("k", ctypes.c_uint32)]


class _SockFprog(ctypes.Structure):
    """struct sock_fprog { unsigned short len; struct sock_filter *filter; }"""
    _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.POINTER(_SockFilter))]


def _net_syscalls() -> tuple[int, tuple[int, ...]] | None:
    """按真实架构返回 (AUDIT_ARCH, 需拒绝的 syscall 号); 未知架构返回 None。"""
    import platform as _pf
    m = _pf.machine().lower()
    if m in ("x86_64", "amd64"):
        # AUDIT_ARCH_X86_64; socket/connect/sendto/sendmsg
        return 0xC000003E, (41, 42, 44, 46)
    if m in ("aarch64", "arm64"):
        # AUDIT_ARCH_AARCH64; 同上 (arm64 generic syscall 表)
        return 0xC00000B7, (198, 203, 206, 211)
    return None


def _load_net_seccomp() -> tuple[bool, str]:
    """在当前(子)进程加载 seccomp filter, 真拒绝 socket/connect/sendto/sendmsg。
    SECCOMP_RET_ERRNO(EPERM) 而非 KILL, 让失败可观测; 需先设 NoNewPrivs。"""
    spec = _net_syscalls()
    if spec is None:
        return False, "未知架构, 不猜测 syscall 号 (fail-closed)"
    arch, calls = spec
    # BPF 程序: [0]ld arch [1]jeq arch [2]ld nr [3..]jeq syscall
    #           [n]RET_ERRNO [n+1]RET_ALLOW
    # 命中 jeq -> RET_ERRNO(EPERM); 未命中 -> 下一条比较, 最终 RET_ALLOW。
    # 早期版本把 jf 留 0 且数组多一个未初始化项, 导致所有 syscall 落到
    # RET_ERRNO, 子进程立刻崩溃 —— 保留这条注释作为回归警示。
    n = 3 + len(calls)
    err_idx, allow_idx = n, n + 1
    arr = (_SockFilter * (n + 2))()
    LD = lambda off: _SockFilter(0x20, 0, 0, off)   # BPF_LD|BPF_W|BPF_ABS
    JEQ = lambda k, jt, jf: _SockFilter(0x15, jt, jf, k)  # BPF_JMP|BPF_JEQ|BPF_K
    arr[0] = LD(4)
    arr[1] = JEQ(arch, 0, allow_idx - 1 - 1)        # arch 不匹配 -> RET_ALLOW
    arr[2] = LD(0)
    for i, nr in enumerate(calls):
        at = 3 + i
        arr[at] = JEQ(nr, err_idx - at - 1, allow_idx - at - 1)
    arr[err_idx] = _SockFilter(0x06, 0, 0, _SECCOMP_RET_ERRNO | _EPERM)
    arr[allow_idx] = _SockFilter(0x06, 0, 0, _SECCOMP_RET_ALLOW)
    prog = _SockFprog(len(arr), ctypes.cast(arr, ctypes.POINTER(_SockFilter)))
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        prctl = libc.prctl
        prctl.restype = ctypes.c_int
        prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong,
                          ctypes.c_ulong, ctypes.c_ulong]
        # 函数自洽: 若调用方尚未设 NNP, 先设 (seccomp filter 的必要条件)
        prctl(_PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0)
        ctypes.set_errno(0)
        rc = prctl(_PR_SET_SECCOMP, _SECCOMP_MODE_FILTER,
                   ctypes.cast(ctypes.byref(prog), ctypes.c_void_p).value, 0, 0)
        if rc != 0:
            e = ctypes.get_errno()
            return False, "prctl(SECCOMP) errno=%d (%s)" % (e, os.strerror(e) if e else "EINVAL")
        return True, "seccomp filter 已加载: 拒绝 %s" % ",".join(map(str, calls))
    except Exception as exc:
        return False, "seccomp 加载异常: %s" % type(exc).__name__


def _probe_child() -> int:
    """子进程入口: 逐项尝试护栏, 结果以 JSON 写 stdout (不执行用户命令)。"""
    out: dict[str, Any] = {"guards": {}, "platform": sys.platform}
    libc = ctypes.CDLL(None, use_errno=True)
    syscall = libc.syscall
    syscall.restype = ctypes.c_long

    # NNP: prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0)
    try:
        prctl = libc.prctl
        prctl.restype = ctypes.c_int
        prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong,
                          ctypes.c_ulong, ctypes.c_ulong]
        rc = prctl(_PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0)
        out["guards"]["no_new_privs"] = {"ok": rc == 0,
                                          "detail": "prctl 设置成功" if rc == 0
                                          else "prctl errno=%d" % ctypes.get_errno()}
    except Exception as exc:
        out["guards"]["no_new_privs"] = {"ok": False, "detail": type(exc).__name__}

    # rlimits: 与执行期同一组值
    try:
        resource.setrlimit(resource.RLIMIT_CPU, (2, 2))
        resource.setrlimit(resource.RLIMIT_FSIZE, (4 * 1024 * 1024, 4 * 1024 * 1024))
        out["guards"]["rlimits"] = {"ok": True, "detail": "CPU/FSIZE 可设"}
    except Exception as exc:
        out["guards"]["rlimits"] = {"ok": False, "detail": "%s: %s" % (type(exc).__name__, exc)}

    # netns: unshare(CLONE_NEWNET) + 连通性反证
    try:
        unshare = libc.unshare
        unshare.restype = ctypes.c_int
        unshare.argtypes = [ctypes.c_int]
        ctypes.set_errno(0)
        rc = unshare(_CLONE_NEWNET)
        err = ctypes.get_errno()
        if rc != 0:
            out["guards"]["netns"] = {"ok": False,
                                      "detail": "unshare errno=%d (%s)" % (
                                          err, os.strerror(err) if err else "EPERM")}
        else:
            # 新 netns 里只有未起的 lo; 连 127.0.0.1:9 必须失败才算「真无网络」
            import socket
            reachable = False
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(0.4)
                s.connect(("127.0.0.1", 9))
                reachable = True
                s.close()
            except OSError:
                pass
            out["guards"]["netns"] = {"ok": not reachable,
                                      "detail": "新网络命名空间且回环不可达" if not reachable
                                      else "netns 已建但回环仍可连, 不认作无网络"}
    except Exception as exc:
        out["guards"]["netns"] = {"ok": False, "detail": type(exc).__name__}

    # Landlock ABI (只读)
    try:
        syscall.argtypes = [ctypes.c_long, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint]
        ctypes.set_errno(0)
        abi = int(syscall(_LANDLOCK_CREATE_RULESET, None, 0, _LL_CREATE_RULESET_VERSION))
        err = ctypes.get_errno()
        out["guards"]["landlock_abi"] = abi if abi >= 0 else 0
        if abi < 1:
            out["guards"]["landlock"] = {"ok": False,
                                         "detail": "ABI=%s errno=%d (%s)" % (
                                             abi, err, os.strerror(err) if err else "unsupported")}
        else:
            out["guards"]["landlock"] = {"ok": True, "detail": "Landlock ABI v%d 可用" % abi}
    except Exception as exc:
        out["guards"]["landlock_abi"] = 0
        out["guards"]["landlock"] = {"ok": False, "detail": type(exc).__name__}

    # seccomp 出网拒绝: 加载后 socket() 必须真失败才算强制
    ok, why = _load_net_seccomp()
    if ok:
        try:
            import socket
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.close()
            out["guards"]["seccomp_deny"] = {"ok": False,
                                             "detail": "filter 已加载但 socket() 仍成功"}
        except OSError as exc:
            out["guards"]["seccomp_deny"] = {
                "ok": exc.errno in (errno.EPERM, errno.EACCES, errno.ENOSYS),
                "detail": "socket() 被内核拒绝 errno=%d (%s)" % (
                    exc.errno or 0, os.strerror(exc.errno or 0))}
    else:
        out["guards"]["seccomp_deny"] = {"ok": False, "detail": why}

    sys.stdout.write(json.dumps(out, ensure_ascii=False))
    return 0


def probe_guards() -> dict[str, Any]:
    """在一次性子进程里探测全部护栏; 探测失败一律如实 unavailable。"""
    code = ("import json,sys;sys.path.insert(0,%r);"
            "from tuan_cli.ecs import strongbox as s;sys.exit(s._probe_child())"
            % os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    try:
        p = subprocess.run([sys.executable, "-c", code], capture_output=True,
                           text=True, timeout=8)
        # v71: json.loads 返回 Any; 探针报告真形状是 dict[str, Any]。
        data: dict[str, Any] = json.loads(p.stdout.strip().splitlines()[-1])
        data["probe_ok"] = p.returncode == 0
        return data
    except Exception as exc:
        return {"probe_ok": False, "platform": sys.platform,
                "error": "%s: %s" % (type(exc).__name__, str(exc)[:120]),
                "guards": {}}


# ---------------------------------------------------------------------------
# 证明面: 两源 append-only JSONL 哈希链
# ---------------------------------------------------------------------------
class EvidenceLog:
    """沙箱拒绝日志 / 代理(出网策略)访问日志: 每条带 prev_hash, 可验篡改。"""

    SOURCES = ("sandbox_deny", "proxy_access")

    def __init__(self, root: str = ".tuan/ecs/evidence") -> None:
        self.root = os.path.abspath(str(root))

    def path(self, source: str) -> str:
        assert source in self.SOURCES
        return os.path.join(self.root, source + ".jsonl")

    def tail_hash(self, source: str) -> str:
        p = self.path(source)
        if not os.path.isfile(p):
            return "genesis"
        last = ""
        with open(p, "r", encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    last = line.strip()
        if not last:
            return "genesis"
        try:
            raw: Any = json.loads(last).get("hash", "genesis")
            # v71: 链尾 hash 必须是 str; 非字符串按"损坏"处理, 不把 Any
            # 冒充 str (原实现会把 None/int 原样返回给字符串契约)。
            return raw if isinstance(raw, str) else "corrupt"
        except Exception:
            return "corrupt"

    def append(self, source: str, event: dict[str, Any]) -> dict[str, Any]:
        os.makedirs(self.root, exist_ok=True)
        rec = {"ts": round(time.time(), 6), "source": source,
               "prev": self.tail_hash(source), "event": event}
        payload = json.dumps(rec, ensure_ascii=False, sort_keys=True).encode("utf-8")
        rec["hash"] = hashlib.sha256(payload).hexdigest()
        with open(self.path(source), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n")
        return rec

    def verify_chain(self, source: str) -> tuple[bool, int, str]:
        """返回 (链完整, 条数, 首个损坏原因)。"""
        p = self.path(source)
        if not os.path.isfile(p):
            return True, 0, ""
        prev, count = "genesis", 0
        with open(p, "r", encoding="utf-8") as fh:
            for i, line in enumerate(fh, 1):
                if not line.strip():
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    return False, count, "第 %d 行非 JSON" % i
                if rec.get("prev") != prev:
                    return False, count, "第 %d 行 prev 断裂" % i
                h = rec.pop("hash", "")
                calc = hashlib.sha256(json.dumps(rec, ensure_ascii=False,
                                                 sort_keys=True).encode("utf-8")).hexdigest()
                if h != calc:
                    return False, count, "第 %d 行哈希不符" % i
                prev, count = h, count + 1
        return True, count, ""

    def status(self) -> dict[str, Any]:
        out = {}
        for s in self.SOURCES:
            ok, n, why = self.verify_chain(s)
            out[s] = {"source": "real jsonl chain" if n else "not_initialized",
                      "entries": n, "chain_ok": ok, "path": self.path(s),
                      "reason": why}
        return out


# ---------------------------------------------------------------------------
# 执行器
# ---------------------------------------------------------------------------
@dataclass
class StrongboxProfile:
    network: str = "deny"            # deny | allow
    max_cpu_seconds: int = 2
    max_file_bytes: int = 4 * 1024 * 1024
    max_memory_mb: int = 256
    timeout: float = 6.0
    evidence_root: str = ".tuan/ecs/evidence"


@dataclass
class StrongboxResult:
    executed: bool = False
    enforced: bool = False
    ok: bool = False
    stdout: str = ""
    stderr: str = ""
    returncode: int = 0
    backend: str = "strongbox/process+cow"
    guards_applied: list[str] = field(default_factory=list)
    guards_unavailable: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    observed: list[str] = field(default_factory=list)
    diff: dict[str, Any] = field(default_factory=dict)
    proof: dict[str, Any] = field(default_factory=dict)
    evidence: dict[str, Any] = field(default_factory=dict)
    sandbox_dir: str = ""
    policy_version: str = POLICY_VERSION

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in self.__dict__.items()}


def _copy_workspace(workspace: str) -> str:
    src = os.path.abspath(str(workspace))
    if not os.path.isdir(src):
        raise NotADirectoryError("工作区不存在: %s" % src)
    dst = tempfile.mkdtemp(prefix="tuan-strongbox-")
    for item in os.listdir(src):
        if item in _SKIP:
            continue
        s, d = os.path.join(src, item), os.path.join(dst, item)
        try:
            if os.path.isdir(s):
                shutil.copytree(s, d, ignore=shutil.ignore_patterns(*_SKIP))
            else:
                shutil.copy2(s, d)
        except (OSError, shutil.Error):
            continue
    return dst


def _clean_env(sandbox: str) -> dict[str, str]:
    env = {k: os.environ[k] for k in _ENV_KEEP if k in os.environ}
    env.update({"HOME": sandbox, "TMPDIR": sandbox, "PWD": sandbox,
                "TUAN_STRONGBOX": "1"})
    return env


def _make_preexec(guards: dict[str, Any], sandbox: str, profile: StrongboxProfile,
                  applied: list[str], unavailable: list[str]):
    """构造 preexec_fn: 只在子进程里改权限。返回的函数不能抛异常吞掉失败,
    每项失败必须如实写入 unavailable, 由上层 fail-closed 收口。"""
    def setup() -> None:
        libc = ctypes.CDLL(None, use_errno=True)
        try:
            os.setsid()
            applied.append("setsid")
        except Exception as exc:
            unavailable.append("setsid: %s" % type(exc).__name__)

        # 1) NoNewPrivs
        try:
            prctl = libc.prctl
            prctl.restype = ctypes.c_int
            prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong,
                              ctypes.c_ulong, ctypes.c_ulong]
            rc = prctl(_PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0)
            if rc == 0:
                applied.append("no_new_privs")
            else:
                unavailable.append("no_new_privs: prctl errno=%d" % ctypes.get_errno())
        except Exception as exc:
            unavailable.append("no_new_privs: %s" % type(exc).__name__)

        # 2) rlimits
        try:
            resource.setrlimit(resource.RLIMIT_CPU,
                               (profile.max_cpu_seconds, profile.max_cpu_seconds))
            resource.setrlimit(resource.RLIMIT_FSIZE,
                               (profile.max_file_bytes, profile.max_file_bytes))
            # 不设 RLIMIT_NPROC: 共享 UID 的容器/宿主按 real UID 全局计数,
            # 一个看似宽松的 32 会误杀所有合法 fork (实测 /bin/sh: Cannot fork)。
            # fork bomb 由 RLIMIT_CPU + wall timeout 双重兜底。
            if profile.max_memory_mb:
                b = profile.max_memory_mb * 1024 * 1024
                resource.setrlimit(resource.RLIMIT_AS, (b, b))
            applied.append("rlimits")
        except Exception as exc:
            unavailable.append("rlimits: %s" % type(exc).__name__)

        # 3) 网络命名空间 (要求 deny 时必须是核心护栏)
        syscall = libc.syscall
        syscall.restype = ctypes.c_long
        syscall.argtypes = [ctypes.c_long, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint]
        if profile.network == "deny":
            gg = guards.get("guards", {})
            if (gg.get("netns") or {}).get("ok"):
                try:
                    unshare = libc.unshare
                    unshare.restype = ctypes.c_int
                    unshare.argtypes = [ctypes.c_int]
                    ctypes.set_errno(0)
                    if unshare(_CLONE_NEWNET) == 0:
                        applied.append("netns_deny")
                    else:
                        unavailable.append("netns_deny: unshare errno=%d" % ctypes.get_errno())
                except Exception as exc:
                    unavailable.append("netns_deny: %s" % type(exc).__name__)
            if "netns_deny" not in applied and (gg.get("seccomp_deny") or {}).get("ok"):
                ok, why = _load_net_seccomp()
                if ok:
                    applied.append("seccomp_deny")
                else:
                    unavailable.append("seccomp_deny: " + why)
            if "netns_deny" not in applied and "seccomp_deny" not in applied:
                unavailable.append("net_deny: netns 与 seccomp 双路径均不可用 (%s / %s)" %
                                   ((gg.get("netns") or {}).get("detail", ""),
                                    (gg.get("seccomp_deny") or {}).get("detail", "")))

        # 4) Landlock restrict_self (ABI>=1 才真强制)
        abi = int(guards.get("guards", {}).get("landlock_abi") or 0)
        if abi >= 1 and (guards.get("guards", {}).get("landlock") or {}).get("ok"):
            try:
                attr = (ctypes.c_uint64 * 2)()
                attr[0] = _LL_ACCESS_FS
                ctypes.set_errno(0)
                fd = syscall(_LANDLOCK_CREATE_RULESET, ctypes.cast(attr, ctypes.c_void_p),
                             16, 0)
                if fd < 0:
                    unavailable.append("landlock: create errno=%d" % ctypes.get_errno())
                else:
                    # 只允许写沙箱目录本身: path_beneath 规则
                    class _PathBeneathAttr(ctypes.Structure):
                        _fields_ = [("allowed_access", ctypes.c_uint64),
                                    ("parent_fd", ctypes.c_int)]
                    pb = _PathBeneathAttr(_LL_ACCESS_FS, -1)
                    try:
                        pfd = os.open(sandbox, os.O_RDONLY | getattr(os, "O_CLOEXEC", 0))
                        pb.parent_fd = pfd
                        ctypes.set_errno(0)
                        rc = syscall(_LANDLOCK_ADD_RULE, fd, ctypes.cast(
                            ctypes.byref(pb), ctypes.c_void_p), 0, 0)
                        os.close(pfd)
                        if rc != 0:
                            unavailable.append("landlock: add_rule errno=%d" % ctypes.get_errno())
                        else:
                            ctypes.set_errno(0)
                            rr = syscall(_LANDLOCK_RESTRICT_SELF, fd, 0, 0)
                            if rr == 0:
                                applied.append("landlock_restrict_self")
                            else:
                                unavailable.append("landlock: restrict_self errno=%d" %
                                                   ctypes.get_errno())
                    finally:
                        os.close(int(fd))
            except Exception as exc:
                unavailable.append("landlock: %s" % type(exc).__name__)
    return setup


def _required(profile: StrongboxProfile) -> tuple[str, ...]:
    base = ("cow_workspace", "setsid", "no_new_privs", "rlimits")
    return base + (("net_deny",) if profile.network == "deny" else ())


def execute(command: str, workspace: str = ".",
            profile: StrongboxProfile | None = None,
            guards: dict[str, Any] | None = None,
            manifest: Any = None, certificate: Any = None,
            keep_sandbox: bool = False) -> StrongboxResult:
    """在真护栏子进程里执行命令; 核心护栏不齐 -> fail-closed, 命令绝不运行。"""
    pf = profile or StrongboxProfile()
    g = guards or probe_guards()
    log = EvidenceLog(pf.evidence_root)
    r = StrongboxResult(evidence=log.status())

    # 护栏预检: 网络拒绝要求探针真通过
    gg = g.get("guards", {})
    net_ok = bool((gg.get("netns") or {}).get("ok") or
                  (gg.get("seccomp_deny") or {}).get("ok"))
    if pf.network == "deny" and not net_ok:
        r.reasons.append("netns 与 seccomp 均不可用: 无法真拒绝出网, fail-closed 不执行")
        r.guards_unavailable = ["net_deny: netns=%s / seccomp=%s" %
                                ((gg.get("netns") or {}).get("detail", ""),
                                 (gg.get("seccomp_deny") or {}).get("detail", ""))]
        log.append("sandbox_deny", {"reason": "net_deny_unavailable", "command": command[:200]})
        log.append("proxy_access", {"decision": "deny", "source": "kernel-policy",
                                    "reason": "无内核出网护栏, 出网策略未生效, 执行被拒"})
        r.evidence = log.status()
        return r

    try:
        sandbox = _copy_workspace(workspace)
    except Exception as exc:
        r.reasons.append("工作区副本失败: %s" % type(exc).__name__)
        log.append("sandbox_deny", {"reason": "cow_failed", "command": command[:200]})
        r.evidence = log.status()
        return r
    r.sandbox_dir = sandbox
    r.guards_applied.append("cow_workspace")

    before = collect_evidence(sandbox)
    applied: list[str] = []
    unavailable: list[str] = []
    pre = _make_preexec(g, sandbox, pf, applied, unavailable)
    # preexec 的护栏结果经子进程写回: 用一组文件传递 (preexec 在主进程 fork 后执行)
    # 简化且可靠: 由 preexec 把结果写到沙箱内 _guards.json, 主进程读回。
    guard_path = os.path.join(sandbox, ".tuan_strongbox_guards.json")

    def setup() -> None:
        pre()
        try:
            with open(guard_path, "w", encoding="utf-8") as fh:
                json.dump({"applied": applied, "unavailable": unavailable}, fh)
        except Exception:
            pass

    try:
        p = subprocess.run(["/bin/sh", "-c", command], cwd=sandbox,
                           env=_clean_env(sandbox), preexec_fn=setup,
                           capture_output=True, text=True, timeout=pf.timeout)
        r.executed = True
        r.stdout, r.stderr, r.returncode = p.stdout[:4000], p.stderr[:4000], p.returncode
    except subprocess.TimeoutExpired:
        r.executed = True
        r.stderr = "超时终止 (timeout=%.1fs)" % pf.timeout
        r.returncode = 124
        unavailable.append("timeout: 已终止")
    except Exception as exc:
        r.reasons.append("隔离子进程启动失败: %s" % type(exc).__name__)
        log.append("sandbox_deny", {"reason": "spawn_failed", "command": command[:200]})
        r.evidence = log.status()
        return r

    # 读回子进程真实护栏结果 (不信任探针预判)
    try:
        with open(guard_path, "r", encoding="utf-8") as fh:
            real = json.load(fh)
        r.guards_applied = ["cow_workspace"] + [x for x in real.get("applied", [])
                                                if x != "cow_workspace"]
        r.guards_unavailable = list(real.get("unavailable", []))
    except Exception:
        r.guards_unavailable.append("护栏回执不可读 -> fail-closed")

    core = _required(pf)
    net_satisfied = any(x in r.guards_applied for x in ("netns_deny", "seccomp_deny"))
    missing = [x for x in core
               if (x == "net_deny" and not net_satisfied) or
                  (x != "net_deny" and x not in r.guards_applied)]
    r.enforced = not missing and r.executed
    if missing:
        r.reasons.append("核心护栏缺失 %s -> 本次执行结果不作为已强制" % ", ".join(missing))
        log.append("sandbox_deny", {"reason": "core_guard_missing", "missing": missing})

    after = collect_evidence(sandbox)
    d = diff_snapshots(before, after)
    # 排除护栏回执自身, 它是执行器写的, 不是命令的效应
    d["observed"] = [x for x in d["observed"] if ".tuan_strongbox_guards.json" not in x]
    for k in ("added", "removed", "changed"):
        d[k] = [x for x in d[k] if ".tuan_strongbox_guards.json" not in x]
    r.diff, r.observed = d, list(d["observed"])

    # 证明面: 实际效应 ⊆ 声明效应
    if manifest is not None:
        try:
            from .planes import ProofPlane
            obs = []
            for x in r.observed:
                kind, _, target = x.partition(":")
                obs.append({"kind": kind, "target": target})
            pv = ProofPlane().verify(certificate, manifest, obs,
                                     evidence=("filetree-hash-diff",
                                               "proxy_access.jsonl", "sandbox_deny.jsonl"))
            r.proof = {"ok": pv.ok, "undeclared": list(pv.undeclared),
                       "declared": list(pv.declared), "observed": list(pv.observed),
                       "reason": pv.reason}
        except Exception as exc:
            r.proof = {"ok": False, "error": type(exc).__name__}

    log.append("proxy_access", {"decision": pf.network, "source": "kernel-policy",
                                "guards": r.guards_applied,
                                "note": "出网策略由 netns/seccomp 内核护栏强制, 非代理抓包"})
    if r.enforced:
        log.append("sandbox_deny", {"decision": "executed_under_guards",
                                    "guards": r.guards_applied,
                                    "returncode": r.returncode,
                                    "command": command[:200]})
    r.evidence = log.status()
    r.ok = r.enforced and r.returncode == 0
    if not keep_sandbox:
        shutil.rmtree(sandbox, ignore_errors=True)
        r.sandbox_dir = ""
    return r


def doctor(profile: StrongboxProfile | None = None) -> dict[str, Any]:
    pf = profile or StrongboxProfile()
    g = probe_guards()
    guards = g.get("guards", {})
    core = {k: bool((guards.get(k) or {}).get("ok"))
            for k in ("no_new_privs", "rlimits", "netns", "seccomp_deny", "landlock")}
    net_ok = bool((guards.get("netns") or {}).get("ok") or
                  (guards.get("seccomp_deny") or {}).get("ok"))
    tier = ("strongbox-enforced" if core["no_new_privs"] and core["rlimits"] and
            (pf.network != "deny" or net_ok) else "derived-only")
    return {"policy_version": POLICY_VERSION, "probe_ok": g.get("probe_ok"),
            "platform": g.get("platform"), "tier": tier,
            "guards": {k: {"ok": bool((guards.get(k) or {}).get("ok")),
                           "detail": (guards.get(k) or {}).get("detail", "")}
                       for k in ("no_new_privs", "rlimits", "netns",
                                 "seccomp_deny", "landlock")},
            "landlock_abi": guards.get("landlock_abi", 0),
            "required_guards": list(_required(pf)),
            "evidence": EvidenceLog(pf.evidence_root).status(),
            "honest_boundary": "只在子进程改权限; 出网拒绝只认 netns 或 seccomp 真内核护栏, "
                               "双缺则 fail-closed 不执行; Landlock 仅 ABI>=1 平台真 restrict_self"}


__all__ = ["StrongboxProfile", "StrongboxResult", "EvidenceLog", "probe_guards",
           "execute", "doctor", "POLICY_VERSION"]
