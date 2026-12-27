# -*- coding: utf-8 -*-
"""证据写入回执账本：链内自洽 ≠ 没有漏写，元失血也不许被静默吞掉。

v86–v93 造了七条各自防篡改的链，但有个**实测复现**的盲区：把
``DecisionDossier.append`` 在写 ``effect`` 回执时注入成抛异常，
``after_tool`` 的 ``except`` 喂一次 ``evidence_chain_broken`` 失血后
就结束了；接着看证据层自己——

    dossier.verify()        ok=True   (链内 hash/seq 自洽)
    ledgers.verify()        ok=True   (head/count 与实际一致)
    anchor_ledgers()        ok=True   (没有"本该 +1"的真值)
    arguments/adjudication  ok=True

**所有可离线复核的证据都说"完整"，而 effect 回执确实丢了。**
因为每条链只知道自己**实际**写了什么，没有任何一层持有
"调用方期望写几条"的独立真值。v90 的 ``batch_conservation`` 是并行
批次的聚合计数，定位不到**具体哪一次写入丢了**，也不覆盖串行路径、
不覆盖 ``observe_bleed`` 自己的姿势回执；v89 的 registry 比较的是
两次实际快照，期望值缺失时无从判红。

本模块给五层：

1. **Append-only 因果凭证链**：``issue()`` 在**每次证据写入之前**
   追加一条 ``issue`` 记录（component / kind / expected_len / writer）；
   ``confirm(seq, actual_len)`` / ``lose(seq, exc_kind)`` 追加一条
   ``settlement`` 记录指回它。链只追加、绝不就地改 hash —— 否则落定
   一条凭证会让后续记录的 ``prev_hash`` 全部失效。sha256 链可离线
   复核，**每条写入都有凭证**：漏写不是"少了一条记录"这种看不出来
   的事，而是一条显式 ``lost`` settlement 带具体 seq 与异常类型。
2. ``verify()`` 做链内复核 + 状态机一致性 + **期望/实际链长对账**；
   ``gaps()`` 给出丢失明细（component / kind / seq / exc_kind），
   ``digest`` 绑定真实凭证序列，``verify_claim()`` 防结论被改写。
   诚实边界：别的链全绿时**不假装它们坏了**，只如实报"本链漏写 N 条"。
3. **v94 补的静默丢弃**：``append`` 返回 ``None`` 不抛异常时,
   ``expected_len`` 与写入后真实记录数不等 —— v93 只在离线
   ``verify()`` 留一条 ``expected_len_mismatch``, 当轮却是
   ``lost=0`` / 无失血 / 姿态 normal / dispatch 照走。本模块把
   ``lose(..., "silent_drop", actual_len=...)`` 与 ``note_sink_failure()``
   接成实时口径, ``verify()`` 额外报 ``silent_drop`` /
   ``sink_failure_active``。

4. **v96 历史漏写落地** (``materialize()``): v95 restore 复现了标志
   与计数却没复现凭证, 封条说 ``write_receipt_lost=1``、新账本
   ``lost=0`` / ``issued=0`` / ``gaps()=[]``。追加 ``restored_loss``
   append-only 凭证把封条 digest / 旧链 head / 漏写数 / 失败计数钉进
   新链可离线复核; 同一封条只落地一次; **历史摘要不冒充本会话真实
   漏写** (``lost`` 仍只统计 settlement)。``RestoreFidelity``
   (``core/restore_fidelity.py``) 再做"封条声明 vs 新进程实际"的
   跨层不变量对账。

5. **元账本自身失败不静默**：``issue()`` / ``confirm()`` / ``lose()``
   自身抛异常时 ``meta_failures`` 计数（进程内 int，不依赖任何链），
   并返回 ``meta_failure=True``；主链据此把 ``_guard_healthy=False``
   并 fail-closed。这是"传感器坏了谁来看传感器"的最后一招，
   不用凭证链去证明凭证链自己没坏。

元失血去重由 ``SinkBleedWindow`` 承担：同 component 连续失败只喂一次
``evidence_sink_failure`` 失血，但**每条丢失写入仍逐条记凭证**，
不是"记一次就完"。

用法::

    from tuan_cli.core.evidence_write_receipt import WriteReceiptLedger
    led = WriteReceiptLedger()
    seq, bad = led.issue("dossier", "effect", expected_len=expected)
    try:
        dossier.append("effect", ...)
    except Exception as exc:
        led.lose(seq, type(exc).__name__)
    else:
        led.confirm(seq, len(dossier.records()))
    v = led.verify(); v["ok"], v["lost"], led.gaps()
"""
from __future__ import annotations

import hashlib
import json
import threading
from typing import Any

_KINDS = ("issue", "settlement", "restored_loss")
_STATES = ("confirmed", "lost")
# v96: 历史漏写落地凭证的结构规则 (进 structural_problems -> 影响 chain_ok)
_RESTORED_RULES = ("duplicate_restored_seal", "bad_restored_seal",
                   "restored_state_inconsistent")
# v95: 「链内结构自洽」与「没有漏写」必须分开。
# 结构性问题是链坏了 (不可封存); 事件性问题是链如实记下了漏写
# (链本身完全自洽, 可以也应该封存 —— 否则失败状态无法跨进程落地)。
_EVENT_RULES = frozenset(("lost_write", "silent_drop", "sink_failure_active"))
_RULE_META_FAILURE = "meta_ledger_failure"
_REMEDIES = {
    "missing_confirm": "issue 无 settlement: 核对写入是否真的发生",
    "orphan_settlement": "settlement 指向不存在的 issue",
    "duplicate_settlement": "同一 issue 被重复落定",
    "expected_len_mismatch": "confirm 的实际链长与期望不符 (floor 模式下低于下界)",
    "lost_write": "证据写入失败: 链内自洽不覆盖漏写, 须按 component 复核",
    "silent_drop": "append 返回 None 静默丢弃: 不抛异常也会漏写, 必须 fail-closed",
    "sink_failure_active": "证据 sink 已失败过: 必须 fail-closed, 不能只降到 degraded",
    "meta_ledger_failure": "凭证账本自身异常: 必须 fail-closed, 不静默",
    "duplicate_restored_seal": "同一封条的历史漏写不得重复落地",
    "bad_restored_seal": "历史漏写凭证字段格式非法",
    "restored_state_inconsistent": "封条声称漏写却无失败计数",
}


def _hex16(value: Any) -> bool:
    s = str(value or "")
    return len(s) == 16 and all(c in "0123456789abcdef" for c in s)


def _sha(obj: Any) -> str:
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


class WriteReceiptLedger:
    """逐次证据写入的因果凭证链（进程内，显式 opt-in 落盘由调用方决定）。"""

    name = "evidence_write_receipt"

    def __init__(self) -> None:
        self.chain: list[dict[str, Any]] = []
        self._lock = threading.RLock()
        self._meta_failures = 0
        # v94: 证据 sink 失败标志 —— 进程内 int, 不依赖任何链。
        # degraded 仍允许 benign dev commands, 光靠姿态预算不够硬。
        self._sink_failures = 0
        self.stats: dict[str, int] = {
            "issued": 0, "confirmed": 0, "lost": 0,
            "meta_failures": 0, "sink_failures": 0,
        }

    @property
    def meta_failures(self) -> int:
        return self._meta_failures

    @property
    def sink_failures(self) -> int:
        return self._sink_failures

    def note_sink_failure(self, exc_kind: str = "") -> int:
        """登记一次证据 sink 失败; 返回累计次数。

        独立于凭证链的进程内计数, 与 ``meta_failures`` 同口径:
        不用链去证明"链有没有在记失败"。
        """
        self._sink_failures += 1
        self.stats["sink_failures"] = self._sink_failures
        return self._sink_failures

    @property
    def lock(self) -> Any:
        return self._lock

    def _append(self, body: dict[str, Any]) -> int:
        """锁内单条原子追加；返回本条 seq。"""
        from .chain_atomicity import writer_tag
        with self._lock:
            seq = len(self.chain) + 1
            row: dict[str, Any] = {"seq": seq, "writer": writer_tag(),
                                   **body}
            prev = (str(self.chain[-1]["hash"])
                    if self.chain else "0" * 64)
            row["prev_hash"] = prev
            row["hash"] = _sha({"prev": prev, **{k: v for k, v in
                                                  row.items()
                                                  if k != "prev_hash"}})
            self.chain.append(row)
        return seq

    def issue(self, component: str, kind: str, *,
              expected_len: int) -> tuple[int, bool]:
        """写入**之前**发票；返回 ``(issue_seq, meta_failure)``。

        ``meta_failure=True`` 表示凭证账本自身坏了 —— 调用方必须据此
        fail-closed，而不是把"没法发凭证"当成"写入会照常成功"。
        """
        try:
            seq = self._append({"kind": "issue",
                                "component": str(component),
                                "write_kind": str(kind),
                                "expected_len": int(expected_len)})
            self.stats["issued"] += 1
            return seq, False
        except Exception:  # noqa: BLE001 - 元账本异常绝不静默
            self._meta_failures += 1
            self.stats["meta_failures"] = self._meta_failures
            return 0, True

    def _settle(self, issue_seq: int, *, state: str,
                actual_len: int | None = None,
                exc_kind: str = "", floor: bool = False) -> bool:
        try:
            self._append({"kind": "settlement",
                          "issue_seq": int(issue_seq),
                          "state": state,
                          "actual_len": (int(actual_len)
                                         if actual_len is not None else -1),
                          "exc_kind": str(exc_kind)[:120],
                          "floor": bool(floor)})
            return True
        except Exception:  # noqa: BLE001
            self._meta_failures += 1
            self.stats["meta_failures"] = self._meta_failures
            return False

    def confirm(self, issue_seq: int, actual_len: int,
                *, floor: bool = False) -> bool:
        """写入成功后落定；把实际序号/链长钉进凭证，供离线对账。

        ``floor=True`` (v94) 用于**并发**写入: ``actual_len`` 是本次
        写入自己的 ``rec.seq``, ``expected_len`` 只是"必须大于写入前
        记录数"的下界。多个写入交织时全局 ``length()`` 会被别的线程
        推高, 用相等比较会把正常并发误判成 ``silent_drop``。
        """
        ok = self._settle(issue_seq, state="confirmed",
                          actual_len=int(actual_len), floor=floor)
        if ok:
            self.stats["confirmed"] += 1
        return ok

    def lose(self, issue_seq: int, exc_kind: str = "",
             actual_len: int = -1, *, floor: bool = False) -> bool:
        """写入失败后落定；漏写变成一条**显式可复核**的凭证。

        ``actual_len`` (v94) 钉进"静默丢弃但链长没变"的现场, 让
        ``gaps()`` 能同时给出期望值与实际值, 而不只是一句异常类型。
        """
        ok = self._settle(issue_seq, state="lost", exc_kind=exc_kind,
                          actual_len=actual_len, floor=floor)
        if ok:
            self.stats["lost"] += 1
        return ok

    def materialize(self, *, seal_digest: str, old_head: str,
                    lost: int, sink_failures: int) -> bool:
        """v96: 把封条声明的**历史漏写**落地成可复核的 append-only 凭证。

        v95 ``restore_gate`` 复现了 ``_evidence_sink_failed`` 标志与
        ``sink_failures`` 计数, 却**没有复现漏写凭证**: 封条说
        ``write_receipt_lost=1``, 新账本 ``lost=0`` / ``issued=0`` /
        ``gaps()=[]`` —— "上次丢了什么"的证据跨进程蒸发, 只剩一个
        计数和标志。本方法追加一条 ``restored_loss`` 记录, 把封条
        digest、旧链 head、漏写数、失败计数钉进新链, 可离线复核。

        同一封条 digest 只允许落地一次 (重复返回 False, 不写链)。
        注意: 这是**历史摘要**, 不冒充本会话真实漏写 (``lost`` 仍只
        统计 ``settlement(state=lost)``), 也不修改姿态与裁决。
        """
        sd = str(seal_digest)[:16]
        oh = str(old_head)[:16]
        n = int(lost)
        sf = int(sink_failures)
        try:
            with self._lock:
                if any(str(r.get("seal_digest", "")) == sd
                       for r in self.chain
                       if r.get("kind") == "restored_loss"):
                    return False
                self._append({"kind": "restored_loss",
                              "seal_digest": sd,
                              "old_head": oh,
                              "lost": n,
                              "sink_failures": sf})
            return True
        except Exception:  # noqa: BLE001 - 元账本异常绝不静默
            self._meta_failures += 1
            self.stats["meta_failures"] = self._meta_failures
            return False

    def restored_losses(self) -> list[dict[str, Any]]:
        """只读列出已落地的历史漏写凭证 (离线复核用)。"""
        with self._lock:
            rs = [dict(x) for x in self.chain]
        return [{"seq": int(r.get("seq", 0)),
                 "seal_digest": str(r.get("seal_digest", "")),
                 "old_head": str(r.get("old_head", "")),
                 "lost": int(r.get("lost", 0)),
                 "sink_failures": int(r.get("sink_failures", 0))}
                for r in rs if r.get("kind") == "restored_loss"]

    def gaps(self) -> list[dict[str, Any]]:
        """只报本链的漏写明细；不假装别的链坏了。"""
        with self._lock:
            rs = [dict(x) for x in self.chain]
        issues = {int(r["seq"]): r for r in rs
                  if r.get("kind") == "issue"}
        out: list[dict[str, Any]] = []
        for r in rs:
            if r.get("kind") != "settlement" or r.get("state") != "lost":
                continue
            src = issues.get(int(r.get("issue_seq", -1)), {})
            out.append({"seq": int(r["seq"]),
                        "issue_seq": int(r.get("issue_seq", -1)),
                        "component": str(src.get("component", "")),
                        "kind": str(src.get("write_kind", "")),
                        "exc_kind": str(r.get("exc_kind", "")),
                        "expected_len": int(src.get("expected_len", -1)),
                        "actual_len": int(r.get("actual_len", -1))})
        return out

    def verify(self) -> dict[str, Any]:
        """离线复核链 + 状态机一致性 + 期望/实际链长对账。"""
        with self._lock:
            rs = [dict(x) for x in self.chain]
        prev = "0" * 64
        problems: list[dict[str, str]] = []
        issues: dict[int, dict[str, Any]] = {}
        settled: dict[int, dict[str, Any]] = {}
        restored: list[dict[str, Any]] = []
        restored_seals: set[str] = set()
        for i, r in enumerate(rs):
            if not isinstance(r, dict):
                problems.append({"rule": "non_dict", "seq": str(i + 1)})
                continue
            if int(r.get("seq", -1)) != i + 1:
                problems.append({"rule": "seq_gap", "seq": str(i + 1)})
            if str(r.get("prev_hash", "")) != prev:
                problems.append({"rule": "chain_break", "seq": str(i + 1)})
            body = {k: v for k, v in r.items() if k not in
                    ("hash", "prev_hash")}
            if _sha({"prev": prev, **body}) != str(r.get("hash", "")):
                problems.append({"rule": "hash_mismatch",
                                 "seq": str(i + 1)})
            prev = str(r.get("hash", prev))
            kind = str(r.get("kind", ""))
            if kind == "issue":
                issues[int(r.get("seq", -1))] = r
            elif kind == "settlement":
                s = int(r.get("issue_seq", -1))
                if s not in issues:
                    problems.append({"rule": "orphan_settlement",
                                     "seq": str(i + 1)})
                elif s in settled:
                    problems.append({"rule": "duplicate_settlement",
                                     "seq": str(i + 1)})
                else:
                    settled[s] = r
                st = str(r.get("state", ""))
                if st == "lost":
                    problems.append({"rule": "lost_write",
                                     "seq": str(i + 1),
                                     "remedy": _REMEDIES["lost_write"]})
                    if str(r.get("exc_kind", "")) == "silent_drop":
                        problems.append({"rule": "silent_drop",
                                         "seq": str(i + 1),
                                         "remedy": _REMEDIES["silent_drop"]})
                elif st == "confirmed":
                    exp = int(issues.get(s, {}).get("expected_len", -1))
                    act = int(r.get("actual_len", -1))
                    # floor 模式: expected_len 是序号下界 (并发交织);
                    # 严格模式: 必须恰好等于 (串行/单元测试)。
                    mismatched = (act < exp if bool(r.get("floor", False))
                                  else act != exp)
                    if mismatched:
                        problems.append({
                            "rule": "expected_len_mismatch",
                            "seq": str(i + 1),
                            "remedy": _REMEDIES["expected_len_mismatch"]})
                else:
                    problems.append({"rule": "unknown_state",
                                     "seq": str(i + 1)})
            elif kind == "restored_loss":
                # v96: 历史漏写落地凭证的结构复核 (进 structural -> chain_ok)
                sd = str(r.get("seal_digest", ""))
                oh = str(r.get("old_head", ""))
                n = r.get("lost", -1)
                sf = r.get("sink_failures", -1)
                if (not _hex16(sd) or (oh and not _hex16(oh))
                        or not isinstance(n, int) or isinstance(n, bool)
                        or n < 0 or not isinstance(sf, int)
                        or isinstance(sf, bool) or sf < 0):
                    problems.append({"rule": "bad_restored_seal",
                                     "seq": str(i + 1),
                                     "remedy": _REMEDIES["bad_restored_seal"]})
                elif sd in restored_seals:
                    problems.append({
                        "rule": "duplicate_restored_seal",
                        "seq": str(i + 1),
                        "remedy": _REMEDIES["duplicate_restored_seal"]})
                else:
                    restored_seals.add(sd)
                if isinstance(n, int) and n > 0 and (
                        not isinstance(sf, int) or sf < 1):
                    problems.append({
                        "rule": "restored_state_inconsistent",
                        "seq": str(i + 1),
                        "remedy": _REMEDIES[
                            "restored_state_inconsistent"]})
                restored.append({"seq": int(r.get("seq", 0)),
                                 "seal_digest": sd, "old_head": oh,
                                 "lost": n if isinstance(n, int) else -1,
                                 "sink_failures": (sf if isinstance(sf, int)
                                                   else -1)})
            else:
                problems.append({"rule": "unknown_kind", "seq": str(i + 1)})
        for s in sorted(set(issues) - set(settled)):
            problems.append({"rule": "missing_confirm", "seq": str(s),
                             "remedy": _REMEDIES["missing_confirm"]})
        if self._sink_failures:
            problems.append({"rule": "sink_failure_active", "seq": "sink",
                             "remedy": _REMEDIES["sink_failure_active"]})
        if self._meta_failures:
            problems.append({"rule": _RULE_META_FAILURE, "seq": "meta",
                             "remedy": _REMEDIES[_RULE_META_FAILURE]})
        rows = [{"seq": int(r.get("seq", 0)), "kind": str(r.get("kind", "")),
                 "state": str(r.get("state", "")),
                 "issue_seq": r.get("issue_seq"),
                 "component": str(r.get("component", "")),
                 "expected_len": r.get("expected_len"),
                 "actual_len": r.get("actual_len"),
                 "floor": bool(r.get("floor", False)),
                 "seal_digest": str(r.get("seal_digest", "")),
                 "old_head": str(r.get("old_head", "")),
                 "lost": r.get("lost", 0),
                 "sink_failures": r.get("sink_failures", 0)}
                for r in rs if isinstance(r, dict)]
        lost = sum(1 for x in rows if x["state"] == "lost")
        confirmed = sum(1 for x in rows if x["state"] == "confirmed")
        structural = [x for x in problems
                      if str(x.get("rule", "")) not in _EVENT_RULES]
        events = [x for x in problems
                  if str(x.get("rule", "")) in _EVENT_RULES]
        # chain_ok: 链内 hash/seq/状态机/期望长度都自洽, 元账本没坏。
        # 允许 chain_ok=True 且 events 非空 —— 一条**如实**记录了漏写
        # 的凭证链不是坏链, 不该被 seal_gate 当成"不可封存"而丢掉
        # 整个失败会话的终态 (v95 实测复现的设计矛盾)。
        chain_ok = not structural
        ok = not problems
        body = {"ok": ok, "chain_ok": chain_ok,
                "structural_problems": structural,
                "event_problems": events,
                "problems": problems, "rows": rows,
                "head": prev[:16],
                "issued": len(issues), "confirmed": confirmed,
                "lost": lost, "pending": len(issues) - len(settled),
                "sink_failures": self._sink_failures,
                "restored_losses": sum(max(0, int(x["lost"]))
                                      for x in restored),
                "restored_seals": len(restored),
                "meta_failures": self._meta_failures}
        return {**body, "digest": _sha(body)[:16],
                "note": "chain_ok=结构自洽 (可封存); ok=完全干净; "
                        "别的链全绿时不假装它们坏了"}

    def verify_claim(self, claimed: Any) -> dict[str, Any]:
        v = self.verify()
        c = dict(claimed) if isinstance(claimed, dict) else {}
        errs: list[str] = []
        if c.get("digest") != v["digest"]:
            errs.append("digest mismatch")
        if bool(c.get("ok")) != v["ok"]:
            errs.append("ok mismatch")
        if int(c.get("lost", -1)) != v["lost"]:
            errs.append("lost mismatch")
        if int(c.get("sink_failures", -1)) != v["sink_failures"]:
            errs.append("sink_failures mismatch")
        if int(c.get("restored_losses", -1)) != v["restored_losses"]:
            errs.append("restored_losses mismatch")
        return {"ok": not errs, "problems": errs, "recomputed": v}

    def report(self) -> dict[str, Any]:
        return {"name": self.name, "stats": dict(self.stats),
                "sink_failures": self._sink_failures,
                "meta_failures": self._meta_failures,
                "verify": self.verify(),
                "note": "逐次写入因果凭证; 元账本异常 fail-closed"}


class SinkBleedWindow:
    """同 component 连续失败只喂一次失血，但凭证仍逐条记。"""

    def __init__(self) -> None:
        self._seen: set[str] = set()
        self.stats = {"bleeds": 0, "suppressed": 0}

    def should_bleed(self, component: str) -> bool:
        c = str(component)
        if c in self._seen:
            self.stats["suppressed"] += 1
            return False
        self._seen.add(c)
        self.stats["bleeds"] += 1
        return True

    def clear(self, component: str) -> None:
        self._seen.discard(str(component))


def report() -> dict[str, Any]:
    return {"name": "evidence_write_receipt",
            "kinds": list(_KINDS), "states": list(_STATES),
            "kinds": list(_KINDS),
            "rules": ["lost_write", "silent_drop", "sink_failure_active",
                      "missing_confirm", "orphan_settlement",
                      "duplicate_settlement", "expected_len_mismatch",
                      "duplicate_restored_seal", "bad_restored_seal",
                      "restored_state_inconsistent", _RULE_META_FAILURE],
            "note": "期望写入守恒 + 静默丢弃识别 + sink 失败 fail-closed; "
                    "与 v90 批次计数守恒互补"}
