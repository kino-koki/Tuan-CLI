# -*- coding: utf-8 -*-
"""v81 回归: 跨账本语义不变量 + 续跑一致性契约。

锁死的真实缺口:
1. 每条证据链都能链内自证哈希正确, 却没有一层检查**链与链之间
   互相矛盾** —— 局部一致、全局撒谎。
2. 检查点落点后环境变了 (换契约 / 换 epoch / 时间线被改写 / 基线
   重置), resume 仍照旧 hint 盲目继续, 拿过期上下文当现状。
"""
from __future__ import annotations

import copy
import json
import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tuan_cli.tools.cua import cross_ledger_invariants as cli
from tuan_cli.tools.cua import handoff
from tuan_cli.tools.cua.agent import CuaAgent
from tuan_cli.tools.cua.perception import Frame
from tuan_cli.tools.cua.planner_providers import ScriptedPlanner
from tuan_cli.tools.cua.resume_integrity import ResumeIntegrity
from tuan_cli.tools.cua.task_contract import Criterion


def _agent(**kw):
    kw.setdefault("mode", "dry-run")
    kw.setdefault("pause_seconds", 0)
    return CuaAgent(**kw)


def _rich():
    a = _agent()
    a.perception.capture = lambda: Frame(b"F1", 10, 10)
    a.perception.ax_provider = lambda: [{"name": n} for n in ("完成", "导出成功")]
    a.perception.ocr_provider = lambda f: [{"text": "导出成功"}]
    a.enable_fusion()
    a.planner = ScriptedPlanner(["observe\n", "click 10 10\n", "done\n"])
    a.handle('导出报表，直到显示"导出成功"', auto_contract=True)
    a.override("改成点取消")
    return a, a.handoff()


def _mk():
    a = _agent()
    a.perception.capture = lambda: Frame(b"F1", 10, 10, app="AppA")
    a.perception.ocr_provider = lambda f: [{"text": "就绪"}]
    return a


class T01_Invariants(unittest.TestCase):
    def test_clean_package_and_offline_digest(self):
        _, pkg = _rich()
        inv = cli.check(pkg)
        self.assertTrue(inv.ok)
        self.assertEqual(inv.checks, 14)
        self.assertTrue(inv.digest)
        self.assertEqual(cli.check(json.loads(json.dumps(
            pkg, ensure_ascii=False))).digest, inv.digest)
        self.assertTrue(handoff.verify(pkg)["invariants"]["ok"])
        self.assertEqual(_agent().status()["experience"]["invariants"]["count"],
                         14)

    def test_semantic_mutations_caught_by_id(self):
        _, pkg = _rich()

        def mutate(fn):
            q = copy.deepcopy(pkg)
            fn(q)
            return cli.check(q)

        def suspect(q):
            for x in q["contract"]["chain"]:
                if x.get("transitions"):
                    x["suspect"] = True
                    x["transitions"]["ocr_contains:导出成功"] = "confirmed"
                    break

        def stale(q):
            for x in q["contract"]["chain"]:
                if x.get("transitions"):
                    x["evidence_stale"] = True
                    x["transitions"]["ocr_contains:导出成功"] = "confirmed"
                    break

        def conflict(q):
            for x in q["contract"]["chain"]:
                if x.get("transitions"):
                    x["fusion"] = {"ocr_contains:导出成功": {
                        "verdict": "conflict", "allow_confirm": False}}
                    x["transitions"]["ocr_contains:导出成功"] = "confirmed"
                    break

        def no_productive(q):
            q["contract"]["satisfied"] = True
            q["effort"]["chain"] = [dict(x, outcome="unproductive")
                                    for x in q["effort"]["chain"]]

        def drop_fp(q):
            for x in q["checkpoints"]:
                x.pop("env_fingerprint", None)

        def forge_head(q):
            for x in q["checkpoints"]:
                x["env_fingerprint"]["timeline_head"] = "deadbeef"

        def wash(q):
            q["drift"]["last"] = {"status": "context_switch",
                                  "baseline": {"app": "AppA"},
                                  "current": {"app": "AppA"}}

        for fn, iid in ((suspect, "I03_suspect_blocks_confirmation"),
                        (stale, "I04_stale_blocks_confirmation"),
                        (conflict, "I05_fusion_conflict_blocks_confirmation"),
                        (no_productive, "I02_satisfied_requires_productive"),
                        (drop_fp, "I13_checkpoint_has_fingerprint"),
                        (forge_head, "I14_checkpoint_timeline_prefix"),
                        (wash, "I10_drift_baseline_not_washed")):
            r = mutate(fn)
            self.assertFalse(r.ok, iid)
            self.assertIn(iid, r.violations, iid)

    def test_warn_level_mutations_and_handoff_exit(self):
        _, pkg = _rich()
        q = copy.deepcopy(pkg)
        q["freshness"] = {"report": {"state": "stale"}, "verdicts": []}
        q["contract"]["satisfied"] = True
        r = cli.check(q)
        self.assertIn("I11_stale_state_agreement", r.warnings)
        q2 = copy.deepcopy(pkg)
        q2["contract"]["chain"].append(dict(q2["contract"]["chain"][-1]))
        r2 = cli.check(q2)
        self.assertIn("I09_effort_covers_contract", r2.warnings)
        q3 = copy.deepcopy(pkg)
        for x in q3["contract"]["chain"]:
            if x.get("transitions"):
                x["suspect"] = True
                break
        hv = handoff.verify(q3)
        self.assertFalse(hv["ok"])
        self.assertFalse(hv["invariants"]["ok"])
        self.assertIn("跨账本不变量", handoff.restore_readonly(pkg)["card"])


class T02_ResumeIntegrity(unittest.TestCase):
    @staticmethod
    def _fields(r):
        return [(x["field"], x["severity"])
                for x in r["integrity"]["mismatches"]]

    def test_normal_resume_consistent(self):
        a = _mk()
        a.handle("往下滚")
        a.override("改成点取消")
        r = a.resume()
        self.assertTrue(r["ok"])
        self.assertTrue(r["resume_consistent"])
        self.assertIn(("epoch", "warn"), self._fields(r))
        self.assertIsNone(r["next_best"])
        self.assertTrue(r["integrity"]["digest"])
        self.assertTrue(r["integrity"]["new_events"])
        self.assertTrue(a.experience.checkpoints[-1].env_fingerprint["digest"])
        self.assertTrue(any(x["status"] == "advisory"
                            for x in a.experience.timeline.chain
                            if x["kind"] == "resume"))

    def test_contract_changed_is_critical(self):
        a = _mk()
        a.handle("往下滚")
        a.override("改成点取消")
        a.set_contract([Criterion("ocr_contains", "导出成功")])
        r = a.resume()
        self.assertFalse(r["resume_consistent"])
        self.assertIn(("contract_fingerprint", "critical"), self._fields(r))
        self.assertEqual(r["next_best"]["source"], "resume_integrity")
        self.assertIn("observe --force", r["next_best"]["action"])
        self.assertTrue(any(x["status"] == "resume_mismatch"
                            for x in a.experience.timeline.chain
                            if x["kind"] == "resume"))

    def test_goal_changed_and_prefix_rewritten(self):
        a = _mk()
        a.handle("往下滚")
        snap = ResumeIntegrity.snapshot(a.experience)
        snap["goal"] = "另一个目标"
        rep = ResumeIntegrity().check(snap, a.experience)
        self.assertFalse(rep.ok)
        self.assertTrue(any(x.field == "goal" for x in rep.mismatches))
        b = _mk()
        b.handle("往下滚")
        b.override("改成点取消")
        head = b.experience.checkpoints[-1].env_fingerprint["timeline_head"]
        idx = [i for i, x in enumerate(b.experience.timeline.chain)
               if x["hash"] == head]
        if idx:
            b.experience.timeline.chain[idx[0]]["hash"] = "deadbeef"
        r = b.resume()
        self.assertFalse(r["resume_consistent"])
        self.assertIn(("timeline_rewritten", "critical"), self._fields(r))

    def test_baseline_reset_warns_and_legacy_refused(self):
        a = _mk()
        a.handle("往下滚")
        a.override("改成点取消")
        a.perception.capture = lambda: Frame(b"F2", 10, 10, app="AppA")
        a.confirm_viewport()
        r = a.resume()
        self.assertTrue(r["resume_consistent"])
        self.assertIn("drift_baseline", r["integrity"]["warnings"])
        b = _mk()
        b.handle("往下滚")
        b.override("改成点取消")
        b.experience.checkpoints[-1].env_fingerprint = {}
        r2 = b.resume()
        self.assertFalse(r2["resume_consistent"])
        self.assertIn("旧检查点", r2["advisory"])

    def test_status_export_and_recovery_playbook(self):
        a = _mk()
        self.assertIn("resume_integrity", a.status()["experience"])
        self.assertIn("invariants", a.status()["experience"])
        from tuan_cli.tools.cua.experience import playbook
        self.assertEqual(playbook("resume_mismatch").source,
                         "resume_integrity")


if __name__ == "__main__":
    unittest.main()
