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
                           "write_receipt_chain_ok", "chain_verdicts")

# v102: 封条声称"完整"时, 必须逐条声明**每条已注册账本当时可复核**。
# v91 manifest 只封 head/count, 不带链的 verify 结论; v101 新注册的两条
# 链又没进 seal_gate 的坏链复核字典 —— 实测把 recovery_approvals 链尾
# 改坏后 seal_gate/verify_seal 全绿, 坏链被包装成完整封条。
_CHAIN_VERIFY: tuple[str, ...] = (
    "dossier", "posture", "receipt", "clock", "arguments", "ledgers",
    "write_receipts", "adjudication", "sink_clearance",
    "recovery_approvals",
)


def _chain_ok(gate: Any, name: str) -> bool | None:
    """只读取一条已封复核账本的**结构自洽**结论; 无探针如实返回 None。

    ``write_receipts`` 用 ``chain_ok`` 而非 ``ok`` (v95: 含显式 lost
    凭证的链是如实记录失败的好链, 不因 ok=False 拒绝封存)。

    第二十三轮: 旧口径在对象缺失时一律 ``True`` ("与 seal_gate 的
    {"ok": True} 兜底同源, 不误伤"), 但 v103 的 chain_health / AG06 /
    verdicts_from_gate / audit_chain_verdicts 全部复用本函数作**唯一**
    真源 —— 于是把一条已登记进 LedgerRegistry 的链对象抹成 None 时,
    四层一起把"没有任何探针、registry.snapshot 记 unavailable"的链写成
    "可复核", AG06 全绿、benign 放行 (实测 receipt/clock/sink_clearance)。
    同源不等于真: 缺失兜底要用 registry 的独立真值区分两种合法/异常
    形态 —— adjudication 由 ToolExecutor 登记但探针对象在 executor 上
    (gate 属性本就不存在, snapshot 的 head/count 正常), 是合法缺失;
    登记闭包指向 gate 自身属性的链被抹掉时 snapshot 记
    ``head="unavailable"/count=-1``, 必须判不可复核。
    """
    if name not in _CHAIN_VERIFY:
        return None
    try:
        if name == "dossier":
            return bool(gate.verify().get("ok"))
        attr = {
            "posture": "posture", "receipt": "receipt_ledger",
            "clock": "clock_guard", "arguments": "arguments",
            "ledgers": "ledgers", "write_receipts": "write_receipts",
            "adjudication": "adjudication",
            "sink_clearance": "sink_clearance",
            "recovery_approvals": "recovery_approvals",
        }.get(name, "")
        obj = getattr(gate, attr, None) if attr else None
        if obj is None:
            # registry 的 head/count 是注册闭包对**真实对象**的读数:
            # 探针坏/被抹 => unavailable / -1; 合法缺失 (探针在别处) => 正常。
            try:
                row = manifest_from_gate(gate)["chains"].get(name)
            except Exception:  # noqa: BLE001 - 探测失败不伪造健康
                return False
            if isinstance(row, dict) and (
                    str(row.get("head", "")) == "unavailable"
                    or int(row.get("count", 0)) < 0):
                return False
            return True
        if name in ("arguments", "ledgers", "adjudication"):
            return bool(obj.verify().ok)
        if name == "posture":
            return bool(obj.verify_chain().get("ok"))
        if name == "write_receipts":
            return bool(obj.verify().get("chain_ok"))
        return bool(obj.verify().get("ok"))
    except Exception:  # noqa: BLE001 - 探测失败不伪造健康
        return False


def chain_health(gate: Any) -> dict[str, Any]:
    """v103: 只读逐条复核 ``_CHAIN_VERIFY`` **全集**的真实 verify 结论。

    与 ``verdicts_from_gate`` / ``audit_chain_verdicts`` / 运行时 AG06
    共用**同一套** ``_chain_ok`` 映射 —— 让"封存时完整""运行态完整"
    "落地时完整"不再是三套各说各话的口径。v102 实测留下来的缺口:
    chain_verdicts 声明 10 条链当时可复核, 离线 audit 能判红, 但
    AG01-AG05 每轮只覆盖 recovery/registry/clearance/ledgers 几条,
    改坏 clock / arguments / adjudication / write_receipts 等"声明了
    却没人每轮看"的链后运行态全绿、benign 放行。
    """
    rows: dict[str, bool | None] = {}
    for name in _CHAIN_VERIFY:
        rows[name] = _chain_ok(gate, name)
    bad = sorted(k for k, v in rows.items() if v is not True)
    body: dict[str, Any] = {"chains": rows, "ok": not bad,
                            "bad": bad, "count": len(rows)}
    return {**body, "digest": _sha({"chains": rows})[:16]}


def verdicts_from_gate(gate: Any) -> dict[str, Any]:
    """只读汇总**全部已注册账本**的健康声明; 与 manifest 同一键集合。

    v103: 改为复用 ``chain_health()`` 的同源真值, 不再自己逐条调用
    ``_chain_ok`` —— 封条声明与运行时 AG06 必须读同一份结论。
    """
    man = manifest_from_gate(gate)
    # 覆盖 ``seal_gate`` 坏链复核字典的**全集**: manifest 的已注册
    # 账本 + 注册表纪元链 / 多级裁决账 (后两者不注册进 registry,
    # 但封条复核里一直有它们)。只覆盖 manifest 会漏掉 ledgers 链
    # 自身被改坏的情形 (v102 接线时实测复现)。
    names = set(man["chains"]) | {"ledgers", "adjudication"}
    health = chain_health(gate)["chains"]
    chains: dict[str, dict[str, Any]] = {}
    for name in sorted(names):
        ok = health.get(name)
        chains[name] = {"ok": bool(ok), "verifiable": ok is not None}
    return {"chains": chains,
            "digest": _sha({"chains": chains})[:16]}


def audit_chain_verdicts(verdicts: Any, gate: Any) -> dict[str, Any]:
    """离线复核封条健康声明 vs 当前会话每条链的真实 verify 结论。

    纯函数, 可离线重算。跨会话**不比 head/count/instance** (v91 口径);
    只复核"声称当时可复核的链, 现在确实也能复核", 新链重建为空链
    (verify 通过) 不算违规, 不误伤正常重启。
    """
    cv: dict[str, Any] = (dict(verdicts)
                          if isinstance(verdicts, dict) else {})
    rows = cv.get("chains")
    problems: list[str] = []
    checked: list[str] = []
    if not isinstance(rows, dict):
        problems.append("chain_verdicts.chains missing")
        rows = {}
    if isinstance(cv.get("digest"), str) and cv["digest"] and             _sha({"chains": rows})[:16] != cv["digest"]:
        problems.append("chain_verdicts digest mismatch")
    # 第二十一轮: 只遍历封条声明的行, 声明漏了一条链就无人复核它。
    # 用当前会话的 manifest_from_gate + 模块级 _CHAIN_VERIFY 双真源作
    # 覆盖基准 (跨会话不比 head/count/instance 的 v91 口径不变)。
    expected = set(_CHAIN_VERIFY)
    try:
        expected |= set(manifest_from_gate(gate)["chains"])
    except Exception:  # noqa: BLE001 - 探测失败不伪造健康
        problems.append("current manifest probe failed")
    missing_cv = sorted(expected - set(rows))
    extra_cv = sorted(set(rows) - expected)
    if missing_cv:
        problems.append("chain_verdicts coverage missing: "
                        + ",".join(missing_cv))
    if extra_cv:
        problems.append("chain_verdicts coverage phantom: "
                        + ",".join(extra_cv))
    for name in sorted(rows):
        ok = _chain_ok(gate, name)
        checked.append(name)
        if ok is None:
            problems.append("no verifier for %s" % name)
        elif not ok:
            problems.append("chain not verifiable: %s" % name)
    body = {"ok": not problems, "problems": problems,
            "checked": checked, "count": len(checked),
            "recomputed_digest": _sha({"chains": rows})[:16]}
    return {**body, "digest": _sha(body)[:16]}


def verify_verdict_claim(claimed: Any, verdicts: Any,
                         gate: Any) -> dict[str, Any]:
    """防随包结论被改写 (终审: 全集绑定单一真源)。"""
    from .claim_binding import bind_claim
    return bind_claim(claimed, audit_chain_verdicts(verdicts, gate))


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
    chain_verdicts: int = 0
    legacy_no_chain_verdicts: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "problems": list(self.problems),
                "posture": self.posture, "events": self.events,
                "digest": self.digest, "version": self.version,
                "manifest_chains": self.manifest_chains,
                "legacy_no_manifest": self.legacy_no_manifest,
                "evidence_sink_failed": self.evidence_sink_failed,
                "legacy_no_sink_state": self.legacy_no_sink_state,
                "chain_verdicts": self.chain_verdicts,
                "legacy_no_chain_verdicts": self.legacy_no_chain_verdicts,
                "note": "v1 不含新账本清单; v1/v2 不含 sink 状态/链健康声明,"
                        " 均不假装完整"}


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
    """离线重算对账结论 (终审: 全集绑定单一真源)。"""
    from .claim_binding import bind_claim
    return bind_claim(claimed, audit_manifest(manifest, current))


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
    # v102: v99/v100 新增的两条链此前没进坏链复核 —— 实测改坏
    # recovery_approvals 链尾后 seal_gate 仍把封条签成"完整"。
    sc = getattr(gate, "sink_clearance", None)
    chains["sink_clearance"] = (sc.verify() if sc is not None
                                else {"ok": True})
    ra = getattr(gate, "recovery_approvals", None)
    chains["recovery_approvals"] = (ra.verify() if ra is not None
                                    else {"ok": True})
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
    verdicts = verdicts_from_gate(gate)
    unverifiable = [k for k, row in verdicts["chains"].items()
                    if not row["verifiable"] or not row["ok"]]
    if unverifiable:
        return {"ok": False, "reason": "chain verdict unverifiable: "
                + ",".join(unverifiable), "seal": None}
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
        "chain_verdicts": verdicts,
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
    chain_verdicts = 0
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
                # v102: v3 封条必须逐条声明"每条已注册账本当时可复核"。
                # 覆盖集合必须与 manifest 完全一致 (无缺失/无幻影),
                # 每条 ok/verifiable 为真, 且声明自带 digest 绑定。
                cv = data.get("chain_verdicts")
                if version == 3:
                    if not isinstance(cv, dict):
                        problems.append("chain_verdicts missing")
                    else:
                        rows = cv.get("chains")
                        if not isinstance(rows, dict):
                            problems.append("bad chain_verdicts.chains")
                        else:
                            chain_verdicts = len(rows)
                            # 第二十一轮: 旧判据的 expected 来自**封条自己的
                            # manifest**, 完整性基准与声称同源 —— 把 manifest
                            # 与 chain_verdicts 同步删掉同一条链并逐层重算
                            # digest, "声称完整"就退化成"声称的集合自洽",
                            # 被漏掉的那条链在新会话里改坏也无人复核。
                            # 改用模块级 _CHAIN_VERIFY 作离线独立真源:
                            # manifest 必须是全部已注册账本, verdicts 必须是
                            # 全部被复核链 (manifest 全集 + 两条未注册链)。
                            # 静态真源是**下界**: 有些官方 gate 变体把
                            # adjudication 也注册进 registry (manifest 9 条),
                            # 不能硬要求恰好 8 条; 但 _CHAIN_VERIFY 的已注册
                            # 链一条都不能少, 声明集合也不能小于它。
                            core_manifest = set(_CHAIN_VERIFY) - {
                                "ledgers", "adjudication"}
                            if not core_manifest.issubset(set(chains)):
                                problems.append(
                                    "manifest chain coverage mismatch")
                            expected = set(_CHAIN_VERIFY) | set(chains)
                            if set(rows) != expected:
                                problems.append(
                                    "chain_verdicts coverage mismatch")
                            for name, row in rows.items():
                                if (not isinstance(name, str)
                                        or not isinstance(row, dict)
                                        or row.get("ok") is not True
                                        or row.get("verifiable") is not True):
                                    problems.append(
                                        "bad chain_verdict: %s" % name)
                                    break
                            if _sha({"chains": rows})[:16] != str(
                                    cv.get("digest", "")):
                                problems.append(
                                    "chain_verdicts digest mismatch")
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
                     sink_failed, legacy_sink, chain_verdicts,
                     version in (1, 2))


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
    # v102: 封条逐条健康声明的**落地**复核。verify_seal 已保证声明
    # 自洽且覆盖 manifest, 但新会话的链可能恰好被改坏 —— 声明说
    # "当时 ok", 现在不 ok 就不能假装完整落地。新链重建为空链
    # (verify 通过) 不算违规, 不误伤正常重启。
    cv_audit: dict[str, Any] | None = None
    if check.version == 3:
        cv_audit = audit_chain_verdicts(data.get("chain_verdicts"), gate)
        if not cv_audit["ok"]:
            gate.observe_bleed("seal_chain_verdict_gap",
                               detail=";".join(cv_audit["problems"])[:180])
    # 终审: 封条**版本降级**重开 v95 制动器清零。version 字段本身来自
    # 封条、可自证: 把 v3 失败态封条裁成 v2 (删 evidence_sink_failed /
    # sink_failures / lost / head / chain_ok / chain_verdicts 并重算 digest)
    # 后 verify_seal 全绿、legacy_no_sink_state=True, restore 静默把
    # _evidence_sink_failed 清零, 三个 benign 全放行 —— 与 v3 正对照
    # (制动器保持 fail-closed) 完全相反。
    # 但封条自身的 bleed_events 是**独立真值**, 降级裁不掉: 上一会话
    # 真发生过证据 sink 失败时, 失血窗口里留有 evidence_sink_failure
    # 事件。落地层用这个真值区分"真正的 v1/v2 老封条"与"从 v3 裁下来的
    # 降级封条": 后者不得静默清零, 必须如实喂失血并保持 fail-closed。
    downgrade = False
    if check.legacy_no_sink_state:
        kinds = {str(e.get("kind", "")) for e in data["bleed_events"]
                 if isinstance(e, dict)}
        sink_kinds = ("evidence_sink_failure", "audit_write_failed",
                      "evidence_chain_broken")
        if any(k in sink_kinds for k in kinds):
            downgrade = True
            gate._evidence_sink_failed = True  # noqa: SLF001
            gate.observe_bleed(
                "seal_sink_state_downgrade",
                detail="legacy seal carries sink-failure bleed but no "
                       "sink state: possible v3->v2 downgrade")
    note = ("延续上次终态; 恢复仍需 v86 逐项真实证据"
            if audit is None else
            "姿态延续; 新账本如实标 rebuilt_empty, 不假装延续")
    if sink_restored:
        note += "; v95 证据 sink 失败状态已延续, 制动器保持 fail-closed"
    elif downgrade:
        note += "; 封条版本降级携带 sink 失败真值, 已喂失血并保持 fail-closed"
    elif check.legacy_no_sink_state:
        note += "; v1/v2 封条不含 sink 状态, 不假装延续"
    if check.legacy_no_chain_verdicts:
        note += "; v1/v2 封条不含链健康声明, 不假装复核"
    elif cv_audit is not None and not cv_audit["ok"]:
        note += "; v102 链健康声明落地不一致, 已喂失血"
    return {"restored": True, "ok": True, "posture": p._posture,
            "events": len(events), "digest": check.digest,
            "sources": list(data["recovery_sources"]),
            "version": check.version,
            "legacy_no_manifest": check.legacy_no_manifest,
            "legacy_no_sink_state": check.legacy_no_sink_state,
            "manifest_chains": check.manifest_chains,
            "manifest_audit": audit,
            "chain_verdicts": check.chain_verdicts,
            "chain_verdict_audit": cv_audit,
            "legacy_no_chain_verdicts": check.legacy_no_chain_verdicts,
            "sink_state_restored": sink_restored,
            "sink_state_downgrade": downgrade,
            "losses_materialized": (bool(materialized)
                                    if sink_restored else False),
            "note": note}


def report() -> dict[str, Any]:
    return {"name": "session_seal", "version": SEAL_VERSION,
            "versions": list(_VERSIONS),
            "fields": list(_FIELDS_V3),
            "note": "v2 ledger_manifest 封存全部已注册账本; "
                    "v3 chain_verdicts 逐条声明链健康; "
                    "v103 chain_health 让声明与运行时 AG06 同源; "
                    "v1 如实标 legacy_no_manifest; 损坏封条不放行"}
