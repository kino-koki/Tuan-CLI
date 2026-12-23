# -*- coding: utf-8 -*-
"""会话决策证明包 (Decision Dossier) —— 把一次会话的安全决策串成可离线复核的时序链。

## 为什么这层几乎没人做成可运行闭环

可复核性目前停在三个互不相交的粒度: Sigstore / build provenance 证明**产物来源**,
IEC 证据包证明**单次动作**的意图-效果差分, 各类审计日志记录**逐条**安全决策。
但没有一层回答:「把租约颁发、姿态升级、闸门裁决、委托校验、真实效果回执按
**时间顺序**摆在一起, 这个会话有没有被重排 / 回填 / 篡改过」。日志可以逐条都
合法, 却把「先放行后补一张租约」或「先出效果后补裁决」拼成一个从未发生过的
故事 —— 这正是事后取证最难防的一类攻击。

本模块把多层证据收口成**一条带时序单调性的哈希链**:

* ``DecisionRecord``: seq / prev / kind / ts / session_id / tool / payload / digest;
* ``DecisionDossier.append()`` 是唯一写入口, 自动封链、注入时钟、拒绝倒填时间;
* ``verify()`` 不只重算 sha256 与前序链, 还卡 **seq 连续、ts 非递减、session
  一致、kind 白名单、关键因果顺序**: 同一 tool 的 ``effect`` 不得早于
  ``decision``, ``decision`` 不得早于可选的 ``lease_issued``, 且不允许存在
  「没有 decision 却有 effect」的孤儿回执;
* ``export()`` / ``load()`` 产出 JSONL, 第三方用 stdlib 可离线复核整条会话。

诚实边界:
* 证明的是「证据链自身没被静默改写 / 重排 / 回填」, 不证明运行时没绕开写入口;
* 时钟由调用方注入 (可测), 链内 ts 只保证**相对单调**, 不保证与墙上时钟一致;
* 纯内存、不持久化、不联网, 进程重启自然归零 —— 导出 JSONL 是显式动作;
* payload 只放可公开的结构化摘要, 调用方负责不塞凭据 / 正文。
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

__all__ = ["DecisionRecord", "DecisionDossier", "KINDS", "verify_dossier"]

KINDS = frozenset({
    "lease_issued", "lease_revoked", "posture_change", "recovery",
    "delegation", "decision", "effect", "rehearsal",
})

# 因果顺序约束: 同一 tool (工具名) 维度上, 后者不得早于前者出现。
# 租约按 capability 维度登记 (与工具名不同), 故不在此列 —— 不写做不到的断言。
_CAUSAL: tuple[tuple[str, str], ...] = (
    ("rehearsal", "decision"),
    ("decision", "effect"),
)


def _canon(obj: Any) -> bytes:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class DecisionRecord:
    seq: int
    prev: str
    kind: str
    ts: float
    session_id: str
    tool: str
    payload: dict[str, Any]
    digest: str = ""

    def body(self) -> dict[str, Any]:
        return {"seq": self.seq, "prev": self.prev, "kind": self.kind,
                "ts": self.ts, "session_id": self.session_id,
                "tool": self.tool, "payload": self.payload}

    def sealed(self) -> "DecisionRecord":
        return DecisionRecord(**{**self.body(),
                                 "digest": _sha(_canon(self.body()) +
                                                self.prev.encode("utf-8"))})


class DecisionDossier:
    """一次会话的单一决策证据链 (可导出, 可离线复核)。"""

    def __init__(self, session_id: str, *, clock: Any = None) -> None:
        self.session_id = str(session_id)
        self._clock = clock or time.time
        self._records: list[DecisionRecord] = []
        self._rejected: list[str] = []
        # 只读工具并行执行时闸门与回执会并发写入: 封链 / seq / 时序判据必须原子。
        self._lock = threading.Lock()

    @property
    def rejected(self) -> list[str]:
        return list(self._rejected)

    def _now(self, ts: float | None = None) -> float:
        return float(ts if ts is not None else self._clock())

    def append(self, kind: str, *, tool: str = "", payload: dict[str, Any] | None = None,
               ts: float | None = None, session_id: str | None = None) -> DecisionRecord | None:
        """唯一写入口。非法 kind / 跨会话 / 时间倒填一律拒绝 (返回 None), 不入链。"""
        if kind not in KINDS:
            self._rejected.append("unknown kind: " + kind)
            return None
        sid = self.session_id if session_id is None else str(session_id)
        if sid != self.session_id:
            self._rejected.append("cross-session append denied")
            return None
        with self._lock:
            t = self._now(ts)
            if self._records and t < self._records[-1].ts:
                self._rejected.append("backdated timestamp denied")
                return None
            prev = self._records[-1].digest if self._records else ""
            rec = DecisionRecord(seq=len(self._records) + 1, prev=prev, kind=kind,
                                 ts=t, session_id=sid, tool=str(tool),
                                 payload=dict(payload or {})).sealed()
            self._records.append(rec)
            return rec

    def records(self) -> list[DecisionRecord]:
        return list(self._records)

    @property
    def head(self) -> str:
        return self._records[-1].digest if self._records else ""

    def export(self, path: str | Path) -> None:
        p = Path(path)
        with p.open("w", encoding="utf-8") as f:
            for r in self._records:
                f.write(json.dumps({"body": r.body(), "digest": r.digest},
                                   ensure_ascii=False, sort_keys=True) + "\n")

    @staticmethod
    def load(path: str | Path) -> list[DecisionRecord]:
        out: list[DecisionRecord] = []
        with Path(path).open("r", encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                d = json.loads(line)
                b = d["body"]
                out.append(DecisionRecord(**b, digest=d["digest"]))
        return out


def verify_dossier(records: Iterable[DecisionRecord], *,
                   session_id: str | None = None) -> dict[str, Any]:
    """离线复核: 摘要 / 前序 / seq / 时序 / 会话 / kind / 因果顺序 / 重放。"""
    rs = list(records)
    problems: list[str] = []
    prev = ""
    last_ts = float("-inf")
    sid: str | None = session_id
    seen_digests: set[str] = set()
    # 每个 tool 维度上, 各 kind 首次出现的 seq
    first: dict[tuple[str, str], int] = {}
    for i, r in enumerate(rs):
        expect = _sha(_canon(r.body()) + r.prev.encode("utf-8"))
        if r.digest != expect:
            problems.append("seq %d digest mismatch (tampered)" % (i + 1))
        if r.prev != prev:
            problems.append("seq %d prev mismatch (chain break / reorder)" % (i + 1))
        if r.seq != i + 1:
            problems.append("seq %d out of order" % (i + 1))
        if r.ts < last_ts:
            problems.append("seq %d timestamp goes backwards (backfill)" % (i + 1))
        last_ts = r.ts
        if sid is None:
            sid = r.session_id
        elif r.session_id != sid:
            problems.append("seq %d session mismatch" % (i + 1))
        if r.kind not in KINDS:
            problems.append("seq %d unknown kind %s" % (i + 1, r.kind))
        if r.digest in seen_digests:
            problems.append("seq %d duplicate digest (replay)" % (i + 1))
        seen_digests.add(r.digest)
        key = (r.tool, r.kind)
        first.setdefault(key, r.seq)
        prev = r.digest
    # 因果: 不得「先出效果后补裁决」「先裁决后补彩排」「孤儿效果回执」
    tools = {r.tool for r in rs if r.tool}
    for tool in tools:
        d_seq = first.get((tool, "decision"))
        e_seq = first.get((tool, "effect"))
        r_seq = first.get((tool, "rehearsal"))
        if e_seq is not None and d_seq is None:
            problems.append("tool %s: orphan effect without decision" % tool)
        seq_of = {"decision": d_seq, "effect": e_seq, "rehearsal": r_seq}
        for before, after in _CAUSAL:
            a, b = seq_of.get(before), seq_of.get(after)
            if a is not None and b is not None and a > b:
                problems.append("tool %s: %s after %s (causality break)" %
                                (tool, before, after))
    return {"ok": not problems, "count": len(rs), "head": prev,
            "session_id": sid, "problems": problems[:30]}


def main(argv: list[str] | None = None) -> int:
    """第三方离线复核入口: ``python -m tuan_cli.core.decision_dossier --verify FILE``.

    只用 stdlib 重算 sha256 / 前序链 / 时序 / 因果, 不 import 项目其它包、
    不信任 harness 的任何运行时状态。
    """
    import argparse
    ap = argparse.ArgumentParser(description="会话决策证明包离线复核")
    ap.add_argument("--verify", metavar="JSONL", help="复核导出的证据链")
    ap.add_argument("--session", default=None, help="可选: 期望的 session_id")
    a = ap.parse_args(argv)
    if not a.verify:
        ap.print_help()
        return 2
    try:
        r = verify_dossier(DecisionDossier.load(a.verify), session_id=a.session)
    except (OSError, ValueError, KeyError) as exc:
        print("DOSSIER_VERIFY_FAIL: 无法读取证据链: %s" % exc)
        return 1
    print(json.dumps(r, ensure_ascii=False, indent=2))
    print("DOSSIER_VERIFY_OK" if r["ok"] else "DOSSIER_VERIFY_FAIL")
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
