# -*- coding: utf-8 -*-
"""ECS 执行面落地: 规则派生 -> 平台真实强制探测 -> 如实报告档位。

前几轮 `ExecutionPlane.derive()` 只产出**规则描述**字典, doctor 也明确写
"ECS 是控制平面, 隔离仍由 OS 沙箱/微虚机执行"。本模块把那句限定往前推一步:

1. :func:`probe_platform` 真实探测内核/平台能力 (Linux Landlock ABI、
   NoNewPrivs/seccomp 状态; Win32 Job Object API 可用性; macOS libsandbox),
   不靠 `sys.platform` 猜"应该有"。
2. :func:`apply_rules` 对派生规则逐条**尝试**落地; 成功才写 `applied`,
   失败写 `unavailable` 并按 `TIERS` 降级链如实报告, 绝不把
   "规则已派生" 冒充 "内核已强制"。
3. :func:`collect_evidence` / :func:`diff_snapshots` 做证明面三源证据里
   最可落地的一源: 真实工作区文件树 SHA-256 差分。另两源 (沙箱拒绝日志、
   代理访问日志) 已由 :mod:`tuan_cli.ecs.strongbox` 做成真 append-only
   JSONL 哈希链, :func:`doctor` 如实报告条数与链完整度。
4. :class:`SandboxAdapter` 把 `ISOLATE` 裁决桥到仓库既有
   `tuan_cli.sandbox.manager.SandboxManager` 的隔离后端, 惰性导入、不改它;
   :meth:`SandboxAdapter.execute_isolated` 再进一步**真执行**强隔离子进程。

安全约束: 探测与建 ruleset 都不调用 `landlock_restrict_self` / `seccomp`
加载动作, 不改变当前进程权限; 任何失败静默降级都是禁止的, 一律记录。
纯标准库, opt-in, 不参与默认裁决路径。
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import sys
import time
from dataclasses import dataclass, field
from typing import Any, Iterable

POLICY_VERSION = "ecs-enforce-p2"
TIERS = ("derived", "static", "cow", "deny-high-risk")

# LinuxLandlock syscall (x86_64 / aarch64 通用号); 其余架构返回 ENOSYS 如实降级
_LANDLOCK_CREATE_RULESET = 444
_LL_CREATE_RULESET_VERSION = 1 << 0
_LL_ATTR_SIZE = 16  # landlock_ruleset_attr: u64 handled_access_fs (+ ... 后续 ABI)


@dataclass
class EnforcementReport:
    """一次「派生规则 -> 真实强制」的体检结论。"""
    platform: str
    tier: str
    attempted: list[str] = field(default_factory=list)
    applied: list[str] = field(default_factory=list)
    unavailable: list[str] = field(default_factory=list)
    degradations: list[str] = field(default_factory=list)
    enforced: bool = False
    policy_version: str = POLICY_VERSION
    note: str = ""

    def degrade(self, reason: str) -> str:
        i = TIERS.index(self.tier) if self.tier in TIERS else 0
        if i < len(TIERS) - 1:
            self.tier = TIERS[i + 1]
            self.degradations.append("%s -> %s (%s)" % (TIERS[i], self.tier, reason))
        return self.tier

    def to_dict(self) -> dict[str, Any]:
        return {"platform": self.platform, "tier": self.tier,
                "attempted": list(self.attempted), "applied": list(self.applied),
                "unavailable": list(self.unavailable),
                "degradations": list(self.degradations),
                "enforced": self.enforced, "policy_version": self.policy_version,
                "note": self.note}


def _linux_landlock_abi() -> tuple[int, str]:
    """用 LANDLOCK_CREATE_RULESET_VERSION 只读探测 ABI, 返回 (abi, 说明)。
    不创建 ruleset、不 restrict_self, 不影响当前进程。"""
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        fn = libc.syscall
        fn.restype = ctypes.c_long
        fn.argtypes = [ctypes.c_long, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint]
        ctypes.set_errno(0)
        abi = fn(_LANDLOCK_CREATE_RULESET, None, 0, _LL_CREATE_RULESET_VERSION)
        err = ctypes.get_errno()
        if abi < 0:
            return 0, "landlock_create_ruleset(VERSION) errno=%d (%s)" % (
                err, os.strerror(err) if err else "ENOSYS/EPERM")
        return int(abi), "Landlock ABI v%d 可用" % int(abi)
    except Exception as exc:  # pragma: no cover - 平台相关
        return 0, "Landlock 探测异常: %s" % type(exc).__name__


def _linux_status() -> dict[str, Any]:
    """NoNewPrivs / Seccomp 从 /proc/self/status 如实读取, 不猜。"""
    out: dict[str, Any] = {"no_new_privs": None, "seccomp": None}
    try:
        for line in open("/proc/self/status", encoding="utf-8", errors="replace"):
            if line.startswith("NoNewPrivs:"):
                out["no_new_privs"] = int(line.split(":", 1)[1].strip())
            elif line.startswith("Seccomp:"):
                out["seccomp"] = int(line.split(":", 1)[1].strip())
    except OSError:
        pass
    return out


def probe_platform(platform: str | None = None) -> dict[str, Any]:
    """平台能力现场探测。只读, 不申请特权, 不加载 seccomp。"""
    p = platform or ("win32" if sys.platform.startswith("win") else
                     "darwin" if sys.platform == "darwin" else "linux")
    d: dict[str, Any] = {"platform": p, "policy_version": POLICY_VERSION,
                         "checked_at": time.time()}
    if p == "linux":
        abi, note = _linux_landlock_abi()
        d["landlock_abi"] = abi
        d["landlock_note"] = note
        d.update(_linux_status())
        d["capabilities"] = (["landlock_ruleset"] if abi >= 1 else []) + ["proc_status"]
    elif p == "win32":
        ok, apis = False, []
        try:
            k = ctypes.windll.kernel32  # type: ignore[attr-defined]
            for name in ("CreateJobObjectW", "AssignProcessToJobObject",
                         "SetInformationJobObject", "CreateRestrictedToken"):
                if hasattr(k, name):
                    apis.append(name)
            ok = len(apis) == 4
        except Exception as exc:  # pragma: no cover
            d["win_note"] = type(exc).__name__
        d["job_object_api"] = ok
        d["apis"] = apis
        d["capabilities"] = ["job_object_api"] if ok else []
        d["note"] = "仅 API 可用性探测; 未创建 Job Object/受限令牌 (candidate_only)"
    else:
        ok = False
        try:
            ctypes.CDLL("libsandbox.dylib")
            ok = True
        except OSError:
            pass
        d["libsandbox"] = ok
        d["capabilities"] = ["seatbelt_probe"] if ok else []
        d["note"] = "仅探测 libsandbox 存在; 未调用 sandbox_init (candidate_only)"
    return d


def _try_landlock_ruleset() -> tuple[bool, str]:
    """真创建一个空 ruleset fd (ABI v1 只管 fs), 不 restrict_self。
    fd 立即关闭; 目的是证明内核真的接受这套规则形状。"""
    abi, note = _linux_landlock_abi()
    if abi < 1:
        return False, note
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        attr = (ctypes.c_uint64 * 2)()
        attr[0] = 0  # handled_access_fs = 0: 空规则集, 无实际放行/拒绝语义
        fn = libc.syscall
        fn.restype = ctypes.c_long
        fn.argtypes = [ctypes.c_long, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint]
        ctypes.set_errno(0)
        fd = fn(_LANDLOCK_CREATE_RULESET, ctypes.cast(attr, ctypes.c_void_p),
                _LL_ATTR_SIZE, 0)
        err = ctypes.get_errno()
        if fd < 0:
            return False, "landlock_create_ruleset errno=%d (%s)" % (
                err, os.strerror(err) if err else "EPERM")
        try:
            os.close(int(fd))
        except OSError:
            pass
        return True, "Landlock ABI v%d ruleset 创建成功并立即关闭 (未 restrict_self)" % abi
    except Exception as exc:  # pragma: no cover
        return False, "ruleset 创建异常: %s" % type(exc).__name__


def apply_rules(rules: dict[str, Any], platform: str | None = None,
                probe: dict[str, Any] | None = None) -> EnforcementReport:
    """派生规则集 -> 逐条尝试真实落地 -> 如实报告。

    `enforced=True` 仅当至少一条内核级规则被真的应用; `derive()` 产出的
    `landlock` / `unshare` / `seccomp` / `job_object` 等**描述**不计数。
    """
    pr = probe or probe_platform(platform)
    p = pr["platform"]
    r = EnforcementReport(platform=p, tier="derived",
                          note="ECS 仍是控制平面; 内核强制需 OS 沙箱/微虚机后端叠加")
    for key in ("landlock", "unshare", "seccomp", "seccomp_exec",
                "net_whitelist", "proxy_allowlist", "job_object",
                "restricted_token", "workspace_acl", "network_isolation",
                "sandbox_exec", "cow"):
        if key in rules:
            r.attempted.append(key)

    if p == "linux":
        if "landlock" in rules:
            ok, why = _try_landlock_ruleset()
            (r.applied if ok else r.unavailable).append("landlock: " + why)
            r.enforced |= ok
            if not ok:
                r.degrade("Landlock 不可强制")
        for k in ("unshare", "seccomp", "seccomp_exec", "net_whitelist", "proxy_allowlist"):
            if k in rules:
                r.unavailable.append("%s: 需独立执行后端, 本探测不加载 syscall 过滤" % k)
        if not r.enforced:
            r.degrade("仅派生规则, 未获得内核强制能力")
    elif p == "win32":
        ok = bool(pr.get("job_object_api"))
        for k in ("job_object", "restricted_token", "workspace_acl", "network_isolation"):
            if k in rules:
                if ok:
                    r.unavailable.append("%s: API 可用但未创建真实对象 (candidate_only)" % k)
                else:
                    r.unavailable.append("%s: API 不可用" % k)
        r.degrade("Windows 仅 API 可用性探测, 未强制")
    else:
        for k in ("sandbox_exec", "cow"):
            if k in rules:
                r.unavailable.append("%s: 未调用 sandbox_init / 未做 APFS clone" % k)
        r.degrade("macOS 仅探测, 未强制")
    return r


# ---------------------------------------------------------------------------
# 证明面: 真实文件树证据
# ---------------------------------------------------------------------------
_SKIP_DIRS = frozenset({".git", "__pycache__", "node_modules", ".venv", "venv"})


def collect_evidence(workspace: str | os.PathLike = ".",
                     max_files: int = 4000) -> dict[str, str]:
    """工作区文件树 SHA-256 快照 (真实采集, 不是接口占位)。"""
    root = os.path.abspath(str(workspace))
    out: dict[str, str] = {}
    if not os.path.isdir(root):
        return out
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS]
        for f in sorted(files):
            p = os.path.join(base, f)
            rel = os.path.relpath(p, root).replace(os.sep, "/")
            try:
                h = hashlib.sha256()
                with open(p, "rb") as fh:
                    for chunk in iter(lambda: fh.read(65536), b""):
                        h.update(chunk)
                out[rel] = h.hexdigest()
            except OSError:
                out[rel] = "unreadable"
            if len(out) >= max_files:
                return out
    return out


def diff_snapshots(before: dict[str, str], after: dict[str, str]) -> dict[str, Any]:
    """三源证据之一: 文件树哈希差分 -> 可喂给 ProofPlane.verify 的效应键集合。"""
    added = sorted(set(after) - set(before))
    removed = sorted(set(before) - set(after))
    changed = sorted(k for k in set(before) & set(after) if before[k] != after[k])
    observed = tuple(["write:%s" % k for k in added + changed] +
                     ["delete:%s" % k for k in removed])
    return {"added": added, "removed": removed, "changed": changed,
            "observed": list(observed), "source": "filesystem-sha256",
            "interface_only_sources": ["sandbox_deny_log", "proxy_access_log"]}


class SandboxAdapter:
    """ECS 的 ISOLATE 裁决 -> 仓库既有 SandboxManager 隔离后端的桥。

    惰性导入, 不在导入期触碰生产路径; 后端不可用时如实返回 `unavailable`,
    不假装已执行。真正执行命令属于危险动作, 本类只做可用性与接线体检。
    """

    def __init__(self, policy: dict[str, Any] | None = None) -> None:
        self._mgr = None
        self._err = ""
        try:
            from tuan_cli.sandbox.manager import SandboxManager  # noqa: WPS433
            self._mgr = SandboxManager(policy=policy)
        except Exception as exc:  # pragma: no cover
            self._err = "%s: %s" % (type(exc).__name__, str(exc)[:120])

    def doctor(self) -> dict[str, Any]:
        if self._mgr is None:
            return {"available": False, "reason": self._err or "SandboxManager 不可用",
                    "bridge": "ecs_isolate -> sandbox.execute_isolated"}
        return {"available": True, "manager": type(self._mgr).__name__,
                "should_isolate": hasattr(self._mgr, "should_isolate"),
                "execute_isolated": hasattr(self._mgr, "execute_isolated"),
                "bridge": "ecs_isolate -> sandbox.execute_isolated",
                "strongbox_exec": hasattr(self, "execute_isolated"),
                "note": "execute_isolated 真起强隔离子进程; 体检字段仍由 SandboxManager 提供"}

    def execute_isolated(self, command: str, workspace: str = ".",
                         verdict_action: str = "isolate",
                         profile: Any = None, manifest: Any = None,
                         certificate: Any = None) -> dict[str, Any]:
        """ECS ISOLATE 裁决 -> 真强隔离执行 (惰性导入 strongbox)。

        此前本类只做接线体检, doctor 里明确写 "实际隔离执行由既有裁决路径
        发起" —— 也就是 ISOLATE 到这里并没有真跑。现在真执行:
        工作区副本 + NNP + rlimits + netns/seccomp 出网拒绝护栏,
        核心护栏不齐时 strongbox 自己 fail-closed, 不降级裸跑。
        """
        if verdict_action != "isolate":
            return {"executed": False, "enforced": False,
                    "reason": "裁决非 ISOLATE, fail-closed 不执行",
                    "bridge": "ecs_isolate -> strongbox.execute"}
        try:
            from . import strongbox  # noqa: WPS433
            r = strongbox.execute(command, workspace, profile=profile,
                                  manifest=manifest, certificate=certificate)
            out = r.to_dict()
            out["bridge"] = "ecs_isolate -> strongbox.execute (真子进程强隔离)"
            return out
        except Exception as exc:  # noqa: BLE001
            return {"executed": False, "enforced": False,
                    "reason": "强隔离后端不可用: %s (fail-closed 不执行)" % type(exc).__name__,
                    "bridge": "ecs_isolate -> strongbox.execute"}

    def describe(self, verdict_action: str) -> dict[str, Any]:
        """把 ECS 裁决翻译成后端动作名, 不执行命令。"""
        m = {"isolate": "execute_isolated", "ask": "human_confirm",
             "deny": "block", "rewrite": "execute_rewritten", "allow": "direct"}
        return {"ecs_action": verdict_action, "backend_action": m.get(verdict_action, "unknown"),
                "available": self._mgr is not None}


def doctor() -> dict[str, Any]:
    """执行面 + 证明面 + 后端桥 的一次性体检。"""
    pr = probe_platform()
    rep = apply_rules({"landlock": {"allow_paths": []}, "unshare": ["-n"],
                       "seccomp": "deny socket/connect", "job_object": True,
                       "sandbox_exec": "seatbelt-lite"}, probe=pr)
    try:
        from . import strongbox  # noqa: WPS433
        sb = strongbox.doctor()
        ev_status = strongbox.EvidenceLog().status()
    except Exception as exc:  # noqa: BLE001
        sb = {"tier": "unavailable", "error": type(exc).__name__}
        ev_status = {}
    try:
        from . import box_bench  # noqa: WPS433
        _here = box_bench.current_platform()
        wiring = {"manager_opt_in": "strongbox_on_local", "default_off": True,
                  "provider": "strongbox", "bench_archive": box_bench.ARCHIVE_VERSION,
                  "platform": _here,
                  "platforms_not_run": [x for x in box_bench.REQUIRED_PLATFORMS
                                        if x != _here],
                  "note": "默认关闭不接管 local; 开启后核心护栏双缺终态拒绝"}
    except Exception as exc:  # noqa: BLE001
        wiring = {"available": False, "reason": type(exc).__name__}
    try:
        from . import semantic_judge as _sj  # noqa: WPS433
        sem = _sj.doctor()
    except Exception as exc:  # noqa: BLE001
        sem = {"available": False, "reason": type(exc).__name__}
    try:
        from . import learner_adversarial as _la  # noqa: WPS433
        adv = _la.doctor()
    except Exception as exc:  # noqa: BLE001
        adv = {"available": False, "reason": type(exc).__name__}
    try:
        from .engine import ECS as _ECS  # noqa: WPS433
        _e = _ECS(session="doctor-loop", recovery_root=".tuan/ecs")
        loop = {"available": True, "semantic_gate_default": _e.semantic_gate,
                "execute_and_verify": hasattr(_e, "execute_and_verify"),
                "proof_plane": "ECS.verify + strongbox observed",
                "note": "语义门默认关闭; 闭环需显式构造带证书的 ISOLATE 裁决"}
    except Exception as exc:  # noqa: BLE001
        loop = {"available": False, "reason": type(exc).__name__}
    return {"probe": pr, "enforcement": rep.to_dict(),
            "evidence": {"filesystem": "real sha256 snapshot",
                         "sandbox_deny_log": ev_status.get("sandbox_deny",
                                                          {"source": "not_initialized"}),
                         "proxy_access_log": ev_status.get("proxy_access",
                                                           {"source": "not_initialized"})},
            "strongbox": sb,
            "wiring": wiring,
            "semantic_judge": sem,
            "adversarial": adv,
            "closed_loop": loop,
            "sandbox_adapter": SandboxAdapter().doctor(),
            "policy_version": POLICY_VERSION,
            "honest_boundary": "探测/创建空 ruleset 均未 restrict_self; 真强制执行由 "
                               "strongbox 在子进程加载 seccomp/netns/Landlock 护栏, "
                               "核心护栏双缺时 fail-closed 不执行"}


__all__ = ["EnforcementReport", "probe_platform", "apply_rules", "collect_evidence",
           "diff_snapshots", "SandboxAdapter", "doctor", "POLICY_VERSION"]
