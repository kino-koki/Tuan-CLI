# -*- coding: utf-8 -*-
"""「完善其他地方」统一回归门禁。

五组, 覆盖本轮补齐的三处从未做过的模块 + 汇总体检:
  1 org_schema             agent.yaml 完整解析 + O1-O7 七道契约
  2 mycontext_governance   MyContext / 工具交集 / 红线并集 / tiering / 审批 / Space 联动
  3 office_regions         docx/xlsx/pptx 稳定定位 / 改写 / diff / 原路径 honesty
  4 native_adapters        四适配器构造 / 脱敏 / SigV4 可复现 / candidate_only
  5 full_doctor            汇总 doctor / 三条资产 / 诚实边界 / 三处都在
"""
from __future__ import annotations

import json
import os
import tempfile
from typing import Any

from . import Organization, DEFAULT_AGENT_YAML
from .schema import OrgChart
from .governance import ToolTiering
from ._fixtures import all_fixtures, minimal_docx

try:
    from tuan_cli.space.office_regions import OfficeRegionResolver, OfficeCoCreate
    from tuan_cli.space.cocreate import CoCreate
    from tuan_cli.space import Space
    _HAS_SPACE = True
except Exception:
    _HAS_SPACE = False
try:
    from tuan_cli.backends.native_adapters import NativeAdapterContract, sigv4_headers
    _HAS_ADAPTERS = True
except Exception:
    _HAS_ADAPTERS = False


def _check(name: str, items: list[tuple[str, bool]], **extra: Any) -> dict[str, Any]:
    passed = sum(1 for _, ok in items if ok)
    return {"suite": name, "passed": passed, "failed": len(items) - passed,
            "total": len(items), "failed_items": [n for n, ok in items if not ok], **extra}


BAD_YAML = """\
org:
  data_domains: [src]
agents:
  - id: a
    role: wizard
    reports_to: ghost
    approval_chain: [a]
    context_scope: [data:secret]
    model_tier: mystery
  - id: b
    role: engineer
    approval_chain: [b, c, d, human]
    max_delegation_depth: 1
"""
DUP_YAML = """\
agents:
  - id: a
    role: engineer
  - id: a
    role: lead
"""


def suite_org_schema() -> dict[str, Any]:
    o = Organization()
    good = OrgChart.from_yaml(DEFAULT_AGENT_YAML).contract()
    bad = OrgChart.from_yaml(BAD_YAML).contract()
    r = o.chart.roster()
    eff = o.chart.effective_tools("eng", {"bash": 3, "git_diff": 0, "approve": 0})
    items = [
        ("合法 agent.yaml 契约通过", good.ok and not good.errors),
        ("非法配置被判红", not bad.ok and len(bad.errors) >= 5),
        ("O1 悬空汇报线被抓", any("O1" in x for x in bad.errors)),
        ("O2 未知角色被抓", any("O2" in x for x in bad.errors)),
        ("O4 审批链含自己被抓", any("O4" in x for x in bad.errors)),
        ("O5 上下文域越界被抓", any("O5" in x for x in bad.errors)),
        ("O7 未声明模型档被抓", any("O7" in x for x in bad.errors)),
        ("重复 id 被抓", not OrgChart.from_yaml(DUP_YAML).contract().ok),
        ("汇报线成环被抓",
         not OrgChart.from_yaml("agents:\n  - id: a\n    reports_to: b\n"
                                "  - id: b\n    reports_to: a\n").contract().ok),
        ("花名册代码生成", len(r) == 2 and r[0]["chain_len"] >= 1),
        ("工具继承取交集不越界", eff["ok"] and "bash" not in eff["effective"]),
        ("角色表与档位齐全", len(o.chart.doctor()["role_catalog"]) == 5
         and len(o.chart.doctor()["tiers"]) == 4),
        ("原始 yaml 有 SHA-256", len(o.chart.doctor()["raw_sha256"]) == 16),
    ]
    return _check("org_schema", items, errors=len(bad.errors), agents=len(r))


def suite_governance() -> dict[str, Any]:
    o = Organization()
    c = o.context("eng")
    lead = o.context("lead")
    t = o.tiering
    a1 = o.governance.authorize_tool("eng", "git_diff")
    a2 = o.governance.authorize_tool("eng", "bash")
    a3 = o.governance.authorize_tool("eng", "undeclared_tool")
    ap = o.governance.approval_for("eng", 2)
    cc = t.cross_check("curl", "curl https://example.com")
    cc2 = t.cross_check("git_diff", "rm -rf build")
    items = [
        ("MyContext 可生成", c.get("ok") and c["sha256"]),
        ("身份/汇报线/角色档齐备", c["identity"]["role"] == "engineer"
         and c["reporting_line"] == ["eng", "lead"]),
        ("描述性文本不含工作流规则词",
         all(w not in c["descriptive_text"].lower()
             for w in ("must", "should", "always", "workflow"))),
        ("工具继承取交集(下级不放宽)", "bash" not in c["allowed_tools"]),
        ("红线继承取并集(上级红线向下传)",
         "no-force-push" in c["redlines"] and "no-secret-export" in c["redlines"]),
        ("角色上界拒绝 t3 工具", not a2["ok"] and a2["rule"] == "ORG-T3"),
        ("允许集合内工具放行", a1["ok"] and a1["tier"] == "t0-read"),
        ("未声明 schema 的工具 fail-closed", not a3["ok"] and a3["rule"] == "ORG-T0"),
        ("高风险审批要求人 gate", ap["ok"] and ap["human_required"] and ap["chain"][-1] == "human"),
        ("工具 tiering 由 effect schema 生成", t.matrix()["bash"]["tier"] == 3
         and t.matrix()["git_diff"]["tier"] == 0),
        ("effects.parse 交叉核对一致", cc["ok"] and cc["checked"]),
        ("声明与实测不一致判红", not cc2["ok"] and cc2["rule"] == "ORG-T1"),
        ("未声明工具进 gaps 不静默", "undeclared_tool" in t.doctor()["gaps"]),
    ]
    if _HAS_SPACE:
        sp = Space("org-link", os.path.join(tempfile.mkdtemp(prefix="org-lnk-"), "s.db"))
        link = o.governance.link_space(sp)
        items.append(("Space 工牌联动取交集", link["linked"] and "rule" in link))
    return _check("mycontext_governance", items, tools=len(t.matrix()))


def suite_office_regions() -> dict[str, Any]:
    if not _HAS_SPACE:
        return _check("office_regions", [("office_regions 可用", False)])
    fx = all_fixtures()
    resolvers = {k: OfficeRegionResolver(v) for k, v in fx.items()}
    items = [
        ("三种 OOXML 均可识别",
         all(OfficeRegionResolver.detect(v) == k for k, v in fx.items())),
        ("docx 段落 region 稳定枚举", any(r.id == "para:2" for r in
                                     resolvers["docx"].list_regions())),
        ("xlsx 单元格 region 稳定枚举", any(r.id == "cell:B3" for r in
                                      resolvers["xlsx"].list_regions())),
        ("pptx 幻灯片/形状 region 齐备",
         {r.id for r in resolvers["pptx"].list_regions()} >=
         {"slide:1", "slide:1.shape:1", "slide:2"}),
        ("anchor 文本解析可用", resolvers["docx"].resolve("anchor:正文第一段") is not None),
        ("region 带内容指纹", all(len(r.fingerprint) == 64
                             for rs in resolvers.values() for r in rs.list_regions())),
        ("region id 唯一", all(len({r.id for r in rs.list_regions()}) ==
                            len(rs.list_regions()) for rs in resolvers.values())),
    ]
    r = resolvers["docx"].apply("para:2", "正文第一段（已修订）")
    items += [
        ("改写返回 before/after 与 diff", r["ok"] and "正文第一段" in r["before"]
         and "已修订" in r["diff"]),
        ("改写前后 SHA-256 不同", r["sha256_before"] != r["sha256_after"]),
        ("改写后 region id 仍稳定", r["id_stable"]),
        ("新文件可再次解析", OfficeRegionResolver.detect(r["bytes"]) == "docx"
         and OfficeRegionResolver(r["bytes"]).resolve("para:2").text == "正文第一段（已修订）"),
        ("xlsx 单元格可改写", resolvers["xlsx"].apply("cell:B3", "99")["ok"]),
        ("pptx 形状可改写", resolvers["pptx"].apply("slide:1.shape:1", "新标题")["ok"]),
        ("不存在 region 被拒", resolvers["docx"].apply("para:999", "x")["rule"] == "OFC-001"),
    ]
    # 原 CoCreate 路径仍如实 unsupported(不破坏既有裁决)
    sp = Space("office-original", os.path.join(tempfile.mkdtemp(prefix="off-"), "s.db"))
    sp.cocreate.put_artifact("A1", "doc.md", "a\nb\n")
    off = sp.cocreate.annotate("A1", "2", "x", region_type="cell")
    items.append(("原 CoCreate 仍如实 unsupported", not off["ok"]
                  and off.get("unsupported") == "cell"))
    adapter = OfficeCoCreate(sp.db, sp.sid)
    an = adapter.annotate("A1", "para:2", "改这里", resolver=resolvers["docx"])
    patch = adapter.patch("A1", resolvers["docx"], {"para:2": "新正文"})
    items.append(("opt-in 共创适配器可注解+预览", an["ok"] and patch["ok"]))
    items.append(("共创适配器不改用户文件",
                  "落盘需显式调用" in adapter.confirm(patch)["note"]))
    return _check("office_regions", items,
                  regions={k: len(v.list_regions()) for k, v in resolvers.items()})


def suite_native_adapters() -> dict[str, Any]:
    if not _HAS_ADAPTERS:
        return _check("native_adapters", [("native_adapters 可用", False)])
    c = NativeAdapterContract().check()
    items = [
        ("四适配器契约 0 error", c["ok"] and not c["errors"]),
        ("candidate_only 如实标注", c["candidate_only"]),
        ("四个请求均可构造", len(c["built"]) == 4),
        ("gemini 用 x-goog-api-key", "x-goog-api-key" in c["built"]["gemini"]["headers"]),
        ("azure 用 deployment 路径", "/openai/deployments/" in c["built"]["azure"]["url"]),
        ("bedrock 用 SigV4 Authorization", "Authorization" in c["built"]["bedrock"]["headers"]),
        ("mistral 用 Bearer", "Authorization" in c["built"]["mistral"]["headers"]),
        ("鉴权头不泄露明文 key", not any("ADP-C6" in e for e in c["errors"])),
        ("SigV4 可复现", c["sigv4_reproducible"]),
        ("SigV4 不泄露 secret", not any("ADP-C9" in e for e in c["errors"])),
        ("运行时映射仍如实标 2 个原生适配器", "仍标 2 个" in c["runtime_mapping"]),
        ("无凭据一律 unavailable", all(not a.healthcheck().available
                                  for a in NativeAdapterContract().adapters)),
    ]
    return _check("native_adapters", items, adapters=c["adapters"])


def suite_full_doctor() -> dict[str, Any]:
    o = Organization()
    d = o.doctor()
    items = [
        ("doctor 覆盖三处其他地方", all(k in d for k in ("org", "office", "adapters"))),
        ("组织层契约通过", d["contract_ok"]),
        ("Office 定位给出 region 样例", d["office"].get("regions", 0) > 0),
        ("Office id 稳定性来源写明", "元素序号" in d["office"].get("id_source", "")),
        ("适配器契约通过", d["adapters"]["contract"]["ok"]),
        ("每个 agent 都有 MyContext", len(d["contexts"]) == len(o.chart.agents)),
        ("三条资产未触碰", len(d["unchanged_assets"]) == 3),
        ("诚实边界写明未改默认姿态", "未改" in d["honest_boundary"]
         and "candidate_only" in d["honest_boundary"]),
        ("策略版本齐全", d["policy_version"] == "org-completion-p0-1"
         and d["org"]["policy_version"] == "org-p0-1"),
    ]
    return _check("full_doctor", items)


def run_all() -> dict[str, Any]:
    suites = [suite_org_schema(), suite_governance(), suite_office_regions(),
              suite_native_adapters(), suite_full_doctor()]
    return {"policy": "org-completion-p0-1", "suites": suites,
            "passed": sum(s["passed"] for s in suites),
            "failed": sum(s["failed"] for s in suites),
            "total": sum(s["total"] for s in suites),
            "reproducible": True}


if __name__ == "__main__":
    print(json.dumps(run_all(), ensure_ascii=False, indent=2))
