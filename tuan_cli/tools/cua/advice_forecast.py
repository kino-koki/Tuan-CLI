# -*- coding: utf-8 -*-
"""建议有效性预演：发出"下一步"之前，先自检它会不会被现状吃掉。

v76 的采纳闭环是**事后**回溯（上一轮建议有没有被采纳、有没有解决），
v83 的可执行性只管**语法**（`parse_line` 能不能跑）。中间空着一层：
建议在当前证据状态下**是否具备推进可能性**。真实反例：

* 契约作用域 mismatch 时给 `observe` —— 旧尺子没重绑，取多少次屏
  都不会证实当前目标；
* ax/ocr 通道已 failure 时给 `observe` —— 传感器自己坏了，重取屏
  拿到的还是空信号；
* 证据 stale 时给 `observe` —— 帧差门控可能继续回退旧观测。

这些建议语法上完全合法（`executable`），却必然无效，正是"建议疲劳"
的另一半来源。本模块做**只读预演**（不执行、不改 next_best）：

- `forecast(outcome)` 从结果卡 `evidence` + `next_best` 提取信号，
  按可复核的规则表逐条判定，输出 `viable / conditional / futile`
  与 `blocked_by` / `reason` / `remedy`；
- `futile` 不偷偷替换用户看到的动作（与 v83 一致），而是给**先做什么**
  的具体 remedy，并在 `render_detail` 给可见 `[建议有效性预演]` 说明；
- `digest` 稳定可对 `outcome.to_dict()` 离线重算；跨账本不变量 I20
  据此校验随包声明没被事后改写。

诚实边界：预演是**基于已知状态维度**的工程研判，不是对未来执行结果
的保证；只判"当前状态是否会吃掉这条建议"，不证明采纳后一定成功。
不改判定、不改命令轨迹与闸门。

用法::

    from tuan_cli.tools.cua.advice_forecast import forecast
    f = forecast(outcome)
    f.status, f.blocked_by, f.remedy, f.digest
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

_STATES = ("viable", "conditional", "futile")


def _dict(x: Any) -> dict[str, Any]:
    return dict(x) if isinstance(x, dict) else {}


def _sha(obj: Any) -> str:
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


@dataclass(frozen=True)
class Forecast:
    status: str = "viable"
    blocked_by: str = ""
    action: str = ""
    source: str = ""
    reason: str = ""
    remedy: str = ""
    digest: str = ""
    signals: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"status": self.status, "blocked_by": self.blocked_by,
                "action": self.action, "source": self.source,
                "reason": self.reason, "remedy": self.remedy,
                "digest": self.digest,
                "honest_futility": self.status != "viable",
                "note": "只读预演; 不保证采纳后一定成功, 不改 next_best"}


def signals(o: Any) -> dict[str, Any]:
    """从结果卡（对象或 dict）提取只读状态信号。"""
    if isinstance(o, dict):
        d = dict(o)
        nb = d.get("next_best")
    else:
        d = o.to_dict() if hasattr(o, "to_dict") else {}
        nb = getattr(o, "next_best", None)
    nb_d = (dict(nb) if isinstance(nb, dict)
            else (nb.to_dict() if nb is not None
                  and hasattr(nb, "to_dict") else {}))
    e = _dict(d.get("evidence"))
    cs = _dict(e.get("contract"))
    fresh = _dict(e.get("freshness"))
    drift = _dict(e.get("drift"))
    effort = _dict(e.get("effort"))
    rc = _dict(e.get("root_cause"))
    ph = _dict(e.get("perception_health"))
    eff = _dict(e.get("effect"))
    return {
        "status": str(d.get("status", "") or ""),
        "has_next": nb is not None,
        "action": str(nb_d.get("action", "") or ""),
        "kind": str(nb_d.get("kind", "") or ""),
        "source": str(nb_d.get("source", "") or ""),
        "scope_mismatch": bool(cs.get("scope_mismatch")),
        "applicable": cs.get("applicable", True),
        "channel_failure": str(ph.get("status", "")) == "failure",
        "channel_inconclusive": bool(ph.get("inconclusive")),
        "stale": bool(fresh.get("stale")),
        "fresh_state": str(fresh.get("state", "") or ""),
        "drift_suspect": bool(drift.get("suspect")),
        "budget_stop": bool(effort.get("should_stop")),
        "primary": str(rc.get("primary", "") or ""),
        "streak": int(eff.get("streak", 0) or 0),
    }


def forecast(o: Any) -> Forecast:
    """对一张结果卡做只读建议有效性预演（纯函数、离线可重算）。"""
    s = signals(o)
    status, blocked, reason, remedy = "viable", "", "", ""
    if not s["has_next"]:
        reason = "本轮无下一步建议，无需预演"
    elif s["scope_mismatch"] and s["source"] != "contract_scope":
        status, blocked = "futile", "contract_scope"
        reason = ("契约作用域 mismatch：旧目标的完成条件尚未重绑，"
                  "任何动作都不会被判成当前目标达成")
        remedy = "先重新编译/显式绑定当前目标的完成契约，再执行该建议"
    elif s["channel_failure"] and s["action"] == "observe":
        status, blocked = "futile", "perception_health"
        reason = ("ax/ocr 双通道已连续无信号（传感器故障），重取屏"
                  "仍会拿到空观测；'没看到'不等于条件未满足")
        remedy = "先修复/接入 ax_provider / ocr_provider / 帧源，再重跑"
    elif s["drift_suspect"] and s["source"] != "viewport_drift":
        status, blocked = "conditional", "viewport_drift"
        reason = "界面疑似已切走，切走期间的观测不会证实目标契约"
        remedy = "先回到目标应用/窗口并显式确认界面，再重取屏"
    elif s["stale"] and s["action"] == "observe":
        status, blocked = "conditional", "observation_freshness"
        reason = ("证据已过期；observe 若被帧差门控继续回退旧观测，"
                  "仍无法产生新证据")
        remedy = "确认拿到真实新观测（必要时由 observe 直调强制取屏）"
    elif s["primary"] == "budget_stop" and s["action"] == "observe":
        status, blocked = "conditional", "effort_ledger"
        reason = "轨迹已判连续空转，单纯重取屏不保证推进任何契约条件"
        remedy = "按 budget_stop 的 why 核对坐标/权限/界面来源后再决定"
    else:
        reason = "当前已知状态维度未发现会吃掉这条建议的阻断条件"
    body = {"status": status, "blocked_by": blocked,
            "action": s["action"], "source": s["source"],
            "signals": s}
    return Forecast(status, blocked, s["action"], s["source"],
                    reason, remedy, _sha(body), dict(s))


def report() -> dict[str, Any]:
    return {"name": "advice_forecast", "states": list(_STATES),
            "rules": ["contract_scope", "perception_health",
                      "viewport_drift", "observation_freshness",
                      "effort_ledger"],
            "note": "只读预演; 不保证采纳后成功, 不改 next_best"}
