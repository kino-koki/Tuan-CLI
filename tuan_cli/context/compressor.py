# -*- coding: utf-8 -*-
"""context/compressor.py —— 工具输出保真压缩器 (对标 Headroom, 纯 Python 原生实现)。

背景: AI agent 一轮会读大量工具输出 (日志/文件/JSON/RAG 块), 原样进 LLM 上下文
会烧掉海量 input token。Headroom (headroomlabs-ai/headroom) 的核心洞察是:
**大部分工具输出是高度冗余的** (重复日志行 / 重复 JSON 结构 / 大段空白), 可以在
不丢关键信息的前提下大幅压缩。实测 21–57% input token 减少, 重复 JSON/日志高达 90%+。

本模块是这套思路的**纯 stdlib 原生重实现** (零第三方依赖, 对齐 Tuan 的
「核心能力自带」哲学 —— 如同当年用 stdlib 重写 httpx/openai), 供
:class:`~tuan_cli.context.manager.ContextManager` 在工具输出进入上下文前调用。

设计原则 (与 Headroom 一致, 与全仓安全语义一致):
  * **保真优先** —— 关键行 (FATAL/ERROR/Traceback/Exception/assert/panic/关键字段)
    **字节级原样保留**, 绝不因压缩而丢失"哪里出错了"的信号。
  * **只压冗余** —— 重复行折叠为「行 ×N」、重复 JSON 结构折叠、大段空白/横幅折叠;
    压缩的是冗余, 不是信息。
  * **可逆 (CCR)** —— 原文按 sha1 缓存在内存, 需要时可按 token 取回完整原文
    (retrieve), 压缩绝不不可逆地销毁数据。
  * **fail-safe** —— 任何异常都回退到原文 (绝不因压缩器崩溃而丢工具输出)。
  * **零依赖** —— 纯 stdlib (re / hashlib / collections), 不引入 headroom 等三方包。
"""

from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

__all__ = [
    "compress_text",
    "retrieve_original",
    "CompressionResult",
    "CompressionStats",
    "Compressor",
    "detect_content_type",
    "savings_report",
    "reset_savings_stats",
]

# ---------------------------------------------------------------------------
# 关键行识别: 这些行字节级保留 (压缩绝不丢"哪里出错了"的信号)
# ---------------------------------------------------------------------------

#: 关键行模式 (不区分大小写匹配; 命中即原样保留)。覆盖错误/崩溃/断言/安全信号。
_CRITICAL_LINE_RE = re.compile(
    r"(?i)"  # 忽略大小写
    r"("
    r"\bfatal\b|\bpanic\b|\berror\b|\bexception\b|\btraceback\b"
    r"|\bassert(?:ion|ionerror)?\b|\babort\b|\bsegfault\b|\bcore dump\b"
    r"|\bcritical\b|\bcaution\b|\bwarning:\b|\bfailed\b|\bfailure\b"
    r"|\brefused\b|\bdenied\b|\bunauthorized\b|\btimeout\b|\btimed out\b"
    r"|\bexit code\b|\bnon-?zero exit\b|\breturncode\b"
    r"|\bat\s+\S+\.py:\d+"            # Python traceback 帧
    r"|^\s*File\s+\""                  # Python traceback File 行
    r"|\bstack (?:trace|overflow)\b"
    r"|\bTODO\b|\bFIXME\b|\bXXX\b"     # 代码标记 (常是关键上下文)
    r")"
)

#: 行首时间戳/进程号等前缀 (折叠重复行时会被归一化, 但关键行不受影响)。
_TS_PREFIX_RE = re.compile(
    r"^\s*(?:\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?Z?\s+)?"
    r"(?:\[[\w.-]+\]\s+)?"
    r"(?:\d{2}:\d{2}:\d{2}\s+)?"
)

#: 纯空白 / 分隔横幅行 (可安全折叠)。
_BLANK_OR_BANNER_RE = re.compile(r"^\s*(?:[-=*#_~]{3,})?\s*$")

#: 一行内连续空白 (折叠时归一化, 但不改动关键行)。
_MULTI_SPACE_RE = re.compile(r"[ \t]{2,}")

# ---------------------------------------------------------------------------
# 内容路由器 (对标 Headroom ContentRouter): 判定内容类型 → 路由到对应策略。
# ---------------------------------------------------------------------------

#: 内容类型常量 (路由键)。
CONTENT_JSON = "json"
CONTENT_CODE = "code"
CONTENT_LOG = "log"
CONTENT_TEXT = "text"

#: 日志行级前缀 (时间戳 / [级别] / 级别关键字 / "模块:" 前缀), 归一化时剥离。
_LOG_PREFIX_RE = re.compile(
    r"^\s*"
    r"(?:\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?Z?\s+)?"
    r"(?:\[\w[\w.-]*\]\s+)?"
    r"(?:\d{2}:\d{2}:\d{2}\s+)?"
    r"(?:(?:TRACE|DEBUG|INFO|NOTICE|WARN(?:ING)?|ERROR|FATAL|CRITICAL|SEVERE|PANIC)"
    r"\b\s*)?"
    r"(?:\w+\s*:\s*)?",
    re.IGNORECASE,
)

#: 代码行指示 (def/class/import/return/async def/装饰器/深缩进)。
_CODE_LINE_RE = re.compile(
    r"^\s*(?:def\s+|async\s+def\s+|class\s+|import\s+|from\s+\S+\s+import\s+"
    r"|return\s+|@[\w.]+|\S.*\)\s*:|[A-Z_]{2,}\s*=)",  # 含常量赋值与签名尾冒号
)


def detect_content_type(text: Any) -> str:
    """判定文本内容类型 (对标 Headroom ContentRouter)。

    返回 ``CONTENT_JSON`` / ``CONTENT_CODE`` / ``CONTENT_LOG`` / ``CONTENT_TEXT``
    之一。启发式 (纯 stdlib, 无 ML):
      * JSON: 整段可被 ``json.loads`` 解析 (以 ``[``/``{`` 开头)。
      * LOG: 样本行 ≥50% 命中日志级前缀/时间戳。
      * CODE: 样本行 ≥40% 命中代码行指示 (def/class/import/缩进)。
      * 否则 TEXT。
    """
    original = text if isinstance(text, str) else ("" if text is None else str(text))
    stripped = original.strip()
    if not stripped:
        return CONTENT_TEXT
    if stripped[0] in "[{":
        import json as _json

        try:
            _json.loads(stripped)
            return CONTENT_JSON
        except (ValueError, TypeError):
            pass  # 截断/流式 JSON → 按行类型走
    lines = [ln for ln in stripped.splitlines() if ln.strip()][:200]
    if len(lines) >= 3:
        n = len(lines)
        log_hits = sum(1 for ln in lines if _LOG_PREFIX_RE.match(ln))
        code_hits = sum(1 for ln in lines if _CODE_LINE_RE.match(ln))
        if log_hits / n >= 0.5:
            return CONTENT_LOG
        if code_hits / n >= 0.4:
            return CONTENT_CODE
    return CONTENT_TEXT


@dataclass
class CompressionResult:
    """一次压缩的结果 (供调用方审计 / 统计)。"""

    original: str
    compressed: str
    original_chars: int
    compressed_chars: int
    token: str                        # 取回原文用的 sha1 短 token
    critical_lines_kept: int = 0      # 字节级保留的关键行数
    repeated_lines_collapsed: int = 0 # 被折叠的重复行数
    truncated: bool = False           # 是否因超长做了头尾截断
    json_items_collapsed: int = 0     # JSON 数组中被折叠的重复元素数
    content_type: str = CONTENT_TEXT  # 内容路由结果 (json/code/log/text)

    @property
    def ratio(self) -> float:
        """压缩比 (0~1, 越小压得越狠); 原文为空时返回 1.0。"""
        if self.original_chars <= 0:
            return 1.0
        return self.compressed_chars / self.original_chars

    def saved_chars(self) -> int:
        return max(0, self.original_chars - self.compressed_chars)


# ---------------------------------------------------------------------------
# 会话级统计 (对标 Headroom stats / 节省报告)
# ---------------------------------------------------------------------------

@dataclass
class CompressionStats:
    """累计压缩统计 (跨调用聚合, 供会话级节省报告)。"""

    calls: int = 0
    original_chars: int = 0
    compressed_chars: int = 0
    critical_lines_kept: int = 0
    repeated_lines_collapsed: int = 0
    json_items_collapsed: int = 0
    truncated_calls: int = 0
    cache_hits: int = 0
    by_type: Dict[str, int] = field(default_factory=dict)

    def record(self, result: CompressionResult) -> None:
        """登记一次压缩结果 (供累计报告)。"""
        self.calls += 1
        self.original_chars += result.original_chars
        self.compressed_chars += result.compressed_chars
        self.critical_lines_kept += result.critical_lines_kept
        self.repeated_lines_collapsed += result.repeated_lines_collapsed
        self.json_items_collapsed += result.json_items_collapsed
        if result.truncated:
            self.truncated_calls += 1
        self.by_type[result.content_type] = self.by_type.get(result.content_type, 0) + 1

    @property
    def saved_chars(self) -> int:
        return max(0, self.original_chars - self.compressed_chars)

    @property
    def ratio(self) -> float:
        """累计压缩比 (0~1, 越小压得越狠); 未压缩任何内容时返回 1.0。"""
        if self.original_chars <= 0:
            return 1.0
        return self.compressed_chars / self.original_chars

    def report(self) -> Dict[str, Any]:
        """生成节省报告 dict (含估算 token 节省; 近似 4 字符/token)。"""
        saved = self.saved_chars
        return {
            "calls": self.calls,
            "original_chars": self.original_chars,
            "compressed_chars": self.compressed_chars,
            "saved_chars": saved,
            "ratio": round(self.ratio, 4),
            "est_tokens_saved": round(saved / 4),
            "critical_lines_kept": self.critical_lines_kept,
            "repeated_lines_collapsed": self.repeated_lines_collapsed,
            "json_items_collapsed": self.json_items_collapsed,
            "truncated_calls": self.truncated_calls,
            "cache_hits": self.cache_hits,
            "by_type": dict(self.by_type),
        }


# ---------------------------------------------------------------------------
# 压缩器
# ---------------------------------------------------------------------------

class Compressor:
    """工具输出保真压缩器 (纯 stdlib, 可逆)。

    用法::

        c = Compressor(max_chars=4000)
        result = c.compress(tool_output_text)
        if result.token:
            original = c.retrieve(result.token)  # 需要时可取回原文
    """

    def __init__(
        self,
        *,
        max_chars: int = 6000,
        keep_head: int = 40,
        keep_tail: int = 25,
        preserve_critical: bool = True,
        collapse_repeats: bool = True,
        cache_originals: bool = True,
        cache_capacity: int = 256,
        cache_ttl_seconds: Optional[float] = 1800.0,
    ) -> None:
        """Args:
            max_chars: 压缩后目标上限 (字符); 超过则做保关键行的头尾截断。
            keep_head: 截断时保留头部行数 (开头通常是命令/上下文)。
            keep_tail: 截断时保留尾部行数 (结尾通常是结果/总结)。
            preserve_critical: 是否字节级保留关键行 (FATAL/ERROR/Traceback…)。
            collapse_repeats: 是否折叠重复行 (日志/JSON 数组的核心冗余)。
            cache_originals: 是否缓存原文以支持 retrieve (可逆)。长会话注意内存。
            cache_capacity: 原文缓存容量 (LRU 上限, 防长跑内存膨胀)。
            cache_ttl_seconds: 原文缓存存活秒数 (对标 Headroom CCR TTL=1800s);
                <=0 表示永不过期。过期条目 retrieve 返回 None (按 TTL 失效)。
        """
        self.max_chars = max(200, int(max_chars))
        self.keep_head = max(1, int(keep_head))
        self.keep_tail = max(1, int(keep_tail))
        self.preserve_critical = bool(preserve_critical)
        self.collapse_repeats = bool(collapse_repeats)
        self._cache: "Dict[str, str]" = {}
        self._cache_order: List[str] = []
        self._cache_ts: "Dict[str, float]" = {}  # token → 插入时刻 (monotonic)
        self._cache_originals = bool(cache_originals)
        self._cache_capacity = max(16, int(cache_capacity))
        self._cache_ttl = float(cache_ttl_seconds) if cache_ttl_seconds is not None else 0.0
        self.stats = CompressionStats()

    # -- 公开入口 --

    def compress(self, text: Any) -> CompressionResult:
        """压缩一段工具输出文本。任何异常都回退原文 (fail-safe)。

        内容类型经 :func:`detect_content_type` 路由 (JSON 走结构化折叠, log/code
        走类型感知归一化折叠, text 走通用折叠); 结果登记到 ``self.stats``。
        """
        original = text if isinstance(text, str) else ("" if text is None else str(text))
        token = self._cache_original(original)
        content_type = detect_content_type(original)
        critical_kept = 0
        collapsed = 0
        truncated = False
        json_collapsed = 0
        try:
            compressed, critical_kept, collapsed, truncated, json_collapsed = \
                self._compress_inner(original, content_type)
        except Exception:  # noqa: BLE001 —— 压缩器绝不因自身异常丢工具输出
            compressed = original
        # 兜底: 压缩后反而更长 (罕见) → 用原文
        if len(compressed) >= len(original):
            compressed = original
            json_collapsed = 0
        result = CompressionResult(
            original=original,
            compressed=compressed,
            original_chars=len(original),
            compressed_chars=len(compressed),
            token=token,
            critical_lines_kept=critical_kept,
            repeated_lines_collapsed=collapsed,
            truncated=truncated,
            json_items_collapsed=json_collapsed,
            content_type=content_type,
        )
        self.stats.record(result)
        return result

    def retrieve(self, token: str) -> Optional[str]:
        """按 token 取回压缩前的完整原文 (可逆 / CCR)。未缓存或已过 TTL 返回 None。"""
        if token not in self._cache:
            return None
        if self._cache_ttl > 0 and \
                time.monotonic() - self._cache_ts.get(token, 0.0) > self._cache_ttl:
            self._expire(token)
            return None
        return self._cache[token]

    def report(self) -> Dict[str, Any]:
        """本压缩器实例的累计节省报告 (对标 Headroom stats)。"""
        return self.stats.report()

    # -- 内部: 缓存 (可逆) --

    def _cache_original(self, original: str) -> str:
        if not self._cache_originals or not original:
            return ""
        token = hashlib.sha1(original.encode("utf-8", "ignore")).hexdigest()[:12]
        if token not in self._cache:
            self._cache[token] = original
            self._cache_order.append(token)
            self._cache_ts[token] = time.monotonic()
            # 顺手清理已过期条目 (惰性清理, 无需后台线程)
            if self._cache_ttl > 0:
                now = time.monotonic()
                for dead in [t for t in self._cache_ts
                              if now - self._cache_ts[t] > self._cache_ttl]:
                    self._expire(dead)
            # 简易 LRU: 超容量淘汰最旧
            while len(self._cache_order) > self._cache_capacity:
                old = self._cache_order.pop(0)
                self._cache.pop(old, None)
                self._cache_ts.pop(old, None)
        return token

    def _expire(self, token: str) -> None:
        """从缓存中移除一个条目 (TTL 过期或 LRU 淘汰)。"""
        self._cache.pop(token, None)
        self._cache_ts.pop(token, None)
        if token in self._cache_order:
            self._cache_order.remove(token)

    # -- 内部: 压缩主流程 --

    def _compress_inner(self, original: str, content_type: str = CONTENT_TEXT) -> tuple:
        """压缩主流程。返回 (压缩文本, 关键行数, 折叠重复行数, 是否截断, JSON折叠数)。

        ``content_type`` 来自 :func:`detect_content_type` 的内容路由; JSON 走结构化
        折叠, log/code 走类型感知归一化折叠, text 走通用折叠。
        """
        if not original.strip():
            return original, 0, 0, False, 0
        lines = original.splitlines()
        if not lines:
            return original, 0, 0, False, 0

        # 0) JSON 结构化压缩 (对标 Headroom 招牌: 重复 JSON 数组压缩 90%+)。
        # 优先尝试; 命中则直接把结构化冗余折叠掉, 不再走逐行折叠。
        json_collapsed = 0
        json_text, json_collapsed = self._compress_json(original)
        if json_collapsed > 0 and len(json_text) < len(original):
            # JSON 压缩已足够; 若仍超长再头尾截断
            if len(json_text) > self.max_chars:
                jlines, _tr = self._truncate_keeping_critical(json_text.splitlines())
                json_text = "\n".join(jlines)
            note = f"\n…[已保真压缩: JSON 折叠 {json_collapsed} 个重复元素]"
            return json_text + note, 0, 0, False, json_collapsed

        # 1) 折叠重复行 + 逐行分类 (关键行保留标记); log/code 走类型感知归一化
        if self.collapse_repeats:
            lines, critical_kept, collapsed = self._collapse_lines(lines, content_type)
        else:
            critical_kept, collapsed = 0, 0
            lines = list(lines)

        # 2) 若仍超长 → 保关键行的头尾截断
        truncated = False
        text = "\n".join(lines)
        if len(text) > self.max_chars:
            lines, truncated = self._truncate_keeping_critical(lines)
            text = "\n".join(lines)

        # 3) 附加压缩标注 (让模型知道这是压缩后的, 需要可取回)
        if truncated or collapsed:
            note = self._footer(critical_kept, collapsed, truncated)
            if len(text) + len(note) <= self.max_chars + len(note):
                text = text + note
        return text, critical_kept, collapsed, truncated, json_collapsed

    def _compress_json(self, text: str) -> tuple:
        """JSON 结构化压缩: 折叠重复数组元素 + 重复键结构。

        对标 Headroom 的招牌能力 (重复 JSON 数组 90%+ 压缩)。仅当整段文本是
        合法 JSON 且折叠确实减少体积时返回压缩文本; 否则返回 (原文, 0)。
        保持结构可读 (LLM 能理解), 标注折叠计数; 原文仍可 retrieve 取回。
        """
        import json as _json

        stripped = text.strip()
        if not stripped or stripped[0] not in "[{":
            return text, 0
        try:
            obj = _json.loads(stripped)
        except (ValueError, TypeError):
            return text, 0  # 非合法 JSON (截断的/流式) → 交给行折叠
        collapsed_box = [0]

        def _canon(v: Any) -> str:
            try:
                return _json.dumps(v, sort_keys=True, ensure_ascii=False)
            except (TypeError, ValueError):
                return repr(v)

        def _emit(v: Any, depth: int) -> str:
            ind = "  " * depth
            if isinstance(v, dict):
                if not v:
                    return "{}"
                inner = ", ".join(f"{k}: {_emit(val, depth + 1)}" for k, val in v.items())
                return "{" + inner + "}"
            if isinstance(v, list):
                if not v:
                    return "[]"
                n = len(v)
                # 大批同键结构对象数组 → 结构摘要 (Headroom 招牌: 同构对象 90%+)。
                # 关键: 即使元素不完全相同 (如 ts 递变), 只要键集一致, 就把
                # "恒定字段 + 变化字段范围" 总结成一行, 而非逐条列出。
                if n >= 8 and all(isinstance(x, dict) for x in v):
                    keysets = {tuple(sorted(x.keys())) for x in v}
                    if len(keysets) == 1:
                        keys = sorted(v[0].keys())
                        const_fields: Dict[str, Any] = {}
                        vary_fields: Dict[str, Any] = {}
                        for k in keys:
                            vals = [x.get(k) for x in v]
                            first = vals[0]
                            if all(x == first for x in vals):
                                const_fields[k] = first
                            else:
                                vary_fields[k] = vals
                        # 变化字段: 记录范围/唯一值数, 附首尾样例
                        vary_desc: Dict[str, Any] = {}
                        for k, vals in vary_fields.items():
                            uniq = list(dict.fromkeys(_canon(x) for x in vals))
                            if len(uniq) <= 3:
                                vary_desc[k] = uniq
                            else:
                                vary_desc[k] = f"{uniq[0]} … {uniq[-1]} ({len(uniq)} 种)"
                        collapsed_box[0] += n - 1
                        return (f"[{n} 个同构对象 keys={keys}; 恒定={const_fields}; "
                                f"变化={vary_desc}]")
                # 折叠连续相同元素
                parts: List[str] = []
                i = 0
                while i < n:
                    canon = _canon(v[i])
                    j = i + 1
                    while j < n and _canon(v[j]) == canon:
                        j += 1
                    run = j - i
                    if run > 1:
                        parts.append(f"{_emit(v[i], depth + 1)}  ×{run}")
                        collapsed_box[0] += run - 1
                    else:
                        parts.append(_emit(v[i], depth + 1))
                    i = j
                return "[" + ", ".join(parts) + "]"
            # 标量
            return _json.dumps(v, ensure_ascii=False)

        try:
            compact = _emit(obj, 0)
        except Exception:  # noqa: BLE001
            return text, 0
        if collapsed_box[0] > 0 and len(compact) < len(text):
            return compact, collapsed_box[0]
        return text, 0

    def _collapse_lines(self, lines: List[str],
                        content_type: str = CONTENT_TEXT) -> tuple:
        """折叠连续重复行 (类型感知归一化后比较), 关键行原样保留。

        ``content_type`` 来自内容路由: log 剥离日志级前缀/时间戳, code 做去缩进
        归一化, 其余通用。类型感知归一化只会让更多行归并 (折叠数只增不减), 关键行
        始终字节级保留, 故不会丢失"哪里出错了"的信号。
        返回 (新行列表, 关键行保留数, 折叠掉的重复行数)。
        """
        out: List[str] = []
        critical_kept = 0
        collapsed = 0
        i = 0
        n = len(lines)
        while i < n:
            line = lines[i]
            is_critical = self.preserve_critical and bool(_CRITICAL_LINE_RE.search(line))
            if is_critical:
                out.append(line)  # 关键行字节级保留 (不归一化、不折叠)
                critical_kept += 1
                i += 1
                continue
            if _BLANK_OR_BANNER_RE.match(line):
                # 连续空白/横幅折叠为一行
                j = i
                while j < n and _BLANK_OR_BANNER_RE.match(lines[j]):
                    j += 1
                if j - i > 1:
                    collapsed += (j - i - 1)
                out.append(lines[i])
                i = j
                continue
            # 归一化后比较连续重复 (日志行常只差时间戳/级别; code 只差缩进)
            norm = self._normalize(line, content_type)
            j = i + 1
            while j < n:
                if _CRITICAL_LINE_RE.search(lines[j]) if self.preserve_critical else False:
                    break  # 关键行打断重复段 (绝不折叠进重复)
                if self._normalize(lines[j], content_type) != norm or not norm:
                    break
                j += 1
            run = j - i
            if run > 2 and norm:
                # 折叠: 保留首行 + 计数标注
                out.append(f"{lines[i].rstrip()}\n…[以上相同的行重复 {run} 次, 已折叠]")
                collapsed += run - 1
            else:
                out.extend(lines[i:j])
            i = j
        return out, critical_kept, collapsed

    @staticmethod
    def _normalize(line: str, content_type: str = CONTENT_TEXT) -> str:
        """类型感知归一化一行用于重复比较。

        log: 剥离日志级前缀 (时间戳/[级别]/级别关键字); code: 去前导缩进 (同一
        代码块内的相同语句折叠); 其余: 去时间戳/进程前缀。随后折叠连续空白、去尾空白。
        """
        if content_type == CONTENT_LOG:
            stripped = _LOG_PREFIX_RE.sub("", line)
        elif content_type == CONTENT_CODE:
            stripped = line.lstrip()
        else:
            stripped = _TS_PREFIX_RE.sub("", line)
        stripped = _MULTI_SPACE_RE.sub(" ", stripped)
        return stripped.strip()

    def _truncate_keeping_critical(self, lines: List[str]) -> tuple:
        """超长时保关键行的头尾截断: 头 keep_head + 尾 keep_tail, 中间折叠。

        中间被折叠处若有关键行, 关键行会"顶穿"折叠被保留 (逐段扫描)。
        """
        if len(lines) <= self.keep_head + self.keep_tail:
            return lines, False
        head = lines[: self.keep_head]
        tail = lines[-self.keep_tail:]
        middle = lines[self.keep_head: -self.keep_tail]
        kept_middle = [ln for ln in middle
                       if self.preserve_critical and _CRITICAL_LINE_RE.search(ln)]
        result = list(head)
        if kept_middle:
            result.append(f"…[中间 {len(middle)} 行已折叠, 保留其中 "
                          f"{len(kept_middle)} 行关键信息]")
            result.extend(kept_middle)
        else:
            result.append(f"…[中间 {len(middle)} 行已折叠]")
        result.extend(tail)
        return result, True

    @staticmethod
    def _footer(critical_kept: int, collapsed: int, truncated: bool) -> str:
        parts = []
        if collapsed:
            parts.append(f"折叠 {collapsed} 行重复")
        if critical_kept:
            parts.append(f"保留 {critical_kept} 行关键信息")
        if truncated:
            parts.append("已头尾截断")
        if not parts:
            return ""
        return f"\n…[已保真压缩: {' · '.join(parts)}]"


# ---------------------------------------------------------------------------
# 模块级便捷入口 (无状态; 需要可逆时用 Compressor 实例)
# ---------------------------------------------------------------------------

_DEFAULT = Compressor()
#: 便捷入口共用的压缩器 (不缓存原文, 故无内存压力; 统计跨调用累计)。
_SHARED = Compressor(cache_originals=False)


def compress_text(text: Any, *, max_chars: int = 6000) -> CompressionResult:
    """便捷压缩 (使用共享无状态压缩器; 不缓存原文, 但累计统计)。

    需要可逆 (retrieve 原文) 时请用 :class:`Compressor` 实例。
    """
    _SHARED.max_chars = max(200, int(max_chars))
    return _SHARED.compress(text)


def retrieve_original(token: str) -> Optional[str]:
    """按 token 取回原文 (仅对缓存型 Compressor 有效; 便捷入口不缓存故总返回 None)。"""
    return _DEFAULT.retrieve(token)


def savings_report() -> Dict[str, Any]:
    """全局节省报告 (对标 Headroom stats): 汇总所有便捷入口的累计压缩统计。

    返回 ``CompressionStats.report()`` 形状的 dict —— 含 ``saved_chars``、
    ``est_tokens_saved`` (近似 4 字符/token)、按内容类型的分布等。
    """
    return _SHARED.stats.report()


def reset_savings_stats() -> None:
    """清零全局节省统计 (测试/会话边界用)。"""
    _SHARED.stats = CompressionStats()
