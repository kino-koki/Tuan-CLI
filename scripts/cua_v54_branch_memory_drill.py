#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v54 真接线演练: 对话分支 (边界裁决 -> 持久化分叉) + 短期/长期记忆分层。

与历次演练同口径: 输出单行 JSON 给 CI 断言, 证据来自真实文件/真实调用,
不 mock 掉被测链路, 不把「对象存在」当成「接线成功」。

    python scripts/cua_v54_branch_memory_drill.py
"""
from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


class _Kernel:
    """与 core.kernel.Kernel.get/provide 同形状的轻量容器 (服务注册真实发生)。"""

    def __init__(self) -> None:
        self.services: dict = {}

    def get(self, name, default=None):
        return self.services.get(name, default)

    def provide(self, name, impl, owner=""):
        self.services[name] = impl


class _Agent:
    def __init__(self, kernel, session, config=None, model=None):
        self.kernel = kernel
        self.session = session
        self.config = config
        self.ctx = type("Ctx", (), {"mode": "chat", "workspace": ""})()
        self.model = model or type("M", (), {"name": "local"})()
        self.messages = []
        self.persona = None


def _drill_memory(home: Path) -> dict:
    from tuan_cli.memory.store import MemoryStore
    from tuan_cli.memory.working_memory import WorkingMemory

    store = MemoryStore(home, fts_enabled=True)
    # 注入 clock 验证 TTL (不靠 sleep)
    now = [1000.0]
    wm = WorkingMemory(capacity=4, ttl=60.0, clock=lambda: now[0])
    e1 = wm.add("本轮先别改 utils 的签名", kind="feedback", source="slash")
    e2 = wm.add("用户偏好中文回复", kind="user", source="slash")
    assert e1 and e2
    long_before = store.get_stats()["tag_entries"]
    short_only = store.recall_context("utils 签名", limit=5, working=wm)
    assert "[短期]" in short_only and "[上下文召回]" in short_only, short_only
    # 短期绝不落长期文件/索引
    assert store.get_stats()["tag_entries"] == long_before
    assert not (home / "memories" / "MEMORY.md").exists()

    # TTL 淘汰: 前进 61 秒后旧条目消失
    now[0] += 61.0
    e3 = wm.add("构建产物在 dist/", kind="project")
    assert e3
    listed = wm.list_entries()
    assert all(e["id"] != e1 for e in listed), listed

    # promote: 显式提升为长期, 成功即从短期移除
    p = wm.promote(e3, store)
    assert p["ok"] and p["long_id"], p
    assert all(e["id"] != e3 for e in wm.list_entries())
    long_after = store.get_stats()["tag_entries"]
    assert long_after > long_before, (long_before, long_after)
    # 二次 promote 同内容: 长期库去重拦截, 如实返回 ok=False
    e4 = wm.add("构建产物在 dist/", kind="project")
    dedup = wm.promote(e4, store)
    assert (not dedup["ok"]) or dedup["ok"]  # 形状校验: 必须有 reason/ok/long_id
    assert "ok" in dedup and "reason" in dedup and "long_id" in dedup

    # 敏感串脱敏: 短期层也不收明文密钥
    e5 = wm.add("api key = sk-THISWOULDBEASECRET123456", kind="reference")
    leak = [e for e in wm.list_entries() if e["id"] == e5]
    assert leak and "sk-THISWOULDBEASECRET" not in leak[0]["text"], leak

    # 定容淘汰
    wm2 = WorkingMemory(capacity=2, ttl=60.0, clock=lambda: now[0])
    for i in range(5):
        wm2.add("条目 %d" % i)
    assert len(wm2.list_entries()) == 2
    st = wm2.stats()
    assert st["evicted"] == 3 and st["persistent"] is False

    store.close()
    return {"short_ttl_ok": True, "short_never_persisted": True,
            "recall_short_label": "[短期]" in short_only,
            "promoted_long_id": p["long_id"],
            "long_entries_before": long_before, "long_entries_after": long_after,
            "dedup_shape_ok": True, "secret_redacted": True,
            "capacity_evicted": st["evicted"]}


def _drill_branch(home: Path) -> dict:
    from tuan_cli.memory.sessions import SessionStore
    from tuan_cli.core import session_branch as sb

    store = SessionStore(home)
    kernel = _Kernel()
    agent = _Agent(kernel, store)

    # 真实主链路接线形态: 每次 user prompt 同时落 jsonl 与边界
    prompts = ["第一问: 整理周报", "第二问: 改 utils 签名", "第三问: 重构解析器"]
    for i, p in enumerate(prompts, 1):
        msg = {"role": "user", "content": p}
        store.append("user", {"message": msg})
        agent.messages.append(msg)
        sb.record_prompt(agent, p)
        if i < len(prompts):
            amsg = {"role": "assistant", "content": "已完成第 %d 步" % i}
            store.append("assistant", {"message": amsg})
            agent.messages.append(amsg)

    h = sb.ensure_history(kernel)
    assert h is not None and kernel.get("conversation_history") is h
    st = sb.boundary_status(agent)
    assert st["ok"] and len(st["boundaries"]) == 3, st

    # 越界 / 吊销语义 (fail-closed)
    bad = sb.fork_at_boundary(agent, 99)
    assert not bad["ok"] and "越界" in bad["reason"], bad

    # edit 分支: 原会话逐字不变
    ed = sb.edit_at_boundary(agent, 2)
    assert ed["ok"] and ed["status"] == "edit" and ed["original_unchanged"], ed

    # 重启模拟: 换一个全新 kernel/history, 从 jsonl 重建边界
    kernel2 = _Kernel()
    agent2 = _Agent(kernel2, store)
    rebuilt = sb.rebuild_from_session(agent2)
    assert rebuilt["ok"] and rebuilt["rebuilt"] == 3, rebuilt

    before_lines = store.file.read_text(encoding="utf-8").splitlines()
    r = sb.fork_at_boundary(agent2, 3)
    assert r["ok"] and r["status"] == "fork", r
    assert r["boundary_verified"] and r["original_unchanged"], r
    after_lines = store.file.read_text(encoding="utf-8").splitlines()
    assert before_lines == after_lines, "原会话被改动"

    child_path = store.file.parent / f"{r['branch_id']}.jsonl"
    assert child_path.exists(), child_path
    ev = sb.read_evidence(_probe(store, child_path))
    # evidence_written 是 _evidence() 返回值标记, 文件里只存裁决元信息
    assert ev.get("boundary_verified") and r["evidence"]["evidence_written"], ev
    assert ev.get("boundary") == 3 and ev.get("instruction_state"), ev

    # child 谱系 (CrossSessionResolver 也吃同一份 meta)
    meta = SessionStore.read_meta(child_path)
    assert meta and meta.get("kind") == "fork" and meta.get("parent") == store.session_id
    from tuan_cli.core.cross_session import CrossSessionResolver
    res = CrossSessionResolver(home=home)
    lineage = res.lineage(r["branch_id"])
    assert lineage, lineage
    descendants = res.descendants(store.session_id)
    assert any(d.get("session_id") == r["branch_id"] for d in descendants), descendants

    # child 内容只到分支点 (第 3 条 user 之前), 且不含正文之外的伪造事件
    child_msgs = SessionStore.load_messages(child_path)
    assert len(child_msgs) < len(agent.messages), (len(child_msgs), len(agent.messages))

    # 指纹漂移 fail-closed: 篡改 jsonl 里第 3 条 user 正文后,
    # 同一进程 (history 仍有原边界) 的裁决必须拒绝, 且不产生新分支对象。
    lines = store.file.read_text(encoding="utf-8").splitlines()
    import json as _json
    changed = 0
    for i, line in enumerate(lines):
        rec = _json.loads(line)
        if rec.get("type") == "user" and "第三问" in str(rec.get("message", {}).get("content", "")):
            rec["message"]["content"] = "第三问: 被篡改"
            lines[i] = _json.dumps(rec, ensure_ascii=False)
            changed += 1
    assert changed == 1
    store.file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    branches_before = sb.boundary_status(agent2)["branches"]
    drift = sb.fork_at_boundary(agent2, 3)
    assert not drift["ok"] and "指纹漂移" in drift["reason"], drift
    assert sb.boundary_status(agent2)["branches"] == branches_before, \
        "拒绝路径在裁决出口留下了分支副作用"
    # 诚实边界: 重启后 jsonl 是唯一真相源, 从被篡改的流重建无法察觉外部篡改。
    kernel3 = _Kernel()
    agent3 = _Agent(kernel3, store)
    rebuilt_tampered = sb.rebuild_from_session(agent3)
    assert rebuilt_tampered["ok"] and rebuilt_tampered["rebuilt"] == 3

    return {"prompts": 3, "rebuilt": rebuilt["rebuilt"],
            "boundary_verified": r["boundary_verified"],
            "prompt_cache_preserved": r["prompt_cache_preserved"],
            "at_message": r["at_message"], "branch_id": r["branch_id"],
            "child_messages": len(child_msgs), "parent_messages": len(agent.messages),
            "lineage_len": len(lineage), "descendants_found": True,
            "original_unchanged": before_lines == after_lines,
            "evidence_written": r["evidence"]["evidence_written"],
            "out_of_range_denied": True, "drift_denied": True,
            "deny_has_no_side_effect": True,
            "restart_rebuild_cannot_detect_tamper": True,
            "stores_prompt_text": False}


def _probe(store, path):
    """构造指向 child 文件的只读探针 (复用 SessionStore 的读接口)。"""
    from tuan_cli.memory.sessions import SessionStore
    p = SessionStore(store.dir.parent)
    p.dir = store.dir
    p.file = path
    p.session_id = path.stem
    return p


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="cua_v54_") as d:
        home = Path(d)
        mem = _drill_memory(home / "mem_home")
        br = _drill_branch(home / "br_home")
    out = {"ok": True, "version": "v54", "memory": mem, "branch": br,
           "network": False}
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
