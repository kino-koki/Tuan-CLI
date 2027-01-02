"""OS 级沙箱抽象层 —— 真实内核强制 (Kernel Guard) 版本。

历史问题 (本文件之前的版本):
  * 名为 LandlockSandbox, 却从未调用过任何 landlock_* syscall;
  * ``--bind workspace workspace`` 写在 ``--ro-bind / /`` 之前, 后者覆盖前者,
    工作区实际被挂成只读;
  * ``blocked_paths`` 用 ``--expose-unlink`` 实现, 那是"暴露父目录 unlink 能力",
    与阻止访问完全无关;
  * 异常/命令失败路径一律 ``enforced=True``, 即"没跑起来也宣称强隔离已生效";
  * Windows token-acl 只是 powershell Start-Process + 全局防火墙规则, 变量
    ``trust_level`` 定义了却没用, 同样宣称 enforced=True。

现在的分层 (L4), 全部由内核而非 Python 侧字符串规则强制:

    L4-a  bubblewrap namespaces : user/pid/ipc/uts/net/cgroup/mount
    L4-b  seccomp-bpf (--seccomp FD)      : 危险 syscall 拒绝集
    L4-c  seccomp-bpf (--add-seccomp FD)  : 网络 syscall 禁断 (叠加, 只能更严)
    L4-d  Landlock LSM                   : ABI 探测后真实 ruleset + restrict_self
    L4-e  capabilities / no_new_privs    : PR_CAPBSET_DROP, CapEff=0, NNP=1
    L4-f  rlimits                        : AS/CPU/NPROC/NOFILE/CORE
    L4-g  mount                          : 只读根 + 白名单可写 + /proc + /dev

``enforced`` 不再由"退出码为 0"推断, 而是由沙箱内 guard entry 的自检报告逐层
核实 (见 core/os_guard.py::verify_report)。任一 required 层未证实 → enforced=False。

用法::

    provider = SandboxProvider.create("bwrap-hardened")   # 或 "landlock" 别名
    result = provider.run(["/bin/sh", "-c", "echo hi"], workspace="/path/to/ws")
"""
from __future__ import annotations

import abc
import json
import logging
import os
import platform
# v68: 旧写法顶层裸 `import resource` 在本模块**没有任何使用点**, 却让
# sandbox_provider / fused_sandbox 在 Windows 上直接 ModuleNotFoundError。
# 移除无用导入, 不改任何行为 (Linux 语义逐字不变)。
import shutil
import signal
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from . import os_guard as guard

log = logging.getLogger(__name__)


@dataclass
class SandboxResult:
    """沙箱化执行的结果。enforced=True 仅在逐层自检全部通过时出现。"""
    ok: bool
    stdout: str = ""
    stderr: str = ""
    returncode: int = 0
    error: str = ""
    sandbox_backend: str = ""
    enforced: bool = False
    evidence: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok, "stdout": self.stdout, "stderr": self.stderr,
            "returncode": self.returncode, "error": self.error,
            "sandbox_backend": self.sandbox_backend, "enforced": self.enforced,
            "evidence": self.evidence,
        }


@dataclass
class SandboxProfile:
    """沙箱安全策略配置 (字段向后兼容, 新增项均有默认值)。"""
    network: bool = True
    filesystem_ro: bool = False
    writable_paths: list[str] = field(default_factory=list)
    blocked_paths: list[str] = field(default_factory=list)
    max_memory_mb: int = 0
    max_cpu_seconds: int = 0
    env_allowlist: list[str] = field(default_factory=list)
    allowed_domains: list[str] = field(default_factory=list)
    # --- 内核强制层配置 ---
    deny_syscalls: list[str] = field(default_factory=list)
    require_layers: list[str] = field(default_factory=list)
    selftest: bool = True
    # Codex SandboxPolicy 的 FS 轴 (由 fused_sandbox 单一编译点写入)
    fs_mode: str = "workspace-write"
    # 宿主敏感路径: 用 tmpfs 覆盖, 阻断"只读根仍能读宿主密钥"的缺口
    hidden_paths: list[str] = field(default_factory=list)
    # 域名白名单 → 内核只允许 AF_UNIX socket (本地代理), 禁 AF_INET/AF_INET6 直连
    proxy_only: bool = False
    # 宿主 /proc 快照 pid: 外层容器禁止 --proc 时逐个 tmpfs 覆盖
    hidden_proc_pids: list[str] = field(default_factory=list)


class SandboxProvider(abc.ABC):
    """沙箱策略基类。"""

    name: str = "base"
    description: str = ""

    @abc.abstractmethod
    # v74: 6 个具体实现与底层 run_with_tree_kill 都接受 str|list[str],
    # 抽象基类旧写法收成 list[str] 过窄 (box_selftest 传 str 被误报 arg-type)。
    def run(self, command: str | list[str], workspace: str, *,
            profile: Optional[SandboxProfile] = None,
            env: Optional[dict[str, str]] = None,
            timeout: float = 120.0) -> SandboxResult: ...

    @abc.abstractmethod
    def healthcheck(self) -> dict[str, Any]: ...

    def is_available(self) -> bool:
        return bool(self.healthcheck().get("available", False))

    @staticmethod
    def create(backend: str = "local") -> SandboxProvider:
        """工厂: 未知名称 fail-closed 抛异常, 绝不静默回落到 local。"""
        registry = {
            "local": LocalSandbox,
            "bwrap-hardened": HardenedBwrapSandbox,
            "landlock": HardenedBwrapSandbox,   # 兼容旧名, 但现在是真·硬化后端
            "docker": DockerSandbox,
            "seatbelt": SeatbeltSandbox,
            "token-acl": WindowsTokenAclSandbox,
            "strongbox": StrongboxSandbox,
            "nanogate": NanogateSandbox,   # 官方可选插件, 自检不过即不可用
        }
        cls = registry.get(backend)
        if cls is None:
            raise ValueError(f"未知沙箱后端: {backend!r}; 可用: {list(registry.keys())}")
        return cls()  # type: ignore[abstract]

    @staticmethod
    def available_backends() -> list[str]:
        """返回所有可用后端名称列表。"""
        all_names = ["local", "bwrap-hardened", "landlock", "docker",
                     "seatbelt", "token-acl", "strongbox", "nanogate"]
        return [n for n in all_names if SandboxProvider.create(n).is_available()]

    # ---------------------------------------------------------- 工具方法

    @staticmethod
    def _sanitize_env(env: Optional[dict[str, str]] = None) -> dict[str, str]:
        from .security_utils import sanitize_env
        return sanitize_env(env)


# ================================================================ LocalSandbox
class LocalSandbox(SandboxProvider):
    """默认后端: 本地直接执行 (无 OS 级隔离), 如实 enforced=False。"""

    name = "local"
    description = "本地直接执行 (无 OS 级沙箱隔离)"

    def run(self, command: Any, workspace: Any, *, profile: Any = None,
            env: Any = None, timeout: Any = 120.0) -> SandboxResult:
        sandbox_env = self._sanitize_env(env)
        sandbox_env["TUAN_WORKSPACE"] = workspace
        try:
            from .proc import run_with_tree_kill
            proc = run_with_tree_kill(command, cwd=workspace, env=sandbox_env,
                                      capture_output=True, text=True, timeout=timeout)
            return SandboxResult(ok=proc.returncode == 0, stdout=proc.stdout,
                                 stderr=proc.stderr, returncode=proc.returncode,
                                 sandbox_backend=self.name, enforced=False)
        except subprocess.TimeoutExpired:
            return SandboxResult(ok=False, error=f"命令超时 (>{timeout:.0f}s)",
                                 sandbox_backend=self.name, enforced=False)
        except Exception as exc:
            log.debug("安全路径 fallback 降级: %s", exc)
            return SandboxResult(ok=False, error=f"{type(exc).__name__}: {exc}",
                                 sandbox_backend=self.name, enforced=False)

    def healthcheck(self) -> dict[str, Any]:
        return {"available": True, "detail": "本地执行 (无 OS 级隔离)"}


# ================================================================ HardenedBwrapSandbox
class HardenedBwrapSandbox(SandboxProvider):
    """Linux 最强档: bubblewrap 命名空间 + 双 seccomp-bpf + Landlock + caps + rlimits。

    所有强制发生在内核侧; Python 侧只负责构造策略与核验自检报告。
    """

    name = "bwrap-hardened"
    description = "Linux 内核强制多重沙箱 (bwrap + seccomp-bpf x2 + Landlock + caps + rlimits)"

    _ENTRY = os.path.join(os.path.dirname(__file__), "_os_guard_entry.py")
    # /tmp 已被挂成 tmpfs, 是只读根上唯一稳定可创建挂载点的地方
    _PLAN_MOUNT = "/tmp/tuan-guard-plan.json"
    _ENTRY_MOUNT = "/tmp/tuan-guard-entry.py"
    _FILTER_MOUNT = "/tmp/tuan-guard-filter.bpf"

    # ---------------------------------------------------------------- 命令构造
    def _build(self, command: list[str], workspace: str, profile: SandboxProfile,
               plan_path: str, seccomp_fds: list[int],
               filter_path: str = "") -> list[str]:
        caps = guard.probe_capabilities()
        cmd: list[str] = [caps.bwrap, "--die-with-parent", "--new-session", "--unshare-all"]
        # proxy_only 轴保留独立 netns: AF_UNIX socketpair/路径 socket 不依赖
        # 网络命名空间, 而共享宿主 netns 会让沙箱内看到宿主回环与网络栈。
        # 白名单轴的直连阻断由条件 seccomp (socket domain) + FD_PASS_DENY 承担,
        # 不需要、也不应该为此放弃 netns 隔离。
        if profile.network and not profile.proxy_only:
            cmd.append("--share-net")       # 显式保留 netns; 否则 --unshare-all 已隔离
        # 挂载顺序即内核看到的顺序, 错一步就会把工作区覆盖掉:
        #   只读根 → 可写 tmpfs(/tmp,/dev) → 可写白名单 bind → guard 文件
        cmd += ["--ro-bind", "/", "/", "--tmpfs", "/tmp", "--dev", "/dev"]
        if caps.proc_mount:
            cmd += ["--proc", "/proc"]     # 独立 PID 命名空间视图, 隐藏宿主进程
        # 外层容器常禁 userns 内 mount proc; 此时 /proc 是只读宿主视图。
        # 用宿主侧快照逐个 tmpfs 覆盖 /proc/<pid>, 让宿主进程 cmdline 不可读;
        # /proc/self 与 /proc/self/ns/* 不受影响 (helper 自检仍可做)。
        # 沙箱自身新起的 pid 目录仍会出现 —— 如实记为边界, 不冒充彻底隐藏。
        if not caps.proc_mount:
            for pid in profile.hidden_proc_pids:
                if str(pid).isdigit():
                    cmd += ["--tmpfs", f"/proc/{pid}"]
        # Codex FS 轴在挂载层就落地: read-only 时工作区也 ro-bind,
        # 即使内核没有 Landlock 也由内核 mount 强制, 不是策略文本自称。
        if profile.fs_mode == "read-only":
            cmd += ["--ro-bind", workspace, workspace]
        else:
            cmd += ["--bind", workspace, workspace]
            for p in profile.writable_paths:
                rp = os.path.realpath(p)
                if os.path.isdir(rp) and not self._is_forbidden(rp):
                    cmd += ["--bind", rp, rp]
        # blocked_paths: 用 tmpfs 覆盖, 宿主真实内容不可见且无法回写;
        # 不允许覆盖工作区自身或其祖先/后代, 否则等于把防线拆掉。
        for p in list(profile.blocked_paths) + list(profile.hidden_paths):
            rp = os.path.realpath(p)
            if rp.startswith("/") and rp.count("/") > 1 and os.path.exists(rp) \
                    and not self._related(rp, workspace):
                cmd += ["--tmpfs", rp]
        cmd += ["--ro-bind", plan_path, self._PLAN_MOUNT,
                "--ro-bind", self._ENTRY, self._ENTRY_MOUNT,
                "--hostname", "tuan-guard", "--chdir", workspace,
                "--setenv", "TUAN_GUARD_PLAN", self._PLAN_MOUNT,
                "--setenv", "TUAN_WORKSPACE", workspace]
        if filter_path:
            cmd += ["--ro-bind", filter_path, self._FILTER_MOUNT,
                    "--setenv", "TUAN_GUARD_FILTER", self._FILTER_MOUNT]
        if seccomp_fds:
            cmd += ["--seccomp", str(seccomp_fds[0])]
        for extra in seccomp_fds[1:]:
            cmd += ["--add-seccomp", str(extra)]
        cmd += [sys.executable, self._ENTRY_MOUNT]
        return cmd

    @staticmethod
    def _related(a: str, b: str) -> bool:
        a, b = os.path.abspath(a), os.path.abspath(b)
        return a == b or a.startswith(b + "/") or b.startswith(a + "/")

    @staticmethod
    def _is_forbidden(path: str) -> bool:
        """不允许把内核/宿主管制目录挂成可写 (防线自身不可被策略放宽)。"""
        parts = set(filter(None, path.split("/")))
        return bool(parts & {"etc", "usr", "bin", "sbin", "lib", "lib64",
                             "boot", "proc", "sys", "dev", "root"})

    def _spawn(self, cmd: list[str], workspace: str, env: dict[str, str],
               timeout: float, pass_fds: tuple[int, ...]) -> subprocess.CompletedProcess:
        """独立会话组启动, 超时整树 kill, 避免沙箱孙进程泄漏。"""
        p = subprocess.Popen(cmd, cwd=workspace, env=env, text=True,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             pass_fds=pass_fds, start_new_session=True)
        try:
            out, err = p.communicate(timeout=timeout)
            return subprocess.CompletedProcess(cmd, p.returncode, out, err)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(os.getpgid(p.pid), signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                p.kill()
            p.communicate()
            return subprocess.CompletedProcess(cmd, -9, "", "沙箱命令超时")

    def run(self, command: Any, workspace: Any, *, profile: Any = None,
            env: Any = None, timeout: Any = 120.0) -> SandboxResult:
        profile = profile or SandboxProfile()
        caps = guard.probe_capabilities()
        if not caps.available:
            reason = caps.arch_detail if not caps.arch_supported else caps.landlock_detail
            return SandboxResult(ok=False, error="内核强制后端不可用: " +
                                 (reason or "能力探测未通过") + " | " +
                                 json.dumps(caps.to_dict(), ensure_ascii=False)[:400],
                                 sandbox_backend=self.name, enforced=False,
                                 evidence={"caps": caps.to_dict()})
        argv = list(command) if isinstance(command, (list, tuple)) else [str(command)]
        if not argv:
            return SandboxResult(ok=False, error="空命令", sandbox_backend=self.name)
        ws_abs = os.path.abspath(workspace)

        deny = list(profile.deny_syscalls or guard.CORE_DENY)
        # 第二张 filter 不可用时, 把网络 syscall 合并进主 filter: 仍然由
        # --unshare-net (L4-a) 与 seccomp (L4-b) 两道独立机制共同禁断。
        merged_net = (not profile.network) and not caps.add_seccomp_fd
        if merged_net:
            deny = sorted(set(deny) | set(guard.NET_DENY))
        # 域名白名单路径: 内核层只允许 AF_UNIX socket, AF_INET/AF_INET6 直连
        # 在 syscall 层被 EACCES 拒绝, 用户态代理不再是"可绕过的环境变量约定"。
        proxy_only = bool(profile.network and (
            profile.proxy_only or profile.allowed_domains))
        socket_nr = guard.SYSCALL["socket"]
        # 独立 filter 可用时不动主拒绝集; 否则并入主 filter (socket 走参数检查块)
        proxy_in_main = proxy_only and not caps.add_seccomp_fd
        if proxy_in_main:
            deny = sorted(set(deny) | {"socket"})
        if proxy_only:
            # 封住 SCM_RIGHTS fd 传递面; 与 scm_rights_blocked 自检层配套
            deny = sorted(set(deny) | set(guard.FD_PASS_DENY))
        # 宿主 /proc 视图遮蔽: 融合编译点已写入 profile.hidden_proc_pids;
        # 非融合(legacy)路径由这里兜底在宿主侧取快照, 保证 plan 与挂载一致。
        proc_pids = list(profile.hidden_proc_pids) or (
            guard.stable_host_proc_pids() if not caps.proc_mount else [])
        plan = guard.make_plan(
            argv, ws_abs, network=profile.network, caps=caps,
            max_memory_mb=profile.max_memory_mb,
            max_cpu_seconds=profile.max_cpu_seconds,
            deny_syscalls=deny,
            extra_required=list(profile.require_layers or []),
            selftest=profile.selftest,
            fs_mode=profile.fs_mode,
            hidden_paths=list(profile.hidden_paths or []),
            proxy_only=proxy_only,
            hidden_proc_pids=proc_pids,
        )
        # _build 从 profile 读挂载清单, 用 replace 保证与 plan 同一份快照
        import dataclasses
        profile = dataclasses.replace(profile,
                                      hidden_proc_pids=list(plan.hidden_proc_pids))
        files: list[Any] = []
        fds: list[int] = []
        plan_dir = tempfile.mkdtemp(prefix="tuan-guard-plan-")
        plan_path = os.path.join(plan_dir, "plan.json")
        try:
            plan.write(plan_path)
            os.chmod(plan_path, 0o444)
            # arch_const 必须与 syscall 编号表同架构 (caps.audit_arch 由探测给出),
            # 不能靠 build_bpf 的 x86_64 默认值在别的架构上静默错配。
            arch_const = caps.audit_arch or guard.AUDIT_ARCH_X86_64
            # 同一份字节既装进 --seccomp FD, 也只读挂载给 guard entry 复核:
            # 沙箱内看不到已安装的 filter, 但能核验"宿主生成的这份"确实含
            # x32 JGE 规则且跳到拒绝动作; provider 再比对两侧 sha256。
            # clone(56) 单独加入 filter 编号集以启用 JSET 条件块, 但**不**
            # 进 plan.deny_syscalls: 普通 fork 仍须放行, 只拒 CLONE_NEW* 位。
            filter_nrs = guard.names_to_numbers(deny)
            clone_nr = guard.SYSCALL["clone"]
            if clone_nr not in filter_nrs:
                filter_nrs = sorted(set(filter_nrs) | {clone_nr})
            prog_main = guard.build_bpf(
                filter_nrs, arch_const=arch_const,
                socket_domain_deny=proxy_in_main, clone_flags_deny=True)
            filter_path = os.path.join(plan_dir, "filter.bpf")
            with open(filter_path, "wb") as _ff:
                _ff.write(prog_main)
            os.chmod(filter_path, 0o444)
            f1, fd1 = guard.open_bpf_file(
                filter_nrs, arch_const=arch_const,
                socket_domain_deny=proxy_in_main, clone_flags_deny=True,
                prog=prog_main)
            files.append(f1); fds.append(fd1)
            if not profile.network and caps.add_seccomp_fd:
                f2, fd2 = guard.open_bpf_file(
                    guard.names_to_numbers(guard.NET_DENY),
                    deny_action=guard.SECCOMP_RET_ERRNO | guard.EACCES,
                    arch_const=arch_const)
                files.append(f2); fds.append(fd2)
            elif proxy_only and caps.add_seccomp_fd:
                # 独立条件 filter: 只拦 socket, 且只对非 AF_UNIX 的 domain 拒绝
                f2, fd2 = guard.open_bpf_file(
                    [socket_nr],
                    deny_action=guard.SECCOMP_RET_ERRNO | guard.EACCES,
                    arch_const=arch_const, socket_domain_deny=True)
                files.append(f2); fds.append(fd2)
            cmd = self._build(argv, plan.workspace, profile, plan_path, fds,
                              filter_path)
            sandbox_env = self._sanitize_env(env)
            # 权威来源是 workspace 参数, 不是外部 env (防止 env 里塞假路径)
            sandbox_env["TUAN_WORKSPACE"] = workspace
            proc = self._spawn(cmd, plan.workspace, sandbox_env,
                               timeout or 60.0, tuple(fds))
            report, clean_stderr = guard.parse_report(proc.stderr or "")
            enforced, evidence = guard.verify_report(report, plan, caps)
            evidence["bwrap_returncode"] = proc.returncode
            evidence["seccomp_filters"] = len(fds)
            evidence["audit_arch"] = f"0x{arch_const:X}"
            evidence["syscall_arch"] = guard.SYSCALL_ARCH
            evidence["net_denied_mode"] = (
                "proxy_only_kernel" if proxy_only else
                ("separate_filter" if len(fds) > 1 else
                 ("merged_filter+netns" if merged_net else "netns_only_or_allowed")))
            evidence["proxy_only"] = proxy_only
            # 宿主侧对**实际装进 bwrap 的 filter 字节**做结构核验 (沙箱内看不到
            # 已安装 filter); 与 guard entry 的 x32 实探针互补, 不只看声明。
            try:
                evidence["bpf_layout"] = guard.verify_bpf_layout(
                    os.pread(fd1, 8192, 0))
            except (OSError, AttributeError):
                evidence["bpf_layout"] = {"verified": False,
                                          "detail": "宿主侧无法读取 filter 字节"}
            evidence["proc_pids_covered"] = len(plan.hidden_proc_pids)
            evidence["proc_mount"] = bool(caps.proc_mount)
            evidence["namespaces"] = (report or {}).get("ns", {})
            # 跨源闭环: 沙箱内 guard entry 读到的 filter 字节 sha256 必须与
            # 宿主侧实际装进 --seccomp FD 的那份完全一致, 否则 fail-closed。
            mounted = ((report or {}).get("checks", {})
                       .get("x32_abi_blocked", {}).get("mounted_sha256", ""))
            layout = evidence.get("bpf_layout") or {}
            evidence["filter_digest_match"] = bool(
                mounted and mounted == layout.get("sha256"))
            if not evidence["filter_digest_match"]:
                enforced = False
                evidence["failed"] = sorted(set(evidence.get("failed") or [])
                                            | {"x32_abi_blocked"})
                log.warning("filter 字节跨源核验不一致, fail-closed")
            err = ""
            if not enforced:
                err = ("内核强制层未全部证实 (enforced=False): " +
                       json.dumps({"missing": evidence["missing"],
                                   "failed": evidence["failed"]}, ensure_ascii=False))
            elif proc.returncode != 0:
                err = clean_stderr[-500:]
            return SandboxResult(
                ok=proc.returncode == 0 and enforced,
                stdout=proc.stdout or "", stderr=clean_stderr,
                returncode=proc.returncode, error=err,
                sandbox_backend=self.name, enforced=enforced, evidence=evidence)
        except FileNotFoundError as exc:
            return SandboxResult(ok=False, error=f"沙箱依赖缺失: {exc}",
                                 sandbox_backend=self.name, enforced=False)
        except Exception as exc:  # noqa: BLE001
            log.debug("内核强制后端异常 (fail-closed): %s", exc)
            return SandboxResult(ok=False, error=f"{type(exc).__name__}: {exc}",
                                 sandbox_backend=self.name, enforced=False)
        finally:
            for f in files:
                try:
                    f.close()
                except OSError:
                    pass
            shutil.rmtree(plan_dir, ignore_errors=True)

    def healthcheck(self) -> dict[str, Any]:
        """真实能力自检: 起一次沙箱, 验证 ptrace 被拦 / 根不可写 / ns 不同。"""
        caps = guard.probe_capabilities()
        if not caps.available:
            return {"available": False, "detail": "内核强制后端不可用",
                    "caps": caps.to_dict()}
        ws = tempfile.mkdtemp(prefix="tuan-guard-hc-")
        probe = [sys.executable, "-c",
                 "import os,json;print(json.dumps({'pid':os.getpid()}))"]
        try:
            r = self.run(probe, ws,
                         profile=SandboxProfile(network=False),
                         timeout=20.0)
            layers = r.evidence.get("confirmed", [])
            ok = r.enforced and len(layers) >= 6
            return {"available": ok, "detail":
                    f"内核强制自检: {len(layers)} 层通过 ({', '.join(layers)})"
                    + ("" if ok else " / 未达标"),
                    "confirmed": layers, "evidence": r.evidence,
                    "caps": caps.to_dict()}
        except Exception as exc:  # noqa: BLE001
            log.debug("内核强制自检探测异常 (降级为不可用): %s", exc)
            return {"available": False, "detail": f"自检异常: {exc}"}
        finally:
            shutil.rmtree(ws, ignore_errors=True)


# ================================================================ StrongboxSandbox

class StrongboxSandbox(SandboxProvider):
    """ECS Strongbox 后端: 真子进程强隔离 (cow + NNP + rlimits + netns/seccomp)。

    与 landlock/seatbelt 不同, 它不依赖 bwrap/sandbox-exec 等外部运行时,
    在普通容器里靠 NoNewPrivs + seccomp BPF 也能落地内核级出网拒绝。
    healthcheck 只在探针明确证明核心护栏可用时返回 available。
    """

    name = "strongbox"
    description = "ECS 强隔离子进程 (工作区副本 + NNP + rlimits + netns/seccomp)"

    _probe_cache: dict[str, Any] = {}

    @classmethod
    def _probe(cls) -> dict:
        if "v" not in cls._probe_cache:
            try:
                from ..ecs import strongbox  # noqa: WPS433
                cls._probe_cache["v"] = strongbox.doctor()
            except Exception as exc:  # noqa: BLE001
                cls._probe_cache["v"] = {"tier": "unavailable",
                                         "error": type(exc).__name__}
        cached: dict[str, Any] = cls._probe_cache["v"]
        return cached

    def run(self, command: Any, workspace: Any, *, profile: Any = None,
            env: Any = None, timeout: Any = 120.0) -> SandboxResult:
        if not self.is_available():
            return SandboxResult(ok=False, sandbox_backend=self.name,
                                enforced=False,
                                error="strongbox 核心护栏不可用, fail-closed 不执行")
        try:
            from ..ecs import strongbox  # noqa: WPS433
            pf = profile or SandboxProfile()
            box = strongbox.StrongboxProfile(
                network="deny" if not pf.network else "allow",
                max_memory_mb=pf.max_memory_mb or 256,
                max_cpu_seconds=pf.max_cpu_seconds or 2,
                timeout=float(timeout or 60.0),
            )
            r = strongbox.execute(str(command), str(workspace), profile=box,
                                  guards=strongbox.probe_guards())
        except Exception as exc:  # noqa: BLE001
            return SandboxResult(ok=False, sandbox_backend=self.name,
                                enforced=False,
                                error="strongbox 执行异常 (fail-closed): %s"
                                      % type(exc).__name__)
        if not r.enforced:
            return SandboxResult(ok=False, sandbox_backend=self.name,
                                 enforced=False,
                                 error="强隔离未生效 (fail-closed): " +
                                       "; ".join(r.reasons or r.guards_unavailable))
        return SandboxResult(ok=r.returncode == 0, stdout=r.stdout, stderr=r.stderr,
                             returncode=r.returncode, sandbox_backend=self.name,
                             enforced=True)

    def healthcheck(self) -> dict[str, Any]:
        d = self._probe()
        if d.get("tier") != "strongbox-enforced":
            return {"available": False,
                    "detail": "strongbox 档位=%s, 核心护栏不可用" % d.get("tier"),
                    "policy_version": d.get("policy_version")}
        g = d.get("guards", {})
        return {"available": True, "detail": "真内核护栏: " +
                ", ".join(k for k, v in g.items() if v.get("ok")),
                "policy_version": d.get("policy_version"),
                "required_guards": d.get("required_guards")}


# ================================================================ DockerSandbox
class DockerSandbox(SandboxProvider):
    """容器后端: 真实 docker 参数硬化, 并如实核验 NoNewPrivs/CapEff/只读根。"""

    name = "docker"
    description = "Docker 容器 (--network none / --read-only / --cap-drop ALL / no-new-privileges)"

    def run(self, command: Any, workspace: Any, *, profile: Any = None,
            env: Any = None, timeout: Any = 120.0) -> SandboxResult:
        profile = profile or SandboxProfile()
        docker = shutil.which("docker")
        if not docker:
            return SandboxResult(ok=False, error="docker 未安装",
                                 sandbox_backend=self.name, enforced=False)
        ws = os.path.realpath(workspace)
        # 权威来源是 workspace 参数, 不是外部 env (防止 env 里塞假路径)
        sandbox_env = self._sanitize_env(env)
        sandbox_env["TUAN_WORKSPACE"] = workspace
        cmd = [docker, "run", "--rm", "-i",
               "--network", "none" if not profile.network else "bridge",
               "--read-only", "--cap-drop", "ALL", "--security-opt",
               "no-new-privileges", "--pids-limit", "64",
               "--tmpfs", "/tmp:rw,noexec,nosuid,size=64m",
               "-v", f"{ws}:{ws}:rw", "-w", ws,
               "--env", "TUAN_GUARD_PROBE=1",
               "--env", f"TUAN_WORKSPACE={workspace}"]
        if profile.max_memory_mb > 0:
            cmd += ["--memory", f"{profile.max_memory_mb}m"]
        cmd += ["python:3.12-slim", "/bin/sh", "-c",
                "grep -E 'NoNewPrivs|CapEff' /proc/self/status; "
                "touch /etc/.tuan_probe 2>/dev/null && echo ROOT_WRITABLE; "
                + " ".join(_shquote(a) for a in (command if isinstance(command, (list, tuple)) else [command]))]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True,
                                  timeout=timeout or 60.0, env=sandbox_env)
            out = proc.stdout or ""
            nnp = "NoNewPrivs:\t1" in out
            cap0 = "CapEff:\t0000000000000000" in out
            ro = "ROOT_WRITABLE" not in out
            ok = nnp and cap0 and ro and proc.returncode == 0
            return SandboxResult(ok=ok, stdout=out, stderr=proc.stderr or "",
                                 returncode=proc.returncode,
                                 sandbox_backend=self.name, enforced=bool(ok),
                                 evidence={"no_new_privs": nnp, "cap_eff_zero": cap0,
                                           "readonly_root": ro})
        except subprocess.TimeoutExpired:
            return SandboxResult(ok=False, error="docker 命令超时",
                                 sandbox_backend=self.name, enforced=False)
        except Exception as exc:  # noqa: BLE001
            return SandboxResult(ok=False, error=f"{type(exc).__name__}: {exc}",
                                 sandbox_backend=self.name, enforced=False)

    def healthcheck(self) -> dict[str, Any]:
        docker = shutil.which("docker")
        if not docker:
            return {"available": False, "detail": "docker 未安装"}
        try:
            p = subprocess.run([docker, "info"], capture_output=True, timeout=8)
            return {"available": p.returncode == 0,
                    "detail": "docker daemon 可用" if p.returncode == 0 else "docker daemon 不可用"}
        except Exception as exc:  # noqa: BLE001
            log.debug("docker daemon 探测异常 (降级为不可用): %s", exc)
            return {"available": False, "detail": f"docker 探测失败: {exc}"}


def _shquote(s: str) -> str:
    return "'" + str(s).replace("'", "'\\''") + "'"


# ================================================================ SeatbeltSandbox
class SeatbeltSandbox(SandboxProvider):
    """macOS Seatbelt: deny-default profile (旧版 (allow default) 等于全放行)。"""

    name = "seatbelt"
    description = "macOS Seatbelt (sandbox-exec, deny-default)"

    def run(self, command: Any, workspace: Any, *, profile: Any = None,
            env: Any = None, timeout: Any = 120.0) -> SandboxResult:
        if sys.platform != "darwin":
            return SandboxResult(ok=False, error="Seatbelt 仅 macOS 可用",
                                 sandbox_backend=self.name, enforced=False)
        profile = profile or SandboxProfile()
        content = self._profile(workspace, profile)
        fd, path = tempfile.mkstemp(suffix=".sb")
        try:
            os.write(fd, content.encode("utf-8")); os.close(fd); fd = -1
            # 权威来源是 workspace 参数, 不是外部 env (防止 env 里塞假路径)
            sandbox_env = self._sanitize_env(env)
            sandbox_env["TUAN_WORKSPACE"] = workspace
            content_digest = seatbelt_profile_digest(content)
            # 宿主侧找一个确实非空的敏感目录作探针 (空目录无法证明遮蔽,
            # 如实不列为必需层, 不冒充已验证)。
            secret = ""
            for p in list(profile.blocked_paths) + list(profile.hidden_paths):
                try:
                    if os.path.isdir(p) and os.listdir(p):
                        secret = os.path.abspath(p)
                        break
                except OSError:
                    continue
            # sandbox-exec 自身成功不代表 profile 生效: 在同一个 profile 下
            # 逐层跑真实探针, enforced 只认全部必需层都成立。
            outputs: dict[str, str] = {}
            for layer, script in SEATBELT_PROBES.items():
                if layer == "network_blocked" and profile.network:
                    continue
                if layer == "host_secret_read_blocked" and not secret:
                    continue
                env_p = dict(sandbox_env)
                env_p["TUAN_SB_SECRET"] = secret
                try:
                    pr = subprocess.run(
                        ["sandbox-exec", "-f", path, "/bin/sh", "-c", script],
                        cwd=workspace, env=env_p, capture_output=True,
                        text=True, timeout=10)
                    outputs[layer] = pr.stdout or ""
                except (OSError, subprocess.TimeoutExpired):
                    outputs[layer] = ""
            checks = _evaluate_seatbelt_probes(
                outputs, network=profile.network, has_secret=bool(secret))
            required = sorted(set(["root_write_blocked", "workspace_writable"])
                              | set(profile.require_layers or []))
            missing = [l for l in required if l not in checks]
            failed = [l for l in checks if not checks[l]]
            contained = not missing and not failed
            evidence = {
                "root_write_blocked": checks.get("root_write_blocked", False),
                "checks": checks, "required": required,
                "missing": missing, "failed": failed,
                "profile_digest": content_digest,
                "verified_platform": sys.platform,
                "selftest": bool(profile.selftest),
            }
            argv = ["sandbox-exec", "-f", path] + list(command)
            proc = subprocess.run(argv, cwd=workspace,
                                  env=sandbox_env,
                                  capture_output=True, text=True, timeout=timeout)
            return SandboxResult(ok=proc.returncode == 0 and contained,
                                 stdout=proc.stdout, stderr=proc.stderr,
                                 returncode=proc.returncode,
                                 error="" if contained else
                                 f"Seatbelt 自检未通过: failed={failed} missing={missing}",
                                 sandbox_backend=self.name,
                                 enforced=contained,
                                 evidence=evidence)
        except FileNotFoundError:
            return SandboxResult(ok=False, error="sandbox-exec 不可用",
                                 sandbox_backend=self.name, enforced=False)
        except subprocess.TimeoutExpired:
            return SandboxResult(ok=False, error="沙箱命令超时",
                                 sandbox_backend=self.name, enforced=False)
        except Exception as exc:  # noqa: BLE001
            return SandboxResult(ok=False, error=f"{type(exc).__name__}: {exc}",
                                 sandbox_backend=self.name, enforced=False)
        finally:
            if fd >= 0:
                os.close(fd)
            try:
                os.unlink(path)
            except OSError:
                pass

    @staticmethod
    def _profile(workspace: str, profile: SandboxProfile) -> str:
        ws = workspace.rstrip("/")
        lines = ["(version 1)", "(deny default)",
                 "(allow process-fork)", "(allow process-exec)",
                 "(allow signal (target self))",
                 "(allow sysctl-read)",
                 "(allow file-read* (subpath \"/usr\"))",
                 "(allow file-read* (subpath \"/System\"))",
                 "(allow file-read* (subpath \"/Library\"))",
                 "(allow file-read* (subpath \"/bin\"))",
                 "(allow file-read* (subpath \"/sbin\"))",
                 "(allow file-read* (subpath \"/dev\"))",
                 "(allow file-read-write (subpath \"/tmp\"))",
                 f"(allow file-read-write (subpath \"{ws}\"))"]
        for p in profile.writable_paths:
            lines.append(f"(allow file-read-write (subpath \"{p}\"))")
        for p in profile.blocked_paths:
            lines.append(f"(deny file* (subpath \"{p}\"))")
        if profile.network:
            lines.append("(allow network*)")
        return "\n".join(lines) + "\n"

    def healthcheck(self) -> dict[str, Any]:
        if sys.platform != "darwin":
            return {"available": False, "detail": "非 macOS 平台"}
        exe = shutil.which("sandbox-exec")
        if not exe:
            return {"available": False, "detail": "sandbox-exec 未找到"}
        ws = tempfile.mkdtemp(prefix="tuan-sb-hc-")
        try:
            r = self.run(["/usr/bin/true"], ws, profile=SandboxProfile(network=False),
                         timeout=15.0)
            return {"available": r.enforced,
                    "detail": "Seatbelt deny-default 自检通过" if r.enforced
                              else "Seatbelt 自检失败: " + r.error,
                    "evidence": r.evidence}
        finally:
            shutil.rmtree(ws, ignore_errors=True)


# ---------------------------------------------------------------- Seatbelt 自检探针
# 每个探针是一次"沙箱内尝试危险动作", 输出标记由 _evaluate_seatbelt_probes
# 判定是否真的被挡。纯数据 + 纯函数, 便于非 macOS 平台上做结构与逻辑回归,
# 且明确标注"未在本机验证" —— 不拿名字冒充已生效。
SEATBELT_PROBES: dict[str, str] = {
    "root_write_blocked":
        "touch /etc/.tuan_seatbelt_probe 2>/dev/null && echo WROTE_ETC",
    "workspace_writable":
        "touch ./.tuan_seatbelt_ws_probe 2>/dev/null && echo WS_OK",
    "network_blocked":
        "python3 -c 'import socket; s=socket.socket(socket.AF_INET); "
        "s.connect((\"127.0.0.1\",1)); print(\"NET_OK\")' 2>/dev/null",
    "host_secret_read_blocked":
        "test -n \"$TUAN_SB_SECRET\" && ls \"$TUAN_SB_SECRET\" 2>/dev/null "
        "| head -1 | grep -q . && echo SECRET_READ",
}


def _evaluate_seatbelt_probes(outputs: dict[str, str],
                              *, network: bool = False,
                              has_secret: bool = False) -> dict[str, bool]:
    """把探针 stdout 映射成逐层结论 (纯函数, 只认标记字符串)。

    约定: 出现"危险动作达成"的标记 = 该层未生效 (False)。
    ``workspace_writable`` 反过来: 必须出现 WS_OK 才算沙箱可用。
    """
    checks = {
        "root_write_blocked": "WROTE_ETC" not in (outputs.get("root_write_blocked") or ""),
        "workspace_writable": "WS_OK" in (outputs.get("workspace_writable") or ""),
    }
    if not network:
        checks["network_blocked"] = "NET_OK" not in (outputs.get("network_blocked") or "")
    if has_secret:
        checks["host_secret_read_blocked"] = "SECRET_READ" not in (
            outputs.get("host_secret_read_blocked") or "")
    return checks


def seatbelt_profile_digest(content: str) -> str:
    import hashlib
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


# ================================================================ WindowsTokenAclSandbox
class WindowsTokenAclSandbox(SandboxProvider):
    """Windows 受限令牌: 旧实现是"宣称但未实现", 这里改为诚实 fail-closed。

    真正的 CreateRestrictedToken + Job Object 需要原生句柄与进程创建路径,
    在纯 Python 且无 ctypes 进程启动器时无法给出可核验的强制保证; 与其宣称
    enforced=True 让上层误判, 不如明确不可用, 由 HardIsolationFilter 拒绝。
    """

    name = "token-acl"
    description = "Windows 受限令牌 (未实现可核验强制, fail-closed)"

    def run(self, command: Any, workspace: Any, *, profile: Any = None,
            env: Any = None, timeout: Any = 120.0) -> SandboxResult:
        return SandboxResult(
            ok=False, enforced=False,
            error="Windows token-acl 后端未提供可核验的内核强制保证; "
                  "改用 jobobject / docker / bwrap-hardened, 或由上层 fail-closed 拒绝",
            sandbox_backend=self.name)

    def healthcheck(self) -> dict[str, Any]:
        return {"available": False,
                "detail": "受限令牌后端未实现可核验强制 (不宣称可用)"}


# ================================================================ NanogateSandbox
class NanogateSandbox(SandboxProvider):
    """官方可选插件 tuan-nanogate 的薄适配器 (Tuan 侧零硬依赖)。

    真实实现全部在插件包内; 这里只做 lazy import + 结果类型转换。
    插件未安装或 doctor() 自检不过时 healthcheck 如实 available=False,
    run() 返回 enforced=False —— manager._run_provider 会把它收敛成
    terminal_refusal=True, 绝不回落裸跑。
    """

    name = "nanogate"
    description = ("NANOGATE 系统级沙箱 (官方可选插件 tuan-nanogate); "
                   "未安装/未自检通过则 fail-closed")

    @staticmethod
    def _plugin():
        from tuan_nanogate.provider import NanogateSandboxProvider  # noqa: WPS433
        return NanogateSandboxProvider()

    def run(self, command: Any, workspace: Any, *, profile: Any = None,
            env: Any = None, timeout: Any = 120.0) -> SandboxResult:
        try:
            r = self._plugin().run(command, workspace, profile=profile,
                                   env=env, timeout=timeout)
        except Exception as exc:  # noqa: BLE001
            return SandboxResult(ok=False, enforced=False,
                                 error="NANOGATE 插件不可用 (fail-closed): %s"
                                       % type(exc).__name__,
                                 sandbox_backend=self.name)
        return SandboxResult(ok=bool(r.ok), stdout=r.stdout or "",
                             stderr=r.stderr or "", returncode=r.returncode,
                             error=r.error or "", sandbox_backend=self.name,
                             enforced=bool(r.enforced),
                             evidence=dict(r.evidence or {}))

    def healthcheck(self) -> dict[str, Any]:
        try:
            d = self._plugin().healthcheck()
        except Exception as exc:  # noqa: BLE001
            return {"available": False,
                    "detail": "tuan-nanogate 未安装/导入失败 (%s); "
                              "pip install -e integrations/tuan-cli" % type(exc).__name__}
        return {"available": bool(d.get("available")),
                "detail": str(d.get("detail", "")),
                "l2_verified": bool(d.get("l2_verified", False))}


# 历史名兼容: 旧版 LandlockSandbox 是"名字叫 landlock、实际只是 bwrap"的空壳,
# 现在指向真实内核强制后端, 老调用点 (含回归测试) 不再落到无强制的空壳上。
LandlockSandbox = HardenedBwrapSandbox
