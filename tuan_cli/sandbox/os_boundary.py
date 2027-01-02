"""OS 级强制执行边界 (B2 ``os_sandbox`` 最后一项真补齐)。

旧态: ``SandboxFilterChain`` 的 L3/L4 **只在 ``verdict.isolate`` 时介入**,
而 ``tools/shell.py::_route_sandbox_isolation`` 也只在 L3 写下隔离裁决时才
改走隔离后端; 其余命令一律落到本地裸执行。也就是说本机即使真有
bwrap-hardened 内核强制能力, 也**不会成为逐命令的默认执行边界** ——
这正是与 CC 的 OS 级沙箱最后一处实质差距。

本模块是「OS 边界」的单一真值源, 被滤网层 / 执行路由 / doctor 共用:

- ``OsBoundary.from_policy`` 读 ``sandbox.os_boundary.mode``:
  ``auto`` (默认) / ``required`` / ``off``;
- ``decide()`` 用**真实后端自检** (``backends.pick_backend``, 可注入 probe)
  判定本次命令是否纳入 OS 级边界:
    * 有强后端 (bwrap-hardened / docker / seatbelt / jobobject / microvm)
      → ``enforced``, 构造 ``isolate`` 裁决交既有 ``SandboxManager`` 执行链;
    * ``auto`` 且无强后端 → ``degraded`` 如实标注, 既有静态滤网路径不变
      (**不擅自翻出厂默认、不假装 enforced**);
    * ``required`` 且无强后端 → ``refused`` fail-closed 拒绝, 不裸跑;
    * ``off`` → 显式退出 (逃生口, 会在 status 里留痕);
- ``boundary_verdict`` 只给「有强后端」构造裁决, 不伪造 enforced;
- ``required_layers`` 复用 ``core.os_guard.default_required_layers`` 的真值,
  与 L4 ``KernelGuardFilter`` 同一份能力清单, 不另立口径。

纪律: 不新开进程出口、不改 ``deny_network_by_default`` 出厂值、
不动 4 层滤网链的既有行为; 无 OS 级能力的平台行为逐字不变。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple, TypedDict

log = logging.getLogger(__name__)

VALID_MODES = ("auto", "required", "off")
STRONG_BACKENDS = frozenset({
    "microvm", "bwrap-hardened", "docker", "landlock", "seatbelt", "jobobject",
    "nanogate",   # 官方可选插件; 只有 doctor() 全项通过才可能被选中
})
Probe = Callable[[str], Tuple[str, bool]]


@dataclass(frozen=True)
class BoundaryDecision:
    """一次执行前的 OS 边界裁决 (结构化, CLI/执行层/doctor 共用同一形状)。"""

    mode: str
    prefer: str
    backend: str = ""
    strong: bool = False
    applies: bool = False           # True=本次命令必须走 OS 级边界(或被拒)
    status: str = "degraded"        # enforced | degraded | refused | off | probe_failed
    reason: str = ""
    required_layers: List[str] = field(default_factory=list)
    config_error: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {"mode": self.mode, "prefer": self.prefer, "backend": self.backend,
                "strong": self.strong, "applies": self.applies, "status": self.status,
                "reason": self.reason, "required_layers": list(self.required_layers),
                "config_error": self.config_error}


class _CommonKwargs(TypedDict):
    """decide() 里各分支共用的具名参数形状。

    v65 类型债收口: 旧写法 ``common = {...}`` 被推断为 ``dict[str, object]``,
    ``BoundaryDecision(**common, ...)`` 让 mypy 把每个具名参数都当成 object,
    产生 15 项 arg-type 误报; TypedDict 展开后每个键保留精确类型, 运行期仍
    是同一个 dict, 零行为变化。
    """
    mode: str
    prefer: str
    required_layers: List[str]
    config_error: bool


class OsBoundary:
    """OS 级边界策略 + 真后端自检的单一判定出口。"""

    def __init__(self, *, mode: str = "auto", prefer: str = "auto",
                 network: bool = False, required_layers: Optional[List[str]] = None,
                 probe: Optional[Probe] = None) -> None:
        self.mode = str(mode or "auto")
        self.prefer = str(prefer or "auto")
        self.network = bool(network)
        self._extra_layers = list(required_layers or [])
        self._probe = probe
        self.config_error = self.mode not in VALID_MODES
        if self.config_error:
            # 坏配置按最严处理: 不静默回落到 auto 让命令裸跑。
            log.warning("OsBoundary: 非法 mode %r, 按 required fail-closed 处理", self.mode)
            self.mode = "required"
        self.decisions = 0

    @classmethod
    def from_policy(cls, policy: Optional[Dict[str, Any]] = None,
                    *, probe: Optional[Probe] = None) -> "OsBoundary":
        """从 ``sandbox`` 策略段装配 (Config / SandboxManager.policy 同形状)。"""
        p = policy or {}
        ob = p.get("os_boundary") or {}
        if not isinstance(ob, dict):
            ob = {}
        res = (p.get("resource") or {}) if isinstance(p.get("resource"), dict) else {}
        return cls(mode=str(ob.get("mode", "auto")),
                   prefer=str(p.get("backend", "auto") or "auto"),
                   network=bool(res.get("deny_network_by_default", False)),
                   required_layers=list(ob.get("required_layers") or []),
                   probe=probe)

    def _probe_backend(self) -> Tuple[str, bool]:
        if self._probe is not None:
            return self._probe(self.prefer)
        from .backends import pick_backend
        return pick_backend(self.prefer)

    def _layers(self) -> List[str]:
        """与 L4 KernelGuardFilter 同源的能力清单 (读不到时回落固定真值)。"""
        try:
            from ..core import os_guard
            caps = os_guard.probe_capabilities()
            # default_required_layers 的 network 参数是「是否允许网络」;
            # self.network 是 deny_by_default, 故取反后传入。
            return list(os_guard.default_required_layers(
                caps, network=not self.network)) + self._extra_layers
        except (ImportError, OSError, ValueError, TypeError, AttributeError) as exc:
            log.debug("OsBoundary: 能力清单读取降级: %s", type(exc).__name__)
            base = ["namespace", "seccomp", "capabilities", "no_new_privs",
                    "readonly_root", "rlimits"]
            if not self.network:
                base.append("network_denied")
            return sorted(set(base + self._extra_layers))

    def decide(self) -> BoundaryDecision:
        self.decisions += 1
        common: _CommonKwargs = {"mode": self.mode, "prefer": self.prefer,
                                "required_layers": self._layers(),
                                "config_error": self.config_error}
        if self.mode == "off":
            return BoundaryDecision(**common, status="off", applies=False,
                                    reason="显式关闭 OS 边界 (sandbox.os_boundary.mode=off)")
        try:
            backend, available = self._probe_backend()
        except (OSError, ValueError, TypeError, AttributeError, RuntimeError) as exc:
            # 探测异常: auto 如实降级, required fail-closed 拒绝, 绝不假装可用。
            status = "degraded" if self.mode == "auto" else "refused"
            return BoundaryDecision(**common, status="probe_failed", applies=(status == "refused"),
                                    reason=f"后端自检异常 ({type(exc).__name__}) 按 {status} 处理")
        strong = bool(available) and str(backend) in STRONG_BACKENDS
        if strong:
            return BoundaryDecision(**common, backend=str(backend), strong=True,
                                    applies=True, status="enforced",
                                    reason=f"OS 级强制后端 {backend} 自检通过, "
                                           "本次命令纳入默认执行边界")
        if self.mode == "required":
            return BoundaryDecision(**common, backend=str(backend), strong=False,
                                    applies=True, status="refused",
                                    reason=f"要求 OS 级边界但无可用强后端 (仅 {backend}); "
                                           "fail-closed 拒绝, 不裸跑")
        return BoundaryDecision(**common, backend=str(backend), strong=False,
                                applies=False, status="degraded",
                                reason=f"本机无 OS 级强制能力 (仅 {backend}), "
                                       "如实降级到既有静态滤网路径; 可配 mode=required 拒绝")

    def boundary_verdict(self, decision: BoundaryDecision) -> Any:
        """把 enforced 裁决转成既有执行链能消费的 Verdict; 其余状态一律抛。"""
        if decision.status != "enforced" or not decision.strong:
            raise ValueError("只有 enforced 裁决才能构造边界 Verdict")
        from .verdict import Action, SEV, Verdict
        return Verdict(
            action=Action.ISOLATE, layer="os_boundary",
            reason="OS 级默认执行边界: " + decision.reason,
            severity=SEV["medium"], isolate=True,
            network=not self.network,     # self.network=deny_by_default; 禁网则不放行
            backend=decision.backend, enforced=True, backend_available=True,
            extra={"os_boundary": decision.to_dict()},
        )

    def refusal_text(self, decision: BoundaryDecision) -> str:
        return ("[已拦截] OS 级执行边界不可用, fail-closed 拒绝执行\n"
                f"原因: {decision.reason}\n"
                "可用: `tuan doctor --compact` 查看 isolation backend; "
                "安装 bwrap / 开启内核 namespace+seccomp 能力, "
                "或显式设置 sandbox.os_boundary.mode=auto|off")

    def status(self) -> Dict[str, Any]:
        d = self.decide()
        self.decisions -= 1     # status 是只读观测, 不计入决策次数
        return {"mode": self.mode, "prefer": self.prefer,
                "decision": d.to_dict(), "decisions": self.decisions,
                "valid_modes": list(VALID_MODES),
                "strong_backends": sorted(STRONG_BACKENDS),
                "network_default_unchanged": True,
                "default_behavior_when_no_strong": "degraded (不假装 enforced)",
                "network": False}


def from_config(*, probe: Optional[Probe] = None) -> OsBoundary:
    """doctor / runtime_posture 入口: 从 Config 的 sandbox 段读同一份策略。"""
    try:
        from ..config.loader import Config
        cfg = Config()
        policy = cfg.get("sandbox", {}) or {}
    except (ImportError, OSError, ValueError, TypeError, AttributeError) as exc:
        log.debug("OsBoundary.from_config: 配置不可用, 回落默认 auto: %s",
                  type(exc).__name__)
        policy = {}
    return OsBoundary.from_policy(policy if isinstance(policy, dict) else {},
                                  probe=probe)


def boundary_lines(*, probe: Optional[Probe] = None) -> List[str]:
    """doctor --compact 附加行 (纯文本无 ANSI, 不挤进既有三行契约)。"""
    b = from_config(probe=probe)
    d = b.decide()
    return [f"os boundary: mode={b.mode} | backend={d.backend or 'none'} | "
            f"status={d.status} | applies={'yes' if d.applies else 'no'}"]


__all__ = ["OsBoundary", "BoundaryDecision", "VALID_MODES", "STRONG_BACKENDS",
           "from_config", "boundary_lines"]
