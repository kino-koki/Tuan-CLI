# -*- coding: utf-8 -*-
"""安全模式库的**静态编译视图**与**动态抑制快照**（热路径三件套收敛）。

背景（本轮 cProfile）
--------------------
字面量预筛后 ``re.Pattern.search`` 从 115745 次降到 14670 次，但每次
``_match_any`` / ``_match_patterns_multi`` 仍要为 622 条模式逐条做：
``_label_suppressed`` → ``_compiled`` → ``required_literal``。
50 次评分里这三件套被调约 7.8 万 / 7.8 万 / 4.9 万次，仍是可观开销。
其中**编译结果与必需字面量只由模式字符串决定，模式库是模块级静态常量**；
抑制状态可由用户本地配置改变，但变化极稀疏。

设计
----
把「每条命令都重算的三件套」拆成两层，都是**语义等价**变换：

1. ``compiled_view(fp)``：按模式库内容指纹（``tuple(patterns)``，可 hash）
   缓存 ``(compiled, key, label)`` 三元组；编译对象全仓**只此一份**
   （``_COMPILED`` 有界 2048 + Lock），替代原先 redline / score 各持一份字典。
2. ``active_view(fp, snapshot, critical_labels)``：按 (内容指纹,
   抑制快照, 硬红线 label 集合) 缓存「未被抑制的有效模式三元组」。
   ``snapshot`` 每次调用现取（读内存缓存 set，成本极低），
   所以 ``suppress()`` / ``release()`` / ``reset_cache()`` 的动态性**完整保留**。

等价性承诺
----------
- ``_label_suppressed(label)`` = ``False`` if label in ``_CRITICAL_LABELS``
  else ``bool(is_suppressed(label))``（异常一律 False）；
  ``is_suppressed`` = 任一抑制关键字等于 label 或出现在 label 中。
  ``suppressed_label_set`` 用完全相同的规则构造 frozenset，并排除硬红线 label。
- 有效模式顺序 = 原模式库顺序（逐条过滤），首个命中即 True 的语义不变；
  ``label`` 随三元组保留，``reasons`` 的顺序与重复度不变。
- 任何读取 / 解析异常 → 空快照 / 空抑制集 → **全部模式生效**（fail-closed 方向）。

3. ``candidate_view(fp, snapshot, critical_labels, text)``：按**文本**缓存
   「通过两层 guard 的 (compiled, label) 元组」。稳态 cProfile 显示剩余
   正则搜索里 84.5% 是 any_of guard 判据本身，而同一文本在一次评分内及
   重复评分间命中率极高（实测 610 次文本调用只有 96 个唯一组合）。
   guard 决策只由这四项决定，纯函数 → 缓存安全，顺序保持库内顺序。

RAM 口径：编译缓存 2048 上限、编译视图 32 上限、抑制集 64 上限、
有效视图 64 上限、候选视图 512 上限，全部 ``lru_cache`` / 显式有界字典，
不随输入增长；候选元组只持有对共享编译对象的引用，不复制正则。
"""
from __future__ import annotations

import re
import threading
from functools import lru_cache
from typing import Any, cast

from .safety_literal_index import any_of_regex, guard_info

# ---- 全仓唯一的编译正则缓存（替代原先 redline / score 各持一份） ----
_COMPILED: dict[str, "re.Pattern[str]"] = {}
_COMPILED_LOCK = threading.Lock()
_COMPILED_MAX = 2048

_VIEW_MAX = 32
_SUPPRESSED_MAX = 64
_ACTIVE_MAX = 64

_LABEL_CATALOG: Any = None


def compiled_pattern(pattern: Any) -> Any:
    """取编译后的正则（IGNORECASE），全仓唯一的有界缓存 + 线程安全。

    与旧 ``safety_redline._compiled`` / ``safety_score._compiled`` 语义一致，
    但两处不再各自编译一份，RAM 省掉一整份 622 条 Pattern 对象。
    """
    if hasattr(pattern, "search"):
        return pattern
    p = _COMPILED.get(pattern)
    if p is None:
        p = re.compile(pattern, re.IGNORECASE)
        with _COMPILED_LOCK:
            p = _COMPILED.get(pattern) or p
            if len(_COMPILED) >= _COMPILED_MAX:
                _COMPILED.clear()
            _COMPILED[pattern] = p
    return p


@lru_cache(maxsize=_VIEW_MAX)
def compiled_view(fp: Any) -> Any:
    """模式库内容指纹 → ``((compiled, str_key, any_keys, label, any_re), ...)``。

    保持库内顺序；两层 guard 见 ``safety_literal_index.guard_info``，
    ``any_re`` 是 ``any_keys`` 的等价预编译 alternation 正则 (无则 None)。
    """
    out = []
    for pattern, label in fp:
        str_key, any_keys = guard_info(pattern)
        out.append((compiled_pattern(pattern), str_key, any_keys, label,
                    any_of_regex(any_keys)))
    return tuple(out)


def suppression_snapshot() -> tuple[str, ...]:
    """当前抑制关键字的稳定快照；读取失败一律空快照（全部模式生效）。"""
    try:
        from ..core.blacklist_override import suppressed_labels
        return tuple(sorted(suppressed_labels()))
    except Exception:  # noqa: BLE001 - 与 _get_suppressed_fn 的降级口径一致
        return ()


def _label_catalog() -> tuple[str, ...]:
    """全部模式库 label 的并集（懒加载，避免顶层 import 造成循环依赖）。"""
    global _LABEL_CATALOG
    if _LABEL_CATALOG is None:
        from . import safety_redline as sr
        pats = (sr._CRITICAL_PATTERNS + sr._HIGH_PATTERNS + sr._MEDIUM_PATTERNS
                + sr._REDLINE_PATTERNS + sr._EXTREME_PATTERNS)
        _LABEL_CATALOG = tuple(dict.fromkeys(label for _, label in pats))
    return cast("tuple[str, ...]", _LABEL_CATALOG)


@lru_cache(maxsize=_SUPPRESSED_MAX)
def suppressed_label_set(snapshot: Any, critical_labels: Any) -> "frozenset[str]":
    """快照 → 被抑制的 label 集合（复刻 ``is_suppressed`` 的逐字规则）。"""
    out: set[str] = set()
    labels = _label_catalog()
    for kw in snapshot:
        for label in labels:
            if label in critical_labels:
                continue
            if kw == label or kw in label:
                out.add(label)
    return frozenset(out)


@lru_cache(maxsize=_ACTIVE_MAX)
def active_view(fp: Any, snapshot: Any, critical_labels: Any) -> Any:
    """(模式库指纹, 抑制快照, 硬红线 label 集) → 有效 (compiled, key, label) 元组。"""
    suppressed = suppressed_label_set(snapshot, critical_labels)
    return tuple(v for v in compiled_view(fp) if v[3] not in suppressed)


def view(patterns: Any, critical_labels: Any) -> Any:
    """调用方入口：现取抑制快照 + 命中有效视图缓存。"""
    return active_view(tuple(patterns), suppression_snapshot(), critical_labels)


# ---------------------------------------------------------------------------
# 候选模式视图: 把「每文本 × 每模式」的 guard 判定收敛为按文本缓存的纯函数
# ---------------------------------------------------------------------------
_CANDIDATE_MAX = 512


@lru_cache(maxsize=_CANDIDATE_MAX)
def candidate_view(fp: Any, snapshot: Any, critical_labels: Any, text: str) -> Any:
    """(模式库指纹, 抑制快照, 硬红线集, 文本) → 通过 guard 的 ``(compiled, label)``。

    guard 决策只由这四个参数决定 (``low = text.lower()`` 是纯函数),
    故可安全缓存; 抑制状态一变, ``snapshot`` 换键立即失效。

    顺序 = 原模式库顺序 (逐条过滤), 因此:
      - ``_match_patterns_multi`` 的 label 追加顺序与重复度不变;
      - ``_match_any`` 的「首个命中即 True」语义不变。
    缓存内的 ``compiled`` 是对全仓唯一编译缓存里对象的**引用**, 不复制正则,
    且容量 512 有界, 不随输入增长。
    """
    low = text.lower()
    out: list[Any] = []
    for v in active_view(fp, snapshot, critical_labels):
        # 两层保守 guard 内联: 冷路径 (缓存 miss) 也要避免每模式一次
        # Python 函数帧 / 生成器帧, 与热路径原内联判据逐字同义。
        str_key, any_keys, any_re = v[1], v[2], v[4]
        if str_key:
            ok = str_key in low
        elif any_re is not None:
            ok = any_re.search(low) is not None
        elif any_keys:
            ok = any(k in low for k in any_keys)
        else:
            ok = True
        if ok:
            out.append((v[0], v[3]))
    return tuple(out)


def candidates_for(patterns: Any, critical_labels: Any, text: str) -> Any:
    """调用方入口: 现取抑制快照 + 命中候选视图缓存。"""
    return candidate_view(tuple(patterns), suppression_snapshot(),
                          critical_labels, text)


def cache_info() -> dict[str, Any]:
    """供 RAM 有界性门禁读取。"""
    def info(f: Any) -> dict[str, int]:
        i = f.cache_info()
        return {"maxsize": i.maxsize, "currsize": i.currsize,
                "hits": i.hits, "misses": i.misses}
    return {"compiled": {"entries": len(_COMPILED), "maxsize": _COMPILED_MAX},
            "compiled_view": info(compiled_view),
            "suppressed_label_set": info(suppressed_label_set),
            "active_view": info(active_view),
            "candidate_view": info(candidate_view)}
