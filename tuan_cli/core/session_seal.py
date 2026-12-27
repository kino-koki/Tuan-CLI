# -*- coding: utf-8 -*-
"""会话终态封存：把"重启即回 normal"里那句没落地的话真正落地。

``PostureBudget`` 的诚实边界写着：

    姿态是本机进程内状态, 重启即回 normal —— 重启前的失血证据仍在
    审计链里, 不假装跨进程持久

但 ``_events`` / ``_chain`` / ``dossier._records`` / ``ReceiptLedger.chain``
**全是进程内 list**，进程一没什么都不剩。前半句"重启即回 normal"
是真的，后半句"证据仍在审计链里"是**没有落地**的：下次启动既没有
证据，也没有任何"上次是 degraded/fail_closed"的可见痕迹，制动器
被一次重启无声清零。这是安全姿态上最容易被无视的绕行路径。

本模块不偷偷改默认行为，而是提供**显式 opt-in** 的终态封条：

- ``seal_gate(gate, path=...)`` 只在被调用时才把姿态、失血窗口事件、
  原有三条链的链头、**全部已注册账本清单 (v2 ``ledger_manifest``)**、
  恢复证据来源压成带 sha256 digest 的 JSON；
- **任一链自身复核不通过就拒绝封存** —— 不把坏链包装成"看起来完整"
  的封条（与 v86 恢复凭证同一诚实口径）；
- ``verify_seal(data)`` 离线复核版本 / 字段白名单 / digest / 事件结构 /
  链头格式 / 姿态取值，篡改、缺字段、乱填全部判红；
- ``restore_gate(data, gate)`` 对账后**延续**姿态：把封条里的失血事件
  原样注回新进程的 ``PostureBudget``，而不是无条件 normal；封条损坏
  时记 ``seal_corrupt`` 失血（fail-closed 保守），**不**当成健康证明。

v2 补的是 v87 自己留下的漂移：封条原说"四条链链头", 实际只有
posture / dossier / receipt 三条, 而 v88–v90 又新增 clock /
arguments / adjudication 等账本并全部登记进 ``LedgerRegistry``。
新账本的终态**根本没有落地证据**, 重启后无声清零且封条声称完整。
``ledger_manifest`` 逐链记录 head/count (不含进程内 instance —— 跨
进程 id 必然不同, 存了只会让每次重启误判), 任一链自身 ``verify()``
不通过就拒绝封存; ``verify_seal`` 离线复核清单结构; ``restore_gate``
把清单与新进程当前账本对账, 如实标 ``rebuilt_empty``, **不假装延续**。
v1 封条仍可复核/restore, 但如实标 ``legacy_no_manifest``。

诚实边界：默认仍是进程内状态，不自动落盘、不后台线程、不联网；
封条可由调用方写到 ``~/.tuan/``，但本模块不替用户决定路径；封条
只含姿态与可复核摘要，不含像素、密钥、命令内容大段自由文本；
``restored`` 只表示"按封条复现了上次终态"，不等于子系统已修好，
恢复仍需 v86 的逐项真实证据。

用法::

    seal = seal_gate(gate, path="~/.tuan/session-seal.json")
    check = verify_seal(seal)
    r = restore_gate(seal, new_gate)
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import dataclass
from typing import Any

SEAL_VERSION = 3
_VERSIONS = (1, 2, 3)
_POSTURES = ("normal", "degraded", "fail_closed")
_FIELDS = ("version", "created_at", "session_id", "posture", "score",
           "bleed_events", "posture_chain_head", "dossier_head",
           "dossier_count", "receipt_chain_head", "receipt_count",
           "recovery_sources", "attestation_digest")
_FIELDS_V2 = _FIELDS + ("ledger_manifest",)
# v95: 制动器证据标志落地。v94 的 _evidence_sink_failed /
# sink_failures 是**进程内**标志, v2 封条一个字段都没有; 而 v94
# 又让 write_receipts.verify()["ok"] 在含 lost 凭证时判红,
# seal_gate 因此拒绝封存失败会话 —— 失败状态既封不进封条, 重启后
# 又无声清零。v3 把"结构自洽但含显式漏写"的链如实封存。
_FIELDS_V3 = _FIELDS_V2 + ("evidence_sink_failed", "sink_failures",
                           "write_receipt_lost", "write_receipt_head",
                           "write_receipt_chain_ok")


def _canon(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"))


def _sha(obj: Any) -> str:
    return hashlib.sha256(_canon(obj).encode("utf-8")).hexdigest()


def _hex(value: Any, n: int) -> bool:
    s = str(value or "")
    return len(s) == n and all(c in "0123456789abcdef" for c in s)


@dataclass(frozen=True)
class SealCheck:
    ok: bool = False
    problems: tuple[str, ...] = ()
    posture: str = ""
    events: int = 0
    digest: str = ""
    version: int = 0
    manifest_chains: int = 0
    legacy_no_manifest: bool = False
    evidence_sink_failed: bool = False
    legacy_no_sink_state: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "problems": list(self.problems),
                "posture": self.posture, "events": self.events,
                "digest": self.digest, "version": self.version,
                "manifest_chains": self.manifest_chains,
                "legacy_no_manifest": self.legacy_no_manifest,
                "evidence_sink_failed": self.evidence_sink_failed,
                "legacy_no_sink_state": self.legacy_no_sink_state,
                "note": "v1 不含新账本清单; v1/v2 不含 sink 状态, 均不假装完整"}


def manifest_from_gate(gate: Any) -> dict[str, Any]:
    """只读汇总**全部已注册账本**的 head/count; 不存进程内 instance。

    这是 v2 封条的核心: v87 只封 3 条链, v88-v90 新增账本的终态
    完全没落地。清单不含 instance —— 跨进程 id 必然不同, 存了只会
    让每次正常重启都被判成 ledger_replaced。
    """
    reg = getattr(gate, "ledgers", None)
    if reg is None or not hasattr(reg, "snapshot"):
        return {"chains": {}, "digest": _sha({"chains": {}})[:16]}
    snap = reg.snapshot()
    chains: dict[str, dict[str, Any]] = {}
    for name in sorted(snap):
        row = snap[name]
        chains[name] = {"head": str(row.get("head", "")),
                        "count": int(row.get("count", 0))}
    return {"chains": chains, "digest": _sha({"chains": chains})[:16]}


def audit_manifest(manifest: Any, current: Any) -> dict[str, Any]:
    """离线把封条清单与新会话账本对账; 如实标 rebuilt_empty, 不洗白。

    纯函数, 可离线重算。``current`` 为 ``LedgerRegistry.snapshot()``
    形态的 dict (head/count/instance); instance 在跨会话对账中**不参与**
    比较, 仅读 head/count。
    """
    chains = (manifest or {}).get("chains", {}) if isinstance(
        manifest, dict) else {}
    cur = current if isinstance(current, dict) else {}
    problems: list[dict[str, str]] = []
    for name in sorted(set(chains) - set(cur)):
        problems.append({"rule": "manifest_ledger_missing",
                         "ledger": name,
                         "remedy": "新会话未登记封条中的账本, 须显式开新纪元"})
    for name in sorted(set(cur) - set(chains)):
        problems.append({"rule": "manifest_ledger_extra",
                         "ledger": name,
                         "remedy": "新账本未在封条中声明, 须显式登记"})
    rebuilt: list[str] = []
    for name, old in chains.items():
        if name not in cur:
            continue
        oh, oc = str(old.get("head", "")), int(old.get("count", 0))
        nh = str(cur[name].get("head", ""))
        nc = int(cur[name].get("count", 0))
        if oc > 0 and oh and (nc == 0 or not nh):
            rebuilt.append(name)
            problems.append({"rule": "session_continuity_gap",
                             "ledger": name,
                             "remedy": "上次终态有记录, 本会话账本为空: "
                                       "如实登记重启清零, 不假装延续"})
        elif nc < oc:
            problems.append({"rule": "session_count_regression",
                             "ledger": name,
                             "remedy": "账本记录数少于封条终态, 须核对"})
    ok = not problems
    body = {"ok": ok, "problems": problems, "rebuilt": rebuilt,
            "sealed": len(chains), "current": len(cur),
            "rebuilt_empty": bool(rebuilt)}
    return {**body, "digest": _sha(body)[:16],
            "note": "跨会话 head/count 对账; instance 不参与 (进程内标识)"}


def recompute_manifest_audit(manifest: Any, current: Any,
                             claimed: Any) -> dict[str, Any]:
    """离线重算对账结论, 检查随包摘要没被事后改写。"""
    r = audit_manifest(manifest, current)
    c = dict(claimed) if isinstance(claimed, dict) else {}
    errs: list[str] = []
    if c.get("digest") != r["digest"]:
        errs.append("digest mismatch")
    if bool(c.get("ok")) != r["ok"]:
        errs.append("ok mismatch")
    return {"ok": not errs, "problems": errs, "recomputed": r}


def seal_gate(gate: Any, *, path: str | None = None,
              created_at: float | None = None) -> dict[str, Any]:
    """封存一次终态；链不自洽时如实拒绝, 不伪造完整。"""
    posture = gate.posture
    chains = {
        "posture": posture.verify_chain(),
        "dossier": gate.verify(),
        "receipt": (gate.receipt_ledger.verify()
                    if getattr(gate, "receipt_ledger", None) is not None
                    else {"ok": True, "head": "", "records": 0}),
        "clock": (gate.clock_guard.verify()
                  if getattr(gate, "clock_guard", None) is not None
                  else {"ok": True}),
        "arguments": (gate.arguments.verify().to_dict()
                      if getattr(gate, "arguments", None) is not None
                      else {"ok": True}),
        "ledgers": (gate.ledgers.verify().to_dict()
                    if getattr(gate, "ledgers", None) is not None
                    else {"ok": True}),
        "write_receipts": (gate.write_receipts.verify()
                           if getattr(gate, "write_receipts", None)
                           is not None else {"ok": True}),
    }
    adj = getattr(gate, "adjudication", None)
    chains["adjudication"] = (adj.verify().to_dict()
                              if adj is not None else {"ok": True})
    # v95: write_receipts 的 "ok" 混合了结构自洽与"没有漏写";
    # 含显式 lost 凭证的链是**如实**记录失败的好链, 应允许封存并把
    # 失败状态一起落地, 而不是拒绝封存导致重启后无声清零。
    broken = [k for k, v in chains.items()
              if not (v.get("chain_ok") if k == "write_receipts"
                      else v.get("ok"))]
    if broken:
        return {"ok": False, "reason": "chain not verifiable: "
                + ",".join(broken), "seal": None}
    # v2: 全部已注册账本清单 (含 v88-v90 新增), 任一链坏链已在上一步拒绝
    manifest = manifest_from_gate(gate)
    att = getattr(posture, "last_attestation", None)
    events = [{"kind": e.kind, "weight": float(e.weight),
               "at": float(e.at), "detail": str(e.detail)[:200]}
              for e in posture._events]  # noqa: SLF001 - 封存需要原始失血窗口
    body: dict[str, Any] = {
        "version": SEAL_VERSION,
        "created_at": float(created_at if created_at is not None
                            else posture._now()),  # noqa: SLF001
        "session_id": str(gate.session_id),
        "posture": str(posture.posture),
        "score": round(float(posture.score()), 3),
        "bleed_events": events,
        "posture_chain_head": str(chains["posture"].get("head", "")),
        "dossier_head": str(gate.dossier_head()),
        "dossier_count": int(chains["dossier"].get("count", 0)),
        "receipt_chain_head": str(chains["receipt"].get("head", "")),
        "receipt_count": int(chains["receipt"].get("records", 0)),
        "recovery_sources": (sorted(set((att.sources or {}).values()))
                             if att is not None and att.sources else []),
        "attestation_digest": (str(att.receipt_digest)
                               if att is not None else ""),
        "ledger_manifest": manifest,
    }
    # v95: 把进程内制动器标志压进封条, 供新进程延续而非清零
    wr = chains["write_receipts"]
    body.update({
        "evidence_sink_failed": bool(
            getattr(gate, "_evidence_sink_failed", False)),
        "sink_failures": int(wr.get("sink_failures", 0)),
        "write_receipt_lost": int(wr.get("lost", 0)),
        "write_receipt_head": str(wr.get("head", "")),
        "write_receipt_chain_ok": bool(wr.get("chain_ok", True)),
    })
    body["digest"] = _sha(body)
    out: dict[str, Any] = {"ok": True, "seal": body}
    if path:
        target = os.path.abspath(os.path.expanduser(str(path)))
        parent = os.path.dirname(target)
        os.makedirs(parent, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=parent, prefix=".seal-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(body, fh, ensure_ascii=False, sort_keys=True,
                          indent=2)
            os.replace(tmp, target)
        except Exception:  # noqa: BLE001 - 落盘失败不影响内存封条
            try:
                os.unlink(tmp)
            except OSError:
                pass
            return {"ok": True, "seal": body,
                    "write_failed": target, "path": None}
        out["path"] = target
    return out


def verify_seal(data: Any) -> SealCheck:
    """离线复核封条；篡改 / 缺字段 / 乱填全部判红。"""
    if not isinstance(data, dict):
        return SealCheck(False, ("non-dict seal",))
    problems: list[str] = []
    if data.get("version") not in _VERSIONS:
        problems.append("version mismatch")
    version = int(data.get("version", 0))
    allowed = set(_FIELDS_V3 if version == 3
                  else (_FIELDS_V2 if version == 2 else _FIELDS))
    if not isinstance(data.get("created_at"), (int, float)):
        problems.append("created_at missing or not numeric")
    if str(data.get("posture", "")) not in _POSTURES:
        problems.append("unknown posture")
    if not isinstance(data.get("score"), (int, float)):
        problems.append("score missing")
    ev = data.get("bleed_events")
    if not isinstance(ev, list):
        problems.append("bleed_events missing")
    else:
        for i, e in enumerate(ev):
            if not isinstance(e, dict) or not all(
                    k in e for k in ("kind", "weight", "at", "detail")):
                problems.append("bad bleed_event at %d" % i)
                break
            if not isinstance(e["weight"], (int, float)) or not isinstance(
                    e["at"], (int, float)):
                problems.append("non-numeric event at %d" % i)
                break
    for field in ("posture_chain_head", "dossier_head"):
        if not _hex(data.get(field), 64) and data.get(field) != "":
            problems.append("bad %s" % field)
    if not _hex(data.get("receipt_chain_head"), 16) and \
            data.get("receipt_chain_head") != "":
        problems.append("bad receipt_chain_head")
    if not isinstance(data.get("recovery_sources"), list):
        problems.append("recovery_sources missing")
    manifest_chains = 0
    legacy = version == 1
    legacy_sink = version in (1, 2)
    sink_failed = False
    if version == 3:
        sf = data.get("evidence_sink_failed")
        ns = data.get("sink_failures")
        lost = data.get("write_receipt_lost")
        head = data.get("write_receipt_head")
        cok = data.get("write_receipt_chain_ok")
        if not isinstance(sf, bool):
            problems.append("evidence_sink_failed missing or not bool")
        if not isinstance(ns, int) or isinstance(ns, bool) or ns < 0:
            problems.append("bad sink_failures")
        if not isinstance(lost, int) or isinstance(lost, bool) or lost < 0:
            problems.append("bad write_receipt_lost")
        if not isinstance(head, str) or (head and not _hex(head, 16)):
            problems.append("bad write_receipt_head")
        if not isinstance(cok, bool) or not cok:
            problems.append("write_receipt_chain_ok must be true")
        # 一致性: 声称失败却没有任何失败凭证, 或反过来
        if isinstance(sf, bool) and sf and (
                not isinstance(ns, int) or ns < 1
                or not isinstance(lost, int) or lost < 1):
            problems.append("sink state inconsistent: failed but no losses")
        if isinstance(sf, bool) and not sf and (
                isinstance(lost, int) and lost > 0):
            problems.append("sink state inconsistent: losses but not failed")
        # 交叉真值: v91 manifest 也封了 write_receipts 的 head, 与 v3
        # 单独字段必须一致。单独重算封条 digest 改 head 而不动清单时
        # 能被离线复核发现 (清单有自己的 digest)。
        man = data.get("ledger_manifest")
        if isinstance(man, dict) and isinstance(man.get("chains"), dict):
            row = man["chains"].get("write_receipts")
            if isinstance(row, dict) and isinstance(head, str) \
                    and str(row.get("head", "")) != head:
                problems.append("sink state inconsistent: head vs manifest")
        sink_failed = sf is True
    if version in (2, 3):
        man = data.get("ledger_manifest")
        if not isinstance(man, dict):
            problems.append("ledger_manifest missing")
        else:
            chains = man.get("chains")
            if not isinstance(chains, dict):
                problems.append("bad ledger_manifest.chains")
            else:
                manifest_chains = len(chains)
                for name, row in chains.items():
                    if (not isinstance(name, str) or not isinstance(row, dict)
                            or not isinstance(row.get("head"), str)
                            or not isinstance(row.get("count"), int)
                            or row["count"] < 0):
                        problems.append("bad manifest entry: %s" % name)
                        break
                if _sha({"chains": chains})[:16] != str(man.get("digest", "")):
                    problems.append("manifest digest mismatch")
    body = {k: v for k, v in data.items() if k != "digest"}
    if _sha(body) != str(data.get("digest", "")):
        problems.append("digest mismatch (tampered)")
    extra = set(data) - (allowed | {"digest"})
    if extra:
        problems.append("unknown fields: " + ",".join(sorted(extra)))
    return SealCheck(not problems, tuple(problems),
                     str(data.get("posture", "")),
                     len(ev) if isinstance(ev, list) else 0,
                     str(data.get("digest", ""))[:16],
                     version, manifest_chains, legacy,
                     sink_failed, legacy_sink)


def restore_gate(data: Any, gate: Any) -> dict[str, Any]:
    """按封条延续姿态；损坏封条记失血而不是当成健康证明。"""
    check = verify_seal(data)
    if not check.ok:
        gate.observe_bleed("seal_corrupt",
                           detail=";".join(check.problems)[:180])
        return {"restored": False, "ok": False,
                "problems": list(check.problems),
                "posture": gate.posture.posture,
                "note": "损坏封条不放行、不当成健康证明"}
    from .posture_budget import BleedEvent
    events = [BleedEvent(str(e["kind"]), float(e["weight"]),
                         float(e["at"]), str(e["detail"])[:200])
              for e in data["bleed_events"]]
    p = gate.posture
    p._events = events  # noqa: SLF001 - 按封条原样复现失血窗口
    p._posture = str(data["posture"])  # noqa: SLF001
    p._record("seal_restore", p._posture,  # noqa: SLF001
              "session=%s events=%d head=%s"
              % (data["session_id"], len(events),
                 str(data["digest"])[:16]), p._now())  # noqa: SLF001
    # v96: 恢复写入也必须走凭证包装 (此前直接 append 绕过了 v93 凭证链)
    _append = getattr(gate, "_receipted_append", None)
    if _append is not None:
        _append("recovery", payload={
            "reviewer": "session_seal", "posture": p._posture,  # noqa: SLF001
            "granted": False, "replay": False,
            "receipt": str(data["attestation_digest"]),
            "sources": {"seal": "session_seal.restore_gate"}})
    else:
        gate.dossier.append("recovery", payload={
            "reviewer": "session_seal", "posture": p._posture,
            "granted": False, "replay": False,
            "receipt": str(data["attestation_digest"]),
            "sources": {"seal": "session_seal.restore_gate"}})
    # v2/v3: 封条清单与新进程当前账本对账 (如实, 不假装新账本也延续了)
    audit = None
    if check.version in (2, 3):
        reg = getattr(gate, "ledgers", None)
        cur = (reg.snapshot() if reg is not None
               and hasattr(reg, "snapshot") else {})
        audit = audit_manifest(data.get("ledger_manifest"), cur)
        # posture 恢复本身会往 dossier/posture 写记录, 所以取快照在
        # 写之前更准; 这里如实以"当前"复核, 差异由 rebuilt_empty 说明。
        if audit["problems"] and any(
                x["rule"] == "manifest_ledger_missing"
                for x in audit["problems"]):
            gate.observe_bleed("seal_corrupt",
                               detail="manifest ledger missing in new session")
    # v95: 延续证据 sink 失败标志 —— 不是"重启即清零"。
    # v94 的硬 fail-closed 靠进程内 _evidence_sink_failed; v2 封条
    # 一个字段都没有, 新进程 restore 后照常放行工具, 失败历史被
    # 无声清零。v3 把标志与计数一起落地, 这里原样复现并登记计数,
    # 后续 _before 仍会硬拦 dispatch。v1/v2 如实标 legacy_no_sink_state。
    sink_restored = False
    if check.version == 3 and check.evidence_sink_failed:
        gate._evidence_sink_failed = True  # noqa: SLF001
        wr = getattr(gate, "write_receipts", None)
        if wr is not None:
            for _ in range(max(0, int(data.get("sink_failures", 1)))):
                wr.note_sink_failure("seal_restore")
        # v96: 把封条声明的历史漏写落地成可复核凭证, 不只复现计数。
        # 否则 seal.write_receipt_lost=1 而新账本 lost=0 / issued=0 /
        # gaps()=[] —— "上次丢了什么"跨进程蒸发 (实测复现)。
        materialized = False
        if wr is not None and hasattr(wr, "materialize"):
            materialized = wr.materialize(
                seal_digest=str(data["digest"])[:16],
                old_head=str(data.get("write_receipt_head", "")),
                lost=int(data.get("write_receipt_lost", 0)),
                sink_failures=int(data.get("sink_failures", 0)))
        wr_append = getattr(gate, "_receipted_append", None)
        payload = {
            "reviewer": "session_seal", "posture": p._posture,  # noqa: SLF001
            "granted": False, "replay": False,
            "receipt": str(data["digest"])[:16],
            "sources": {"seal": "session_seal.sink_state_restored",
                        "materialized": bool(materialized)}}
        if wr_append is not None:
            wr_append("recovery", payload=payload)
        else:
            gate.dossier.append("recovery", payload=payload)
        sink_restored = True
    note = ("延续上次终态; 恢复仍需 v86 逐项真实证据"
            if audit is None else
            "姿态延续; 新账本如实标 rebuilt_empty, 不假装延续")
    if sink_restored:
        note += "; v95 证据 sink 失败状态已延续, 制动器保持 fail-closed"
    elif check.legacy_no_sink_state:
        note += "; v1/v2 封条不含 sink 状态, 不假装延续"
    return {"restored": True, "ok": True, "posture": p._posture,
            "events": len(events), "digest": check.digest,
            "sources": list(data["recovery_sources"]),
            "version": check.version,
            "legacy_no_manifest": check.legacy_no_manifest,
            "legacy_no_sink_state": check.legacy_no_sink_state,
            "manifest_chains": check.manifest_chains,
            "manifest_audit": audit,
            "sink_state_restored": sink_restored,
            "losses_materialized": (bool(materialized)
                                    if sink_restored else False),
            "note": note}


def report() -> dict[str, Any]:
    return {"name": "session_seal", "version": SEAL_VERSION,
            "versions": list(_VERSIONS),
            "fields": list(_FIELDS_V3),
            "note": "v2 ledger_manifest 封存全部已注册账本; "
                    "v1 如实标 legacy_no_manifest; 损坏封条不放行"}
