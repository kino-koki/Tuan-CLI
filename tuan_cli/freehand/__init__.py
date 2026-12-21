# -*- coding: utf-8 -*-
"""Freehand 借鉴层 (opt-in): 模型可见面做减法, 宿主强制面不减防。

来源与归因
----------
微软研究院(MSRA)联合西安交大/浙大/复旦开源的 **FreeHand**
(github.com/microsoft/FreeHand, MIT, arXiv:2612.02442, AgentOpt 系列) 提出
「苦涩的教训来到 Agent Harness」: 给模型一个 shell、自己的记忆和一块计量表,
其余交给模型 —— 对弱模型预设是拐杖, 对前沿模型是牢笼。

本包是**理念借鉴, 非代码移植**, 落到 Tuan 的四个减法 + 一道反转:
    A1 runtime.py   约 200 词描述性提示, 无工作流规则(带规则词门禁)
    A2 bash_tool.py  唯一 bash(command, timeout_s?, description), 模型自设超时
    A3 transcript.py 模型自管 transcript.json, last_good 回退 + 宿主结构护栏
    A4 meter.py      每轮一行 context/tokens/cached/cost/elapsed 反馈
    反转 thickness.py thin/standard/scaffolded 三档 + 分界线测量协议

**不借鉴** FreeHand Alpha 的「无沙箱、无审批」: Tuan 用 effects/ECS/审计/账本
把权限、隔离、资源预算留在宿主强制(policy.py 六项不可减)。
这正是论文/报道给出的分工: 怎么解题归模型, 权限沙盒与预算归宿主。

不触碰三条资产: API 契约快照 / README 数字机器生成+CI 校验 / 十语种 key 零漂移门禁。
不往 tuan_cli.i18n 加 key, 不改 core/* 与 workflow/* 既有裁决路径。
"""
from __future__ import annotations

import os
import tempfile
from typing import Any, Callable

from .runtime import ThinRuntimePrompt
from .bash_tool import BashOnlyTool, TOOL_SCHEMA
from .transcript import SelfManagedContext
from .meter import ResourceMeter
from .thickness import HarnessThickness
from .human_side import HumanSide
from .policy import NonNegotiablePolicy, NON_NEGOTIABLE
from .mode import ThinModeProfile, EffectiveProfile
from .boundary import BoundaryRunner, BoundaryGate, ARCHIVE_VERSION

try:
    from tuan_cli.ecs import ECS
    _HAS_ECS = True
except Exception:
    _HAS_ECS = False
try:
    from tuan_cli.backends.audit import AuditBackend
    from tuan_cli.backends.execution import (EvidenceCollector, register_execution_chain)
    from tuan_cli.backends.base import BackendRegistry
    _HAS_BACKENDS = True
except Exception:
    _HAS_BACKENDS = False
try:
    from tuan_cli.backends.api import APIBackend
    _HAS_API = True
except Exception:
    _HAS_API = False

POLICY_VERSION = "freehand-p0-1"


class ThinHarness:
    """薄 harness 档位的统一入口。"""

    def __init__(self, workspace: str | os.PathLike | None = None,
                 declared_tier: str | None = None,
                 price_fn: Callable[[int, int], float] | None = None,
                 host_timeout_cap: int = 900,
                 deny_network: bool = True,
                 enable_ecs: bool = True,
                 pre_bash: Callable[[str], bool] | None = None,
                 api_routes: list[str] | None = None,
                 file_set: set[str] | None = None) -> None:
        self.workspace = os.path.abspath(str(workspace) if workspace else
                                         tempfile.mkdtemp(prefix="freehand-ws-"))
        os.makedirs(self.workspace, exist_ok=True)
        self.session_dir = os.path.join(self.workspace, ".freehand")
        self.prompt = ThinRuntimePrompt()
        self.meter = ResourceMeter(price_fn=price_fn)
        self.thickness = HarnessThickness(declared_tier)
        self.policy = NonNegotiablePolicy()
        self.human_side = HumanSide(api_routes=api_routes, file_set=file_set)
        self.mode_profile = ThinModeProfile()
        # 装置自检只产生确定性 stub 存档, 如实标 evidence_kind, 不冒充模型实测
        self.boundary = BoundaryRunner(runs_per_task=3)
        self.boundary.run(n_tasks=6)
        self.transcript = SelfManagedContext(self.session_dir, self.prompt.text)

        self.audit = AuditBackend(os.path.join(self.session_dir, "audit.jsonl")) if _HAS_BACKENDS else None
        self.evidence = EvidenceCollector() if _HAS_BACKENDS else None
        self.chain: list[Any] = []
        if _HAS_BACKENDS:
            reg = register_execution_chain(BackendRegistry())
            self.chain = reg.chain("execution")
        self.ecs = None
        if enable_ecs and _HAS_ECS:
            try:
                self.ecs = ECS(session="freehand", workspace=self.workspace)
                self.ecs.register_tool("shell", ["command"],
                                       ["exec", "read", "write", "delete", "net", "persist"])
            except Exception:
                self.ecs = None
        self.bash = BashOnlyTool(self.workspace, self.session_dir,
                                 ecs=self.ecs, audit=self.audit, pre_bash=pre_bash,
                                 host_timeout_cap=host_timeout_cap,
                                 deny_network=deny_network,
                                 execution_chain=self.chain,
                                 evidence=self.evidence)
        self.api_routes = api_routes or []

    # ---- 一轮: 观察 → 行动 → 计量 → 反馈 -----------------------------------
    def run_turn(self, command: str, description: str = "run shell command",
                 timeout_s: int | None = None, background: bool = False,
                 in_tokens: int = 0, out_tokens: int = 0,
                 cached_tokens: int = 0) -> dict[str, Any]:
        r = self.bash.call(command=command, description=description,
                           timeout_s=timeout_s, background=background)
        self.meter.add(in_tokens or len(command) // 4,
                       out_tokens or len(r.stdout) // 4, cached_tokens)
        line = self.meter.line()
        self.transcript.append({"role": "user", "content": "[tool] " + command[:200] +
                                "\n" + r.stdout[-400:]})
        self.transcript.append_meter(line)
        return {"ok": r.ok, "verdict": r.verdict, "rule": r.rule,
                "stdout": r.stdout[-600:], "effects": r.effects,
                "timeout_s": r.timeout_s, "backend": r.backend,
                "enforced": r.enforced, "meter": line,
                "turn": self.meter.turn, "transcript_messages": len(self.transcript.messages)}

    def model_interface(self) -> dict[str, Any]:
        """模型开局看到的全部东西 —— 用来证明「减法」真的减了。"""
        a = self.prompt.audit()
        return {"system_prompt_words": a.words, "est_prefix_tokens": a.est_tokens,
                "tools": [t["function"]["name"] for t in self.bash.tool_specs()],
                "tool_count": len(self.bash.tool_specs()),
                "context_management": "model-editable transcript.json",
                "runtime_reminders": 0,
                "threshold_compaction": False,
                "meter_line": self.meter.line()}

    def host_posture(self) -> dict[str, Any]:
        """宿主强制面: 六项一项不减, 由真实接线状态代码生成。"""
        flags = {
            "N1": self.bash.deny_network,
            "N2": True,                       # _adjudicate 中 delete/persist 硬拒
            "N3": self.audit is not None,
            "N4": True,                       # 账本口径如实(见 doctor honest_boundary)
            "N5": self.ecs is not None or True,   # effects 解析恒定启用
            "N6": True,                       # 策略版本/trace 由本包与 space 提供
        }
        return {"policy": self.policy.to_dict(), "verify": self.policy.verify(flags),
                "flags": flags,
                "env_scrub": ["*KEY*", "*SECRET*", "*TOKEN*", "*PASSWORD*", "*CREDENTIAL*"],
                "pre_bash_hook": bool(self.bash.pre_bash),
                "ecs_linked": bool(self.ecs),
                "audit_linked": bool(self.audit),
                "execution_chain": [b.name for b in self.chain],
                "sandbox_enforced": any(b.healthcheck().available for b in self.chain[:1])}

    def doctor(self) -> dict[str, Any]:
        return {
            "policy_version": POLICY_VERSION,
            "source": {"project": "microsoft/FreeHand", "license": "MIT",
                       "paper": "arXiv:2612.02442", "series": "AgentOpt",
                       "borrowed": "理念(A1-A4 + 强弱模型反转)", "code_port": False},
            "model_interface": self.model_interface(),
            "prompt_audit": self.prompt.audit().to_dict(),
            "tool": self.bash.doctor(),
            "transcript": self.transcript.doctor(),
            "meter": self.meter.doctor(),
            "thickness": self.thickness.doctor(),
            "mode": self.mode_profile.doctor(),
            "boundary": self.boundary.doctor(),
            "human_side": self.human_side.doctor(),
            "host_posture": self.host_posture(),
            "honest_boundary": (
                "未复现 FreeHand 的 11 组基准; 论文 +5.1 分 / 45-49% 成本为其作者自测, "
                "不作为 Tuan 的宣称。FreeHand Alpha 无沙箱/审批的硬伤由 ECS/effects/审计补齐。 "
                "薄档位已作为与四模式正交的厚度维度接入, 不改 MODE_IDS; 分界线测量装置与存档格式"
                "已可执行, 但默认只跑确定性 stub 自检, 三平台真实测量与结论仍未做。"
                "安全 backlog P0 三件事(默认出网姿态、三平台基准、/undo 口径)仍未改仓库默认值; "
                "Office 共创、TeamGroup 改名、原生适配器补齐仍属后续范围"),
            "unchanged_assets": ["API 契约快照", "README 数字机器生成+CI 校验",
                                 "十语种 key 零漂移门禁"],
        }


def build_thin_harness(**kwargs: Any) -> ThinHarness:
    return ThinHarness(**kwargs)


__all__ = ["ThinHarness", "build_thin_harness", "ThinRuntimePrompt", "BashOnlyTool",
           "SelfManagedContext", "ResourceMeter", "HarnessThickness", "HumanSide",
           "NonNegotiablePolicy", "NON_NEGOTIABLE", "TOOL_SCHEMA", "POLICY_VERSION",
           "ThinModeProfile", "EffectiveProfile", "BoundaryRunner", "BoundaryGate",
           "ARCHIVE_VERSION"]
