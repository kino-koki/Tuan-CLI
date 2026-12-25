# -*- coding: utf-8 -*-
"""组织层 (opt-in): 补 Tuan 里反复被列为「其他地方 / 剩余边界」的三处短板。

本轮「完善其他地方」覆盖三处此前从未做过的模块, 统一由本包门面汇总与体检:

  1. `tuan_cli/org/schema.py` + `governance.py`
     agent.yaml 完整解析、MyContext 组织上下文、岗位治理、375 工具 tiering 的
     **引擎**(由显式 effect schema 分级, 不硬编码 375)、审批链与委托深度,
     以及 Space 工牌/KeyRing 的可选交集联动。
  2. `tuan_cli/space/office_regions.py`
     docx/xlsx/pptx 的 OOXML 稳定区域定位(纯标准库), 让「Office 区域定位未做」
     这条反复出现的剩余边界有了 opt-in 实现; 原 CoCreate 的 unsupported 分支不改。
  3. `tuan_cli/backends/native_adapters.py`
     gemini/azure/bedrock/mistral 四个原生请求构造适配器 + SigV4 + 契约门禁;
     如实标 candidate_only, 不虚报已接入运行时。

三条最值钱资产依旧未触碰: API 契约快照 / README 数字机器生成+CI 校验 /
十语种 key 零漂移门禁。不改 modes/*, core/*, workflow/* 与默认姿态。
"""
from __future__ import annotations

from typing import Any

from .schema import OrgChart, AgentSpec, ContractVerdict, ROLE_CATALOG, TIER_NAMES
from .governance import Governance, ToolTiering, MyContext, EFFECT_TIER

try:
    from tuan_cli.space.office_regions import (OfficeRegionResolver, OfficeCoCreate,
                                               Region, KINDS)
    _HAS_OFFICE = True
except Exception:
    _HAS_OFFICE = False
try:
    from tuan_cli.backends.native_adapters import NativeAdapterContract, ADAPTER_NAMES
    _HAS_ADAPTERS = True
except Exception:
    _HAS_ADAPTERS = False

POLICY_VERSION = "org-completion-p0-1"

DEFAULT_AGENT_YAML = """\
org:
  name: tuan-example
  policy_version: org-p0-1
  data_domains: [src, docs]
agents:
  - id: lead
    name: 负责人
    role: lead
    department: platform
    capabilities: [read, write, review]
    tools: [bash, git_diff, approve]
    redlines: [no-force-push, no-secret-export]
    approval_chain: [human]
    context_scope: [data:src, data:docs]
    model_tier: frontier
    harness_tier: thin
    max_delegation_depth: 2
  - id: eng
    name: 工程师
    role: engineer
    reports_to: lead
    department: platform
    capabilities: [read, write]
    tools: [bash, git_diff, approve]
    redlines: [no-secret-export]
    approval_chain: [lead, human]
    context_scope: [data:src]
    model_tier: frontier
    harness_tier: thin
"""


class Organization:
    """一处汇总本轮补齐的三处「其他地方」。"""

    def __init__(self, yaml_text: str | None = None,
                 tool_declarations: dict[str, list[str]] | None = None,
                 space=None, vault=None) -> None:
        self.chart = OrgChart.from_yaml(yaml_text or DEFAULT_AGENT_YAML)
        self.tiering = ToolTiering(tool_declarations or {
            "bash": ["exec", "read", "write", "delete", "net", "persist"],
            "git_diff": ["read"],
            "approve": ["exec"],
            "file_read": ["read"],
            "file_write": ["write"],
            "pip_install": ["exec", "net", "persist"],
            "curl": ["net"],
            "rm_rf": ["delete"],
        })
        self.governance = Governance(self.chart, self.tiering, space=space, vault=vault)
        self.office = None
        if _HAS_OFFICE:
            try:
                from ._fixtures import minimal_docx
                self.office = OfficeRegionResolver(minimal_docx())
            except Exception:
                pass
        self.adapters = NativeAdapterContract() if _HAS_ADAPTERS else None

    def context(self, agent_id: str) -> dict[str, Any]:
        return self.governance.context(agent_id)

    def doctor(self) -> dict[str, Any]:
        c = self.chart.contract()
        d: dict[str, Any] = {
            "policy_version": POLICY_VERSION,
            "scope": "本轮完善的三处其他地方: 组织层 / Office 区域定位 / 原生适配器",
            "org": self.governance.doctor(),
            "office": (self.office.doctor() if self.office else
                       {"available": _HAS_OFFICE, "reason": "office_regions 不可用或夹具未构造"}),
            "office_cocreate": ((OfficeCoCreate.__doc__ or "").split("\n")[1].strip()
                                if _HAS_OFFICE else "unavailable"),
            "adapters": (self.adapters.doctor() if self.adapters else
                         {"available": _HAS_ADAPTERS}),
            "contexts": {a: self.context(a)["sha256"] for a in self.chart.agents},
            "contract_ok": c.ok,
            "unchanged_assets": ["API 契约快照", "README 数字机器生成+CI 校验",
                                 "十语种 key 零漂移门禁"],
            "honest_boundary": (
                "组织层/工具 tiering 是 overlay 引擎, 未改 modes/*, core/*, workflow/* 与默认姿态; "
                "Office 定位为 opt-in 适配器, 原 CoCreate.annotate(cell/slide) 仍返回 unsupported; "
                "原生适配器只做请求构造与契约门禁(candidate_only), 未接入生产 LLM 路径; "
                "工具清单由注入的 effect schema 生成, 不硬编码 375; "
                "安全 backlog P0 三件事与三平台真实测量仍未做"),
        }
        return d


def build_organization(**kwargs: Any) -> Organization:
    return Organization(**kwargs)


__all__ = ["Organization", "build_organization", "OrgChart", "AgentSpec",
           "ContractVerdict", "Governance", "ToolTiering", "MyContext",
           "ROLE_CATALOG", "TIER_NAMES", "EFFECT_TIER", "POLICY_VERSION"]
