# -*- coding: utf-8 -*-
"""链原子性与并发归因：别把"多线程交织"当成"有人篡改"，也别反过来洗白。

v88/v89 的三条新账本（``adjudication`` / ``arguments`` / ``ledgers``）
都是普通 list，而 ``ToolExecutor._execute_parallel`` 用
``ThreadPoolExecutor`` 真并发：``note()`` / ``bind()`` /
``verify_dispatch()`` / ``anchor()`` 会在**同一条链**上被多个线程同时
"读 len → 构造 body → 算 hash → append"。``ExecutionGate`` 的 RLock
只保护 gate 内部，锁外这三本账没有任何保护。

实测后果不是"偶发崩溃"，而是更隐蔽的两头不讨好：

* **假阳性制动**：交织让阶段账的 ``verify()`` 报
  ``stage_skipped`` / ``dispatch_unadjudicated``，进而喂回
  ``gate_stage_gap`` 失血，把正常并发会话无端拉到 degraded；
* **归因失效**：真篡改（hash mismatch）混进一堆并发语义噪声里，
  分不清是"写入没加锁"还是"有人改了链"。

本模块给三层各补一块：

1. ``chain_lock()`` / ``AtomicChain`` —— 把"读 seq → 构造 → 算 hash →
   append"包进 RLock；``verify()`` 用同一把锁取**只读快照**，不再读
   到半构造的 dict。原子的是**单条记录**，不是整批 dispatch（不串行化
   工具执行，不牺牲并行度）。
2. ``writer_tag()`` —— 每条链记录带进程内线程标识的稳定摘要（不泄露
   线程名/堆栈），供归因用，**不参与任何放行判定**。
3. ``classify(records, problems)`` —— 把账本 ``verify()`` 的违规分成
   ``post_hoc_tamper``（hash/seq/prev 类，真篡改）与
   ``semantic_under_concurrency``（链自洽但语义违规且多 writer 交错，
   仍判红但给"先查写入原子性"的 remedy，不洗白、不误喂失血）。
4. ``batch_conservation()`` —— 并行批次的**计数守恒**独立真值：
   N 个 tool call 完成后应恰好有 N bind / N dispatch_check / 3N 阶段
   note / N epoch anchor；缺任一数就是"并发下证据丢失"，
   与 ledger_registry 的 head/count 变化对账互补。

诚实边界：只做进程内原子性与归因，不是分布式共识、不防多进程写
同一文件；writer_tag 是线程标识摘要不是身份凭证；计数守恒只覆盖已
声明账本，不证明工具内部行为；链仍是进程内账本，不落盘。

用法::

    from tuan_cli.core.chain_atomicity import classify, batch_conservation
    c = classify(chain_records, problems)
    c["verdict"], c["digest"]
    b = batch_conservation(n_calls=40, binds=40, dispatch_checks=40,
                           stage_notes=120, epochs=40)
"""
from __future__ import annotations

import hashlib
import json
import threading
from typing import Any

_RULES_TAMPER = frozenset({
    "seq_gap", "chain_break", "hash_mismatch", "non_dict",
    "unknown_kind", "unknown_stage", "verdict_digest_mismatch",
    "duplicate_consumption",
})
_RULES_SEMANTIC = frozenset({
    "stage_skipped", "stage_reordered", "deny_overridden",
    "dispatch_unadjudicated", "arg_drift", "unbound_dispatch",
    "ledger_disappeared", "unknown_ledger", "ledger_replaced",
    "head_regression", "head_stale",
})
_VERDICTS = ("clean", "post_hoc_tamper", "semantic_under_concurrency",
             "mixed")


def _sha(obj: Any) -> str:
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def chain_lock() -> Any:
    """账本专用可重入锁 (RLock: 复核函数会在锁内再调 verify)。"""
    return threading.RLock()


def writer_tag() -> str:
    """当前线程的稳定摘要; 不泄露线程名/堆栈, 不参与放行判定。"""
    return _sha({"tid": threading.get_ident()})[:12]


class AtomicChain:
    """把"读 seq → 构造 → 算 hash → append"做成单次原子操作。

    账本把 ``append`` 委托给 ``write()``；``snapshot()`` 在同一把锁下
    返回只读拷贝，杜绝复核时读到半构造 dict。
    """

    def __init__(self, *, genesis: str = "0" * 64) -> None:
        self._records: list[dict[str, Any]] = []
        self._lock = chain_lock()
        self.genesis = str(genesis)

    @property
    def lock(self) -> Any:
        return self._lock

    def write(self, body: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            prev = (str(self._records[-1]["hash"])
                    if self._records else self.genesis)
            rec: dict[str, Any] = {
                "seq": len(self._records) + 1,
                "writer": writer_tag(),
                "prev_hash": prev,
                **{k: v for k, v in body.items()
                   if k not in ("seq", "writer", "prev_hash", "hash")},
            }
            rec["hash"] = _sha({"prev": prev, **{k: v for k, v in
                                                  rec.items()
                                                  if k != "hash"}})
            self._records.append(rec)
            return dict(rec)

    def snapshot(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._records]

    def __len__(self) -> int:
        with self._lock:
            return len(self._records)

    def __iter__(self) -> Any:
        return iter(self.snapshot())

    def __getitem__(self, idx: int) -> dict[str, Any]:
        return self.snapshot()[idx]


def interleave_stats(records: Any) -> dict[str, Any]:
    """多 writer / 相邻切换次数; 只读统计, 不改判定。"""
    rs = list(records or [])
    writers = [str(r.get("writer", "")) for r in rs if isinstance(r, dict)]
    switches = sum(1 for i in range(1, len(writers))
                   if writers[i] != writers[i - 1])
    return {"records": len(rs), "writers": len(set(writers)),
            "switches": switches,
            "concurrent": bool(len(set(writers)) > 1 and switches > 0)}


def classify(records: Any, problems: Any) -> dict[str, Any]:
    """归因: 真篡改 vs 并发下语义违规; 输出可离线重算 digest。"""
    rs = list(records or [])
    ps = [dict(p) if isinstance(p, dict) else {"rule": str(p)}
          for p in (problems or [])]
    tamper = [p for p in ps if str(p.get("rule", "")) in _RULES_TAMPER]
    semantic = [p for p in ps
                if str(p.get("rule", "")) in _RULES_SEMANTIC]
    other = [p for p in ps if p not in tamper and p not in semantic]
    stats = interleave_stats(rs)
    # 只有"链内结构自洽 + 确实并发 + 仅语义违规"才归到并发侧;
    # 任何 hash/seq 问题一律真篡改, 不被并发噪声洗白。
    if tamper:
        verdict = "mixed" if semantic or other else "post_hoc_tamper"
    elif semantic or other:
        verdict = ("semantic_under_concurrency"
                   if stats["concurrent"] else "mixed")
    else:
        verdict = "clean"
    items: list[dict[str, str]] = []
    for p in tamper:
        items.append({"class": "post_hoc_tamper",
                      "rule": str(p.get("rule", "")),
                      "remedy": "离线重算 hash/seq/prev; 不接受改写记录"})
    for p in semantic + other:
        items.append({
            "class": ("semantic_under_concurrency"
                      if verdict == "semantic_under_concurrency"
                      else "semantic"),
            "rule": str(p.get("rule", "")),
            "remedy": ("先查并发写入原子性 (note/bind/anchor 是否加锁), "
                       "仍判红不洗白") if stats["concurrent"]
                      else "按账本规则逐条复核, 不给并发 excuses"})
    body = {"verdict": verdict, "items": items, "stats": stats,
            "note": "并发交织不被洗白, 真篡改不被并发噪声掩盖"}
    return {"verdict": verdict, "ok": verdict == "clean",
            "items": items, "stats": stats,
            "digest": _sha(body)[:16], "note": body["note"]}


def recompute(records: Any, problems: Any, claimed: Any) -> dict[str, Any]:
    """离线重算归因结论, 检查随包摘要没被事后改写。"""
    r = classify(records, problems)
    c = dict(claimed) if isinstance(claimed, dict) else {}
    errs: list[str] = []
    if c.get("digest") != r["digest"]:
        errs.append("digest mismatch")
    if c.get("verdict") != r["verdict"]:
        errs.append("verdict mismatch")
    return {"ok": not errs, "problems": errs, "recomputed": r}


def batch_conservation(*, n_calls: int, binds: int,
                       dispatch_checks: int, stage_notes: int,
                       epochs: int) -> dict[str, Any]:
    """并行批次计数守恒: 缺任一数即"并发下证据丢失"。"""
    n = int(n_calls)
    expected = {"binds": n, "dispatch_checks": n,
                "stage_notes": 3 * n, "epochs": n}
    actual = {"binds": int(binds), "dispatch_checks": int(dispatch_checks),
              "stage_notes": int(stage_notes), "epochs": int(epochs)}
    gaps = {k: {"expected": expected[k], "actual": actual[k]}
            for k in expected if expected[k] != actual[k]}
    ok = not gaps and n > 0
    body = {"ok": ok, "n_calls": n, "expected": expected,
            "actual": actual, "gaps": gaps}
    return {"ok": ok, "n_calls": n, "expected": expected,
            "actual": actual, "gaps": gaps,
            "digest": _sha(body)[:16],
            "note": "计数守恒只覆盖已声明账本; 不证明工具内部行为"}


def counts(*, adjudication: Any = None, arguments: Any = None,
           ledgers: Any = None) -> dict[str, int]:
    """批次前后各取一次计数快照, 差值用于 batch_conservation。

    只读, 不改账本; 在调用方自己的锁外使用, 不引入新锁序。
    """
    adj = list(adjudication.chain) if adjudication is not None else []
    arg = list(arguments.chain) if arguments is not None else []
    led = list(ledgers.chain) if ledgers is not None else []
    return {
        "binds": sum(1 for r in arg
                     if isinstance(r, dict) and r.get("kind") == "bind"),
        "dispatch_checks": sum(
            1 for r in arg if isinstance(r, dict)
            and r.get("kind") == "dispatch_check"),
        "stage_notes": len(adj),
        "epochs": len(led),
    }


def delta(before: dict[str, int], after: dict[str, int],
          ) -> dict[str, int]:
    """计数差值; 负差值如实保留 (由 conservation 判红)。"""
    return {k: int(after.get(k, 0)) - int(before.get(k, 0))
            for k in ("binds", "dispatch_checks", "stage_notes", "epochs")}


def report() -> dict[str, Any]:
    return {"name": "chain_atomicity", "verdicts": list(_VERDICTS),
            "note": "原子单条记录 + 并发归因 + 批次计数守恒; "
                    "不串行化 dispatch, 不防多进程"}
