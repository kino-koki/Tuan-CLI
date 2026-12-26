# -*- coding: utf-8 -*-
"""时钟异常守卫：别让"改一下系统时间"静默掐掉安全传感器。

姿态预算、决策证明包、恢复凭证、信号桥节流**全部**读 wall clock
(`time.time()`)。几乎没人把"时钟异常"当成 agent harness 的制动器
攻击面，但它是真实且双向的：

* **回拨**（NTP 校正 / 用户改时间 / 容器快照恢复）：
  `_last_signal_probe` 是 wall-clock 基准，回拨后
  `now - last_probe >= 30` 长期不成立 → 隔离后端探测**静默被节流**，
  新失血不再被采集；同时 `t - e.at` 变负，失血事件永不过期，
  姿态卡在升级态（fail-closed 方向，但会永久卡死且难诊断）。
* **前跳**：`t - e.at` 巨大 → 失血事件瞬间"过期"，`score()` 归零；
  `_posture` 单调不自动降（既有防线守住了），但节流基准落后，
  每次工具调用都重跑重探测，产生噪声。

本模块不改任何既有判据，而是提供**单调化时间基准 + 可复核异常账**：

- 双读数：wall (`time.time`) 与 mono (`time.monotonic`)；
  `expected = prev_wall + (mono - prev_mono)` 是按真实经过时间推算的
  墙上时间，与系统改时间无关；
- ``check()`` 比较 ``wall`` 与 ``expected``，超出容差判
  ``backward`` / ``forward``，写 sha256 链（seq/prev/hash/wall/mono/
  expected/skew/state），``verify()`` 离线复核篡改/断链/乱序/状态白名单；
- ``now()`` 返回 **expected**（单调推算值），供节流基准使用 ——
  时钟异常不影响"真实过了多久"，因此不能让探测器静默；
- 异常**单独**记事件并交给调用方喂回姿态预算（`clock_skew` 失血），
  绝不把"时间对不上"悄悄当成健康证明。

诚实边界：只观测与推算，不改系统时钟、不改既有 `score()` 的
window 语义（PostureBudget 的 clock 仍由调用方注入）；不联网对时；
链是进程内账本，不落盘、不跨进程；容差是工程默认值。

用法::

    g = ClockGuard()
    state = g.check()          # "ok" / "backward" / "forward"
    monotonic_wall = g.now()   # 单调推算的墙上时间基准
    g.verify(), g.report()
"""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from typing import Any

_STATES = ("ok", "backward", "forward")


def _sha(obj: Any) -> str:
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True)
class ClockEvent:
    state: str = "ok"
    wall: float = 0.0
    mono: float = 0.0
    expected: float = 0.0
    skew: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {"state": self.state, "wall": round(self.wall, 6),
                "mono": round(self.mono, 6),
                "expected": round(self.expected, 6),
                "skew": round(self.skew, 6)}


class ClockGuard:
    """wall/mono 双读数守卫；异常可离线复核，时间基准单调。"""

    name = "clock_guard"

    def __init__(self, *, wall: Any = None, mono: Any = None,
                 tolerance: float = 1.0) -> None:
        self._wall = wall or time.time
        self._mono = mono or time.monotonic
        self.tolerance = float(tolerance)
        self._prev_wall: float | None = None
        self._prev_mono: float | None = None
        self._expected: float = 0.0
        self.chain: list[dict[str, Any]] = []
        self.stats = {"checks": 0, "ok": 0, "backward": 0, "forward": 0}

    def _read(self) -> tuple[float, float]:
        return float(self._wall()), float(self._mono())

    def check(self) -> str:
        """取一次双读数，返回状态；异常写链（链内可离线复核）。"""
        wall, mono = self._read()
        self.stats["checks"] += 1
        if self._prev_wall is None or self._prev_mono is None:
            self._prev_wall, self._prev_mono = wall, mono
            self._expected = wall
            state = "ok"
            skew = 0.0
        else:
            expected = self._prev_wall + (mono - self._prev_mono)
            skew = wall - expected
            if abs(skew) <= self.tolerance:
                state = "ok"
                self._prev_wall, self._prev_mono = wall, mono
            else:
                state = "backward" if skew < 0 else "forward"
                # 基准**不锚到被篡改的 wall**, 而是留在单调推算轴上:
                # now() 永远按真实经过时间推进, 节流基准不会被时间旅行掐死;
                # 时钟持续异常时每次 check 如实报, 由调用方去重喂回失血。
                self._prev_wall, self._prev_mono = expected, mono
            self._expected = self._prev_wall
        self.stats[state] = self.stats.get(state, 0) + 1
        body: dict[str, Any] = {
            "seq": len(self.chain) + 1,
            "state": state, "wall": round(wall, 6),
            "mono": round(mono, 6),
            "expected": round(self._expected, 6),
            "skew": round(skew, 6)}
        prev = str(self.chain[-1]["hash"]) if self.chain else "0" * 64
        body["prev_hash"] = prev
        body["hash"] = _sha({"prev": prev, **{k: v for k, v in
                                               body.items()
                                               if k != "prev_hash"}})
        self.chain.append(body)
        return state

    def now(self) -> float:
        """单调推算的墙上时间基准；未初始化时先 check()。"""
        if self._prev_wall is None:
            self.check()
        return float(self._expected)

    @property
    def last_state(self) -> str:
        return str(self.chain[-1]["state"]) if self.chain else "ok"

    @property
    def last_skew(self) -> float:
        return float(self.chain[-1]["skew"]) if self.chain else 0.0

    def verify(self) -> dict[str, Any]:
        """离线复核：seq / prev / hash / 状态白名单 / mono 单调。"""
        prev = "0" * 64
        last_mono = float("-inf")
        for i, r in enumerate(self.chain):
            if not isinstance(r, dict):
                return {"ok": False, "reason": "non-dict at %d" % i}
            if int(r.get("seq", -1)) != i + 1:
                return {"ok": False, "reason": "seq gap at %d" % i}
            if str(r.get("prev_hash", "")) != prev:
                return {"ok": False, "reason": "prev break at %d" % i}
            if str(r.get("state", "")) not in _STATES:
                return {"ok": False, "reason": "bad state at %d" % i}
            if float(r.get("mono", -1)) < last_mono:
                return {"ok": False, "reason": "mono backwards at %d" % i}
            last_mono = float(r.get("mono", 0))
            body = {k: v for k, v in r.items() if k not in ("hash",
                                                             "prev_hash")}
            if _sha({"prev": prev, **body}) != r["hash"]:
                return {"ok": False, "reason": "hash mismatch at %d" % i}
            prev = str(r["hash"])
        return {"ok": True, "records": len(self.chain),
                "head": prev[:16],
                "note": "链内复核; 异常单独记事件, 不当成健康证明"}

    def report(self) -> dict[str, Any]:
        return {"name": self.name, "stats": dict(self.stats),
                "tolerance_s": self.tolerance,
                "last_state": self.last_state,
                "monotonic_now": round(self.now(), 6),
                "chain": [dict(x) for x in self.chain],
                "verify": self.verify(),
                "note": "只观测/推算; 不改系统时钟, 不改既有 score() 语义"}


def report() -> dict[str, Any]:
    return {"name": "clock_guard", "states": list(_STATES),
            "note": "wall/mono 双读数; 时钟异常不能让传感器静默"}
