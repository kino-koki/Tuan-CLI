# -*- coding: utf-8 -*-
"""全后端回归门禁 —— 把「所有后端」变成可复现的数字。

九组, 逐条对应上一轮承认的缺口与优化.docx 的后端级条目:
  1 workflow_all_handlers   8 类 handler 全真实 + 贯通工作流(code+database+kb+plugin+llm)
  2 execution_chain         四档 healthcheck 如实 / best() 降级记录 / 不锁主进程
  3 landlock_ctypes         syscall 444 ABI 探测 + preexec 子进程作用域
  4 cow_and_evidence        真实文件树差分 + 三源证据产出 observed
  5 audit_failclosed        DENY/ISOLATE 阻断 / ALLOW 放行 / 拒绝 YOLO / 修复命令
  6 provider_matrix         代码生成 63 家 + 契约 0 error + 不虚报原生适配器
  7 crypto_gate             缺依赖拒绝 / 显式开关+理由 / doctor 非零退出
  8 api_unified             端点真实模块产出 / 404 / 零伪造响应
  9 space_orchestration     DAG 校验/断点恢复/子树回滚/跨进程锁/headless/KeyRing
"""
from __future__ import annotations

import json
import os
import tempfile
from typing import Any

from . import build_everything, doctor
from .base import BackendRegistry
from .execution import (COWBackend, EvidenceCollector, ExecSpec, LandlockBackend,
                        register_execution_chain, _LandlockSys)
from .audit import AuditBackend
from .crypto import CryptoBackend, _HAS_CRYPTOGRAPHY
from .providers import ProviderMatrixBackend
from .workflow import build_all_backends


def _check(name: str, items: list[tuple[str, bool]], **extra: Any) -> dict[str, Any]:
    passed = sum(1 for _, ok in items if ok)
    return {"suite": name, "passed": passed, "failed": len(items) - passed,
            "total": len(items), "failed_items": [n for n, ok in items if not ok], **extra}


def suite_workflow() -> dict[str, Any]:
    dbp = os.path.join(tempfile.mkdtemp(prefix="wf-bench-"), "wf.db")
    b = build_all_backends(db_path=dbp)
    eng, h = b["engine"], b["handlers"]
    items = [("8 类 handler 全接真实后端", len(h) == 8 and eng is not None)]
    # 各后端单独 smoke
    pl = b["backends"]["plugin"]
    pl.register("double", lambda x: x * 2, ["x"], ["exec"])
    r = h["_plugin"](plugin_id="", tool_name="double", parameters={"x": 21})
    items.append(("plugin 后端可调用且带 effect schema",
                  r.get("status") == "ok" and r.get("result") == 42))
    items.append(("未声明 schema 的工具被拒",
                  not pl.register("bad", lambda: 1, [], [])))
    kb = b["backends"]["knowledge"]
    kb.add("docs", "a", "Landlock 是 Linux 内核沙箱机制")
    kb.add("docs", "b", "SQLite WAL 支持跨进程并发")
    hits = h["_knowledge"](query="Landlock", datasets=["docs"], top_k=3)
    items.append(("knowledge FTS5 真实检索", any("Landlock" in x["content"] for x in hits)))
    code = h["_code"](code="result = {'n': inputs['x'] * 3}", language="python",
                      inputs={"x": 5})
    items.append(("code 后端子进程沙箱", code == {"n": 15}))
    db = h["_database"]
    db(operation="create", table="t", query="CREATE TABLE IF NOT EXISTS t (id INTEGER PRIMARY KEY, n INTEGER)")
    db(operation="insert", table="t", query="INSERT INTO t(n) VALUES(:n)", params={"n": 7})
    rows = db(operation="select", table="t", query="SELECT * FROM t")
    items.append(("database 后端真实读写", rows == [{"id": 1, "n": 7}]))
    items.append(("select 不得夹带写语句",
                  h["_database"](operation="select", query="DROP TABLE t").get("rule") == "DB-001"))
    llm = h["_llm"](model="x", messages=[{"role": "user", "content": "ping"}])
    items.append(("llm 后端可用(离线如实标 offline)", isinstance(llm, str) and "ping" in llm
                  and b["offline_llm"]))
    items.append(("engine 装齐 8 handler", all(k in eng.handlers for k in h)))
    # 贯通工作流
    final, err = {}, None
    try:
        from tuan_cli.workflow import workflow_from_dict, EV_ERROR, EV_END
        wf = workflow_from_dict({"id": "e2e", "graph": {"nodes": [
            {"id": "start", "ntype": "start", "data": {"inputs": [{"name": "x"}]}},
            {"id": "code", "ntype": "code", "data": {"code": "result={'d':inputs['x']*3}",
             "input_variables": [{"name": "x", "value": "x"}], "output": "d"}},
            {"id": "db", "ntype": "database", "data": {"operation": "select", "table": "t",
             "query": "SELECT * FROM t LIMIT 1", "output": "rows"}},
            {"id": "end", "ntype": "end", "data": {"outputs": [{"name": "d", "value": "code.d"}]}}],
            "edges": [{"source": "start", "target": "code"},
                      {"source": "code", "target": "db"}, {"source": "db", "target": "end"}]}})
        for ev in eng.run(wf, {"x": 5}):
            if ev.type == EV_ERROR: err = ev.data.get("error")
            if ev.type == EV_END: final = ev.data.get("outputs", {})
    except Exception as exc:
        err = str(exc)
    items.append(("贯通工作流 code+database 端到端", err is None and final.get("d") == 15))
    return _check("workflow_all_handlers", items, handlers=sorted(h), err=err)


def suite_execution_chain() -> dict[str, Any]:
    reg = register_execution_chain(BackendRegistry())
    chosen, degraded = reg.best("execution")
    items = [
        ("五档执行后端已注册", len(reg.chain("execution")) == 5),
        ("best() 选到可用档位", chosen is not None),
        ("降级有如实记录(不静默)", isinstance(degraded, list)
         and (not degraded or any("(" in x for x in degraded))),
        ("每档 healthcheck 给 reason", all(x.healthcheck().reason for x in reg.all())),
        ("MicroVM 未安装如实不可达",
         reg.get("microvm").healthcheck().available ==
         bool(reg.get("microvm").healthcheck().detail["candidates"] and
              any(reg.get("microvm").healthcheck().detail["candidates"].values()))),
        ("doctor 含 chains 档位", "execution" in reg.doctor()["chains"]),
    ]
    return _check("execution_chain", items,
                  selected=chosen.name if chosen else None, degraded=degraded)


def suite_landlock() -> dict[str, Any]:
    abi, reason = _LandlockSys.abi()
    h = LandlockBackend().healthcheck()
    spec = ExecSpec(argv=["echo", "ok"], allow_paths=[tempfile.gettempdir()],
                    no_network=True)
    r = LandlockBackend().call(spec)
    pre = r.get("preexec")
    # 关键: 主进程调用 healthcheck/call 后仍能自由执行(未被 restrict)
    import subprocess, sys
    proc = subprocess.run([sys.executable, "-c", "print('alive')"],
                          capture_output=True, text=True, timeout=10)
    items = [
        ("syscall 444 ABI 探测可用或如实说明", isinstance(abi, int) and bool(reason)),
        ("healthcheck 不锁主进程", proc.returncode == 0 and "alive" in proc.stdout),
        ("可用时派生规则带 allow_paths",
         (r.get("allow_paths") == [tempfile.gettempdir()]) if h.available else True),
        ("可用时给出子进程 preexec", callable(pre) if h.available else not r.get("ok")),
        ("可用时规则每条命令独立",
         ("命令结束即销毁" in r.get("note", "")) if h.available else True),
        ("不支持时 enforced=False 不假装生效",
         (h.available and r["enforced"]) or (not h.available and not r.get("enforced", True))),
    ]
    return _check("landlock_ctypes", items, abi=abi, reason=reason[:80])


def suite_cow_evidence() -> dict[str, Any]:
    ws = tempfile.mkdtemp(prefix="cow-src-")
    with open(os.path.join(ws, "a.txt"), "w") as f: f.write("original")
    cow = COWBackend()
    r = cow.call(ExecSpec(workspace=ws))
    d = cow.diff(r["cow_dir"], r["before"])
    with open(os.path.join(r["cow_dir"], "b.txt"), "w") as f: f.write("new")
    os.remove(os.path.join(r["cow_dir"], "a.txt"))
    d2 = cow.diff(r["cow_dir"], r["before"])
    ec = EvidenceCollector()
    ec.record_proxy("github.com", True)
    ec.record_deny("landlock", "open: EACCES")
    out = ec.call(cow=cow, cow_dir=r["cow_dir"], before=r["before"], stderr="EPERM denied\n")
    kinds = {x["kind"] for x in out["observed"]}
    items = [
        ("COW 真实建隔离目录", r["ok"] and os.path.isdir(r["cow_dir"])),
        ("宿主文件未被动过", os.path.exists(os.path.join(ws, "a.txt"))),
        ("文件树哈希差分识别新增/删除", "b.txt" in d2["added"] and "a.txt" in d2["removed"]),
        ("三源证据齐备", out["evidence"] == ["filetree-hash-diff", "proxy-log", "sandbox-deny-log"]),
        ("拒绝日志捕获 EACCES/EPERM", out["counts"]["deny"] >= 2),
        ("产出可喂证明面的 observed", {"write", "delete", "net"}.issubset(kinds)),
        ("不依赖 auditd/eBPF", not ec.healthcheck().detail["privileged"]),
    ]
    return _check("cow_and_evidence", items, observed=len(out["observed"]))


def suite_audit() -> dict[str, Any]:
    a = AuditBackend(":memory:")
    d0 = a.record("rm -rf /", "deny")
    d1 = a.record("cat a.py", "allow")
    # 制造只读审计目录
    d = tempfile.mkdtemp(prefix="audit-ro-")
    os.chmod(d, 0o500)
    a2 = AuditBackend(os.path.join(d, "audit.jsonl"))
    hi = a2.record("rm -rf /", "deny")
    lo = a2.record("cat a.py", "allow")
    yolo = a2.record("anything", "allow", yolo=True)
    doc = a2.doctor()
    os.chmod(d, 0o700)
    items = [
        ("正常审计写入成功", d0["allowed"] and d1["allowed"]),
        ("DENY 审计失败阻断执行", not hi["allowed"] and hi["rule"] == "AUD-001"),
        ("ALLOW 审计失败才放行", lo["allowed"] and lo["rule"] == "AUD-002"),
        ("audit_failures>0 拒绝 YOLO", not yolo["allowed"] and yolo["rule"] == "AUD-003"),
        ("失败计数如实上报", doc["audit_failures"] >= 2),
        ("doctor 给修复命令", "chmod" in doc["fix"]),
    ]
    return _check("audit_failclosed", items, failures=doc["audit_failures"])


def suite_providers() -> dict[str, Any]:
    p = ProviderMatrixBackend()
    m = p.matrix()
    c = p.contract_check()
    items = [
        ("矩阵由代码生成(非空)", len(m) > 0),
        ("一致性契约 0 error", c["ok"] and not c["errors"]),
        ("63 家预设全有矩阵行", len(m) == c["providers"]),
        ("五维能力齐备", all(all(d in r for d in
          ("caching", "reasoning", "vision", "tool_choice", "structured_output"))
          for r in m.values())),
        ("如实区分原生适配器与预设", c["base_url_presets"] > 0
         and c["generated_from_code"]),
        ("可产出 markdown 供门禁", "| provider | adapter |" in p.markdown()),
    ]
    return _check("provider_matrix", items, providers=len(m),
                  native=c["native_adapters"], presets=c["base_url_presets"])


def suite_crypto() -> dict[str, Any]:
    c = CryptoBackend()
    r = c.call("encrypt")
    c2 = CryptoBackend(True, "离线演示, 已人工复核风险")
    r2 = c2.call("encrypt")
    c3 = CryptoBackend(True, "")     # 开关无理由 -> 仍拒绝
    if _HAS_CRYPTOGRAPHY:
        items = [
            ("有 cryptography 走 AES-GCM 不静默回退",
             r["ok"] and r["provider"] == "cryptography" and not r["fallback"]),
            ("显式开关不覆盖真库(不降级)", not r2["fallback"]),
            ("无理由开关仍可用(真库优先)", c3.healthcheck().available),
            ("doctor 无需非零退出", r.get("doctor_exit") is None),
            ("审计留痕", len(c2.audit) >= 1),
        ]
    else:
        items = [
            ("缺 cryptography 一律拒绝", not r["ok"] and r["rule"] == "CRY-001"),
            ("显式降级开关需带理由", not c3.healthcheck().available),
            ("带理由的显式降级如实标未评审",
             r2["ok"] and r2["fallback"] and not r2["reviewed"]),
            ("doctor 非零退出信号", r.get("doctor_exit") == 1),
            ("审计留痕", len(c2.audit) >= 1),
        ]
    return _check("crypto_gate", items, has_cryptography=_HAS_CRYPTOGRAPHY)


def suite_api() -> dict[str, Any]:
    from tuan_cli.space import Space
    sp = Space("api-bench")
    b = build_everything(space=sp)
    api = b["api"]
    paths = ["%s %s" % k for k in api.handlers]
    r1 = api.handle("GET", "/api/backends/doctor")
    r2 = api.handle("GET", "/api/ecs/doctor")
    r3 = api.handle("GET", "/api/providers/matrix")
    r4 = api.handle("GET", "/api/no-such-route")
    d = api.doctor()
    items = [
        ("路由表覆盖六类后端", len(api.handlers) >= 8),
        ("backends/doctor 由注册表产出", r1["ok"] and "chains" in r1),
        ("ecs/doctor 由真实 ECS 产出", r2["ok"] and "planes" in r2["doctor"]),
        ("providers/matrix 由代码生成", r3["ok"] and len(r3["matrix"]) > 0),
        ("未知路径返回 404 不伪造", r4["status"] == 404),
        ("零伪造响应", d["fake_responses"] == 0),
    ]
    return _check("api_unified", items, routes=len(api.handlers))


def suite_space_orchestration() -> dict[str, Any]:
    from tuan_cli.space import Space
    from tuan_cli.space.orchestration import DAGStore, HeadlessTriggerRunner
    from tuan_cli.space.vault import KeyRingVault
    td = tempfile.mkdtemp(prefix="space-orch-")
    path = os.path.join(td, "s.db")
    sp = Space("orch", path)
    dag = DAGStore(sp.db, sp.sid)
    items = []
    items.append(("DAG 重复节点被拒", not dag.plan("g", [("a", []), ("a", [])])["ok"]))
    items.append(("DAG 悬空依赖被拒", not dag.plan("g", [("a", ["ghost"])])["ok"]))
    items.append(("DAG 环被拒", not dag.plan("g", [("a", ["b"]), ("b", ["a"])])["ok"]))
    p = dag.plan("g1", [("a", []), ("b", ["a"]), ("c", ["a", "b"])])
    items.append(("合法 DAG 可规划", p["ok"] and p["nodes"] == 3))
    calls = []
    def _run_node(n: Any) -> dict:
        calls.append(n)
        return {"ok": True, "n": n}
    r = dag.execute("g1", _run_node)
    items.append(("拓扑执行顺序正确", r["order"] == ["a", "b", "c"]))
    calls2 = []
    dag.resume("g1", lambda n: calls2.append(n))
    items.append(("断点恢复复用已完成节点", calls2 == []))
    dag.plan("g2", [("a", []), ("b", ["a"]), ("c", ["b"])])
    r2 = dag.execute("g2", lambda n: (_ for _ in ()).throw(RuntimeError("fail"))
                     if n == "a" else {"ok": True})
    states = {x["id"]: x["state"] for x in dag.state("g2")}
    items.append(("失败子树回滚", states["a"] == "failed" and states["b"] == "rolled_back"))
    items.append(("跨进程锁统一(BEGIN IMMEDIATE/WAL)",
                  "BEGIN IMMEDIATE" in sp.doctor()["storage"]["cross_process_lock"]))
    # headless 消费 approved 触发
    sp.triggers.register("t1", "approval", {"when": {}, "then": {"command": "git status"},
                                            "with": {}, "limits": {}})
    f = sp.triggers.fire("t1", "approval", "e1", "新审批")
    if f.get("state") == "waiting_human":
        sp.triggers.confirm(f["fire_id"])
    runner = HeadlessTriggerRunner(sp.db, sp.sid, dag)
    consumed = runner.consume()
    items.append(("触发器 approved 后 headless 消费",
                  len(consumed) >= 1 and consumed[0]["headless"]))
    # KeyRing 凭证语义
    v = KeyRingVault(sp.db, sp.sid)
    g = v.issue("m1", "a1", "anthropic", ["edit"], ["src/"])
    v1 = v.verify(g["grant"], g["sig"], "m1", "a1", "anthropic", nonce="n1")
    v2 = v.verify(g["grant"], g["sig"], "m1", "a1", "anthropic", nonce="n1")
    v3 = v.verify(g["grant"], "bad", "m1", "a1", "anthropic")
    rot = v.rotate()
    items.append(("KeyRing 验签通过", v1["ok"]))
    items.append(("nonce 防重放", not v2["ok"] and v2["rule"] == "VLT-004"))
    items.append(("验签失败被拒", not v3["ok"]))
    items.append(("轮换保留 7 天宽限", rot["old_key_retained"] and rot["rotation_grace"] == 7 * 86400))
    return _check("space_orchestration", items)


def run_all() -> dict[str, Any]:
    suites = [suite_workflow(), suite_execution_chain(), suite_landlock(),
              suite_cow_evidence(), suite_audit(), suite_providers(), suite_crypto(),
              suite_api(), suite_space_orchestration()]
    return {"policy": "backends-p0-1", "suites": suites,
            "passed": sum(s["passed"] for s in suites),
            "failed": sum(s["failed"] for s in suites),
            "total": sum(s["total"] for s in suites),
            "reproducible": True}


if __name__ == "__main__":
    print(json.dumps(run_all(), ensure_ascii=False, indent=2))
