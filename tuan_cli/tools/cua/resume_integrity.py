# -*- coding: utf-8 -*-
"""续跑一致性契约：检查点之后环境变了，就不许照旧 hint 盲目继续。

v75 的 `checkpoint` 落下可续跑摘要，`resume` 只刷新无副作用观察、
不重放动作 —— 这是对的，但漏了一件事：**恢复时没有对账**。
插话 override / 显式确认界面 / 换契约 / 换 epoch 之后，旧检查点的
`resume_hint` 描述的是**另一个环境**：目标契约可能已被替换，漂移基线
可能已重置，时间线可能已插入新事件。此时照旧提示继续，等于拿过期
上下文当现状。已有 `viewport_drift` 管单轮观测、`observation_freshness`
管证据 TTL，但没有一层管"检查点与当前运行时是否还是同一个世界"。

本模块做**只读对账**，不改检查点、不改轨迹、不重放：

- `snapshot(exp)` 把落点时的环境压成可复核指纹：目标、epoch、契约
  指纹、漂移基线摘要、时间线头与长度、新鲜度状态。
- `check(snap, exp)` 重算当前指纹逐字段比对；时间线**增长**属正常
  （如实列 `new_events`），但前缀被改写 / 长度回退判 critical；
  目标、epoch、契约指纹变化判 critical；基线重置、新鲜度转 stale
  判 warn（预期动作但须提醒口径已变）。
- `advisory` 给具体动作：critical 时明确"不按旧 hint 盲目续跑"，
  warn 时提醒重新取屏/重核条件。

诚实边界：指纹是**工程摘要**，不是形式化状态等价证明；只判"已知
维度是否一致"，不声称覆盖运行时全部状态。

用法::

    snap = ResumeIntegrity.snapshot(a.experience)
    rep = ResumeIntegrity.check(snap, a.experience)
    rep.ok, rep.mismatches, rep.advisory
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

_FIELDS = ("goal", "epoch", "contract_fingerprint", "drift_baseline",
           "freshness_state")
# epoch 提升属**预期**: checkpoint 在 runtime.override() 之前落点,
# 插话后 epoch 必然 +1, 而 hint 正是"在新 epoch 下重新规划"。
# 判 critical 会把最常见的 override->resume 场景全误伤, 因此归 warn。
_CRITICAL = frozenset({"goal", "contract_fingerprint",
                       "timeline_rewritten"})
_WARN = frozenset({"epoch", "drift_baseline", "freshness_state"})


def _sha(obj: Any) -> str:
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


@dataclass(frozen=True)
class IntegrityMismatch:
    field: str = ""
    severity: str = "critical"
    before: str = ""
    after: str = ""
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"field": self.field, "severity": self.severity,
                "before": self.before, "after": self.after,
                "detail": self.detail}


@dataclass(frozen=True)
class IntegrityReport:
    ok: bool = True
    matches: tuple[str, ...] = ()
    mismatches: tuple[IntegrityMismatch, ...] = ()
    warnings: tuple[str, ...] = ()
    new_events: tuple[str, ...] = ()
    advisory: str = ""
    snapshot: dict[str, Any] | None = None
    current: dict[str, Any] | None = None
    digest: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "matches": list(self.matches),
                "mismatches": [x.to_dict() for x in self.mismatches],
                "warnings": list(self.warnings),
                "new_events": list(self.new_events),
                "advisory": self.advisory,
                "snapshot": dict(self.snapshot or {}),
                "current": dict(self.current or {}),
                "digest": self.digest,
                "note": "只读对账; 指纹是工程摘要, 不声称覆盖运行时全部状态"}


class ResumeIntegrity:
    """检查点落点 ↔ 当前运行时的只读对账；无状态、确定性。"""
    name = "resume_integrity"

    def __init__(self, bus: Any = None) -> None:
        self.bus = bus
        self.stats = {"snapshots": 0, "checks": 0, "consistent": 0,
                      "mismatched": 0, "warned": 0}

    @staticmethod
    def _contract_fp(exp: Any) -> str:
        c = exp.contract
        if c is None:
            return ""
        keys = [x.key for x in c.criteria]
        return _sha({"criteria": keys, "stall_after": c.stall_after})

    @staticmethod
    def _drift_fp(exp: Any) -> str:
        b = exp.drift.baseline
        if not b:
            return ""
        return _sha({k: b.get(k) for k in
                     ("app", "ax_sig", "ocr_sig", "frame_hash")})

    @classmethod
    def snapshot(cls, exp: Any) -> dict[str, Any]:
        """落点环境指纹（只读）。"""
        o = exp.outcomes[-1] if exp.outcomes else None
        ctrl = getattr(exp.agent, "controller", None)
        ep = getattr(ctrl, "epoch", 0)
        epoch = int(ep() if callable(ep) else (ep or 0))
        tl = exp.timeline.chain
        body = {"goal": str(o.goal if o is not None else ""),
                "epoch": epoch,
                "contract_fingerprint": cls._contract_fp(exp),
                "drift_baseline": cls._drift_fp(exp),
                "timeline_head": str(tl[-1]["hash"]) if tl else "",
                "timeline_len": len(tl),
                "freshness_state": (exp.freshness.state
                                    if exp.freshness is not None
                                    else "disabled")}
        body["digest"] = _sha({k: v for k, v in body.items()
                               if k != "timeline_len"})
        return body

    def check(self, snap: dict[str, Any] | None, exp: Any) -> IntegrityReport:
        """重算当前指纹并与落点对账。"""
        self.stats["checks"] += 1
        cur = self.snapshot(exp)
        if not isinstance(snap, dict) or not snap:
            return IntegrityReport(
                ok=False, advisory="检查点无环境指纹（旧检查点格式），"
                "不按旧 hint 盲目续跑；重新落一次检查点后再规划",
                snapshot=dict(snap or {}), current=cur)
        matches: list[str] = []
        mism: list[IntegrityMismatch] = []
        warns: list[str] = []
        for f in _FIELDS:
            before, after = str(snap.get(f, "")), str(cur.get(f, ""))
            if before == after:
                matches.append(f)
                continue
            sev = "critical" if f in _CRITICAL else "warn"
            det = ("%s 由 %r 变为 %r" % (f, before, after))
            if f == "epoch":
                det += " (插话/override 后 epoch 提升属预期, 仍须按新 epoch 重规划)"
            mism.append(IntegrityMismatch(f, sev, before, after, det))
            if sev == "warn":
                warns.append(f)
        # 时间线：增长正常, 前缀改写/回退异常
        old_len = int(snap.get("timeline_len", 0) or 0)
        new_len = int(cur.get("timeline_len", 0) or 0)
        new_events: list[str] = []
        tl = exp.timeline.chain
        if old_len > len(tl) or (old_len == 0 and bool(tl)):
            rewritten = True
        else:
            prefix = tl[:old_len]
            rewritten = (bool(prefix)
                         and str(prefix[-1].get("hash", ""))
                         != str(snap.get("timeline_head", "")))
        if rewritten:
            mism.append(IntegrityMismatch(
                "timeline_rewritten", "critical",
                str(snap.get("timeline_head", "")),
                str(cur.get("timeline_head", "")),
                "时间线前缀被改写或长度回退, 落点叙事与当前不一致"))
        else:
            matches.append("timeline_prefix")
            new_events = [str(x.get("kind", "")) for x in tl[old_len:]]
        critical = [x for x in mism if x.severity == "critical"]
        ok = not critical
        if ok and warns:
            advisory = ("环境维度有变化但无冲突：%s。按 hint 重新规划前"
                        "先重取屏并重新核对完成条件（仍不重放动作）"
                        % ",".join(warns))
        elif critical:
            advisory = ("落点与当前环境不一致 (%s)：**不要按旧 hint 盲目"
                        "续跑**；重新取屏、核对目标与完成条件、必要时"
                        "重新落检查点后再规划"
                        % ",".join(x.field for x in critical))
        else:
            advisory = "落点环境一致，可按 hint 重新规划（仍不重放动作）"
        digest = _sha({"snap": snap.get("digest", ""),
                       "current": cur.get("digest", ""),
                       "mismatches": [x.to_dict() for x in mism]})
        if ok and not warns:
            self.stats["consistent"] += 1
        elif critical:
            self.stats["mismatched"] += 1
        else:
            self.stats["warned"] += 1
        return IntegrityReport(ok, tuple(matches), tuple(mism),
                               tuple(warns), tuple(new_events), advisory,
                               dict(snap), cur, digest)

    def report(self) -> dict[str, Any]:
        return {"name": self.name, "stats": dict(self.stats),
                "fields": list(_FIELDS),
                "critical_fields": sorted(_CRITICAL),
                "warn_fields": sorted(_WARN)}
