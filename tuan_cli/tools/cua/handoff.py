# -*- coding: utf-8 -*-
"""会话移交包：把一整场 CUA 尝试打包成可离线复核、可交接的只读快照。

前面每一层都各自可复核（契约链 / 会话时间线 / 经验剧本 / 努力账本 /
漂移判定 / 建议采纳），但**没有人把它们收进一个可交接的边界**：换进程、
换机器、请另一个人接手时，得从聊天记录里拼"当时目标是什么、契约是
哪几条、证据有没有被改过、切没切错界面、上次哪条路径被证实过"。
更危险的是，任何"接着干"的诱惑都容易变成重放命令 —— 二次真实副作用
属红线。

本模块只做三件事，全部只读：

1. ``build(experience)``：把契约定义、编译线索、各条证据链、漂移基线、
   经验先验、检查点、采纳记录与结果卡状态收成单个 JSON 可序列化包，
   并给包算 sha256（内容摘要，防事后改写）。
2. ``verify(pkg)``：**离线**逐链重算（各模块自己的复核器）+ 重算包摘要，
   篡改 / 断链 / 乱序 / 伪造 achieved 全判红；不依赖运行时状态。
3. ``restore_readonly(pkg)``：产出人可读的交接卡，明确
   ``no_replay=True`` —— 只交接"知道什么", 绝不交接"再做一遍"。

用法::

    pkg = build(agent.experience)
    verify(pkg)                       # 离线复核
    card = restore_readonly(pkg)      # 交接卡, 不重放
    python -m tuan_cli.tools.cua.handoff --verify handoff.json

诚实边界：包里只存结构化摘要与哈希链，不存像素、不存令牌、不存凭据；
``skipped_modes`` 如实带上，dry-run 的"成功"不会被包装成真实执行保证。
"""
from __future__ import annotations

import hashlib
import json
import sys
from typing import Any

from . import (cross_ledger_invariants, effort_ledger, playbook_memory,
               session_timeline, task_contract)

_PKG_KEYS = ("schema", "generated_t", "goal", "status", "contract",
             "compilation", "drift", "timeline", "playbook", "effort",
             "adoptions", "checkpoints", "outcomes",
             "freshness", "capability", "attestations",
             "perception_health", "remedy")
SCHEMA = "tuan-cua-handoff/1"


def _content_hash(d: dict[str, Any]) -> str:
    body = {k: v for k, v in d.items() if k not in ("content_hash", "verify")}
    raw = json.dumps(body, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _chain_ok(verdict: Any) -> bool:
    if isinstance(verdict, dict):
        return bool(verdict.get("ok"))
    return bool(getattr(verdict, "ok", False))


def build(exp: Any) -> dict[str, Any]:
    """从 ExperienceLoop 收包；不修改任何运行时状态。"""
    contract = exp.contract
    tl = exp.timeline
    pb = exp.playbook
    dr = exp.drift
    ef = getattr(exp, "effort", None)
    last = exp.outcomes[-1] if exp.outcomes else None
    cs = contract.status() if contract is not None else None
    pkg: dict[str, Any] = {
        "schema": SCHEMA,
        "generated_t": float(__import__("time").monotonic()),
        "goal": last.goal if last is not None else "",
        "status": last.status if last is not None else "",
        "contract": ({"criteria": cs["criteria"], "satisfied": cs["satisfied"],
                      "confirmed": cs["confirmed"], "required": cs["required"],
                      "states": cs["states"], "chain": exp_contract_chain(contract),
                      "chain_ok": cs["chain_ok"]}
                     if cs is not None else None),
        "compilation": exp.compilations[-1] if exp.compilations else None,
        "drift": {"baseline": dict(dr.baseline or {}), "status": dr.status,
                  "suspect": dr.suspect, "stats": dict(dr.stats),
                  "last": dr.verdicts[-1].to_dict() if dr.verdicts else None},
        "timeline": {"chain": tl.export(), "ok": tl.verify().ok},
        "playbook": {"chain": pb.export(), "ok": pb.verify()["ok"],
                     "stats": dict(pb.stats)},
        "effort": ({"chain": ef.export(), "report": ef.report()}
                   if ef is not None else None),
        "adoptions": [dict(x) for x in exp.adoptions[-16:]],
        "checkpoints": [cp.to_dict() for cp in exp.checkpoints[-8:]],
        "outcomes": [o.to_dict() for o in exp.outcomes[-8:]],
        "attestations": [a.to_dict() for a in exp.attestations[-8:]],
        "freshness": ({"report": exp.freshness.report(),
                       "verdicts": [v.to_dict() for v in
                                    exp.freshness.verdicts[-32:]]}
                      if exp.freshness is not None else None),
        "capability": exp.preflight.report(),
        "perception_health": exp.perception_health.report(),
        "remedy": exp.remedy.report(),
        "contract_scope": (exp.contract.scope.report()
                           if exp.contract is not None
                           and exp.contract.scope is not None else None),
    }
    # 包内复核结果随包带上，但 verify() 会独立重算, 不信任这里的值
    pkg["verify"] = {"chains": _verify_chains(pkg),
                     "note": "随包快照, 离线复核以 verify() 重算为准"}
    pkg["content_hash"] = _content_hash(pkg)
    return pkg


def exp_contract_chain(contract: Any) -> list[dict[str, Any]]:
    return contract.export() if contract is not None else []


def _verify_chains(pkg: dict[str, Any]) -> dict[str, bool]:
    out: dict[str, bool] = {}
    c = pkg.get("contract")
    out["contract"] = (task_contract.verify_chain(c["chain"])["ok"]
                       if isinstance(c, dict) and "chain" in c else True)
    tl = pkg.get("timeline")
    out["timeline"] = (session_timeline.verify(tl["chain"]).ok
                       if isinstance(tl, dict) and "chain" in tl else True)
    pb = pkg.get("playbook")
    out["playbook"] = (playbook_memory.verify(pb["chain"])["ok"]
                       if isinstance(pb, dict) and "chain" in pb else True)
    ef = pkg.get("effort")
    out["effort"] = (effort_ledger.verify(ef["chain"])["ok"]
                     if isinstance(ef, dict) and "chain" in ef else True)
    # 随包声明的 ok 必须和重算一致（防把 ok 字段直接改成 True）
    for k, declared in (("timeline", tl), ("playbook", pb)):
        if isinstance(declared, dict) and "ok" in declared:
            out[k] = out[k] and bool(declared["ok"])
    if isinstance(c, dict) and "chain_ok" in c:
        out["contract"] = out["contract"] and bool(c["chain_ok"])
    if isinstance(ef, dict) and isinstance(ef.get("report"), dict):
        out["effort"] = out["effort"] and bool(ef["report"].get("ok", True))
    return out


def verify(pkg: dict[str, Any]) -> dict[str, Any]:
    """离线复核移交包：逐链重算 + 包摘要重算 + 准入检查。"""
    if not isinstance(pkg, dict):
        return {"ok": False, "reason": "非字典包", "chains": {}}
    if str(pkg.get("schema", "")) != SCHEMA:
        return {"ok": False, "reason": "未知 schema", "chains": {}}
    reasons: list[str] = []
    digest = _content_hash(pkg)
    if digest != str(pkg.get("content_hash", "")):
        reasons.append("包内容摘要不一致 (事后改写/字段增删)")
    chains = _verify_chains(pkg)
    for k, ok in chains.items():
        if not ok:
            reasons.append("%s 链复核未通过" % k)
    # v81: 链内哈希防改写, 跨账本不变量防链间语义矛盾 —— 两者互补。
    # 纯函数、离线重算, 不信任随包声明。
    inv = cross_ledger_invariants.check(pkg)
    if not inv.ok:
        reasons.append("跨账本不变量违反: %s"
                       % ",".join(inv.violations + inv.warnings))
    # 经验剧本里只许 achieved 条目 (由 playbook verify 保证), 此处再查声明状态
    pb = pkg.get("playbook")
    if isinstance(pb, dict):
        for r in pb.get("chain", []):
            if isinstance(r, dict) and r.get("status") != "achieved":
                reasons.append("经验剧本含非证实达成条目")
                break
    return {"ok": not reasons, "reason": "; ".join(reasons),
            "chains": chains, "invariants": inv.to_dict(), "records": {
                "contract": len((pkg.get("contract") or {}).get("chain", [])),
                "timeline": len((pkg.get("timeline") or {}).get("chain", [])),
                "playbook": len((pb or {}).get("chain", [])),
                "effort": len(((pkg.get("effort") or {}).get("chain", [])))},
            "content_hash": digest}


def restore_readonly(pkg: dict[str, Any]) -> dict[str, Any]:
    """人可读交接卡；`no_replay=True` 永远成立, 不触碰任何运行时状态。"""
    v = verify(pkg)
    c = pkg.get("contract") or {}
    comp = pkg.get("compilation") or {}
    dr = pkg.get("drift") or {}
    pb = pkg.get("playbook") or {}
    ef = pkg.get("effort") or {}
    criteria = [x.get("key", "") for x in (c.get("criteria") or [])]
    priors = [str(r.get("goal", "")) for r in (pb.get("chain") or [])]
    skipped: list[str] = []
    for r in (pb.get("chain") or []):
        skipped.extend(str(x) for x in (r.get("skipped_modes") or []))
    lines = ["目标: %s" % (pkg.get("goal") or "（未记录）"),
             "上次状态: %s" % (pkg.get("status") or "（未记录）"),
             "完成契约: %s" % (", ".join(criteria) or "（未设契约）"),
             "契约已由屏幕证据证实: %s" % bool(c.get("satisfied")),
             "契约编译线索: %s (置信度 %s)" % (comp.get("source", "无"),
                                        comp.get("confidence", "unknown")),
             "界面基线: %s / 状态 %s / suspect=%s" %
             (dr.get("baseline", {}).get("app", "") or "（无 app 信息）",
              dr.get("status", "unknown"), bool(dr.get("suspect"))),
             "可用只读先验: %s" % (", ".join(priors) or "无"),
             "经验链复核: %s" % v["chains"].get("playbook"),
             "跨账本不变量: %s (%d 项检查 / %d 通过)" %
             ("通过" if (v.get("invariants") or {}).get("ok") else "违反",
              (v.get("invariants") or {}).get("checks", 0),
              (v.get("invariants") or {}).get("passed", 0)),
             "观测新鲜度: %s" % (((pkg.get("freshness") or {})
                                .get("report") or {}).get("state", "未启用")),
             "能力对账: %s 次检查" % (((pkg.get("capability") or {})
                                  .get("stats") or {}).get("checks", 0)),
             "契约作用域: %s" % (((pkg.get("contract_scope") or {})
                               .get("status")) or "未绑定"),
             "结果卡签名: %d 条" % len(pkg.get("attestations") or []),
             "观测通道: %s" % (((pkg.get("perception_health") or {})
                             .get("status")) or "healthy"),
             "恢复后果对账: %s 轮 / %s 次无效恢复"
             % (((pkg.get("remedy") or {}).get("stats") or {})
                .get("notes", 0),
                ((pkg.get("remedy") or {}).get("stats") or {})
                .get("ineffective", 0)),
             "努力账本: %s" % ((ef.get("report") or {}).get("hint", "无记录")),
             "随包检查点: %d 个 / 采纳记录: %d 条" %
             (len(pkg.get("checkpoints") or []), len(pkg.get("adoptions") or []))]
    if skipped:
        lines.append("注意: 先验路径来自 %s（按设计跳过真实副作用）, "
                     "不保证本次真实执行结果" % "/".join(sorted(set(skipped))))
    if not v["ok"]:
        lines.append("⚠ 移交包复核未通过: %s —— 不要据此接续任何动作" % v["reason"])
    return {"ok": v["ok"], "reason": v["reason"], "chains": v["chains"],
            "invariants": v.get("invariants"),
            "no_replay": True,
            "note": "只交接'知道什么', 不交接'再做一遍'; 接续需重新取屏与"
                    "自己的证据链, 重放命令会产生二次真实副作用",
            "card": "\n".join(lines),
            "goal": pkg.get("goal", ""), "criteria": criteria,
            "prior_goals": priors,
            "content_hash": v["content_hash"]}


def _main(argv: list[str]) -> int:
    if len(argv) >= 3 and argv[1] == "--verify":
        try:
            with open(argv[2], "r", encoding="utf-8") as fh:
                pkg = json.load(fh)
        except (OSError, ValueError) as ex:
            sys.stdout.write("HANDOFF_READ_FAIL %s\n" % ex)
            return 2
        v = verify(pkg)
        sys.stdout.write(json.dumps(v, ensure_ascii=False, indent=2) + "\n")
        if len(argv) >= 4 and argv[3] == "--card":
            sys.stdout.write(restore_readonly(pkg)["card"] + "\n")
        return 0 if v["ok"] else 1
    sys.stdout.write("usage: python -m tuan_cli.tools.cua.handoff "
                     "--verify FILE [--card]\n")
    return 2


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv))
