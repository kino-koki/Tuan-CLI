# -*- coding: utf-8 -*-
"""多级闸门裁决账：链内自洽之外，还要证明"每一级都真的按序说话了"。

v87 的 ``grant_dispatch`` 对账的是"闸门允许过的决策集合 vs 真实
dispatch 序列"（**外部**真值）；但主链上还有一层没人管的事：
``_security_gate_check`` → ``_sandbox_gate_check`` →
``_execution_gate_check`` → ``_dispatch`` 是**多级串联**，现有证据
只覆盖后两级（execution gate 的 dossier / effect 回执）。如果某条
路径跳过统一安全闸门直奔执行闸门，或某级拒绝后仍出现后级放行，
链内哈希、姿态预算、grant_dispatch 都可能依然自洽 —— 因为
grant_dispatch 看的是"授权 vs dispatch"，不检查**裁决的阶段序列**。

本模块把"哪一级在什么顺序说了什么"压成一条可离线复核的账：

- ``STAGES = ("security", "execution", "dispatch")`` 是声明式单一真源；
  ``note(tool, stage, allowed, reason="")`` 写 sha256 链
  (seq/prev/hash/tool/stage/allowed/reason)；
- ``verify()`` 除链内复核外，按 tool 分组校验 5 条阶段不变量：
  * ``unknown_stage`` —— 未知阶段；
  * ``stage_skipped`` —— 缺 security 却出现 execution/dispatch；
  * ``stage_reordered`` —— 阶段序号非递增（含重复阶段）；
  * ``deny_overridden`` —— 任一级拒绝后仍出现更后阶段；
  * ``dispatch_unadjudicated`` —— dispatch 缺前置裁决；
- 违规逐条带 tool / stage / remedy，`digest` 覆盖 verdict，
  ``verify_claim()`` 离线重算检查随包结论没被事后改写；
- ``bleed_sink`` 可选绑定（``ExecutionGate.observe_bleed``），
  ``note`` 发现违规时喂回 ``gate_stage_gap`` 失血，把传感器接回
  制动器；未绑定时保持纯账本，不影响主链控制流。

诚实边界：只记录调用方**如实登记**的阶段，不自己截获 dispatch；
不证明某级内部逻辑正确、不重新执行工具；``allowed=True`` 只表示
"这一级没拦"，不等于全局安全；链是进程内账本，不落盘、不跨进程。

用法::

    led = AdjudicationLedger()
    led.note("probe", "security", True)
    led.note("probe", "execution", True)
    led.note("probe", "dispatch", True)
    led.verify()["ok"], led.report()
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

STAGES: tuple[str, ...] = ("security", "execution", "dispatch")
from .chain_atomicity import chain_lock, writer_tag

_STATES = ("consistent", "gap")


def _sha(obj: Any) -> str:
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True)
class StageVerdict:
    ok: bool = False
    state: str = "gap"
    violations: tuple[dict[str, str], ...] = ()
    groups: int = 0
    digest: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "state": self.state,
                "violations": [dict(x) for x in self.violations],
                "groups": self.groups, "digest": self.digest,
                "note": "阶段序列复核; 不证明某级内部逻辑正确"}


class AdjudicationLedger:
    """多级闸门裁决序列账；只读复核 + 可选失血注入。"""

    name = "adjudication_ledger"

    def __init__(self, *, bleed_sink: Any = None) -> None:
        self.chain: list[dict[str, Any]] = []
        # v90: 并行路径下 note() 会被多线程同时调用; 单条写入必须原子
        self._lock = chain_lock()
        self.bleed_sink = bleed_sink
        self.stats = {"notes": 0, "denies": 0, "violations": 0,
                      "bleeds": 0}
        # 分组按**调用实例**而非工具名: 同一工具被多次调用时,
        # 若按 tool 分组会把多次 security 记录误判成 stage_reordered。
        # 每次必经的 security 阶段自动开新 inv (篡改 inv 会被 hash 校验抓到)。
        self._inv = 0
        # v90: (tool, writer) -> 当前打开的调用实例。并发下若只把
        # "_inv 自增" 放进锁、后续阶段仍读全局 _inv, 一个调用的
        # security 会拿到 inv=16 而它的 execution 读到别的线程推到
        # 的 inv=20 —— 分组错乱并被误判 stage_skipped (实测复现)。
        self._open: dict[tuple[str, str], int] = {}
        self.last_verdict: StageVerdict | None = None

    @property
    def lock(self) -> Any:
        return self._lock

    def note(self, tool: str, stage: str, allowed: bool,
             *, reason: str = "") -> StageVerdict:
        """登记一级裁决；违规时可选喂回失血（不改控制流）。

        v90: 单条写入原子 + 实例按 (tool, writer) 归属; 失血回调在
        锁外调用, 避免与 ExecutionGate._lock 形成锁序倒置。
        """
        with self._lock:
            w = writer_tag()
            key = (str(tool), w)
            if str(stage) == STAGES[0]:
                self._inv += 1
                self._open[key] = self._inv
            cur_inv = int(self._open.get(key, 0))
            body: dict[str, Any] = {
                "seq": len(self.chain) + 1, "inv": cur_inv,
                "tool": str(tool),
                "stage": str(stage), "allowed": bool(allowed),
                "reason": str(reason)[:160], "writer": w}
            prev = str(self.chain[-1]["hash"]) if self.chain else "0" * 64
            body["prev_hash"] = prev
            body["hash"] = _sha({"prev": prev, **{k: v for k, v in
                                                   body.items()
                                                   if k != "prev_hash"}})
            self.chain.append(body)
            self.stats["notes"] += 1
            if not allowed:
                self.stats["denies"] += 1
        v = self.verify()
        self.last_verdict = v
        if not v.ok:
            self.stats["violations"] += len(v.violations)
            if self.bleed_sink is not None:
                try:
                    self.bleed_sink(
                        "gate_stage_gap",
                        detail=(";".join(x["rule"] + ":" + x["tool"]
                                         for x in v.violations))[:180])
                    self.stats["bleeds"] += 1
                except Exception:  # noqa: BLE001 - 证据层异常不阻断主链
                    pass
        return v

    def verify(self) -> StageVerdict:
        """离线复核链内 + 阶段不变量，逐条给 remedy。"""
        prev = "0" * 64
        groups: dict[str, list[dict[str, Any]]] = {}
        problems: list[dict[str, str]] = []
        with self._lock:
            rs = [dict(x) for x in self.chain]
        for i, r in enumerate(rs):
            if not isinstance(r, dict):
                problems.append({"rule": "non_dict", "tool": "",
                                 "stage": "seq%d" % i,
                                 "remedy": "重算链; 拒绝非 dict 记录"})
                continue
            seq = int(r.get("seq", -1))
            if seq != i + 1:
                problems.append({"rule": "seq_gap", "tool": "",
                                 "stage": "seq%d" % i,
                                 "remedy": "重算 seq 连续性"})
            if str(r.get("prev_hash", "")) != prev:
                problems.append({"rule": "chain_break", "tool": "",
                                 "stage": "seq%d" % i,
                                 "remedy": "重算 prev/hash 链"})
            body = {k: v for k, v in r.items() if k not in ("hash",
                                                             "prev_hash")}
            if _sha({"prev": prev, **body}) != str(r.get("hash", "")):
                problems.append({"rule": "hash_mismatch", "tool": "",
                                 "stage": "seq%d" % i,
                                 "remedy": "离线重算 digest, 拒绝改写记录"})
            prev = str(r.get("hash", prev))
            stage = str(r.get("stage", ""))
            tool = str(r.get("tool", ""))
            inv = str(r.get("inv", ""))   # 缺失时 hash 已判红, 分组仍可复核
            if stage not in STAGES:
                problems.append({"rule": "unknown_stage", "tool": tool,
                                 "stage": stage,
                                 "remedy": "阶段必须在 STAGES 声明式真源内"})
                continue
            groups.setdefault("%s#%s" % (tool, inv), []).append(r)
        for _key, rows in groups.items():
            tool = str(rows[0].get("tool", "")) if rows else ""
            idxs = [STAGES.index(str(x.get("stage", "")))
                    for x in rows if str(x.get("stage", "")) in STAGES]
            seen_deny = -1
            for j, x in enumerate(rows):
                st = str(x.get("stage", ""))
                k = STAGES.index(st)
                if j > 0 and k <= idxs[j - 1]:
                    problems.append({
                        "rule": "stage_reordered", "tool": tool,
                        "stage": st,
                        "remedy": "阶段序号必须严格递增, 不得重复/倒置"})
                if st != "security" and 0 not in idxs[:j + 1]:
                    problems.append({
                        "rule": "stage_skipped", "tool": tool,
                        "stage": st,
                        "remedy": "先过 security 统一闸门, 不得跳级"})
                if x.get("allowed") is False:
                    seen_deny = max(seen_deny, k)
                elif seen_deny >= 0 and k > seen_deny:
                    problems.append({
                        "rule": "deny_overridden", "tool": tool,
                        "stage": st,
                        "remedy": "任一级拒绝后不得出现更后阶段放行"})
                if st == "dispatch" and not any(
                        str(y.get("stage", "")) in ("security", "execution")
                        for y in rows[:j]):
                    problems.append({
                        "rule": "dispatch_unadjudicated", "tool": tool,
                        "stage": st,
                        "remedy": "dispatch 前必须有前置裁决记录"})
        # 同一 rule/tool/stage 去重, 避免重复 note 刷屏
        uniq: list[dict[str, str]] = []
        seen: set[str] = set()
        for p in problems:
            key = "|".join((p["rule"], p["tool"], p["stage"]))
            if key not in seen:
                seen.add(key)
                uniq.append(p)
        ok = not uniq
        # 签名必须绑定**真实裁决序列**: 只盖 verdict 会让 clean 与
        # normal_deny 等不同序列算出同一 digest, 证明不了"看了哪条链"。
        seq_rows = [{"inv": str(r.get("inv", "")),
                     "tool": str(r.get("tool", "")),
                     "stage": str(r.get("stage", "")),
                     "allowed": bool(r.get("allowed"))}
                    for r in rs if isinstance(r, dict)]
        head = str(rs[-1].get("hash", ""))[:16] if rs else ""
        verdict_state = "consistent" if ok else "gap"
        verdict_body: dict[str, Any] = {
            "ok": ok, "state": verdict_state, "violations": uniq,
            "groups": len(groups), "seq": seq_rows, "head": head}
        return StageVerdict(ok, verdict_state, tuple(uniq), len(groups),
                            _sha(verdict_body)[:16])

    def verify_claim(self, claimed: Any) -> dict[str, Any]:
        """离线重算随包结论，检查没被事后改写。"""
        v = self.verify()
        c = dict(claimed) if isinstance(claimed, dict) else {}
        problems: list[str] = []
        if c.get("digest") != v.digest:
            problems.append("digest mismatch")
        if bool(c.get("ok")) != v.ok:
            problems.append("ok mismatch")
        if list(c.get("violations") or []) != [dict(x) for x in
                                               v.violations]:
            problems.append("violations mismatch")
        return {"ok": not problems, "problems": problems,
                "recomputed": v.to_dict()}

    def report(self) -> dict[str, Any]:
        return {"name": self.name, "stages": list(STAGES),
                "stats": dict(self.stats),
                "last": (self.last_verdict.to_dict()
                         if self.last_verdict is not None else None),
                "chain": [dict(x) for x in self.chain],
                "verify": self.verify().to_dict(),
                "note": "只记录如实登记的阶段; 不证明某级内部逻辑正确"}


def report() -> dict[str, Any]:
    return {"name": "adjudication_ledger", "stages": list(STAGES),
            "note": "多级裁决序列复核, 与 grant_dispatch 的外部真值对账互补"}
