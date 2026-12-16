"""子进程 OS 级出网强制层 —— 把「Internet OFF」从 Python 钩子落到真实内核边界。

补的是什么缺口
--------------
``net_gate`` patch 的是**当前 Python 进程**的 ``socket.getaddrinfo`` /
``socket.connect``。tuan 里大量路径会 ``subprocess`` 拉起原生命令
(curl / git / pip / node / MCP server / 后台 shell …)，这些进程**不走 Python
钩子**。前几轮靠 ``build_child_env`` 清洗 env + ``plan_egress`` 计划层裁决,
但 env 清洗拦不住一个直接 ``socket()`` 的二进制。

用户口径: "没有开启时, 就一定无法通过 tuan 的任何系统对供应商以外的地址
联网"; 且要"越严格越好", 同时"越简单越好, 太繁琐的安装会劝退人"。
因此这里**不编译、不装运行时**, 只把平台自带的隔离机制接到子进程 argv 前:

=========  =========================================  ======================
平台       包装 (零编译)                              结构性证据
=========  =========================================  ======================
Linux      ``bwrap --unshare-net --bind / / --dev /dev -- <argv>``
                                                       netns 内只剩 lo, 无默认路由
macOS      ``sandbox-exec -f <generated tuan.sb> <argv>``
                                                       Seatbelt `(deny network*)`
Windows    AppContainer / 受限 token (需一次 UAC)     暂无零编译等价, 如实标 false
=========  =========================================  ======================

``bwrap --unshare-net`` 是**内核 network namespace** 级隔离: 新 netns 里只有
未配置地址的 lo, 任何非回环 ``connect`` 直接 ``ENETUNREACH``, 与子进程用什么
语言写、是否读 env 完全无关。这比"清洗 env"高一个层级, 也补上了
``platform_guard`` 之前只探测/生成配置、没有任何执行路径消费它的空档。

诚实边界
--------
- 只在 ``net_gate.is_enabled()`` 为 False (Internet OFF / 出厂姿态) 时包装;
  开启后不包装, 由 egress 代理 / claim 强绑定承担。
- 能力探测**真实试跑一次** bwrap 并读 netns 结构, 不是"which 到了就算可用"。
  不可用则 ``enforced=false`` 并在 doctor 明确显示, 绝不冒充已隔离。
- Windows 没有零编译等价: 保留 ``windows_acl_script`` 的一次性授权入口,
  未授权时如实标"仅 Python 闸门 + env 清洗", 不写成已强制。
- 不做域名级过滤 (netns 是全断), 不拦入站监听, 不替代凭据隔离。
- 包装失败**不静默裸跑**: 由调用方按 ``strict`` 决定拒绝还是显式降级留痕。
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

log = logging.getLogger(__name__)

ENV_DISABLE = "TUAN_CHILD_GUARD_DISABLE"
ENV_FORCE = "TUAN_CHILD_GUARD_FORCE"
_PROBE_SCRIPT = (
    "import json,socket\n"
    "v='NO_ATTEMPT'\n"
    "try:\n"
    " s=socket.socket(socket.AF_INET,socket.SOCK_STREAM);s.settimeout(1.5)\n"
    " s.connect(('1.1.1.1',443));v='CONNECTED';s.close()\n"
    "except OSError as e: v='BLOCKED:%s'%e.errno\n"
    "except Exception as e: v='BLOCKED:%s'%type(e).__name__\n"
    "print(json.dumps({'verdict':v}))\n"
)
_CACHE_LOCK = threading.Lock()
_CAP_CACHE: Optional[dict[str, Any]] = None

# 进程级钩子: patch subprocess.Popen.__init__ / asyncio 两个 spawn 工厂。
_INSTALL_LOCK = threading.Lock()
_ORIG_POPEN_INIT: Any = None
_ORIG_ASYNC_EXEC: Any = None
_ORIG_ASYNC_SHELL: Any = None
_INSTALLED = False
# 授权作用域 (thread-local): 能力探测 / 自检进程在此作用域内不自动包装,
# 否则 A/B 对照组也会被隔离, 判据自证失效。作用域只给本模块内部使用。
_TLS = threading.local()
_HOOK_STATS = {"wrapped": 0, "skipped": 0, "scope_bypass": 0}
_HOOK_STATS_LOCK = threading.Lock()


def _in_scope() -> bool:
    return bool(getattr(_TLS, "authorized", 0))


@contextlib.contextmanager
def authorized_scope(reason: str = "") -> Iterator[None]:
    """仅限本模块能力探测/自检使用: 暂时关闭自动包装 (不改变 should_wrap 判定)。"""
    _TLS.authorized = getattr(_TLS, "authorized", 0) + 1
    try:
        yield
    finally:
        _TLS.authorized -= 1
        if _TLS.authorized <= 0:
            _TLS.authorized = 0


def _bump_hook(key: str) -> None:
    with _HOOK_STATS_LOCK:
        _HOOK_STATS[key] = _HOOK_STATS.get(key, 0) + 1


def hook_stats() -> dict[str, Any]:
    with _HOOK_STATS_LOCK:
        return dict(_HOOK_STATS)


def is_installed() -> bool:
    return _INSTALLED


# ------------------------------------------------------------------ 能力探测
def _run_probe(argv: list[str]) -> Optional[str]:
    # 能力探测必须绕过自动包装: 对照组裸跑才拿得到 baseline=CONNECTED。
    # 这是本模块唯一合法的 scope 用途, 不对外暴露成"可配置绕过"。
    with authorized_scope("capability-probe"):
        try:
            p = subprocess.run(argv, capture_output=True, text=True, timeout=15)
            return str(json.loads(p.stdout.strip().splitlines()[-1]).get("verdict")
                       or "NO_ATTEMPT")
        except (OSError, ValueError, IndexError, AttributeError,
                subprocess.SubprocessError) as exc:
            log.debug("child_guard 探针失败: %s", type(exc).__name__)
            return None


def _bwrap_probe() -> dict[str, Any]:
    """A/B 对照实测 ``bwrap --unshare-net`` 是否**真的**挡住出网。

    为什么必须对照: 单纯看到 ``BLOCKED:101`` 不能证明是隔离生效 —— 环境本身
    可能就没外网。另外 ``--bind / /`` 会把宿主 ``/sys``、``/proc`` 一并 bind
    进来, 读 ``/sys/class/net`` 看到的是宿主网卡列表, **不能**当作 netns 结构
    证据 (本轮实测踩过这个坑: 用 sysfs 判据把明明生效的隔离误判为不可用)。

    唯一严谨判据: 同一脚本、同一目标地址, 不包装时连得上 (CONNECTED),
    包装后被内核拒绝 (BLOCKED:101 = ENETUNREACH)。若无外网导致对照组也
    BLOCKED, 则标 ``inconclusive``, 如实降级, 不冒充已隔离。
    """
    exe = shutil.which("bwrap")
    if not exe:
        return {"available": False, "mechanism": "bwrap --unshare-net",
                "reason": "bwrap 未安装"}
    plain = [sys.executable, "-c", _PROBE_SCRIPT]
    wrapped = [exe, "--unshare-net", "--bind", "/", "/", "--dev", "/dev",
               "--"] + plain
    baseline = _run_probe(plain)
    isolated = _run_probe(wrapped)
    ok = baseline == "CONNECTED" and isinstance(isolated, str) and \
        isolated.startswith("BLOCKED")
    if not ok:
        reason = ("无外网, 无法自证隔离 (对照组也不可达)"
                  if baseline and baseline.startswith("BLOCKED")
                  else f"A/B 对照未通过 (baseline={baseline}, isolated={isolated})")
    else:
        reason = ""
    return {
        "available": ok, "mechanism": "bwrap --unshare-net",
        "baseline_verdict": baseline, "isolated_verdict": isolated,
        "verdict": isolated, "reason": reason,
        "structural_evidence": ok,
        "inconclusive": bool(baseline and baseline.startswith("BLOCKED")),
    }


def capability(*, refresh: bool = False) -> dict[str, Any]:
    """返回当前平台的子进程 OS 级出网强制能力 (进程内缓存, 只探测一次)。"""
    global _CAP_CACHE
    if _CAP_CACHE is not None and not refresh:
        return _CAP_CACHE
    with _CACHE_LOCK:
        if _CAP_CACHE is not None and not refresh:
            return _CAP_CACHE
        plat = "windows" if os.name == "nt" else ("macos" if sys.platform == "darwin"
                                                  else "linux")
        out: dict[str, Any] = {
            "platform": plat, "available": False, "mechanism": "",
            "wrapper": [], "reason": "", "structural_evidence": False,
            "pending_user_action": [],
        }
        if plat == "linux":
            pr = _bwrap_probe()
            out.update(pr)
            if pr["available"]:
                exe = shutil.which("bwrap") or "bwrap"
                out["wrapper"] = [exe, "--unshare-net", "--bind", "/", "/",
                                  "--dev", "/dev", "--"]
        elif plat == "macos":
            exe = shutil.which("sandbox-exec")
            from . import platform_guard, security_setup as ss
            home = ss.setup_path().parent / "sandbox"
            profile = home / "tuan.sb"
            if exe and profile.is_file():
                text = profile.read_text(encoding="utf-8")
                if "(deny network*)" in text:
                    out.update({"available": True, "mechanism": "sandbox-exec (Seatbelt)",
                                "wrapper": [exe, "-f", str(profile), "--"],
                                "structural_evidence": True,
                                "reason": ""})
                else:
                    out["reason"] = "tuan.sb 缺少 (deny network*)"
            else:
                out["reason"] = "sandbox-exec 或 tuan.sb 不可用 (跑一次 tuan security-setup)"
        else:
            out["reason"] = "Windows 无零编译等价; 需一次性 UAC/AppContainer 授权"
            out["pending_user_action"] = [
                "以管理员运行一次 tuan security-setup 生成的 tuan-acl-init.ps1"]
        _CAP_CACHE = out
        return out


def invalidate_cache() -> None:
    """姿态/环境变更后显式失效 (下一次调用重新实跑探针)。"""
    global _CAP_CACHE
    with _CACHE_LOCK:
        _CAP_CACHE = None


# ------------------------------------------------------------------ 包装判定
def _gate_off() -> bool:
    """Internet 总闸是否处于 OFF (fail-closed: 读不到按 OFF)。"""
    try:
        from . import net_gate
        return not net_gate.is_enabled()
    except Exception as exc:  # 宽异常兜底 (fail-closed)
        log.debug("child_guard 读总闸失败, 按 OFF: %s", exc)
        return True


def _os_enforcement_requested() -> bool:
    try:
        from . import security_setup as ss
        return ss.os_enforcement_requested()
    except Exception:
        return True   # 未配置 = 最严格


def should_wrap() -> tuple[bool, str]:
    """是否该给子进程套 OS 级网卡隔离; 返回 ``(wrap, reason)``。"""
    if os.environ.get(ENV_DISABLE, "").strip().lower() in ("1", "true", "on", "yes"):
        return False, "TUAN_CHILD_GUARD_DISABLE 显式关闭"
    force = os.environ.get(ENV_FORCE, "").strip().lower() in ("1", "true", "on", "yes")
    if not force and not _gate_off():
        return False, "Internet 已开启 (无需 OS 级全断)"
    if not force and not _os_enforcement_requested():
        return False, "姿态显式只要 Python 闸门 (doctor 标 DEGRADED)"
    cap = capability()
    if not cap["available"]:
        return False, "OS 级机制不可用: " + (cap.get("reason") or "未知")
    return True, cap["mechanism"]


def wrap_argv(cmd: Any, *, shell: bool = False) -> Optional[list[str]]:
    """把命令转成「带隔离前缀」的 argv; 不该包装时返回 None。

    返回非 None 时调用方必须把 ``shell`` 改为 False (前缀是 argv, 不是 shell 串)。
    ``shell`` 参数为 True 的串命令显式转成 ``/bin/sh -c <cmd>`` 再包装, 语义等价。
    """
    wrap, _ = should_wrap()
    if not wrap:
        return None
    prefix = list(capability()["wrapper"])
    if shell:
        if isinstance(cmd, (list, tuple)):
            return None   # shell 为 True 且 cmd 为 list 是异常组合, 交原路径
        return prefix + ["/bin/sh", "-c", str(cmd)]
    if isinstance(cmd, (list, tuple)):
        argv = [str(x) for x in cmd]
    elif isinstance(cmd, str):
        # 非 shell 的字符串命令 (subprocess 会当作可执行文件名)
        argv = [cmd]
    else:
        return None
    if not argv:
        return None
    # 防递归: 已经在隔离前缀里的命令不再套第二层
    if argv[0] == prefix[0] or Path(argv[0]).name == Path(prefix[0]).name:
        return None
    return prefix + argv


def probe_isolation(*, force: bool = False) -> dict[str, Any]:
    """给测试/doctor 用的一次性对抗证据 (真实起子进程)。"""
    cap = capability()
    wrapped = wrap_argv([sys.executable, "-c", _PROBE_SCRIPT])
    if wrapped is None and not force:
        return {"wrapped": False, "reason": should_wrap()[1],
                "capability": cap, "blocked": False, "evidence": None}
    argv = wrapped or (list(cap["wrapper"]) + [sys.executable, "-c", _PROBE_SCRIPT]
                       if cap["wrapper"] else [])
    if not argv:
        return {"wrapped": False, "reason": "无可用 wrapper", "capability": cap,
                "blocked": False, "evidence": None}
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=20)
        ev = json.loads(p.stdout.strip().splitlines()[-1])
    except (OSError, ValueError, IndexError, subprocess.SubprocessError) as exc:
        return {"wrapped": True, "reason": f"探针失败: {type(exc).__name__}",
                "capability": cap, "blocked": False, "evidence": None}
    blocked = str(ev.get("verdict") or "").startswith("BLOCKED")
    cap = capability()
    baseline = cap.get("baseline_verdict")
    return {"wrapped": True, "reason": cap["mechanism"], "capability": cap,
            "blocked": blocked, "evidence": ev,
            "ab_proof": baseline == "CONNECTED" and blocked,
            "baseline_verdict": baseline}


# ------------------------------------------------------------------ 进程级钩子
def _patched_popen_init(self: Any, args: Any, *a: Any, **kw: Any) -> Any:
    """subprocess.Popen.__init__ 钩子: 覆盖全仓 180+ 处裸调出口。

    为什么下沉到这一层: 上一轮只在 ``core/proc.py`` 的两个函数里显式包装,
    但 AST 盘点显示 ``tuan_cli/`` 下有 180+ 处直接 ``subprocess.run`` /
    ``Popen`` / ``asyncio.create_subprocess_exec``, 它们全都不经过那两个入口。
    逐个改调用点既易漏又无法防新增; patch 进程级工厂是唯一能给出
    "任何系统"覆盖的位置 (与 net_gate patch socket 同构)。
    """
    global _ORIG_POPEN_INIT
    if _in_scope():
        _bump_hook("scope_bypass")
        return _ORIG_POPEN_INIT(self, args, *a, **kw)
    shell = bool(kw.get("shell", False))
    guarded = wrap_argv(args, shell=shell)
    if guarded is None:
        _bump_hook("skipped")
        return _ORIG_POPEN_INIT(self, args, *a, **kw)
    # 包装后必须是 argv + shell=False; 同时保留调用方给的全部其它 kwargs。
    kw = dict(kw)
    kw["shell"] = False
    _bump_hook("wrapped")
    return _ORIG_POPEN_INIT(self, guarded, *a, **kw)


def _async_exec_wrapper(orig: Callable[..., Any]) -> Callable[..., Any]:
    """包装 ``asyncio.create_subprocess_exec(*args, **kwargs)``。"""
    def _wrapped(*args: Any, **kwargs: Any) -> Any:
        if _in_scope():
            _bump_hook("scope_bypass")
            return orig(*args, **kwargs)
        guarded = wrap_argv(list(args))
        if guarded is None:
            _bump_hook("skipped")
            return orig(*args, **kwargs)
        _bump_hook("wrapped")
        return orig(*guarded, **kwargs)
    return _wrapped


def _async_shell_wrapper(orig: Callable[..., Any]) -> Callable[..., Any]:
    """包装 ``asyncio.create_subprocess_shell(cmd, **kwargs)``。

    shell 语义转 ``/bin/sh -c`` 后交给 exec 工厂, 保持与同步路径同一判据。
    """
    def _wrapped(cmd: Any, *args: Any, **kwargs: Any) -> Any:
        if _in_scope():
            _bump_hook("scope_bypass")
            return orig(cmd, *args, **kwargs)
        guarded = wrap_argv(cmd, shell=True)
        if guarded is None:
            _bump_hook("skipped")
            return orig(cmd, *args, **kwargs)
        _bump_hook("wrapped")
        # 前缀里已含 /bin/sh -c, 用 exec 工厂启动 argv (不再经 shell 工厂)。
        return _ORIG_ASYNC_EXEC(*guarded, **kwargs)
    return _wrapped


def install() -> bool:
    """安装进程级子进程出网钩子 (幂等)。返回是否已安装。

    刻意**不**在导入时自动调用, 也不在这里做能力探测 (``capability()`` 会真实
    起两次子进程, 约 0.1–3s, 放进冷启动会毁掉 perf-cold-start.md 的优化)。
    探测发生在第一次真实子进程启动时, 由 ``wrap_argv`` 惰性触发。
    """
    global _INSTALLED, _ORIG_POPEN_INIT, _ORIG_ASYNC_EXEC, _ORIG_ASYNC_SHELL
    if _INSTALLED:
        return True
    with _INSTALL_LOCK:
        if _INSTALLED:
            return True
        _ORIG_POPEN_INIT = subprocess.Popen.__init__
        _ORIG_ASYNC_EXEC = asyncio.create_subprocess_exec
        _ORIG_ASYNC_SHELL = asyncio.create_subprocess_shell
        subprocess.Popen.__init__ = _patched_popen_init
        asyncio.create_subprocess_exec = _async_exec_wrapper(_ORIG_ASYNC_EXEC)
        asyncio.create_subprocess_shell = _async_shell_wrapper(_ORIG_ASYNC_SHELL)
        _INSTALLED = True
        log.debug("child-guard installed (subprocess.Popen / asyncio spawn)")
    return True


def uninstall() -> None:
    """仅供测试/受控回退; 生产路径不调用。"""
    global _INSTALLED
    if not _INSTALLED:
        return
    with _INSTALL_LOCK:
        if not _INSTALLED:
            return
        if _ORIG_POPEN_INIT is not None:
            subprocess.Popen.__init__ = _ORIG_POPEN_INIT
        if _ORIG_ASYNC_EXEC is not None:
            asyncio.create_subprocess_exec = _ORIG_ASYNC_EXEC
        if _ORIG_ASYNC_SHELL is not None:
            asyncio.create_subprocess_shell = _ORIG_ASYNC_SHELL
        _INSTALLED = False


def status_lines() -> list[str]:
    """doctor --compact 的纯文本姿态行 (无 ANSI)。"""
    cap = capability()
    wrap, reason = should_wrap()
    st = hook_stats()
    lines = [
        "child egress guard: " + (f"{cap['mechanism']} | enforced="
                                   f"{'true' if wrap else 'false'} | hook="
                                   f"{'installed' if _INSTALLED else 'not-installed'}"
                                   f" | wrapped={st.get('wrapped', 0)}"),
    ]
    if cap.get("structural_evidence"):
        lines.append("child egress evidence: A/B connect "
                     + str(cap.get("baseline_verdict") or "?") + " -> "
                     + str(cap.get("isolated_verdict") or "?")
                     + " (unshare-net 内核 netns)")
    elif cap.get("inconclusive"):
        lines.append("child egress evidence: INCONCLUSIVE (本机无外网, "
                     "对照组也不可达; 不冒充已验证)")
    if not wrap:
        lines.append("child egress note: " + reason + " (如实标注, 不冒充已隔离)")
    for a in cap.get("pending_user_action") or []:
        lines.append("child egress pending: " + a)
    return lines


__all__ = ["capability", "invalidate_cache", "should_wrap", "wrap_argv",
           "probe_isolation", "status_lines", "install", "uninstall",
           "is_installed", "hook_stats", "authorized_scope",
           "ENV_DISABLE", "ENV_FORCE"]
