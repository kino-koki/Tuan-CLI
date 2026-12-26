# -*- coding: utf-8 -*-
"""v83 回归: 恢复动作可执行性 + 结果卡决策签名。

锁死的真实缺口:
1. 结果卡给"下一步[command]"却从没用真实解析器验证过 ——
   "wait 后重试" parse_line 返回 None, "observe --force" 的 --force
   被 _SPEC["observe"] == [] 静默吞掉, 是假语义。
2. 时间线 outcome 事件写自由文本, handoff 的 outcomes 是另一份拷贝,
   I17 只重算 root_cause 摘要 —— 把某张卡 status 改掉、卡片与叙事
   脱节, 链内哈希与已有不变量都仍然自洽。
"""
from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tuan_cli.tools.cua import cross_ledger_invariants as cli
from tuan_cli.tools.cua import handoff
from tuan_cli.tools.cua.advice_executability import assess, audit_playbook
from tuan_cli.tools.cua.agent import CuaAgent
from tuan_cli.tools.cua.experience import _PLAYBOOK, playbook
from tuan_cli.tools.cua.outcome_attestation import attest, verify_package
from tuan_cli.tools.cua.perception import Frame
from tuan_cli.tools.cua.protocol import parse_line


def _agent(**kw):
    kw.setdefault("mode", "dry-run")
    kw.setdefault("pause_seconds", 0)
    return CuaAgent(**kw)


def _wire(a, texts=("就绪",)):
    a.perception.capture = lambda: Frame(b"F1", 10, 10)
    a.perception.ocr_provider = lambda f: [{"text": x} for x in texts]


def _multi():
    a = _agent()
    _wire(a)
    a.handle("往下滚")
    a.handle("再滚一下")
    a.handle("点确认")
    return a, a.handoff()


class T01_AdviceExecutability(unittest.TestCase):
    def test_handbook_audit_clean(self):
        r = audit_playbook(_PLAYBOOK)
        self.assertTrue(r["ok"], r["violations"])
        self.assertEqual(r["count"], 18)
        self.assertGreaterEqual(r["command_count"], 7)
        self.assertEqual(audit_playbook(_PLAYBOOK)["digest"], r["digest"])

    def test_old_fake_commands_recognized(self):
        self.assertEqual(
            assess({"kind": "command", "action": "wait 后重试"}).status,
            "unparseable")
        self.assertIsNone(parse_line("wait 后重试"))
        a = assess({"kind": "command", "action": "observe --force"})
        self.assertEqual(a.status, "silent_args_dropped")
        self.assertEqual(a.parsed_line, "observe")

    def test_fixed_actions_and_non_protocol(self):
        for action in ("wait 500", "observe"):
            self.assertEqual(assess({"kind": "command",
                                     "action": action}).status, "executable")
            self.assertIsNotNone(parse_line(action))
        for kind in ("config", "human", "resume"):
            v = assess({"kind": kind, "action": "自然语言指引"})
            self.assertEqual(v.status, "non_protocol")
            self.assertFalse(v.parseable)
            self.assertFalse(v.to_dict()["dishonest"])
        self.assertEqual(playbook("动作速率限制").action, "wait 500")
        self.assertEqual(playbook("stale_evidence").action, "observe")
        self.assertEqual(playbook("resume_mismatch").action, "observe")

    def test_result_card_carries_assessment(self):
        a, _ = _multi()
        o = a.history[-1].outcome
        ae = o.evidence["advice_executability"]
        nb = o.next_best.to_dict() if o.next_best else None
        self.assertEqual(ae["digest"], assess(nb).digest)
        self.assertIn("advice_executability", a.status()["experience"])

    def test_dishonest_advice_visible_warning(self):
        a = _agent()
        a.handle("往下滚")
        fake = a.history[-1].outcome
        fake.next_best = playbook("stale_evidence")
        fake.next_best.action = "wait 后重试"
        fake.evidence["advice_executability"] = assess(fake.next_best).to_dict()
        self.assertIn("[建议可执行性告警]",
                      a.experience.render_detail(a.history[-1], "base"))

    def test_i18_mutation_caught(self):
        a, pkg = _multi()
        q = copy.deepcopy(pkg)
        q["outcomes"][-1]["next_best"] = {"kind": "command",
                                          "action": "wait 后重试",
                                          "why": "", "safe": True,
                                          "source": "x"}
        self.assertIn("I18_command_advice_executable",
                      cli.check(q).violations)


class T02_Attestation(unittest.TestCase):
    def test_three_way_clean_and_recomputable(self):
        _, pkg = _multi()
        v = verify_package(pkg)
        self.assertTrue(v["ok"], v["mismatches"])
        self.assertEqual(v["checked"], 3)
        self.assertEqual(v["declared"], 3)
        self.assertEqual(v["events"], 3)
        self.assertEqual(len(set(v["digests"])), 3)
        self.assertEqual([attest(o).digest for o in pkg["outcomes"]],
                         v["digests"])

    def test_mutations_caught(self):
        _, pkg = _multi()

        def mutate(fn):
            q = copy.deepcopy(pkg)
            fn(q)
            return verify_package(q)

        def tamper_event(q):
            ev = [x for x in q["timeline"]["chain"]
                  if x["kind"] == "attestation"]
            ev[1]["contract"]["attestation"] = "deadbeef"

        cases = {
            "status": lambda q: q["outcomes"][1].__setitem__(
                "status", "BLOCKED_FAKE"),
            "confidence": lambda q: q["outcomes"][1].__setitem__(
                "confidence", "low"),
            "declaration": lambda q: q["attestations"][1].__setitem__(
                "digest", "deadbeef"),
            "event": tamper_event,
            "drop_card": lambda q: q["outcomes"].pop(),
            "reorder": lambda q: q["outcomes"].reverse(),
        }
        for name, fn in cases.items():
            self.assertFalse(mutate(fn)["ok"], name)

    def test_i19_and_handoff_exits(self):
        _, pkg = _multi()
        self.assertEqual(cli.check(pkg).checks, 21)
        self.assertIn("结果卡签名", handoff.restore_readonly(pkg)["card"])
        q = copy.deepcopy(pkg)
        q["attestations"][-1]["digest"] = "deadbeef"
        self.assertIn("I19_outcome_attestation_consistent",
                      cli.check(q).violations)
        self.assertFalse(handoff.verify(q)["ok"])


if __name__ == "__main__":
    unittest.main()
