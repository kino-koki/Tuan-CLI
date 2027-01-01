# -*- coding: utf-8 -*-
"""正则模式**保守必需字面量**的两层预筛索引（热路径等价加速）。

动机
----
``score()`` 稳态 cProfile：``re.Pattern.search`` 14670 次、0.135s，
占 53% 内部时间。按 (模式, 文本, 窗) 分解后发现 **95.5% 的搜索
(206/216 每条命令) 来自 69 条「空 key」模式** —— 它们以 ``BRANCH`` /
``ASSERT`` / ``SUBPATTERN`` / ``MAX_REPEAT`` 开头，旧版只取「顶层连续
LITERAL 串」，遇到这些 op 就放弃。本版递归穿过它们，把必要条件取出来。

两层保守必要条件
----------------
``guard_info(pattern) -> (str_key, any_keys)``：

- ``str_key``：**任何成功匹配都必然包含**的最长连续 ASCII 字面量（小写）。
- ``any_keys``：当 ``str_key`` 为空时，``BRANCH`` 各分支的必需字面量并集；
  **任何成功匹配必然至少包含其中一个**。

判定规则（``_guards`` 递归，只做保守下界）
------------------------------------------
设节点序列是 AND 关系，则匹配成功时每个节点的 AND 型 guard 都必然成立：

- ``LITERAL``：累积连续串；非 ASCII 断串（规避 IGNORECASE 的 Unicode
  大小写折叠边缘差异）。
- ``SUBPATTERN``：子模式必然匹配 → 取内层最长 str guard。
- ``ASSERT``（正向 lookahead / lookbehind）：要求文本里存在该模式 →
  取内层最长 str guard。``ASSERT_NOT``（负向断言）**跳过** —— 它的内部
  字面量不是必要条件。
- ``MAX_REPEAT`` / ``MIN_REPEAT`` 且 ``min >= 1``：至少匹配一次 →
  取内层最长 str guard；``min == 0`` 跳过。
- ``BRANCH``：某一分支匹配。若**每个**分支都能给出 str guard，
  则 (a) 所有分支 guard 的交集是 str guard，(b) 并集构成 ``any_of``
  必要条件；只要有一个分支提不出 guard，整个约束**放弃**（保守）。
- ``IN`` / ``ANY`` / ``AT`` / ``GROUPREF`` / ``CATEGORY`` / 其它：跳过。
- 解析异常、内部 API 变化、非字符串模式 → 空 guard，调用方**必跑正则**。

因为 guard 只来自 ``LITERAL``（必须消费字符），上述每一步都是必要条件，
所以 ``can_skip_guard`` 为真时正则**必定**不匹配 —— 这是等价变换而非
启发式放宽。

滑窗安全性：guard 串长度限 ``<= 256``；滑窗 512 / 步长 256（50% 重叠）
保证任意长度 <= 256 的连续区间必然完整落在某个窗口内，不会被窗边界切断。

RAM 口径：``guard_info`` 按模式字符串 ``lru_cache(2048)`` 有界缓存
（现行唯一模式 637 条），不随输入增长；只缓存短字符串，不持有编译对象。
"""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

try:  # Python 3.11+: 内部实现收敛到 re._parser
    from re import _parser as _sre  # type: ignore[attr-defined]
except ImportError:  # pragma: no cover - 老版本兜底
    try:
        import sre_parse as _sre  # type: ignore[no-redef]
    except ImportError:
        _sre = None  # type: ignore[assignment]

_MIN_LITERAL = 2
_MAX_GUARD_LEN = 256  # 与 _match_any 的 512 窗 / 256 步长对应
_CACHE_SIZE = 2048

_LITERAL = getattr(_sre, "LITERAL", None)
_BRANCH = getattr(_sre, "BRANCH", None)
_SUBPATTERN = getattr(_sre, "SUBPATTERN", None)
_MAX_REPEAT = getattr(_sre, "MAX_REPEAT", None)
_MIN_REPEAT = getattr(_sre, "MIN_REPEAT", None)
_ASSERT = getattr(_sre, "ASSERT", None)


def _guards(seq: Any) -> tuple[list[str], list[tuple[str, ...]]]:
    """返回 (AND 型 str guard 列表, any_of 型 guard 列表)，都是保守必要条件。"""
    strs: list[str] = []
    anys: list[tuple[str, ...]] = []
    buf: list[str] = []

    def flush() -> None:
        s = "".join(buf)
        if _MIN_LITERAL <= len(s) <= _MAX_GUARD_LEN and all(ord(c) < 128 for c in s):
            strs.append(s.lower())
        buf.clear()

    for op, av in seq:
        if op is _LITERAL:
            c = chr(av)
            if ord(c) < 128:
                buf.append(c.lower())
                continue
            flush()
            continue
        flush()
        sub = None
        if op is _SUBPATTERN:
            sub = av[3]
        elif op in (_MAX_REPEAT, _MIN_REPEAT):
            if av[0] >= 1:
                sub = av[2]
        elif op is _ASSERT:  # 仅正向断言; ASSERT_NOT 是不同 op, 这里不处理
            sub = av[1]
        elif op is _BRANCH:
            gs = [_guards(list(b)) for b in av[1]]
            cand = [max(g[0], key=len) for g in gs if g[0]]
            if cand and len(cand) == len(gs):
                common = set(cand[0])
                for c in cand[1:]:
                    common &= {c}
                if common:
                    strs.append(max(common, key=len))
                anys.append(tuple(sorted(set(cand))))
            continue
        if sub is not None:
            s2, a2 = _guards(list(sub))
            if s2:
                strs.append(max(s2, key=len))
            anys.extend(a2)
    flush()
    return strs, anys


@lru_cache(maxsize=_CACHE_SIZE)
def guard_info(pattern: Any) -> tuple[str, tuple[str, ...]]:
    """模式 → (最长保守必需字面量, BRANCH 并集必要条件)。

    纯函数, 有界缓存; 不抛异常 —— 安全判定链路不能因优化索引失败而中断。
    ``any_keys`` 只在 ``str_key`` 为空时由调用方使用。
    """
    if not isinstance(pattern, str) or _sre is None:
        return ("", ())
    try:
        strs, anys = _guards(list(_sre.parse(pattern, re.IGNORECASE)))
        str_key = max(strs, key=len) if strs else ""
        any_keys = () if str_key else (
            min(anys, key=len) if anys else ())  # 成员最少 ⇒ 检查成本最低
        return (str_key, any_keys)
    except Exception:  # noqa: BLE001 - 解析失败一律退化为不预筛
        return ("", ())


@lru_cache(maxsize=_CACHE_SIZE)
def any_of_regex(any_keys: Any) -> Any:
    """``any_of`` 必要条件 → 单个预编译 alternation 正则 (或 None)。

    ``any(k in lower for k in any_keys)`` 与
    ``any_of_regex(any_keys).search(lower) is not None`` **严格等价**:
    guard 都是小写 ASCII 字面量, ``re.escape`` 后 alternation 的每一支
    是纯字面子串匹配; 文本已 ``lower()``, 大小写折叠不再介入。

    收益在调用结构而非单次比较: 旧判据每次要创建生成式帧并走
    ``builtins.any`` (稳态 7.5 万个生成式 + 1.6 万次 any), 现由 C 层
    一次正则搜索完成, 消除全部 Python 帧。缓存按 any_keys 元组有界。
    """
    if not any_keys:
        return None
    try:
        return re.compile("(?:" + "|".join(re.escape(k) for k in any_keys) + ")")
    except Exception:  # noqa: BLE001 - 编译失败由调用方退化为逐项 any
        return None


def required_literal(pattern: Any) -> str:
    """最长保守必需字面量；兼容旧接口（现由递归 guard 提供，覆盖更广）。"""
    return guard_info(pattern)[0]


def required_any_of(pattern: Any) -> tuple[str, ...]:
    """BRANCH 各分支必需字面量的并集：匹配时必含其一（无 str guard 才用）。"""
    return guard_info(pattern)[1]


def can_skip(key: str, lower_text: str) -> bool:
    """旧的单串判据：有必需字面量且文本里没有 ⇒ 正则必定不匹配。"""
    return bool(key) and key not in lower_text


def can_skip_guard(str_key: str, any_keys: Any, lower_text: str) -> bool:
    """两层判据（语义封装；热路径内联同义判据以省函数帧）。"""
    if str_key:
        return str_key not in lower_text
    if any_keys:
        return not any(k in lower_text for k in any_keys)
    return False


def cache_info() -> dict[str, Any]:
    """供 RAM 有界性门禁读取。"""
    i = guard_info.cache_info()
    return {"maxsize": i.maxsize, "currsize": i.currsize,
            "hits": i.hits, "misses": i.misses}
