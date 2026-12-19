# -*- coding: utf-8 -*-
"""协作空间回归门禁 —— 把「能用的产品」变成可复现的数字。

九组验收, 逐条对应《优化.docx》里方案 A/B/C/D/E 的验收标准:
  1 持久性(重启恢复 + CLI/Web 并发写不丢更新)
  2 真路由(定向/广播/死信/伪造前缀不影响路由)
  3 全量消息(12000 条零截断)
  4 真冲突(三方合并成功 / 合并失败进仲裁且两版保留)
  5 花名册(静默成员仍可指派, 不靠消息去重)
  6 工牌授权(越权带规则号 / 独立预算 / human @ 与打断)
  7 触发器(幂等 / 触发原因与规则版本 / 高风险待确认)
  8 共创(3 条意见 / 未选部分零改动 / 一键回滚)
  9 全链路 trace(指派→执行→验收 一条 trace_id)
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
from typing import Any

from .schema import SpaceDB
from .protocol import Message, SpaceProtocol
from .identity import AgentCard
from . import Space


def new_space(session: str = "bench", shared: str | None = None) -> Space:
    td = tempfile.mkdtemp(prefix="space-bench-")
    return Space(name=session, db_path=shared or os.path.join(td, "space.db"))


def _check(name: str, items: list[tuple[str, bool]]) -> dict[str, Any]:
    passed = sum(1 for _, ok in items if ok)
    return {"suite": name, "passed": passed, "failed": len(items) - passed,
            "total": len(items),
            "failed_items": [n for n, ok in items if not ok]}


def suite_persistence() -> dict[str, Any]:
    td = tempfile.mkdtemp(prefix="space-restart-")
    path = os.path.join(td, "space.db")
    s = Space("restart", path)
    s.add_member("planner", "Planner", "agent")
    s.proto.write("plan", "v1", "planner")
    s.proto.send(Message(msg_type="result", sender="planner", recipient="*", value="hi"))
    before = s.doctor()["storage"]["tables"]
    s2 = Space("restart", path)           # 模拟进程重启: 新实例/新连接读同一文件
    kb = s2.proto.read("plan")
    items = [
        ("重启后黑板恢复", bool(kb) and kb["value"] == "v1"),
        ("重启后花名册恢复", {"planner", "coordinator"}.issubset(
            {m["id"] for m in s2.proto.roster()})),
        ("重启后消息恢复", len(s2.proto.messages()) == 1),
        ("重启后六表齐备", {"space", "member", "agent", "artifact", "task", "thread"}.issubset(
            {r["name"] for r in s2.db.all("SELECT name FROM sqlite_master WHERE type='table'")})),
    ]
    # CLI 与 Web 两个进程/连接同时写不同 key
    a, b = Space("concurrent", path), Space("concurrent", path)
    errs: list[str] = []
    def writer(sp: Space, tag: str) -> None:
        try:
            for i in range(30):
                sp.proto.write("%s-%d" % (tag, i), str(i), tag)
        except Exception as exc:
            errs.append(str(exc))
    t1 = threading.Thread(target=writer, args=(a, "cli"))
    t2 = threading.Thread(target=writer, args=(b, "web"))
    t1.start(); t2.start(); t1.join(); t2.join()
    got = len(Space("concurrent", path).proto.kb_all())
    # 并发写入新的 concurrent 空间(60 条), 与重启空间的 plan 互不串扰
    items.append(("CLI/Web 并发写不丢更新", got == 60 and not errs))
    items.append(("WAL 已启用", Space("concurrent", path).doctor()["storage"]["wal"] == "wal"))
    return _check("persistence_A", items)


def suite_routing() -> dict[str, Any]:
    s = new_space("routing")
    for m, r in [("planner", "agent"), ("worker-a", "agent"), ("worker-b", "agent"), ("boss", "human")]:
        s.add_member(m, m, r)
    s.proto.send(Message(msg_type="request", sender="planner", recipient="worker-a", value="do A"))
    s.proto.send(Message(msg_type="status", sender="planner", recipient="role:agent", value="all"))
    s.proto.send(Message(msg_type="status", sender="planner", recipient="*", value="broadcast"))
    # 伪造字符串前缀: 不得改变路由
    s.proto.send(Message(msg_type="result", sender="worker-a", recipient="worker-b",
                         value="[→planner] 这是内容不是路由"))
    inbox_a = s.proto.inbox("worker-a")
    inbox_b = s.proto.inbox("worker-b")
    dl = s.proto.send(Message(msg_type="request", sender="planner",
                              recipient="ghost", value="nobody"))
    items = [
        ("定向消息只到指定接收者", any(m["recipient"] == "worker-a" for m in inbox_a)
         and not any(m["recipient"] == "worker-a" for m in inbox_b)),
        ("role: 路由生效", any(m["recipient"] == "role:agent" for m in inbox_a)),
        ("广播进入所有收件箱", any(m["recipient"] == "*" for m in inbox_a)
         and any(m["recipient"] == "*" for m in inbox_b)),
        ("value 里的 [→x] 前缀不影响路由",
         any("[→planner]" in m["value"] and m["recipient"] == "worker-b" for m in inbox_b)),
        ("未匹配接收者进死信", not dl["ok"] and dl["reason"] == "unmatched_recipient"
         and len(s.proto.dead_letters()) == 1),
        ("收件人来自花名册", len(s.proto.resolve_recipients("worker-a")) == 1),
    ]
    return _check("true_routing_E", items)


def suite_full_history() -> dict[str, Any]:
    td = tempfile.mkdtemp(prefix="space-hist-")
    s = Space("hist", os.path.join(td, "h.db"))
    s.add_member("w", "w")
    for i in range(12000):
        s.proto.send(Message(msg_type="progress", sender="w", recipient="*",
                             value="p%d" % i))
    n = len(s.proto.messages())
    items = [("12000 条零截断", n == 12000),
             ("无 5000 截断", n > 5000),
             ("全量可追溯", len(s.db.all("SELECT * FROM message WHERE space_id=?", (s.sid,))) == 12000)]
    return _check("full_history_E", items)


def suite_conflict() -> dict[str, Any]:
    s = new_space("conflict")
    base = "line1\nline2\nline3\nline4\nline5\n"
    a = "line1\nA2\nline3\nline4\nline5\n"          # 改第 2 行
    b = "line1\nline2\nline3\nline4\nB5\n"          # 改第 5 行 -> 可合并
    r1 = s.conflicts.detect("doc.md", base, a, b, "worker-a", "worker-b")
    merged = s.proto.read("doc.md")
    ok_merged = (r1["state"] == "merged" and merged
                 and "A2" in merged["value"] and "B5" in merged["value"])
    c = "line1\nC2\nline3\nline4\nline5\n"          # 同改第 2 行 -> 冲突
    r2 = s.conflicts.detect("doc.md", base, a, c, "worker-a", "worker-c")
    q = s.conflicts.queue()
    cf = s.db.one("SELECT * FROM conflict WHERE id=?", (r2["conflict_id"],))
    rr = s.conflicts.resolve(r2["conflict_id"], merged_text="line1\nMERGED2\nline3\nline4\nB5\n",
                             decided_by="human")
    items = [
        ("三方合并成功且双方修改都保留", ok_merged),
        ("同区冲突升级为仲裁队列", r2["state"] == "arbitration" and len(q) == 1),
        ("两版原始内容全保留", cf and cf["value_a"] == a and cf["value_b"] == c),
        ("合并失败带冲突标记", "<<<<<<<" in r2["merged"]),
        ("人裁决后写回黑板", rr["ok"] and "MERGED2" in s.proto.read("doc.md")["value"]),
        ("裁决不删除历史版本", len(s.conflicts.conflicts()) == 2),
    ]
    return _check("real_conflict_E", items)


def suite_roster() -> dict[str, Any]:
    s = new_space("roster")
    s.add_member("silent", "从未发过言", "agent")
    a = s.assign("T1", "静默成员的任务", "silent")
    s.proto.send(Message(msg_type="result", sender="someone", recipient="*", value="hi"))
    roster = s.proto.roster()
    items = [
        ("静默成员在花名册", any(m["id"] == "silent" for m in roster)),
        ("静默成员可被指派", a["ok"]),
        ("成员不靠消息去重", "silent" in [m["id"] for m in roster]
         and "someone" not in [m["id"] for m in roster]),
        ("不在花名册的指派被拒", not s.assign("T2", "x", "ghost")["ok"]),
    ]
    return _check("real_roster_A", items)


def suite_identity() -> dict[str, Any]:
    s = new_space("identity")
    s.add_member("w1", "w1", "agent")
    s.add_member("boss", "老板", "human")
    card = AgentCard(identity="代码工", role="worker",
                     capabilities=("read_file", "edit"), data_scope=("src/",),
                     budget={"tokens": 1000, "tools": 3}, approval_policy="auto",
                     provider="anthropic")
    s.enroll("w1", card)
    s.identity.grant("w1", "w1", "anthropic", ["read_file", "edit"], ["src/"])
    r1 = s.identity.authorize("w1", "w1", "anthropic", "shell", "src/a.py")
    r2 = s.identity.authorize("w1", "w1", "anthropic", "edit", "/etc/passwd")
    r3 = s.identity.authorize("w1", "w1", "anthropic", "edit", "src/a.py")
    r4 = s.identity.authorize("w1", "w1", "anthropic", "edit", "src/a.py")
    r5 = s.identity.authorize("w1", "w1", "anthropic", "edit", "src/a.py")
    r6 = s.identity.authorize("w1", "w1", "anthropic", "edit", "src/a.py")
    v = s.identity.budget_view("w1")
    men = s.identity.mention("w1", "boss", "请验收", trace_id="tr-x")
    itr = s.identity.interrupt("boss", "w1", "先停一下", trace_id="tr-x")
    inbox = s.proto.inbox("boss")
    items = [
        ("越权工具被拒并给规则号", r1["rule"] == "AGT-004"),
        ("数据域越界被拒", r2["rule"] == "AGT-005"),
        ("合法调用通过", r3["ok"]),
        ("预算超额被拒", r6["rule"] == "AGT-006"),
        ("每 Agent 独立预算视图", v["used"].get("tools") == 3 and v["limits"]["tools"] == 3),
        ("human 可被 @", men["ok"] and any(m["msg_type"] == "mention" for m in inbox)),
        ("human 可打断(urgent)", itr["ok"] and any(
            m["msg_type"] == "interrupt" and m["priority"] == "urgent"
            for m in s.proto.inbox("w1"))),
        ("消息带 agent_id+policy_version", any(m["policy_version"] for m in s.proto.messages())),
    ]
    return _check("agent_identity_B", items)


def suite_triggers() -> dict[str, Any]:
    s = new_space("triggers")
    reg = s.triggers.register("T-approval", "approval",
        {"when": {"contains": "新审批"}, "then": {"command": "git status"},
         "with": {}, "limits": {"require_approval": False}})
    r1 = s.triggers.fire("T-approval", "approval", "evt-1", "新审批: PR #42")
    r2 = s.triggers.fire("T-approval", "approval", "evt-1", "新审批: PR #42")
    s.triggers.register("T-risk", "file_watch",
        {"when": {"any": ["lockfile", "package"]},
         "then": {"command": "npm install --save-dev vitest"}, "with": {}, "limits": {}})
    r3 = s.triggers.fire("T-risk", "file_watch", "evt-2", "package.json changed")
    recs = s.triggers.records()
    conf = s.triggers.confirm(r3["fire_id"])
    items = [
        ("规则注册成功", reg),
        ("重复投递只跑一次", r2["duplicate"] and len([x for x in recs if x["idem_key"] == "approval:evt-1"]) == 1),
        ("记录含触发原因", all(x["reason"] for x in recs)),
        ("记录含规则版本", all(x["rule_version"] for x in recs)),
        ("高风险产出待确认项", r3["state"] == "waiting_human" and r3["plan"]["pending_confirm"]),
        ("触发≠决定: 确认后才 approved", conf["ok"] and conf["state"] == "approved"),
        ("后果判定复用效应层", r3["plan"]["effect_layer"] == "tuan_cli.effects.parse"),
    ]
    return _check("event_triggers_C", items)


def suite_cocreate() -> dict[str, Any]:
    s = new_space("cocreate")
    base = "# 标题\n第一段保留\n第二段保留\n第三段保留\n结尾保留\n"
    s.cocreate.put_artifact("A1", "doc.md", base)
    untouched_before = base.splitlines(True)
    for region, note in [("2", "第一段改了\n"), ("4", "第三段改了\n"),
                         ("5", "结尾改了\n")]:
        s.cocreate.annotate("A1", region, note, "human", "line")
    p = s.cocreate.build_patch("A1")
    proposed = p["proposed"].splitlines(True)
    # 意见落在 2/4/5 行; 第 1、3 行(索引 0、2)必须逐字不变
    untouched_ok = (proposed[0] == untouched_before[0]
                    and proposed[2] == untouched_before[2])
    conf = s.cocreate.confirm(p["patch_id"])
    cur = s.db.one("SELECT content FROM artifact WHERE space_id=? ORDER BY version DESC LIMIT 1",
                   (s.sid,))
    rb = s.cocreate.rollback("doc.md")
    back = s.db.one("SELECT content FROM artifact WHERE space_id=? ORDER BY version DESC LIMIT 1",
                    (s.sid,))
    off = s.cocreate.annotate("A1", "2", "x", region_type="cell")
    items = [
        ("3 条意见一次提交", p["annotations"] == 3 and p["ok"]),
        ("生成 patch 与预览 diff", "@@" in p["diff"] and "+" in p["diff"]),
        ("未选部分零改动", untouched_ok),
        ("人确认后原地落地", conf["ok"] and "第一段改了" in (cur or {})["content"]),
        ("版本可追溯", len(s.cocreate.versions("doc.md")) >= 3),
        ("一键回滚可用", rb["ok"] and "第一段保留" in (back or {})["content"]),
        ("Office 区域如实报未实现", not off["ok"] and off.get("unsupported") == "cell"),
    ]
    return _check("human_cocreate_D", items)


def suite_trace() -> dict[str, Any]:
    s = new_space("trace")
    s.add_member("w", "w", "agent")
    s.add_member("human", "验收人", "human")
    s.enroll("w", AgentCard(identity="w", role="worker",
                            capabilities=("edit",), data_scope=("src/",),
                            approval_policy="auto"))
    s.identity.grant("w", "w", "*", ["edit"], ["src/"])
    a = s.assign("T1", "重构权限裁决层", "w")
    e = s.execute("T1", command="cat README.md", tool="edit", target="src/a.py")
    ac = s.accept("T1", "human", True, "验收通过")
    tr = s.trace(a["trace_id"])
    kinds = [m["msg_type"] for m in tr["messages"]]
    items = [
        ("指派成功带 trace_id", a["ok"] and bool(a["trace_id"])),
        ("执行过工牌授权", e["ok"] and e["policy_version"]),
        ("人验收落地", ac["ok"] and ac["state"] == "accepted"),
        ("一条 trace 串起消息", len(tr["messages"]) >= 3
         and "request" in kinds and "status" in kinds and "feedback" in kinds),
        ("审计事件含 trace_id", len(tr["audit"]) >= 2),
        ("ECS 后果判定已接入", e.get("ecs") is not None),
    ]
    return _check("full_trace_A", items)


def run_all() -> dict[str, Any]:
    suites = [suite_persistence(), suite_routing(), suite_full_history(),
              suite_conflict(), suite_roster(), suite_identity(), suite_triggers(),
              suite_cocreate(), suite_trace()]
    return {"policy": "space-p0-1", "suites": suites,
            "passed": sum(x["passed"] for x in suites),
            "failed": sum(x["failed"] for x in suites),
            "total": sum(x["total"] for x in suites),
            "reproducible": True}


if __name__ == "__main__":
    print(json.dumps(run_all(), ensure_ascii=False, indent=2))
