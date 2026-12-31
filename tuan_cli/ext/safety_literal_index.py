# -*- coding: utf-8 -*-
"""正则模式的**保守必需字面量**索引, 用于安全评分热路径的等价预筛。

动机
----
``score()`` 稳态 cProfile 显示 ``re.Pattern.search`` 占 ~52% 内部时间
(115745 次 / 50 次评分)。模式库有 622 条, 长命令滑窗又放大到 8 窗。
但绝大多数模式含明确必需字面量 (``DROP`` / ``base64`` / ``powershell`` / ...),
一条不含该字面量的文本**不可能**命中该模式 —— 用一次 ``str in`` 换掉一次
正则搜索, 是纯性能优化, 不改变任何判定。

严格的等价承诺
--------------
本模块只提取「任何成功匹配都必然包含的连续字面量」, 走 ``re._parser`` 的
解析树**顶层 AND 序列**:

- 只收集连续的 ``LITERAL`` 节点; 遇到任何其他 op
  (``BRANCH`` / ``SUBPATTERN`` / ``IN`` / ``ANY`` / 重复 / 断言 / 分组引用 ...)
  立即收尾当前串并跳过该节点。跳过只会**少**提取, 不会错误提取。
- 只保留 ASCII 且长度 >= 2 的串, 统一小写 (模式库以 IGNORECASE 编译);
  非 ASCII 字面量一律丢弃, 规避 Unicode 大小写折叠与 ``re.IGNORECASE``
  在边缘码点上的差异。
- 取**最长**的一个必需串作为预筛键 (最长 ⇒ 出现概率最低 ⇒ 跳过最多),
  每个文本对每个模式只做一次 ``in``。

因此: ``key and key not in text.lower()`` ⇒ 该模式必定不匹配, 可安全跳过。
任何解析异常、内部 API 变化、非字符串模式 → 返回 ``""``, 调用方退化为
「必跑正则」, 判定逐位不变。等价性另由 ``scripts/check_perf_hotpath.py``
用 2497 条绕过矩阵 + 290 条红队载荷对参考路径逐位断言。

RAM 口径: 结果按模式字符串做 ``lru_cache(maxsize=2048)`` 有界缓存
(现行模式库 622 条), 不随输入增长; 缓存的是短字符串, 不持有编译对象。
"""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

try:  # Python 3.11+: 内部实现收敛到 re._parser
    from re import _parser as _sre
except ImportError:  # pragma: no cover - 老版本兜底
    try:
        import sre_parse as _sre  # type: ignore[no-redef]
    except ImportError:
        _sre = None  # type: ignore[assignment]

_MIN_LITERAL = 2
_CACHE_SIZE = 2048


def _longest_ascii_run(seq: Any) -> str:
    """从顶层 (op, av) 序列提取最长的连续 ASCII LITERAL 串 (小写)。"""
    best = ""
    buf: list[str] = []

    def flush() -> None:
        nonlocal best, buf
        s = "".join(buf)
        if len(s) >= _MIN_LITERAL and len(s) > len(best):
            best = s
        buf = []

    literal = getattr(_sre, "LITERAL", None)
    for op, av in seq:
        if literal is not None and op is literal:
            ch = chr(av)
            if ord(ch) < 128:
                buf.append(ch.lower())
                continue
            # 非 ASCII 字面量: 保守断串, 不参与预筛
        flush()
    flush()
    return best


@lru_cache(maxsize=_CACHE_SIZE)
def required_literal(pattern: Any) -> str:
    """返回该模式的最长保守必需字面量 (小写 ASCII); 无法确定则返回 ``""``。

    纯函数, 有界缓存; 不抛异常 —— 安全判定链路不能因优化索引失败而中断。
    """
    if not isinstance(pattern, str) or _sre is None:
        return ""
    try:
        parsed = _sre.parse(pattern, re.IGNORECASE)
        return _longest_ascii_run(parsed)
    except Exception:  # noqa: BLE001 - 解析失败一律退化为不预筛
        return ""


def can_skip(key: str, lower_text: str) -> bool:
    """保守跳过判据: 有必需字面量且文本里没有 ⇒ 正则必定不匹配。"""
    return bool(key) and key not in lower_text


def cache_info() -> dict[str, Any]:
    """供 RAM 有界性门禁读取。"""
    i = required_literal.cache_info()
    return {"maxsize": i.maxsize, "currsize": i.currsize,
            "hits": i.hits, "misses": i.misses}
