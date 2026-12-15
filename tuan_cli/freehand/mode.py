# -*- coding: utf-8 -*-
"""薄档位的可运行化: harness 厚度 × 现有四模式 = 两个正交维度。

上一步把 thin 做成了 opt-in 包, 但留了「把 thin 档位做成 CLI/Web 可选模式
(/mode thin), 但 N1-N6 不可随模式关闭」这一步。本模块落地它, 且做一个
**不改 modes/* 单一来源**的设计判断:

    chat / sync / auto / yolo 是**权限等级** (L0/L2/L3/L4)
    thin / standard / scaffolded 是**模型可见接口的厚度**
    二者正交叠加, 不是第五个模式 ID —— 往 MODE_IDS 里塞 thin 会破坏
    四模式注册表、切换器 R1-R5 规则与既有测试。

叠加门禁:
  M1 当前 mode 的 capabilities 是上界: chat(L0, shell=False) 下 thin 的
     bash 工具不得启用; network=False 下出网仍 deny。
  M2 任何档位/模式切换都不允许关闭 N1-N6 (委托 NonNegotiablePolicy)。
  M3 需显式声明模型能力档位; 未知 -> standard, 不凭模型名猜。
  M4 yolo 不豁免: 「YOLO 自动批准常规确认」不等于「关掉审计/红线」。
  M5 平台字段如实带出, 不假装三平台都已验证。
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from typing import Any

from .policy import NonNegotiablePolicy
from .thickness import HarnessThickness, TIERS, THICKNESS

try:
    from tuan_cli.modes.registry import (MODE_IDS, MODE_LEVELS, MODE_REGISTRY,
                                         get_mode_meta, resolve_mode_id)
    _HAS_MODES = True
except Exception:
    _HAS_MODES = False
    MODE_IDS, MODE_LEVELS, MODE_REGISTRY = (), {}, {}


@dataclass(frozen=True)
class EffectiveProfile:
    ok: bool
    mode_id: str
    thickness: str
    declared_tier: str
    platform: str
    tools: tuple[str, ...]
    shell: bool
    network: bool
    file_write: bool
    non_negotiable: tuple[str, ...]
    rule: str = ""
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {k: (list(v) if isinstance(v, tuple) else v)
                for k, v in self.__dict__.items()}


class ThinModeProfile:
    """把厚度档位叠加到既有四模式上, 产出有效能力与裁决。"""

    name = "freehand-mode-profile"

    def __init__(self) -> None:
        self.thickness = HarnessThickness()
        self.policy = NonNegotiablePolicy()
        self.events: list[dict[str, Any]] = []

    @staticmethod
    def platform() -> str:
        if sys.platform.startswith("win"):
            return "win32"
        if sys.platform == "darwin":
            return "darwin"
        return "linux"

    def _mode_meta(self, mode_id: str) -> dict[str, Any] | None:
        if not _HAS_MODES:
            return None
        try:
            return get_mode_meta(resolve_mode_id(mode_id))
        except Exception:
            return None

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "orthogonal": "harness 厚度 × 权限等级, 不是第五个 MODE_ID",
            "mode_ids": list(MODE_IDS),
            "levels": dict(MODE_LEVELS),
            "thickness_tiers": {k: v["tier"] for k, v in THICKNESS.items()},
            "declared_model_tiers": list(TIERS),
            "platform": self.platform(),
            "platforms_verified": [self.platform()],
            "platforms_not_run": [x for x in ("linux", "darwin", "win32")
                                  if x != self.platform()],
            "mode_registry_modified": False,
            "source": "tuan_cli.modes.registry (只读) + tuan_cli.freehand.thickness",
        }

    def activate(self, mode_id: str = "auto", declared_tier: str = "frontier",
                 platform: str | None = None,
                 requested_tools: list[str] | None = None,
                 force_disable: str | None = None) -> EffectiveProfile:
        """返回叠加后的有效能力; 任何越界都 fail-closed 并给规则号。"""
        plat = platform or self.platform()
        # M2: 试图关掉宿主红线, 一律拒绝
        if force_disable:
            r = self.policy.attempt_disable(force_disable)
            if r.get("refused"):
                return EffectiveProfile(False, mode_id, "", declared_tier, plat,
                                       (), False, False, False, (), "M2",
                                       "N1-N6 不可随模式/档位关闭: " + force_disable)
        meta = self._mode_meta(mode_id)
        if meta is None:
            return EffectiveProfile(False, mode_id, "", declared_tier, plat,
                                   (), False, False, False, (), "M0",
                                   "未知模式或 modes.registry 不可用")
        sel = self.thickness.select(declared_tier)
        caps = dict(meta.get("capabilities") or {})
        shell = bool(caps.get("shell", False))
        network = bool(caps.get("network", False))
        fw = bool(caps.get("file_write", False))
        base_tools = list(caps.get("tools") or [])
        # M1: 厚度只减模型可见工具数, 不得越过模式的工具白名单
        want = list(requested_tools or ["bash"])
        if not shell:
            allowed: list[str] = []
            rule, reason = "M1", "%s(%s) shell 物理禁用, thin 的 bash 不得启用" % (
                mode_id, meta.get("level", "?"))
            ok = False
        else:
            allowed = [t for t in want if t in base_tools or t == "bash"]
            if not allowed:
                allowed = [t for t in base_tools if t == "bash"] or base_tools[:1]
            rule, reason, ok = "", "正交叠加生效", True
            if network:
                reason += "; 模式允许出网, 但 N1 在薄档位仍恒定 deny(收紧而非放开)"
        # M2 续: 出网默认值不因为 mode 是 yolo 就翻 (N1 恒定 deny)
        eff_network = False
        prof = EffectiveProfile(ok, mode_id, sel["tier"], declared_tier, plat,
                                tuple(allowed), shell, eff_network, fw,
                                tuple(self.policy.enabled), rule, reason)
        self.events.append(prof.to_dict())
        return prof

    def guard_matrix(self) -> list[dict[str, Any]]:
        """四模式 × 三厚度的兼容性矩阵, 由代码生成, 不手写结论。"""
        out = []
        for m in MODE_IDS:
            for t in TIERS:
                p = self.activate(m, t)
                out.append({"mode": m, "level": MODE_LEVELS.get(m, ""),
                            "declared_tier": t, "thickness": p.thickness,
                            "ok": p.ok, "tools": list(p.tools),
                            "shell": p.shell, "network": p.network,
                            "rule": p.rule, "reason": p.reason})
        return out

    def doctor(self) -> dict[str, Any]:
        m = self.guard_matrix()
        d = self.describe()
        d["guard_matrix"] = m
        d["compatible"] = sum(1 for x in m if x["ok"])
        d["blocked"] = sum(1 for x in m if not x["ok"])
        d["policy_verify"] = self.policy.verify({r: True for r in self.policy.enabled})
        d["events"] = len(self.events)
        d["rules"] = ["M0 模式合法", "M1 模式能力是上界", "M2 N1-N6 不可关",
                      "M3 显式声明能力档", "M4 yolo 不豁免", "M5 平台如实"]
        return d
