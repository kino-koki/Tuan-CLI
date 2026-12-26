# -*- coding: utf-8 -*-
"""账本注册表 / 跨链纪元锚：别让"换一条干净链"悄悄抹掉整场证据。

v86–v88 造了很多条**各自**可离线复核的账本：dossier（决策因果）、
posture（失血）、receipt（恢复凭证）、clock（时钟异常）、
adjudication（阶段序列）、argument_binding（实参绑定）。每条链都
防篡改、防乱序、防重放 —— 但**没有一层**在运行时发现"某条链被
静默换成全新实例"。把 ``adjudication`` 账本清空重来，其余链照常
增长、各自 verify() 全绿，主链照样跑；v87 的 seal 只在显式调用
时封存终态，v88 的 inv 分组只是链内。这是"局部一致、全局撒谎"
的最后一处结构性缺口。

本模块把**跨链 head 集合**当成可复核的会话纪元：

- ``LedgerRegistry.register(name, head_fn, count_fn, instance=...)``
  声明式登记所有链（只读摘要函数 + 进程内实例标识，不交出链对象、
  不改链内容）；
- ``snapshot()`` 取每链 ``(head, count)``；
- ``anchor()`` 与上一纪元对账，逐链给出可证伪判定：
  * ``ledger_disappeared`` —— 已注册链从快照消失；
  * ``unknown_ledger`` —— 出现未声明的新链（防悄悄加一条假链）；
  * ``ledger_replaced`` —— count 减少 / head 变空 / count>0 却无 head；
  * ``head_regression`` —— head 回退到本会话曾出现过的更早值；
  * ``head_stale`` —— count 增长但 head 未变（链没长的嫌疑）；
- 每个纪元写 sha256 链 (seq/prev/hash/epoch/heads/state/digest)，
  ``verify()`` 离线复核；``digest`` 绑定**真实快照序列**；
- 可选 ``bleed_sink``：异常喂回 ``ledger_reset`` 失血；未绑定时
  保持纯账本，不改主链控制流。

诚实边界：只观测已注册链的 head/count 摘要，不证明链内容正确、
不自己写链、不阻止调用方换链对象（那是失血 + 姿态制动器的事）；
注册项由调用方如实提供；链是进程内账本，不落盘、不跨进程。

用法::

    reg = LedgerRegistry()
    reg.register("dossier", lambda: d.head, lambda: len(d.records()))
    a = reg.anchor()
    a["ok"], a["violations"], reg.verify()
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Callable

from .chain_atomicity import chain_lock, writer_tag

_STATES = ("consistent", "gap")
_RULES = ("ledger_disappeared", "unknown_ledger", "ledger_replaced",
          "head_regression", "head_stale", "session_continuity_gap",
          "session_count_regression")
_REMEDIES = {
    "ledger_disappeared": "已注册账本不得从快照消失, 检查是否被替换",
    "unknown_ledger": "新账本必须先 register 声明, 不得静默加入",
    "ledger_replaced": "count 回退/head 变空视为换新实例, 须显式开新纪元",
    "head_regression": "head 回退到历史值, 须显式开新纪元且留证据",
    "head_stale": "count 增长但 head 未变, 检查链是否真的写入",
    "session_continuity_gap": "上次终态有记录, 本会话账本为空: "
                              "如实登记重启清零, 不假装延续",
    "session_count_regression": "账本记录数少于封条终态, 须核对",
}


def _sha(obj: Any) -> str:
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True)
class EpochVerdict:
    ok: bool = False
    state: str = "gap"
    epoch: int = 0
    violations: tuple[dict[str, str], ...] = ()
    digest: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "state": self.state,
                "epoch": self.epoch,
                "violations": [dict(x) for x in self.violations],
                "digest": self.digest,
                "note": "跨链 head 对账; 不证明链内容正确"}


class LedgerRegistry:
    """已注册账本的跨链纪元锚; 只读复核 + 可选失血注入。"""

    name = "ledger_registry"

    def __init__(self, *, bleed_sink: Any = None) -> None:
        self._entries: dict[str, tuple[Callable[[], str],
                                       Callable[[], int], Any,
                                       Any]] = {}
        self.chain: list[dict[str, Any]] = []
        self._lock = chain_lock()
        self.bleed_sink = bleed_sink
        self.stats = {"anchors": 0, "violations": 0, "bleeds": 0}
        self._history: dict[str, list[str]] = {}
        self.last_verdict: EpochVerdict | None = None

    @property
    def lock(self) -> Any:
        return self._lock

    def register(self, name: str, head_fn: Callable[[], str],
                 count_fn: Callable[[], int], *,
                 instance: Any = "",
                 lock: Any = None) -> None:
        """声明式登记; 重复登记同名视为替换 (由 anchor 判 ledger_replaced)。

        ``instance`` 是进程内实例标识。仅靠 head 不够: 哈希链是确定性
        的, 把链换成"内容相同的全新实例"会得到**同一个 head** 和同一个
        count, head-only 锚完全看不出来。实例标识补上这一维。
        """
        # instance 可为静态 str 或 Callable (动态探测当前链对象)。
        # 静态值抓不到"注册后把链对象换成新实例", 故主链一律用 Callable。
        # lock: 与写入该链的锁一致, 保证 head 与 count 是**同一时刻**
        # 的读数。并发下分两次读会被别的线程撕裂, 触发 head_stale /
        # head_regression 假阳性 (接线时实测复现)。
        self._entries[str(name)] = (head_fn, count_fn, instance, lock)

    @property
    def names(self) -> list[str]:
        return sorted(self._entries)

    def snapshot(self) -> dict[str, dict[str, Any]]:
        """只读取每链 head/count; 探测失败记 unavailable 而非伪造健康。"""
        out: dict[str, dict[str, Any]] = {}
        for name, (hf, cf, inst, lk) in self._entries.items():
            def read() -> tuple[str, int]:
                try:
                    h = str(hf() or "")
                except Exception:  # noqa: BLE001
                    h = "unavailable"
                try:
                    c = int(cf() or 0)
                except Exception:  # noqa: BLE001
                    c = -1
                return h, c
            if lk is not None:
                with lk:
                    head, count = read()
            else:
                head, count = read()
            try:
                ident = str(inst() if callable(inst) else (inst or ""))
            except Exception:  # noqa: BLE001
                ident = "unavailable"
            out[name] = {"head": head, "count": count,
                         "instance": ident}
        return out

    def anchor(self, *, from_manifest: Any = None,
               enforce: bool = False) -> dict[str, Any]:
        """取一个跨链纪元锚, 与上一纪元对账; 违规可选喂回失血。

        v91: ``from_manifest`` 是 v2 封条的 ``ledger_manifest``。
        新进程**首纪元**原本 ``prev_snap=None`` 会跳过全部对账 ——
        于是"重启后所有账本被换成空的新实例"恰恰是注册表最看不出来
        的场景, 空链被当成合法健康起点。传入封条清单后首纪元有了
        上一会话真值, 可判 ``session_continuity_gap`` 等。

        跨会话对账**不比较 instance** (进程内 id 必然不同, 比较会让
        每次正常重启都误判 ledger_replaced); 也不比较 head_regression
        (新会话没有本会话历史)。``enforce=False`` 时只把违规如实记进
        纪元链 (verify 判红), 不喂回失血 —— 重启是正常事件, 不误伤;
        ``enforce=True`` 连跨会话 continuity_gap 也接回制动器, 供显式
        opt-in 的续跑使用 (正常重启用默认 False, 不误伤)。调用方须保证
        enforce 的失血**不会**被后续 restore 覆盖 (见
        ``ExecutionGate.resume_from_seal`` 的顺序说明)。
        """
        snap = self.snapshot()
        prev = self.chain[-1] if self.chain else None
        prev_snap = (dict(prev["heads"]) if prev is not None
                     and isinstance(prev.get("heads"), dict) else None)
        problems: list[dict[str, str]] = []
        cross_session = False
        if prev_snap is None and from_manifest is not None:
            man = from_manifest.get("chains", {}) if isinstance(
                from_manifest, dict) else {}
            if isinstance(man, dict) and man:
                prev_snap = {
                    name: {"head": str(row.get("head", "")),
                           "count": int(row.get("count", 0)),
                           "instance": ""}
                    for name, row in man.items()
                    if isinstance(row, dict)}
                cross_session = True
        if prev_snap is not None:
            for name in set(prev_snap) - set(snap):
                problems.append({"rule": "ledger_disappeared",
                                 "ledger": name, "epoch": str(len(self.chain)),
                                 "remedy": _REMEDIES["ledger_disappeared"]})
            for name in set(snap) - set(prev_snap):
                problems.append({"rule": "unknown_ledger",
                                 "ledger": name, "epoch": str(len(self.chain)),
                                 "remedy": _REMEDIES["unknown_ledger"]})
            for name, cur in snap.items():
                old = prev_snap.get(name)
                if old is None:
                    continue
                h, c = str(cur["head"]), int(cur["count"])
                oh, oc = str(old.get("head", "")), int(old.get("count", 0))
                oi = str(old.get("instance", ""))
                if cross_session:
                    # 跨会话: 上一会话终态有记录, 本会话链是空的 =>
                    # 如实登记重启清零, 不假装延续, 也不误判成篡改。
                    if oc > 0 and oh and (c == 0 or not h):
                        problems.append({
                            "rule": "session_continuity_gap",
                            "ledger": name, "epoch": str(len(self.chain)),
                            "remedy": _REMEDIES["session_continuity_gap"]})
                    elif c < oc:
                        problems.append({
                            "rule": "session_count_regression",
                            "ledger": name, "epoch": str(len(self.chain)),
                            "remedy": _REMEDIES["session_count_regression"]})
                elif (str(cur["instance"]) != oi
                        or c < oc or (not h and c > 0)
                        or h == "unavailable"):
                    problems.append({"rule": "ledger_replaced",
                                     "ledger": name, "epoch": str(len(self.chain)),
                                     "remedy": _REMEDIES["ledger_replaced"]})
                elif h and h != oh and h in self._history.get(name, []):
                    # 正常增长产生**新** head; 回到本会话曾出现过的旧 head
                    # 就是回退 (例如把链对象换回旧实例)。
                    problems.append({"rule": "head_regression",
                                     "ledger": name, "epoch": str(len(self.chain)),
                                     "remedy": _REMEDIES["head_regression"]})
                elif c > oc and h == oh:
                    problems.append({"rule": "head_stale",
                                     "ledger": name, "epoch": str(len(self.chain)),
                                     "remedy": _REMEDIES["head_stale"]})
        for name, cur in snap.items():
            h = str(cur["head"])
            if h and h not in self._history.setdefault(name, []):
                self._history[name].append(h)
        state = "consistent" if not problems else "gap"
        with self._lock:
            epoch = len(self.chain) + 1
            body: dict[str, Any] = {
                "seq": len(self.chain) + 1, "epoch": epoch, "heads": snap,
                "state": state, "problems": problems,
                "cross_session": cross_session,
                "writer": writer_tag()}
            prev_hash = (str(self.chain[-1]["hash"])
                         if self.chain else "0" * 64)
            body["prev_hash"] = prev_hash
            body["hash"] = _sha({"prev": prev_hash, **{k: v for k, v in
                                                        body.items()
                                                        if k != "prev_hash"}})
            body["digest"] = _sha({"seq": body["seq"], "heads": snap,
                                   "state": state, "problems": problems,
                                   "cross_session": cross_session})[:16]
            self.chain.append(body)
            self.stats["anchors"] += 1
        v = self.verify()
        self.last_verdict = v
        if problems:
            self.stats["violations"] += len(problems)
            self.stats["cross_session_anchors"] = (
                self.stats.get("cross_session_anchors", 0)
                + (1 if cross_session else 0))
            if (self.bleed_sink is not None
                    and (not cross_session or enforce)):
                try:
                    self.bleed_sink(
                        "ledger_reset",
                        detail=(";".join(x["rule"] + ":" + x["ledger"]
                                         for x in problems))[:180])
                    self.stats["bleeds"] += 1
                except Exception:  # noqa: BLE001 - 证据层异常不阻断主链
                    pass
        # ok 只表示**本轮**一致; 累计链内自洽在 verify 字段里单独给,
        # 否则一次历史违规会让之后每个纪元都误报"本轮失败"。
        return {"ok": not problems, "state": state, "epoch": epoch,
                "cross_session": cross_session, "enforced": bool(enforce),
                "violations": [dict(x) for x in problems],
                "digest": v.digest, "snapshot": snap,
                "verify": v.to_dict(),
                "note": "跨链 head 对账; 不证明链内容正确"}

    def verify(self) -> EpochVerdict:
        """离线复核纪元链 + 逐纪元违规清单; digest 绑定真实快照序列。"""
        prev = "0" * 64
        problems: list[dict[str, str]] = []
        with self._lock:
            rs = [dict(x) for x in self.chain]
        for i, r in enumerate(rs):
            if not isinstance(r, dict):
                problems.append({"rule": "non_dict", "ledger": "",
                                 "epoch": str(i), "remedy": "重算链"})
                continue
            if int(r.get("seq", -1)) != i + 1:
                problems.append({"rule": "seq_gap", "ledger": "",
                                 "epoch": str(i), "remedy": "重算 seq"})
            if str(r.get("prev_hash", "")) != prev:
                problems.append({"rule": "chain_break", "ledger": "",
                                 "epoch": str(i), "remedy": "重算 prev/hash"})
            body = {k: v for k, v in r.items() if k not in ("hash",
                                                             "prev_hash",
                                                             "digest")}
            if _sha({"prev": prev, **body}) != str(r.get("hash", "")):
                problems.append({"rule": "hash_mismatch", "ledger": "",
                                 "epoch": str(i), "remedy": "离线重算 digest"})
            if _sha({"seq": r.get("seq"), "heads": r.get("heads"),
                     "state": r.get("state"),
                     "problems": r.get("problems"),
                     "cross_session": r.get("cross_session",
                                            False)})[:16] != str(
                         r.get("digest", "")):
                problems.append({"rule": "verdict_digest_mismatch",
                                 "ledger": "", "epoch": str(i),
                                 "remedy": "重算随纪元结论"})
            prev = str(r.get("hash", prev))
            if str(r.get("state", "")) == "gap":
                for p in (r.get("problems") or []):
                    if isinstance(p, dict):
                        problems.append({
                            "rule": str(p.get("rule", "")),
                            "ledger": str(p.get("ledger", "")),
                            "epoch": str(i + 1),
                            "remedy": str(p.get("remedy", ""))})
        uniq: list[dict[str, str]] = []
        seen: set[str] = set()
        for p in problems:
            key = "|".join((p["rule"], p["ledger"], p["epoch"]))
            if key not in seen:
                seen.add(key)
                uniq.append(p)
        ok = not uniq
        state = "consistent" if ok else "gap"
        rows = [{"seq": int(r.get("seq", 0)),
                 "heads": dict(r.get("heads") or {}),
                 "state": str(r.get("state", "")),
                 "digest": str(r.get("digest", ""))}
                for r in rs if isinstance(r, dict)]
        verdict_body: dict[str, Any] = {
            "ok": ok, "state": state, "epoch": len(self.chain),
            "violations": uniq, "rows": rows, "head": prev[:16]}
        return EpochVerdict(ok, state, len(self.chain), tuple(uniq),
                            _sha(verdict_body)[:16])

    def report(self) -> dict[str, Any]:
        return {"name": self.name, "names": self.names,
                "stats": dict(self.stats), "rules": list(_RULES),
                "last": (self.last_verdict.to_dict()
                         if self.last_verdict is not None else None),
                "verify": self.verify().to_dict(),
                "note": "只观测 head/count 摘要; 不自己写链, 不改链内容"}


def report() -> dict[str, Any]:
    return {"name": "ledger_registry", "rules": list(_RULES),
            "note": "跨链纪元锚, 与 v87 seal / v88 链内复核互补"}
