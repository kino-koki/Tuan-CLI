"""v54 回归: 对话分支真接线 + 短期/长期记忆分层。

与 scripts/cua_v54_branch_memory_drill.py 同口径, 但拆成独立用例:
- 短期层不落盘 / TTL / 定容 / 脱敏 / promote 到真实长期库
- recall_context 短期优先且旧调用方 (working=None) 行为不变
- ConversationHistory 经 session_branch 注册为 kernel 服务、主链路可记录
- 边界 fork 生成真实 child jsonl + 谱系 + 证据, 越界/指纹漂移 fail-closed
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tuan_cli.core import session_branch as sb
from tuan_cli.memory.sessions import SessionStore
from tuan_cli.memory.store import MemoryStore
from tuan_cli.memory.working_memory import WorkingMemory


class _Kernel:
    def __init__(self): self.services = {}

    def get(self, name, default=None): return self.services.get(name, default)

    def provide(self, name, impl, owner=""): self.services[name] = impl


class _Agent:
    def __init__(self, kernel, session):
        self.kernel = kernel
        self.session = session
        self.config = None
        self.ctx = type("Ctx", (), {"mode": "chat", "workspace": ""})()
        self.model = type("M", (), {"name": "local"})()
        self.messages = []
        self.persona = None


class TestWorkingMemory(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="cua_v54_mem_")
        self.home = Path(self.tmp.name)
        self.store = MemoryStore(self.home, fts_enabled=True)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_short_never_persists_and_recall_labels(self):
        wm = WorkingMemory(capacity=4, ttl=60)
        wm.add("本轮先别改 utils 的签名", kind="feedback")
        before = self.store.get_stats()["tag_entries"]
        ctx = self.store.recall_context("utils 签名", limit=5, working=wm)
        self.assertIn("[短期]", ctx)
        self.assertEqual(self.store.get_stats()["tag_entries"], before)
        self.assertFalse((self.home / "memories" / "MEMORY.md").exists())

    def test_old_recall_signature_unchanged(self):
        wm = WorkingMemory()
        wm.add("一条短期记忆")
        # working=None 时与 v53 一致: 无长期记忆即返回 ""
        self.assertEqual(self.store.recall_context("无关任务", limit=5), "")

    def test_ttl_and_capacity_eviction(self):
        now = [1000.0]
        wm = WorkingMemory(capacity=2, ttl=60, clock=lambda: now[0])
        a = wm.add("旧条目")
        wm.add("第二条")
        wm.add("第三条")
        self.assertEqual(len(wm.list_entries()), 2)
        self.assertNotIn(a, [e["id"] for e in wm.list_entries()])
        now[0] += 61
        self.assertEqual(wm.list_entries(), [])
        self.assertGreaterEqual(wm.stats()["expired"], 1)
        self.assertEqual(wm.stats()["evicted"], 1)
        self.assertIs(wm.stats()["persistent"], False)

    def test_promote_to_long_and_dedup_is_honest(self):
        wm = WorkingMemory()
        eid = wm.add("构建产物在 dist/", kind="project")
        r = wm.promote(eid, self.store)
        self.assertTrue(r["ok"] and r["long_id"])
        self.assertNotIn(eid, [e["id"] for e in wm.list_entries()])
        self.assertEqual(len(self.store.search_by_kind("project", limit=10)), 1)
        eid2 = wm.add("构建产物在 dist/", kind="project")
        d = wm.promote(eid2, self.store)
        self.assertFalse(d["ok"])
        self.assertIn("去重", d["reason"])
        self.assertIn(eid2, [e["id"] for e in wm.list_entries()])

    def test_secret_redacted_in_short_layer(self):
        wm = WorkingMemory()
        eid = wm.add("api key = sk-THISWOULDBEASECRET123456")
        text = [e["text"] for e in wm.list_entries() if e["id"] == eid][0]
        self.assertNotIn("sk-THISWOULDBEASECRET", text)


class TestSessionBranch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="cua_v54_br_")
        self.store = SessionStore(Path(self.tmp.name))
        self.kernel = _Kernel()
        self.agent = _Agent(self.kernel, self.store)
        for i in range(1, 4):
            p = f"第{i}问: 任务{i}"
            msg = {"role": "user", "content": p}
            self.store.append("user", {"message": msg})
            self.agent.messages.append(msg)
            sb.record_prompt(self.agent, p)
            if i < 3:
                a = {"role": "assistant", "content": f"完成{i}"}
                self.store.append("assistant", {"message": a})
                self.agent.messages.append(a)

    def tearDown(self):
        self.tmp.cleanup()

    def test_history_registered_as_kernel_service(self):
        h = sb.ensure_history(self.kernel)
        self.assertIsNotNone(h)
        self.assertIs(self.kernel.get("conversation_history"), h)
        st = sb.boundary_status(self.agent)
        self.assertTrue(st["ok"])
        self.assertEqual(len(st["boundaries"]), 3)

    def test_rebuild_from_jsonl_after_restart(self):
        k2, a2 = _Kernel(), _Agent(_Kernel(), self.store)
        a2.kernel = k2
        r = sb.rebuild_from_session(a2)
        self.assertTrue(r["ok"])
        self.assertEqual(r["rebuilt"], 3)
        self.assertEqual(r["source"], "jsonl")

    def test_fork_creates_real_child_with_evidence(self):
        before = self.store.file.read_text(encoding="utf-8").splitlines()
        r = sb.fork_at_boundary(self.agent, 3)
        self.assertTrue(r["ok"], r)
        self.assertTrue(r["boundary_verified"] and r["original_unchanged"])
        self.assertEqual(before, self.store.file.read_text(encoding="utf-8").splitlines())
        child = self.store.file.parent / f"{r['branch_id']}.jsonl"
        self.assertTrue(child.exists())
        meta = SessionStore.read_meta(child)
        self.assertEqual(meta["kind"], "fork")
        self.assertEqual(meta["parent"], self.store.session_id)
        probe = SessionStore(Path(self.tmp.name))
        probe.dir = self.store.dir
        probe.file = child
        ev = sb.read_evidence(probe)
        self.assertTrue(ev["boundary_verified"])
        self.assertTrue(ev["instruction_state"])
        self.assertEqual(ev["boundary"], 3)
        self.assertLess(len(SessionStore.load_messages(child)), len(self.agent.messages))

    def test_out_of_range_and_drift_fail_closed(self):
        bad = sb.fork_at_boundary(self.agent, 99)
        self.assertFalse(bad["ok"])
        self.assertIn("越界", bad["reason"])
        # 篡改第 3 条 user 正文: 同一进程的边界指纹应拒绝, 且不留分支副作用
        lines = self.store.file.read_text(encoding="utf-8").splitlines()
        for i, line in enumerate(lines):
            rec = json.loads(line)
            if rec.get("type") == "user" and "第3问" in str(
                    rec.get("message", {}).get("content", "")):
                rec["message"]["content"] = "被篡改"
                lines[i] = json.dumps(rec, ensure_ascii=False)
        self.store.file.write_text("\n".join(lines) + "\n", encoding="utf-8")
        branches = sb.boundary_status(self.agent)["branches"]
        drift = sb.fork_at_boundary(self.agent, 3)
        self.assertFalse(drift["ok"])
        self.assertIn("指纹漂移", drift["reason"])
        self.assertEqual(sb.boundary_status(self.agent)["branches"], branches)

    def test_edit_does_not_change_original(self):
        r = sb.edit_at_boundary(self.agent, 2)
        self.assertTrue(r["ok"] and r["status"] == "edit")
        self.assertTrue(r["original_unchanged"])
        self.assertEqual(len(sb.boundary_status(self.agent)["boundaries"]), 3)


if __name__ == "__main__":
    unittest.main()
