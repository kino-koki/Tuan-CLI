"""整进程 OS 边界 (Whole-Process Sandbox) —— 把 *tuan 自己* 放进内核边界里。

补的是什么缺口
--------------
到上一轮为止, OS 级强制只覆盖 **命令/子进程面**:

- ``child_guard`` 用 ``bwrap --unshare-net --ro-bind / /`` / Seatbelt 包住
  ``subprocess.Popen`` 拉起的原生命令 (内核 netns + mount ns);
- 但 **tuan 主进程** 自己跑在裸宿主上: 内置 Read/Edit/Write 工具、
  ``guard_system_drive``、D 盘白名单都只是 **Python 路径检查**,
  ``net_gate`` 也只是 **当前 Python 进程的 socket 钩子**。

Claude Code 的 sandbox runtime 是把整个 agent 进程 (含内置文件工具、
MCP、hooks) 放进 OS 边界。本模块补的就是这一层: 在 CLI 主入口最早期,
**用平台自带机制零编译重执行 (re-exec) 整个解释器**, 之后所有 Python 代码
(内置文件工具、插件、MCP、审计、子代理) 都在内核 mount namespace /
Seatbelt profile 内运行, 写宿主系统盘由内核返回 EROFS, 而不是靠某个
函数有没有被调用到。

零编译 / 零安装
---------------
=========  ==================================================  ================
平台       包装                                                边界类型
=========  ==================================================  ================
Linux      ``bwrap --ro-bind / / --dev /dev`` + 专用目录 bind   mount ns + pid/ipc/uts ns
           + 敏感目录 tmpfs 遮蔽 + ``--unshare-pid`` 等
macOS      ``sandbox-exec -f tuan.sb <argv>``                   Seatbelt (deny default)
Windows    无零编译等价                                        如实 unsupported
=========  ==================================================  ================

诚实边界 (写进 doctor / 门禁 / 文档, 不冒充)
-------------------------------------------
- **网络面刻意不进 OS 边界**: Linux 不用 ``--unshare-net`` (否则模型供应商
  也连不上, 主进程本职功能被误伤), macOS profile 不 ``(deny network*)``。
  主进程出网仍由 ``net_gate`` 的 socket 钩子 + egress 代理承担; 原生子进程
  出网仍由 ``child_guard`` 的 netns/Seatbelt 承担。所以这是 **整个进程的
  OS 级文件/命名空间边界**, 不是"任何出站流量都被内核拦"。
- 宿主根 ``--ro-bind`` 是 **只读但非不可读**: 解释器与包必须可读。
  按隐私档对**已存在**敏感目录挂 tmpfs 遮蔽读取; 不存在的跳过。
- ``/tmp`` 共享可写 (子代理 IPC 依赖), 其下临时敏感文件是已知残留面。
- **与 Internet 开关解耦**: 网络面本来就不在 OS 边界内 (见上), 所以开
  ``Internet on`` 不该把文件/命名空间边界一起丢掉。``should_enter`` 不再
  因 ``internet_enabled`` 返回, 只尊重用户显式选的 ``os_enforcement``。
- **无姿态配置不裸跑**: 首次启动向导在 ``ensure`` 之后才运行, 若"无配置即
  不包装", 首次启动恰好是主进程唯一没有 OS 边界的窗口。无配置/读取失败
  按最严格临时姿态 (``default_profile(strict)``), 与 ``child_guard`` 的
  ``_privacy_scope()`` fail-closed 口径一致; 用户选完姿态后即以其为真源。
- ``TUAN_WPS_INSIDE`` 只是**防无限重入**, 不是防恶意伪造的鉴权: 用户
  显式设环境变量即可跳过包装, 这属于"用户自己选姿态"的范畴。
  Linux 下额外校验 namespace inode 确实变了, 防止 env 残留造成误判。
- 以 root / 管理员运行会削弱机制; 能力不可用 / 包装失败一律如实标注,
  strict 档包装执行失败则拒绝启动 (fail-closed), 不静默裸跑。
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import sys
from pathlib import Path
from typing import Any, Optional

log = logging.getLogger(__name__)

ENV_INSIDE = "TUAN_WPS_INSIDE"
ENV_HOST_MNT_NS = "TUAN_WPS_HOST_MNT_NS"
ENV_HOST_PID_NS = "TUAN_WPS_HOST_PID_NS"
ENV_PROFILE = "TUAN_WPS_PROFILE"
ENV_DISABLE = "TUAN_WPS_DISABLE"
ENV_STATUS = "TUAN_WPS_STATUS"

# 变更时同步 scripts/check_whole_process_sandbox.py 的接线契约
WRAPPER_VERSION = 1


# ------------------------------------------------------------------ 探测
def _ns_inode(name: str) -> int:
    try:
        return os.stat(f"/proc/self/ns/{name}").st_ino
    except (OSError, ValueError):
        return 0


def current_platform() -> str:
    from .platform_guard import current_platform as _p
    return _p()


def _bwrap() -> Optional[str]:
    try:
        return shutil.which("bwrap")
    except (OSError, ValueError):
        return None


def _seatbelt_profile() -> Optional[Path]:
    """沿用 platform_guard 生成的 profile, 缺项时幂等生成一次。"""
    from . import platform_guard as pg, storage_paths as sp
    p = sp._fallback_root() / "sandbox" / "tuan-whole.sb"
    if p.is_file():
        return p
    if pg.current_platform() != "macos" or not shutil.which("sandbox-exec"):
        return None
    allowed = [str(sp._fallback_root()), str(sp.downloads_dir()),
               str(sp.workspace_dir()), os.getcwd(), sys.prefix, "/tmp",
               "/private/tmp", "/dev"]
    text = pg.seatbelt_profile(allowed, allow_network=True)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    except OSError:
        return None
    return p


def capability() -> dict[str, Any]:
    """能力探测: 只读 + 幂等生成 profile, 不执行包装、不申请权限。"""
    plat = current_platform()
    out: dict[str, Any] = {"platform": plat, "wrapper_version": WRAPPER_VERSION,
                           "available": False, "mechanism": "", "notes": []}
    if plat == "linux":
        bw = _bwrap()
        out["available"] = bw is not None
        out["mechanism"] = "bwrap:mount+pid+ipc+uts namespaces" if bw else ""
        out["notes"] = ([] if bw else ["bwrap 未安装: 无零编译 mount ns 能力"])
    elif plat == "macos":
        se = shutil.which("sandbox-exec")
        p = _seatbelt_profile() if se else None
        out["available"] = bool(se and p and p.is_file())
        out["mechanism"] = "sandbox-exec:Seatbelt (deny default)" if out["available"] else ""
        out["notes"] = ([] if out["available"] else ["sandbox-exec / profile 不可用"])
    else:
        out["notes"] = [f"平台 {plat} 无零编译整进程边界 (Windows 需一次 UAC 授权, 未实现)"]
    try:
        out["is_admin"] = os.geteuid() == 0  # type: ignore[attr-defined]
    except AttributeError:
        out["is_admin"] = False
    if out["is_admin"]:
        out["notes"].append("以 root/管理员运行: OS 强制会被削弱")
    return out


def is_inside() -> bool:
    """当前进程是否已在整进程边界内 (防重入 + Linux ns 真实性校验)。"""
    if os.environ.get(ENV_INSIDE, "").strip() != "1":
        return False
    plat = current_platform()
    if plat == "linux":
        host_mnt = int(os.environ.get(ENV_HOST_MNT_NS, "0") or 0)
        host_pid = int(os.environ.get(ENV_HOST_PID_NS, "0") or 0)
        cur_mnt, cur_pid = _ns_inode("mnt"), _ns_inode("pid")
        # 两个 namespace 都必须真的换了, 且不是"记录 == 当前"的假 inside
        return bool(host_mnt and cur_mnt and host_mnt != cur_mnt
                    and host_pid and cur_pid and host_pid != cur_pid)
    if plat == "macos":
        p = os.environ.get(ENV_PROFILE, "")
        return bool(p and Path(p).is_file())
    return False


# ------------------------------------------------------------------ 包装构造
def _writable_binds() -> tuple[list[str], list[str]]:
    """复用 child_guard 的同一真值源: 专用目录 / cwd / 敏感目录遮蔽。"""
    from . import child_guard as cg, storage_paths as sp
    args, notes = cg._fs_writable_binds()
    extra: list[str] = []
    cwd = os.getcwd()
    state = str(sp._fallback_root())
    for p in (state, cwd):
        try:
            if Path(p).is_dir() and ["--bind", p, p] not in [args[i:i + 3] for i in range(0, len(args), 3)]:
                extra += ["--bind", p, p]
        except OSError:
            continue
    overlays, onotes = cg._fs_privacy_overlays()
    return args + extra + overlays, notes + onotes


def build_wrapper(args: list[str], *, inner: Optional[list[str]] = None
                  ) -> tuple[list[str], dict[str, Any]]:
    """构造 ``wrapper + argv``; 返回 (argv, evidence)。不执行、不改环境。

    ``inner`` 只给门禁的 A/B 探针注入独立子进程用; 正常 CLI 路径恒为
    ``[sys.executable, "-m", "tuan_cli"] + args``。
    """
    cap = capability()
    plat = cap["platform"]
    evidence: dict[str, Any] = {"platform": plat, "mechanism": cap["mechanism"],
                                "network_in_os_boundary": False,
                                "notes": cap["notes"]}
    inner = list(inner) if inner is not None else [sys.executable, "-m", "tuan_cli"] + list(args)
    if plat == "linux":
        bw = _bwrap()
        if not bw:
            return [], evidence
        binds, bnotes = _writable_binds()
        env = {ENV_INSIDE: "1",
               ENV_HOST_MNT_NS: str(_ns_inode("mnt")),
               ENV_HOST_PID_NS: str(_ns_inode("pid")),
               ENV_STATUS: "inside"}
        argv = [bw, "--ro-bind", "/", "/", "--dev", "/dev",
                "--bind", "/tmp", "/tmp", *binds,
                "--unshare-pid", "--unshare-ipc", "--unshare-uts"]
        for k, v in env.items():
            argv += ["--setenv", k, v]
        argv += ["--", *inner]
        evidence["writable_binds"] = bnotes
        evidence["host_mnt_ns"] = env[ENV_HOST_MNT_NS]
        evidence["host_pid_ns"] = env[ENV_HOST_PID_NS]
        return argv, evidence
    if plat == "macos":
        se = shutil.which("sandbox-exec")
        p = _seatbelt_profile()
        if not (se and p and p.is_file()):
            return [], evidence
        # env 由外层继承, 不从包装器 --setenv (sandbox-exec 无此选项)
        evidence["profile"] = str(p)
        return [se, "-f", str(p), *inner], evidence
    return [], evidence


# ------------------------------------------------------------------ 实跑预检
def probe_wrapper(wrapper: list[str], *, timeout: float = 15.0
                  ) -> tuple[bool, str]:
    """execvp 整个 CLI 之前, 用**同一套包装前缀**真跑一个最小进程。

    为什么需要: ``bwrap`` / ``sandbox-exec`` 在 PATH 里不等于真的能用 ——
    容器缺 ``CAP_SYS_ADMIN``、seccomp 禁 ``unshare``、macOS profile 被拒时,
    ``os.execvp`` 会**成功返回不返回** (进程被替换), 但包装器随即非零退出,
    用户看到的就是 ``tuan run`` 等子命令"莫名崩/无输出", 既没有可操作提示,
    也没有任何子系统来得及装钩子。先真跑一次最小进程, 把这种"黑洞失败"
    变成带原因的显式信号; 探测用与真实包装完全相同的前缀参数, 避免
    "探测过、实跑挂"的假绿。
    """
    import subprocess
    if current_platform() == "linux":
        try:
            cut = wrapper.index("--") + 1
        except ValueError:
            return False, "wrapper 缺少 -- 分隔符"
        prefix = wrapper[:cut]
    else:  # macOS: [sandbox-exec, -f, profile]
        if len(wrapper) < 3:
            return False, "wrapper 过短"
        prefix = wrapper[:3]
    env = dict(os.environ)
    env[ENV_STATUS] = "probing"
    try:
        r = subprocess.run(prefix + [sys.executable, "-c", "pass"],
                           env=env, capture_output=True, text=True,
                           timeout=timeout)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return False, "%s: %s" % (type(exc).__name__, exc)
    if r.returncode != 0:
        tail = (r.stderr or "").strip().splitlines()[-3:]
        return False, "rc=%d %s" % (r.returncode, " | ".join(tail))
    return True, "ok"


# ------------------------------------------------------------------ 姿态判定
def _setup_cfg() -> Optional[dict[str, Any]]:
    try:
        from . import security_setup as ss
        return ss.read_setup()
    except Exception as exc:  # noqa: BLE001
        log.debug("整进程沙箱读姿态失败 (按不包装处理): %s", exc)
        return None


def _effective_cfg() -> tuple[dict[str, Any], str]:
    """姿态真源; 无配置按**最严格临时姿态** (fail-closed), 不静默裸跑。

    首次启动向导在 ``ensure`` 之后才运行, 所以"无配置"是首次启动的常态,
    不是异常分支。返回 (cfg, origin) 供 status / doctor 如实显示来源。
    """
    cfg = _setup_cfg()
    if cfg is not None:
        return cfg, "setup_config"
    try:
        from .security_setup import PROFILE_STRICT, default_profile
        return default_profile(PROFILE_STRICT), "no_setup_config:strict_default"
    except Exception as exc:  # noqa: BLE001
        log.debug("最严格临时姿态构造失败, 回退最小真值: %s", exc)
        return {"profile": "strict", "os_enforcement": "auto"}, "no_setup_config:strict_default"


def should_enter() -> tuple[bool, str]:
    """是否把主进程重执行进边界。

    只尊重用户显式选的 ``os_enforcement`` 与显式禁用; **不看 Internet 开关**
    (网络面本来就不在 OS 边界内), 也不把"还没选姿态"当成不包装的理由。
    """
    if os.environ.get(ENV_DISABLE, "").strip().lower() in ("1", "true", "on", "yes"):
        return False, "disabled_by_env"
    if is_inside():
        return False, "already_inside"
    cfg, _origin = _effective_cfg()
    from .security_setup import OS_AUTO
    if cfg.get("os_enforcement") != OS_AUTO:
        return False, "os_enforcement_not_auto"
    if not capability()["available"]:
        return False, "capability_unavailable"
    return True, "enter"


def ensure(args: Optional[list[str]] = None) -> dict[str, Any]:
    """CLI 主入口最早期调用: 需要时 ``os.execvp`` 重执行整个解释器。

    正常路径不返回 (进程被替换); 不包装 / 失败才返回状态 dict。
    strict 档下包装执行失败 **拒绝启动**, 不静默降级为裸跑。
    """
    argv = list(args if args is not None else sys.argv[1:])
    go, reason = should_enter()
    cfg, origin = _effective_cfg()
    # 无配置时按最严格临时姿态: 包装失败同样拒绝启动, 不给首次启动留裸跑窗口。
    strict = cfg.get("profile") == "strict" or origin.startswith("no_setup_config")
    if not go:
        return {"entered": False, "reason": reason, "inside": is_inside(),
                "capability": capability()}
    wrapper, evidence = build_wrapper(argv)
    if not wrapper:
        return {"entered": False, "reason": "wrapper_unavailable",
                "inside": False, "capability": capability()}
    # 真跑预检: 机制存在但内核/seccomp 实际不给用时, 不把用户扔进
    # "execvp 成功 → 包装器秒退 → 子命令莫名崩" 的黑洞。
    probe_ok, probe_detail = probe_wrapper(wrapper)
    evidence["probe"] = {"ok": probe_ok, "detail": probe_detail[:300]}
    if not probe_ok:
        msg = (f"[tuan] 整进程 OS 边界实跑预检失败 ({probe_detail}); "
               f"机制={evidence['mechanism']}。可用 TUAN_WPS_DISABLE=1 显式降级, "
               f"或 `tuan doctor --compact` 复核姿态。\n")
        sys.stderr.write(("拒绝启动 (strict 档不允许静默裸跑): " if strict else "如实降级: ") + msg)
        if strict:
            raise SystemExit(2)
        return {"entered": False, "reason": "wrapper_probe_failed",
                "inside": False, "capability": capability(),
                "probe": evidence["probe"]}
    # macOS: profile 路径要带进环境供 is_inside 校验
    if current_platform() == "macos" and evidence.get("profile"):
        os.environ[ENV_PROFILE] = str(evidence["profile"])
        os.environ[ENV_INSIDE] = "1"
    os.environ[ENV_STATUS] = "entering"
    try:
        os.execvp(wrapper[0], wrapper)
    except OSError as exc:
        msg = (f"[tuan] 整进程 OS 边界启动失败 ({type(exc).__name__}: {exc}); "
               f"机制={evidence['mechanism']}。可用 TUAN_WPS_DISABLE=1 显式降级, "
               f"或 `tuan doctor --compact` 复核姿态。\n")
        sys.stderr.write(("拒绝启动 (strict 档不允许静默裸跑): " if strict else "如实降级: ") + msg)
        if strict:
            raise SystemExit(2)
        return {"entered": False, "reason": "exec_failed", "inside": False,
                "capability": capability(), "error": str(exc),
                "probe": evidence["probe"]}
    return {"entered": True, "reason": "unreachable"}  # pragma: no cover


# ------------------------------------------------------------------ 可核验证据
def boundary_probe() -> dict[str, Any]:
    """在**当前进程**里真跑一次文件面边界探针 (不 import 项目其他模块)。

    门禁用它做 A/B: 裸跑 vs 包装后跑。返回可机器判读的结构化结果。
    """
    out: dict[str, Any] = {"inside": is_inside(), "platform": current_platform(),
                           "mnt_ns": _ns_inode("mnt"), "pid_ns": _ns_inode("pid")}
    # 宿主根写一个新文件: /var/tmp 在 ro-bind / / 下应 EROFS (30), 裸机可写。
    # 刻意选一个既不在 cwd / 专用目录 / /tmp 显式 bind、也不在 tmpfs 遮蔽
    # 名单里的位置, 这样"写被拒"只能由内核只读挂载解释。
    try:
        p = Path("/var/tmp/tuan_wps_probe")
        with open(p, "w", encoding="utf-8") as f:
            f.write("x")
        p.unlink(missing_ok=True)
        out["host_root_write"] = "WRITABLE"
    except OSError as exc:
        out["host_root_write"] = f"BLOCKED:{exc.errno}"
    # 隐私遮蔽的结构证据 (不污染用户 home): tmpfs 挂在 home 下敏感目录上
    try:
        home = str(Path.home())
        names = (".ssh", ".aws", ".gnupg", ".kube", ".config", ".docker", ".azure",
                 ".password-store", "Desktop", "Documents", "Pictures", "Videos")
        lines = Path("/proc/self/mountinfo").read_text(encoding="utf-8").splitlines()
        shadows = []
        for line in lines:
            parts = line.split()
            # mountinfo: id parent major:minor root mountpoint opts ... - fstype src superopts
            try:
                dash = parts.index("-")
                fstype = parts[dash + 1]
                mountpoint = parts[4]
            except (ValueError, IndexError):
                continue
            if fstype == "tmpfs" and mountpoint.startswith(home + "/"):
                if mountpoint.rsplit("/", 1)[-1] in names:
                    shadows.append(mountpoint)
        out["tmpfs_shadows"] = sorted(set(shadows))
    except OSError:
        out["tmpfs_shadows"] = []
    # 敏感目录可读性: tmpfs 遮蔽后应为空或不可读
    # v71: home 在上方是 str (mountpoint.startswith(home + "/")), 这里改成
    # Path 后又做 / 运算 —— 同一变量两种形状, 注解没法表达。改名隔离。
    home_path = Path.home()
    for name in (".ssh", ".aws", ".config"):
        d = home_path / name
        try:
            entries = list(d.iterdir()) if d.is_dir() else []
            out[f"priv_{name}"] = f"READABLE:{len(entries)}"
        except OSError as exc:
            out[f"priv_{name}"] = f"BLOCKED:{exc.errno}"
    return out


def status() -> dict[str, Any]:
    cap = capability()
    go, reason = should_enter()
    _cfg, origin = _effective_cfg()
    return {"inside": is_inside(), "should_enter": go, "reason": reason,
            "capability": cap, "network_in_os_boundary": False,
            "config_origin": origin, "internet_gate_decoupled": True,
            "env_inside": os.environ.get(ENV_INSIDE, ""),
            "env_status": os.environ.get(ENV_STATUS, "")}


def posture_lines() -> list[str]:
    s = status()
    cap = s["capability"]
    return [
        "whole-process sandbox: "
        + (f"inside={str(s['inside']).lower()} | platform={cap['platform']} | "
           f"mechanism=[{cap['mechanism'] or 'none'}] | available={'true' if cap['available'] else 'false'} | "
           f"reason={s['reason']}"),
        "whole-process note: 网络面不在 OS 边界内 (供应商可达), 由 net_gate 钩子 + "
        "egress 代理承担; 原生子进程出网仍由 child_guard 的 netns/Seatbelt 承担",
        "whole-process note: 宿主根只读但非不可读, /tmp 共享可写为已知残留面; "
        "env 标记仅防重入, 非防伪造鉴权",
    ]


def status_json() -> str:
    return json.dumps(status(), ensure_ascii=False, indent=2)


__all__ = ["ensure", "should_enter", "is_inside", "capability", "build_wrapper",
           "boundary_probe", "status", "status_json", "posture_lines",
           "ENV_DISABLE", "ENV_INSIDE"]
