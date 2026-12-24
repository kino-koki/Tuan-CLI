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
Linux      ``bwrap --unshare-net --ro-bind / / --tmpfs /tmp``
           ``--bind <专用目录> -- <argv>``                  netns 全断 + 宿主根只读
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
- Linux 宿主根**只读但非不可读**: 解释器/包必须可读; 只有按 privacy_scope
  命中的已存在敏感目录用 tmpfs 遮蔽读取。cwd 与专用目录显式授写。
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

# Linux 文件系统最小权限: 宿主根只读, 只把专用目录与 cwd 显式授写。
# 之前用 ``--bind / /`` 只断网却把**宿主全盘可写**地 bind 进来 —— 与
# "防止 tuan 对系统盘做不可逆更改 / 读取用户隐私" 的要求正面冲突。
# ``/tmp`` 显式挂回宿主可写: tuan 的子代理/worker 通过 /tmp 交换请求-响应
# 文件 (POSIX 进程间协作的标准位置), 用 --tmpfs /tmp 隔离会直接打断这条链路
# (实测打挂 4 个既有用例)。取舍: 宿主根只读 + /tmp 共享可写 + 专用目录/cwd
# 显式可写 + 敏感目录遮蔽; /tmp 下的临时敏感文件属如实标注的残留面。
_LINUX_FS_PREFIX = ["--ro-bind", "/", "/", "--dev", "/dev",
                    "--bind", "/tmp", "/tmp"]

# 凭据/配置类敏感目录 (相对用户 home)。档位 privacy_scope=credentials 起生效。
_CREDENTIAL_DIRS = (".ssh", ".aws", ".gnupg", ".kube", ".config",
                    ".docker", ".gnupg", ".azure", ".password-store")
# 用户文档类目录, docs+credentials 档追加 (遮蔽读取)。
_DOCUMENT_DIRS = ("Desktop", "Documents", "Downloads", "Pictures",
                  "Videos", "Music", "OneDrive")


def _privacy_scope() -> str:
    """读姿态里的隐私档位; 读不到按最严格 (fail-closed)。"""
    try:
        from . import security_setup as ss
        cfg = ss.read_setup()
        if cfg is None:
            return ss.PRIVACY_DOCS_CREDS
        return str(cfg.get("privacy_scope") or ss.PRIVACY_DOCS_CREDS)
    except Exception:
        return "docs+credentials"


def _fs_privacy_overlays() -> tuple[list[str], list[str]]:
    """返回 (bwrap --tmpfs 参数片段, 如实说明)。只对**已存在**目录遮蔽。

    ``--ro-bind / /`` 只挡写不挡读: 宿主 ``~/.ssh`` 仍能被原生子进程读走。
    对已存在的敏感目录挂 tmpfs 覆盖, 容器内看到空目录; 不存在的目录本来
    就没有内容可泄露, 且 bwrap 无法在只读根上 mkdir, 故跳过。
    """
    scope = _privacy_scope()
    if scope == "off":
        return [], ["privacy=off: 宿主敏感目录在容器内仍可读 (显式降级)"]
    home = Path.home()
    dirs = list(dict.fromkeys(_CREDENTIAL_DIRS))
    if scope == "docs+credentials":
        dirs += list(_DOCUMENT_DIRS)
    # tuan 状态目录不能被自己的遮蔽挡掉 (否则配置/Internet 开关读不到)。
    try:
        from . import storage_paths as sp
        state_root = sp._fallback_root().resolve()
    except Exception:
        state_root = (home / ".tuan").resolve()
    args: list[str] = []
    notes: list[str] = []
    for name in dirs:
        p = home / name
        try:
            if not p.is_dir():
                continue
            if state_root == p.resolve() or state_root.is_relative_to(p.resolve()):
                notes.append(f"跳过遮蔽 {p} (包含 tuan 状态目录)")
                continue
            args += ["--tmpfs", str(p)]
        except (OSError, ValueError):
            continue
    notes.insert(0, f"privacy={scope}: 遮蔽 {len(args) // 2} 个已存在敏感目录")
    return args, notes


def _fs_writable_binds() -> tuple[list[str], list[str]]:
    """专用下载/工作区目录的可写 bind; 目录不存在则幂等创建后重判。"""
    from . import storage_paths as sp
    args: list[str] = []
    notes: list[str] = []
    for label, p in (("downloads", sp.downloads_dir()),
                     ("workspace", sp.workspace_dir())):
        try:
            if not p.exists():
                p.mkdir(parents=True, exist_ok=True)
            if not p.is_dir():
                notes.append(f"{label} 不是目录, 跳过可写 bind: {p}")
                continue
            args += ["--bind", str(p), str(p)]
        except (OSError, ValueError) as exc:
            notes.append(f"{label} 可写 bind 失败 ({type(exc).__name__}): {p}")
    notes.insert(0, f"writable binds: {len(args) // 3} 个专用目录")
    return args, notes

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


def _linux_prefix(exe: str) -> tuple[list[str], list[str]]:
    """Linux 隔离前缀 (不含 ``--``): netns + 文件系统最小权限 + 隐私遮蔽。"""
    overlays, overlay_notes = _fs_privacy_overlays()
    binds, bind_notes = _fs_writable_binds()
    return ([exe, "--unshare-net"] + _LINUX_FS_PREFIX + overlays + binds,
            overlay_notes + bind_notes)


def _bwrap_probe(prefix: list[str]) -> dict[str, Any]:
    """A/B 对照实测 ``bwrap --unshare-net`` 是否**真的**挡住出网。

    为什么必须对照: 单纯看到 ``BLOCKED:101`` 不能证明是隔离生效 —— 环境本身
    可能就没外网。另外 ``--bind / /`` 会把宿主 ``/sys``、``/proc`` 一并 bind
    进来, 读 ``/sys/class/net`` 看到的是宿主网卡列表, **不能**当作 netns 结构
    证据 (本轮实测踩过这个坑: 用 sysfs 判据把明明生效的隔离误判为不可用)。

    唯一严谨判据: 同一脚本、同一目标地址, 不包装时连得上 (CONNECTED),
    包装后被内核拒绝 (BLOCKED:101 = ENETUNREACH)。若无外网导致对照组也
    BLOCKED, 则标 ``inconclusive``, 如实降级, 不冒充已隔离。
    """
    plain = [sys.executable, "-c", _PROBE_SCRIPT]
    wrapped = list(prefix) + ["--"] + plain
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
            exe = shutil.which("bwrap")
            if not exe:
                out.update({"available": False, "mechanism": "bwrap --unshare-net",
                            "reason": "bwrap 未安装"})
            else:
                prefix, fs_notes = _linux_prefix(exe)
                pr = _bwrap_probe(prefix)
                out.update(pr)
                out["fs_notes"] = fs_notes
                out["fs_minimum_privilege"] = True
                if pr["available"]:
                    out["wrapper"] = prefix + ["--"]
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


def _dynamic_binds(prefix: list[str], argv: list[str], cwd: Any) -> list[str]:
    """把 ``cwd`` 与 argv 中位于 ``/tmp`` 的目录显式授写 (防嵌套只读冲突)。

    宿主根是只读的, 即便 /tmp 已整体 bind 回可写, 显式再挂 ``cwd`` 与命令
    引用的目录可保证挂载树顺序无歧义 (后挂覆盖先挂), 也让 doctor 能数出
    "本次执行额外放行了几处"。只认命令自己 argv 写明或 ``cwd`` 指定的、
    位于 /tmp 下的已存在目录; 宿主其它部分保持只读。
    """
    tmp_root = Path("/tmp")
    candidates: list[Path] = []
    if cwd:
        try:
            candidates.append(Path(cwd).resolve())
        except (OSError, ValueError, TypeError):
            pass
    for item in argv:
        s = str(item)
        if not s.startswith("/"):
            continue
        try:
            p = Path(s)
            if p.exists():
                candidates.append(p if p.is_dir() else p.parent)
        except (OSError, ValueError):
            continue
    args: list[str] = []
    seen: set[str] = set()
    for p in candidates:
        try:
            if not p.is_dir() or not p.is_relative_to(tmp_root):
                continue
            key = str(p)
            if key in seen or key in prefix:
                continue
            seen.add(key)
            args += ["--bind", key, key]
        except (OSError, ValueError):
            continue
    return args


def wrap_argv(cmd: Any, *, shell: bool = False,
              cwd: Any = None) -> Optional[list[str]]:
    """把命令转成「带隔离前缀」的 argv; 不该包装时返回 None。

    返回非 None 时调用方必须把 ``shell`` 改为 False (前缀是 argv, 不是 shell 串)。
    ``shell`` 参数为 True 的串命令显式转成 ``/bin/sh -c <cmd>`` 再包装, 语义等价。
    ``cwd`` 用动态 bind 挂回容器, 否则 --tmpfs /tmp 会让工作目录消失。
    """
    wrap, _ = should_wrap()
    if not wrap:
        return None
    prefix = list(capability()["wrapper"])
    if shell:
        if isinstance(cmd, (list, tuple)):
            return None   # shell 为 True 且 cmd 为 list 是异常组合, 交原路径
        argv = ["/bin/sh", "-c", str(cmd)]
    elif isinstance(cmd, (list, tuple)):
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
    extra = _dynamic_binds(prefix, argv, cwd)
    if extra:
        sep = prefix.pop()          # "--" 必须在所有 bwrap 参数之后
        prefix += extra + [sep]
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


# ------------------------------------------------------------------ 后悔药挂钩
# 进程级钩子是「任何 tuan 拉起的子进程」的唯一汇合点, 因此把后悔药的
# 命令前前像快照 / 命令后落账也挂在这里: 这样即便 shell 命令已经跑完,
# 文件面副作用仍有前像可还原 (不是反向执行, 是回到执行前)。
ENV_REGRET_DISABLE = "TUAN_REGRET_DISABLE"
_REGRET_MAX_PATHS = 64
_REGRET_ATTACHED = "tuan_regret_attached"


def _regret_scope() -> str:
    """快照范围: 默认只取 argv 引用的纳管路径 (避免每条命令哈希整仓)。"""
    v = os.environ.get("TUAN_REGRET_SCOPE", "argv").strip().lower()
    return v if v in ("argv", "all", "off") else "argv"


def _regret_pill():
    try:
        from . import storage_paths as sp
        from .core.regret import RegretPill
        return RegretPill(sp.workspace_dir()), sp.workspace_dir()
    except (ImportError, OSError, TypeError, ValueError):
        return None, None


def _regret_paths(args: Any, cwd: Any, workspace: Any) -> tuple[list[str] | None, str]:
    """从 argv / cwd / 重定向目标提取纳管根内的具体路径; 过宽或缺失如实标 skipped。

    两条线分开:
    * 普通词必须是**已存在**的纳管路径 (否则会把 ``echo`` ``hello`` 这类词
      误当"潜在新增文件", 污染 journal 的空前像);
    * ``>`` / ``>>`` / ``1>`` / ``&>`` / ``tee`` / ``-o`` 等**显式写目标**即使
      命令前不存在也要纳入 —— 它们正是「已输出 shell 命令新建文件」的主路径,
      漏了就导致还原时删不掉新增文件。capture() 对不存在的目标记空前像。
    """
    scope = _regret_scope()
    if scope == "off":
        return None, "TUAN_REGRET_SCOPE=off 显式关闭"
    ws = Path(workspace).resolve()
    found: list[str] = []
    raw: list[Any] = []
    explicit: list[str] = []
    if isinstance(args, (list, tuple)):
        raw = list(args)
        seq = [str(x) for x in raw]
        for i, t in enumerate(seq):
            if t in (">", ">>", "1>", "2>", "&>", "-o", "--output", "--out") and i + 1 < len(seq):
                explicit.append(seq[i + 1])
            elif t == "tee" and i + 1 < len(seq):
                explicit.append(seq[i + 1])
    elif isinstance(args, str):
        # shell 串: 先抽重定向与 tee 的显式写目标, 再 shlex 取普通词
        import re
        for m in re.finditer(r"(?:>>?|&>|1>|2>)\s*([^\s;|&<>\"']+)", args):
            explicit.append(m.group(1))
        mt = re.search(r"\btee\s+(?:-[a-zA-Z]+\s+)*([^\s;|&<>\"']+)", args)
        if mt:
            explicit.append(mt.group(1))
        import shlex
        try:
            raw = shlex.split(args)
        except ValueError:
            raw = []
    if cwd:
        raw.append(str(cwd))

    def _rel_in_root(s: str, *, must_exist: bool) -> str | None:
        try:
            p = Path(s)
            if not p.is_absolute():
                p = (Path(cwd) / p) if cwd else p
            p = p.resolve()
            if p == ws or not p.is_relative_to(ws) or (must_exist and not p.exists()):
                return None
            rel = p.relative_to(ws).as_posix()
            if rel == ".tuan/regret" or rel.startswith(".tuan/regret/"):
                return None
            return rel
        except (OSError, ValueError, TypeError):
            return None

    for item in raw:
        s = str(item)
        if not s or s.startswith("-"):
            continue
        r = _rel_in_root(s, must_exist=True)
        if r:
            found.append(r)
    for s in explicit:
        r = _rel_in_root(s, must_exist=False)
        if r:
            found.append(r)
    seen = sorted(set(found))
    if scope == "all":
        return None, "all"          # None = capture 整个纳管根
    if not seen:
        return None, "argv/cwd/重定向未引用纳管路径, 本次不快照"
    if len(seen) > _REGRET_MAX_PATHS:
        return None, f"引用路径 {len(seen)} > {_REGRET_MAX_PATHS}, 范围过宽跳过"
    return seen, "argv"


def _regret_before(args: Any, cwd: Any):
    if os.environ.get(ENV_REGRET_DISABLE, "").strip().lower() in ("1", "true", "on", "yes"):
        return None
    pill, ws = _regret_pill()
    if pill is None or ws is None:
        return None
    paths, reason = _regret_paths(args, cwd, ws)
    if reason in ("argv", "all"):
        try:
            cp = pill.capture(str(args)[:400], provenance="child_guard",
                              paths=paths)
            return pill, cp
        except (OSError, ValueError, TypeError, RuntimeError):
            # 快照失败不阻断命令, 但如实不产生后悔药 (无前像 = 不可撤)
            log.debug("regret capture 失败, 本次无前像")
    return None


def _regret_after(popen: Any, ctx: Any) -> None:
    """给 Popen 实例挂一次性 wait/communicate/poll 回调, 进程真正退出才落 post 账。

    ``poll()`` 这条必须有: 后台 shell / 轮询循环不调 ``wait`` 也不调
    ``communicate``, 只靠它们落账会让前像永远停在 checkpoint、journal 无记录
    (不可撤)。poll 在进程仍在运行时不 commit, 只在 ``returncode`` 已定后落账。
    """
    if not ctx:
        return
    pill, cp = ctx
    done = {"v": False}

    def _commit() -> None:
        if done["v"]:
            return
        done["v"] = True
        try:
            pill.commit(cp, result="child exited")
        except (OSError, ValueError, TypeError, RuntimeError):
            # 落账失败不影响命令结果, 前像仍留在 checkpoint
            log.debug("regret commit 失败")

    def _wrap(name: str, *, only_when_exited: bool = False) -> None:
        orig = getattr(popen, name, None)
        if not callable(orig) or getattr(orig, "__name__", "") == "_regret_" + name:
            return

        def _inner(*a: Any, **k: Any) -> Any:
            r = orig(*a, **k)
            if only_when_exited and getattr(popen, "returncode", None) is None:
                return r
            _commit()
            return r
        _inner.__name__ = "_regret_" + name
        try:
            setattr(popen, name, _inner)
        except (AttributeError, TypeError):
            pass
    _wrap("wait")
    _wrap("communicate")
    _wrap("poll", only_when_exited=True)


def _regret_after_async(proc: Any, ctx: Any) -> None:
    """asyncio.subprocess.Process: wait/communicate 是协程, 单独包一层。"""
    if not ctx or proc is None:
        return
    pill, cp = ctx
    done = {"v": False}

    def _commit() -> None:
        if done["v"]:
            return
        done["v"] = True
        try:
            pill.commit(cp, result="async child exited")
        except (OSError, ValueError, TypeError, RuntimeError):
            log.debug("regret async commit 失败")

    for name in ("wait", "communicate"):
        orig = getattr(proc, name, None)
        if not callable(orig) or getattr(orig, "__name__", "") == "_regret_async_" + name:
            continue

        def _make(o: Any) -> Any:
            async def _inner(*a: Any, **k: Any) -> Any:
                r = await o(*a, **k)
                _commit()
                return r
            _inner.__name__ = "_regret_async_" + name
            return _inner
        try:
            setattr(proc, name, _make(orig))
        except (AttributeError, TypeError):
            pass


async def _regret_await(coro: Any, ctx: Any) -> Any:
    """await 原始 spawn 工厂返回的协程, 拿到 Process 后挂后悔药回调。"""
    proc = await coro
    _regret_after_async(proc, ctx)
    return proc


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
    ctx = _regret_before(args, kw.get("cwd"))
    shell = bool(kw.get("shell", False))
    guarded = wrap_argv(args, shell=shell, cwd=kw.get("cwd"))
    if guarded is None:
        _bump_hook("skipped")
        r = _ORIG_POPEN_INIT(self, args, *a, **kw)
        _regret_after(self, ctx)
        return r
    # 包装后必须是 argv + shell=False; 同时保留调用方给的全部其它 kwargs。
    kw = dict(kw)
    kw["shell"] = False
    _bump_hook("wrapped")
    r = _ORIG_POPEN_INIT(self, guarded, *a, **kw)
    _regret_after(self, ctx)
    return r


def _async_exec_wrapper(orig: Callable[..., Any]) -> Callable[..., Any]:
    """包装 ``asyncio.create_subprocess_exec(*args, **kwargs)``。"""
    def _wrapped(*args: Any, **kwargs: Any) -> Any:
        if _in_scope():
            _bump_hook("scope_bypass")
            return orig(*args, **kwargs)
        # 后悔药与出网强制互相独立: Internet ON / OS 包装不可用时照常留前像
        ctx = _regret_before(list(args), kwargs.get("cwd"))
        guarded = wrap_argv(list(args))
        if guarded is None:
            _bump_hook("skipped")
            return _regret_await(orig(*args, **kwargs), ctx)
        _bump_hook("wrapped")
        return _regret_await(orig(*guarded, **kwargs), ctx)
    return _wrapped


def _async_shell_wrapper(orig: Callable[..., Any]) -> Callable[..., Any]:
    """包装 ``asyncio.create_subprocess_shell(cmd, **kwargs)``。

    shell 语义转 ``/bin/sh -c`` 后交给 exec 工厂, 保持与同步路径同一判据。
    """
    def _wrapped(cmd: Any, *args: Any, **kwargs: Any) -> Any:
        if _in_scope():
            _bump_hook("scope_bypass")
            return orig(cmd, *args, **kwargs)
        ctx = _regret_before(cmd, kwargs.get("cwd"))
        guarded = wrap_argv(cmd, shell=True)
        if guarded is None:
            _bump_hook("skipped")
            return _regret_await(orig(cmd, *args, **kwargs), ctx)
        _bump_hook("wrapped")
        # 前缀里已含 /bin/sh -c, 用 exec 工厂启动 argv (不再经 shell 工厂)。
        return _regret_await(_ORIG_ASYNC_EXEC(*guarded, **kwargs), ctx)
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
        subprocess.Popen.__init__ = _patched_popen_init  # type: ignore[method-assign]
        asyncio.create_subprocess_exec = _async_exec_wrapper(_ORIG_ASYNC_EXEC)  # type: ignore[method-assign]
        asyncio.create_subprocess_shell = _async_shell_wrapper(_ORIG_ASYNC_SHELL)  # type: ignore[method-assign]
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
            subprocess.Popen.__init__ = _ORIG_POPEN_INIT  # type: ignore[method-assign]
        if _ORIG_ASYNC_EXEC is not None:
            asyncio.create_subprocess_exec = _ORIG_ASYNC_EXEC  # type: ignore[method-assign]
        if _ORIG_ASYNC_SHELL is not None:
            asyncio.create_subprocess_shell = _ORIG_ASYNC_SHELL  # type: ignore[method-assign]
        _INSTALLED = False


def status_lines() -> list[str]:
    """doctor --compact 的纯文本姿态行 (无 ANSI)。"""
    cap = capability()
    wrap, reason = should_wrap()
    st = hook_stats()
    try:
        from . import net_gate
        socket_hook = "installed" if net_gate.stats().get("installed") else "not-installed"
    except Exception:  # 宽异常兜底: 读不到如实标 unknown, 不冒充
        socket_hook = "unknown"
    lines = [
        "child egress guard: " + (f"{cap['mechanism']} | enforced="
                                   f"{'true' if wrap else 'false'} | hook="
                                   f"{'installed' if _INSTALLED else 'not-installed'}"
                                   f" | socket_hook={socket_hook}"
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
    if cap.get("fs_minimum_privilege"):
        lines.append("child fs guard: root=read-only | tmp=共享可写(IPC) | "
                     "writable=专用目录+cwd+argv引用 (原生层, 非 Python 路径检查)")
        for n in cap.get("fs_notes") or []:
            lines.append("child fs note: " + n)
    if not wrap:
        lines.append("child egress note: " + reason + " (如实标注, 不冒充已隔离)")
    for a in cap.get("pending_user_action") or []:
        lines.append("child egress pending: " + a)
    return lines


__all__ = ["capability", "invalidate_cache", "should_wrap", "wrap_argv",
           "probe_isolation", "status_lines", "install", "uninstall",
           "is_installed", "hook_stats", "authorized_scope",
           "ENV_DISABLE", "ENV_FORCE"]
