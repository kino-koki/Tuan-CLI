# -*- coding: utf-8 -*-
"""证据 sink 解除凭证：让 fail-closed 制动器有**合规出口**。

v94 把"证据写入失败"做成硬 fail-closed 标志 ``_evidence_sink_failed``，
v95 的 v3 封条把它跨进程延续，v97 的持续守卫每轮重算保真 —— 三层
都对，但合起来产生一个**没有出口的死锁**（v98 实测复现）::

    A(失败): failed=True  sink_failures=1  lost=1
    seal v3: evidence_sink_failed=True
    B(重启, sink 健康): restore -> failed=True (v95 延续)
    B.recover(full evidence): granted=False,
              unknown=('evidence_sink_failed',)  # 规则表里没这条
    B.before_tool('read_file'): 证据写入失败, fail-closed 拒绝

``recovery_receipt.EVIDENCE_RULES`` 没有 ``evidence_sink_failure``
条目，``recovery_probe`` 没有对应自动字段，而
``_evidence_sink_failed`` 在全仓**没有任何清除代码路径**（只被置
True）。于是：证据 sink 失败一次 → v3 封条如实延续 → 新进程即使
sink 已修好、v86 全套真实证据齐备，也永久锁死；唯一"出路"是手工
清进程内标志 —— 恰恰是 v97 持续守卫要防的无凭证洗白。安全系统把
自己锁死，且不给合规解除路径。

本模块把解除做成 **SC01–SC06** 条可证伪、带 ID / remedy 的不变量，
并签发绑定当前失败窗口的一次性凭证：

- SC01 显式 reviewer（不接受空/匿名）
- SC02 失败标志当前确实置位（没失败就不该签解除凭证）
- SC03 **真实写入通道往返探针**：在真实 ``_receipted_append`` 上做
  N 次写入，逐条确认返回成功且无新增 ``lost`` / ``silent_drop`` /
  ``sink_failure_active``；探针产生真实写入并如实标 ``probe=True``，
  **不冒充业务证据**
- SC04 失败历史已如实落地凭证（``chain_ok`` / ``meta_failures=0`` /
  ``restored_losses`` 与 ``sink_failures`` 对账）
- SC05 落地保真 ``assess()`` 干净（v97 持续守卫同一真值）
- SC06 凭证绑定窗口指纹且未重放
- SC07 (v99) 审批决策已落地且绑定凭证

签发成功才由 ``ExecutionGate.clear_sink_failure()`` 清除标志；
``_fidelity_seal`` 持续守卫**不关闭**，且 ``restore_fidelity.RF02``
改为接受"有合法 clearance 凭证"的解除，新增 RF14 校验凭证与窗口
绑定，防止口头豁免把守卫变成摆设。``recovery_receipt`` 新增
``evidence_sink_failure -> sink_clearance_ok`` 规则，
``recovery_probe`` 自动采集该字段（调用方不得覆盖），于是
``attest_recovery()`` 能真正 granted，v86 恢复链闭环。

诚实边界：不宣称"丢掉的历史证据被补回"，只证明"当前写入通道恢复
且失败历史已如实落地凭证"；``lost`` / ``restored_losses`` 永久保留。
凭证是进程内账本，**不进 v91 manifest / v3 封条**：跨进程必须重新
签发，不能继承"已解除"（这正是想要的安全语义）。能同时改内存所有
账本与标志的持写权限者不在本层防护范围（同 v87/v95/v97 口径）。

用法::

    grant = gate.delegation_root(("sink_clearance",))       # v99
    ap = gate.authorize_clearance(reviewer="ops", grant=grant)
    r = gate.clear_sink_failure(reviewer="ops", reason="审计写入恢复",
                                approval=ap)
    r["ok"], r["clearance"], gate.sink_clearance.verify()
"""
from __future__ import annotations

import hashlib
import json
import threading
from typing import Any

INVARIANTS: tuple[tuple[str, str, str], ...] = (
    ("SC01", "显式 reviewer", "解除必须有具名责任人, 不接受匿名"),
    ("SC02", "失败标志当前置位", "没失败就不该签解除凭证"),
    ("SC03", "真实写入通道往返探针通过", "必须真写 N 次且逐条凭证确认"),
    ("SC04", "失败历史已如实落地凭证", "历史不可补, 但必须已如实记账"),
    ("SC05", "落地保真 assess 干净", "v97 持续守卫同一真值不得有 fail"),
    ("SC06", "凭证绑定当前窗口且未重放", "同一窗口只签发一次"),
    # v99: 解除是唯一没有决策锚的高特权动作; reviewer 只是任意字符串
    ("SC07", "审批决策已落地且绑定凭证", "须有真实 delegation 授权 + dossier 审批决策"),
)

_PROBE_ROUNDS = 3


def _sha(obj: Any) -> str:
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _result(rid: str, status: str, detail: str = "") -> dict[str, str]:
    remedy = dict((x[0], x[2]) for x in INVARIANTS).get(rid, "")
    return {"id": rid, "status": status, "detail": detail,
            "remedy": remedy}


class SinkClearance:
    """证据 sink 解除凭证账本；只读评估 + 真跑写入探针 + 一次性签发。"""

    def __init__(self, gate: Any) -> None:
        self.gate = gate
        self._lock = threading.RLock()
        self.chain: list[dict[str, Any]] = []
        self.stats = {"evaluations": 0, "probes": 0,
                      "issued": 0, "replays": 0, "denied": 0}

    # ------------------------------------------------------------ 只读事实
    def window_nonce(self) -> str:
        """失败窗口指纹: 只取**失败固有量**, 不含随正常写入增长的 head。

        接线时抓出的真实耦合缺陷: 首版把 write_receipts 的 head
        纳入指纹, 而签发凭证后 ``clear_sink_failure`` 必然要写一条
        ``recovery`` 回执 (它本身也是一次凭证写入), head 立刻变化,
        刚签发的凭证在下一轮 ``current()`` 就被判"窗口不匹配"而
        失效 —— v98 的出口被自己写下的回执锁死。改用
        sink_failures / lost / restored_losses / seal digest 这四个
        失败固有量: 探针与回执的成功写入都不改变它们。
        """
        wr = getattr(self.gate, "write_receipts", None)
        v = wr.verify() if wr is not None else {}
        seal = getattr(self.gate, "_fidelity_seal", None)
        sd = str(seal.get("digest", ""))[:16] if isinstance(
            seal, dict) else ""
        return _sha({"sink_failures": int(v.get("sink_failures", 0)),
                     "lost": int(v.get("lost", 0)),
                     "restored_losses": int(v.get("restored_losses", 0)),
                     "seal": sd})[:16]

    def _probe_channel(self) -> tuple[bool, str]:
        """真跑写入通道往返探针 (产生真实写入, 如实标 probe)。"""
        append = getattr(self.gate, "_receipted_append", None)
        wr = getattr(self.gate, "write_receipts", None)
        if append is None or wr is None:
            return False, "no receipted append channel"
        before = wr.verify()
        b_lost = int(before.get("lost", 0))
        b_silent = sum(1 for x in before.get("problems", [])
                       if str(x.get("rule", "")) == "silent_drop")
        ok = True
        detail = []
        for i in range(_PROBE_ROUNDS):
            try:
                good = bool(append("recovery", payload={
                    "reviewer": "sink_clearance.probe",
                    "probe": True, "round": i}))
            except Exception as exc:  # noqa: BLE001 - 探针异常=通道未恢复
                good = False
                detail.append("%s" % type(exc).__name__)
            self.stats["probes"] += 1
            ok = ok and good
        after = wr.verify()
        a_lost = int(after.get("lost", 0))
        a_silent = sum(1 for x in after.get("problems", [])
                       if str(x.get("rule", "")) == "silent_drop")
        if a_lost > b_lost or a_silent > b_silent:
            ok = False
        if not bool(after.get("chain_ok", False)):
            ok = False
        if int(after.get("meta_failures", 0)) > 0:
            ok = False
        return ok, ("rounds=%d lost=%d->%d silent=%d->%d %s"
                    % (_PROBE_ROUNDS, b_lost, a_lost,
                       b_silent, a_silent, ",".join(detail)))

    def _history_ok(self, v: dict[str, Any]) -> tuple[bool, str]:
        sf = int(v.get("sink_failures", 0))
        lost = int(v.get("lost", 0))
        rest = int(v.get("restored_losses", 0))
        meta = int(v.get("meta_failures", 0))
        ok = (bool(v.get("chain_ok")) and meta == 0
              and (lost + rest) >= sf >= 1)
        return ok, ("chain_ok=%s meta=%d sink_failures=%d lost=%d"
                    " restored=%d" % (v.get("chain_ok"), meta, sf,
                                      lost, rest))

    def evaluate(self, *, reviewer: str = "",
                 reason: str = "",
                 approval: dict[str, Any] | None = None) -> dict[str, Any]:
        """只读评估 + 真跑探针；**不签发、不修改标志**。"""
        from .clearance_authority import verify_binding
        from .restore_fidelity import assess, snapshot_gate
        self.stats["evaluations"] += 1
        rid = str(reviewer or "").strip()
        gate = self.gate
        out: list[dict[str, str]] = []
        add = lambda r, s, d="": out.append(_result(r, s, d))  # noqa: E731
        add("SC01", "pass" if rid else "fail",
            "reviewer=%s" % (rid or "<empty>"))
        failed = bool(getattr(gate, "_evidence_sink_failed", False))
        add("SC02", "pass" if failed else "fail",
            "failed=%s" % failed)
        # SC03: 只有 SC02 成立才跑探针 (没失败时不制造无谓写入)
        if failed:
            pok, pdet = self._probe_channel()
            add("SC03", "pass" if pok else "fail", pdet)
        else:
            add("SC03", "skipped", "no sink failure to clear")
        wr = getattr(gate, "write_receipts", None)
        v = wr.verify() if wr is not None else {}
        hok, hdet = self._history_ok(v)
        add("SC04", "pass" if hok else "fail", hdet)
        seal = getattr(gate, "_fidelity_seal", None)
        if isinstance(seal, dict):
            f = assess(seal, snapshot_gate(gate))
            fok = bool(f["ok"])
            fdet = "failed_ids=%s" % ",".join(f["failed_ids"])
        else:
            fok, fdet = True, "no fidelity seal (pure in-process failure)"
        add("SC05", "pass" if fok else "fail", fdet)
        nonce = self.window_nonce()
        issued = any(str(x.get("nonce", "")) == nonce
                     for x in self.chain)
        add("SC06", "fail" if issued else "pass",
            "nonce=%s issued=%s" % (nonce, issued))
        # v99 SC07: 审批决策锚。没有真实 delegation 授权 + dossier
        # 审批决策, 就只是一句 reviewer 字符串, 不该解除 fail-closed。
        ap = dict(approval) if isinstance(approval, dict) else {}
        ap_ok = (bool(ap.get("ok")) and ap.get("digest")
                 and ap.get("nonce") == nonce
                 and ap.get("reviewer") == rid
                 and ap.get("grant"))
        binding: dict[str, Any] = {"ok": False, "problems": []}
        if ap_ok:
            # 第十七轮修复: 签发前用与离线 verify() 同源的 verify_binding
            # 对"拟签发的凭证行"做完整 AP01–AP05 复核。旧逻辑只查
            # find_approval + grant 一致, approval_seq 与真实决策 seq 的
            # 绑定 (AP05) 只在事后 verify() 里复核 —— 篡改 approval["seq"]
            # 能清掉 _evidence_sink_failed 并放行, 凭证链事后才判红
            # (签发时未复核、运行时不看的时序缺口)。nonce/ reviewer 一律
            # 用本轮独立重算的真值, 不采信随包字段。
            row_like = {"approval_digest": str(ap["digest"])[:16],
                        "approval_seq": int(ap.get("seq", 0) or 0),
                        "grant": str(ap["grant"]),
                        "nonce": nonce,
                        "reviewer": rid}
            binding = verify_binding(self.gate, row_like,
                                     window_nonce=nonce)
            ap_ok = bool(binding["ok"])
        add("SC07", "pass" if ap_ok else "fail",
            "approval=%s grant=%s binding=%s" % (
                bool(ap.get("ok")), str(ap.get("grant", ""))[:16],
                ",".join(str(x) for x in binding.get("problems", []))[:60]
                or "ok"))
        statuses = {x["status"] for x in out}
        ok = "fail" not in statuses and "skipped" not in statuses
        body = {"ok": ok,
                "results": [dict(x) for x in out],
                "pass": sum(1 for x in out if x["status"] == "pass"),
                "fail": sum(1 for x in out if x["status"] == "fail"),
                "skipped": sum(1 for x in out if x["status"] == "skipped"),
                "failed_ids": [x["id"] for x in out
                               if x["status"] == "fail"],
                "reviewer": rid, "reason": str(reason or ""),
                "nonce": nonce,
                "note": "只评估+真跑探针; 不签发、不修改标志"}
        return {**body, "digest": _sha(body)[:16]}

    def issue(self, *, reviewer: str = "", reason: str = "",
              approval: dict[str, Any] | None = None) -> dict[str, Any]:
        """评估通过才签发一次性凭证；写 append-only 链, 可离线复核。"""
        ev = self.evaluate(reviewer=reviewer, reason=reason,
                           approval=approval)
        if not ev["ok"]:
            self.stats["denied"] += 1
            # SC06 已在 evaluate 阶段挡住同一窗口的重复签发;
            # 口径上算作一次 replay, 而不是笼统的 denied。
            if "SC06" in ev["failed_ids"]:
                self.stats["replays"] += 1
            return {"ok": False, "granted": False, "evaluation": ev,
                    "clearance": None,
                    "note": "评估未通过, 标志保持置位"}
        nonce = ev["nonce"]
        with self._lock:
            if any(str(x.get("nonce", "")) == nonce
                   for x in self.chain):
                self.stats["replays"] += 1
                return {"ok": False, "granted": False,
                        "evaluation": ev, "clearance": None,
                        "note": "同一失败窗口凭证已签发 (防重放)"}
            prev = (str(self.chain[-1]["hash"])
                    if self.chain else "0" * 64)
            body = {"seq": len(self.chain) + 1,
                    "kind": "clearance", "nonce": nonce,
                    "reviewer": ev["reviewer"],
                    "reason": ev["reason"],
                    "evaluation_digest": ev["digest"],
                    "probe_rounds": _PROBE_ROUNDS,
                    # v99: 审批决策锚 (SC07 / RF15 的交叉真值来源)
                    "approval_digest": str(
                        (approval or {}).get("digest", ""))[:16],
                    "approval_seq": int(
                        (approval or {}).get("seq", 0) or 0),
                    "grant": str((approval or {}).get("grant", "")),
                    "prev_hash": prev}
            row = {**body, "hash": _sha({
                "prev": prev, **{k: x for k, x in body.items()
                                 if k != "prev_hash"}})}
            self.chain.append(row)
            self.stats["issued"] += 1
        cl = {"granted": True, "digest": row["hash"][:16],
              "nonce": nonce, "reviewer": ev["reviewer"],
              "reason": ev["reason"],
              "evaluation_digest": ev["digest"],
              "approval_digest": str(row["approval_digest"]),
              "grant": str(row["grant"]),
              "seq": row["seq"]}
        return {"ok": True, "granted": True, "evaluation": ev,
                "clearance": cl,
                "note": "凭证绑定当前失败窗口; 跨进程需重新签发"}

    def current(self) -> dict[str, Any]:
        """当前有效凭证 (窗口匹配 + 链自洽)；供 probe / RF14 只读取用。"""
        v = self.verify()
        if not v["ok"] or not self.chain:
            return {"valid": False, "digest": "", "nonce": ""}
        row = self.chain[-1]
        nonce = self.window_nonce()
        if str(row.get("nonce", "")) != nonce:
            return {"valid": False, "digest": "",
                    "nonce": str(row.get("nonce", ""))}
        return {"valid": True, "digest": str(row["hash"])[:16],
                "nonce": nonce,
                "reviewer": str(row.get("reviewer", ""))}

    def verify(self) -> dict[str, Any]:
        """离线复核 sha256 链 + seq + nonce 唯一 + 字段白名单。"""
        with self._lock:
            rs = [dict(x) for x in self.chain]
        prev = "0" * 64
        problems: list[str] = []
        seen: set[str] = set()
        from .clearance_authority import verify_binding
        for i, r in enumerate(rs):
            if int(r.get("seq", -1)) != i + 1:
                problems.append("seq_gap at %d" % i)
            if str(r.get("prev_hash", "")) != prev:
                problems.append("chain_break at %d" % i)
            body = {k: x for k, x in r.items() if k != "hash"}
            if _sha({"prev": prev, **{k: x for k, x in body.items()
                                      if k != "prev_hash"}}) != str(
                                          r.get("hash", "")):
                problems.append("hash_mismatch at %d" % i)
            prev = str(r.get("hash", prev))
            n = str(r.get("nonce", ""))
            if not n or len(n) != 16:
                problems.append("bad nonce at %d" % i)
            elif n in seen:
                problems.append("duplicate nonce at %d" % i)
            else:
                seen.add(n)
            if not str(r.get("reviewer", "")):
                problems.append("missing reviewer at %d" % i)
            # v99: 每条凭证都必须有真实审批决策绑定 (离线可复核)
            b = verify_binding(self.gate, r,
                               window_nonce=self.window_nonce())
            if not b["ok"]:
                problems.extend("%s@%d: %s" % (
                    str(x).split()[0], i, x) for x in b["problems"])
        body = {"ok": not problems, "head": prev[:16],
                "entries": len(rs), "problems": problems,
                "stats": dict(self.stats),
                "invariants": len(INVARIANTS)}
        return {**body, "digest": _sha(body)[:16]}

    def verify_claim(self, claimed: Any) -> dict[str, Any]:
        """对随包结论离线重算，防改写。"""
        v = self.verify()
        c = dict(claimed) if isinstance(claimed, dict) else {}
        errs: list[str] = []
        if c.get("digest") != v["digest"]:
            errs.append("digest mismatch")
        if bool(c.get("ok")) != v["ok"]:
            errs.append("ok mismatch")
        return {"ok": not errs, "problems": errs, "recomputed": v}


def report() -> dict[str, Any]:
    return {"name": "sink_clearance",
            "invariants": [{"id": x[0], "description": x[1],
                            "remedy": x[2]} for x in INVARIANTS],
            "probe_rounds": _PROBE_ROUNDS,
            "note": "fail-closed 的合规出口; 不进 v91 manifest / v3 封条,"
                    " 跨进程必须重新签发"}
