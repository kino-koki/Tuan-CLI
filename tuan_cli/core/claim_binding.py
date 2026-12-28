# -*- coding: utf-8 -*-
"""随包结论复核的**单一真源**：``claimed`` 必须是重算结论的逐字段全等副本。

终审实测复现的系统性缺口：全仓十余处 ``verify_claim`` /
``verify_report`` / ``recompute_*`` 都是"逐字段比对"——比 digest、ok、
再加两三个顺手想到的字段。导出的证据报告里改任意**没被比对**的诊断字段
（``results`` / ``fail`` / ``count`` / ``problems`` / ``entries`` /
``note`` / 整个 ``checks`` 判据字典…）并保留 digest，离线复核一律判绿。
"防随包摘要被事后改写"因此只在少数几个字段上成立。

第二十三轮给 ``authority_guard.verify_report`` 补了 body digest 绑定，
但那是**局部**修法，且只有在 digest 恰好等于 body 全集的 hash 时才可用
（多数账本 ``verify()`` 的 digest 是链/verdict_body 的 hash，不是返回
dict 的 hash）。本模块给出适用于两种形态的统一判据：

* ``recomputed`` 是重算出的**完整结论**（dict 或带 ``to_dict()`` 的对象）；
* ``claimed`` 中**重算结论的每个字段**都必须逐值存在（含 digest），
  被改 / 被删一律判红并给出具体字段名；
* ``claimed`` 允许带额外扩展字段（如 ``ExecutionGate`` 包装对账结论时
  补的 ``inconclusive_dispatch`` / ``state``），如实列在 ``extra_fields``
  里但不判红——离线层无法判定扩展元数据的真假，不伪造结论。

这是"全集绑定"而非"再补几个字段"，未来新增字段自动被覆盖。跨模块统一
调用同一个函数，避免本项目反复出现的"多套口径各自为政"。

诚实边界：只保证随包结论与重算结论一致，不证明重算逻辑本身正确，也不
证明账本链内容真实；``claimed`` 的 digest 由各模块自己定义，本模块不
重新解释其语义。
"""
from __future__ import annotations

import json
from typing import Any


def _canon(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"))


def as_dict(recomputed: Any) -> dict[str, Any]:
    """把重算结论规范成 dict；对象走 ``to_dict()``，其余如实转 dict。"""
    if hasattr(recomputed, "to_dict"):
        try:
            d = recomputed.to_dict()
            if isinstance(d, dict):
                return dict(d)
        except Exception:  # noqa: BLE001 - 不伪造健康
            pass
    return dict(recomputed) if isinstance(recomputed, dict) else {}


def bind_claim(claimed: Any, recomputed: Any) -> dict[str, Any]:
    """离线复核随包结论：返回 ``{ok, problems, recomputed}``。

    与 ``verify_report`` / ``verify_claim`` / ``recompute_*`` 的调用约定
    一致：``ok`` 表示随包结论没被事后改写；``problems`` 给出逐字段诊断；
    ``recomputed`` 是本次重算的完整结论，供第三方直接对照。
    """
    r = as_dict(recomputed)
    c = dict(claimed) if isinstance(claimed, dict) else {}
    errs: list[str] = []
    if not r:
        errs.append("recomputed claim empty")
    extra = sorted(set(c) - set(r))
    missing = sorted(set(r) - set(c))
    if missing:
        errs.append("missing claim fields: " + ",".join(missing))
    for key in sorted(set(r) - set(missing)):
        # 用规范化字符串比较, 兼容 list/tuple、dict 顺序等 JSON 等价形态
        if _canon(c[key]) != _canon(r[key]):
            errs.append("%s mismatch" % key)
    return {"ok": not errs, "problems": errs, "recomputed": r,
            "extra_fields": extra}
