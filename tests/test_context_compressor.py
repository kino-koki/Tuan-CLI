# -*- coding: utf-8 -*-
"""上下文保真压缩测试 (对标 Headroom 的原生重实现)。

覆盖:
  * Compressor: 关键行字节级保留 (FATAL/ERROR/Traceback)、重复行折叠、
    可逆 (retrieve 原文)、计数器口径、空/短/畸形输入 fail-safe、
    "压缩后不更短则回退原文" 兜底。
  * ContextManager 接线: _slim_old_tools 升级为保真压缩 (不再无脑砍 200 字符)、
    可配置开关 (compress_tools=False 保持原样)、统计口径。
"""

from __future__ import annotations

import pytest

from tuan_cli.context.compressor import Compressor, compress_text
from tuan_cli.context.manager import ContextManager


# ---------------------------------------------------------------------------
# 测试数据工厂
# ---------------------------------------------------------------------------

def _tool_output(n_log: int = 500) -> str:
    """典型工具输出: 大量重复日志 + 中间藏 FATAL/Traceback + 尾部重复。"""
    lines = ["INFO cache hit size=1024"] * n_log
    lines += ["FATAL db connection lost",
              "Traceback (most recent call last):",
              '  File "app/db.py", line 42, in connect',
              "ConnectionError: timeout after 30s"]
    lines += ["INFO retrying"] * max(50, n_log // 2)
    return "\n".join(lines)


_CRITICAL_NEEDLES = (
    "FATAL db connection lost",
    "Traceback (most recent call last):",
    '  File "app/db.py", line 42, in connect',
    "ConnectionError: timeout after 30s",
)


# ---------------------------------------------------------------------------
# Compressor —— 保真 / 折叠 / 可逆
# ---------------------------------------------------------------------------

class TestCompressorFidelity:
    def test_critical_lines_preserved_byte_for_byte(self):
        c = Compressor(max_chars=4000)
        r = c.compress(_tool_output(500))
        for needle in _CRITICAL_NEEDLES:
            assert needle in r.compressed, f"关键信息丢失: {needle}"

    def test_repeats_collapsed(self):
        c = Compressor(max_chars=4000)
        r = c.compress(_tool_output(500))
        # 500 行相同日志 + 250 行 retrying → 应折叠掉绝大部分
        assert r.repeated_lines_collapsed >= 600
        assert r.saved_chars() > 10000  # 原文 ~16k, 压到 ~250, 省 >10k

    def test_counters_consistent(self):
        c = Compressor(max_chars=4000)
        r = c.compress(_tool_output(500))
        assert r.critical_lines_kept >= 4
        assert r.repeated_lines_collapsed >= 600
        assert r.compressed_chars == len(r.compressed)
        assert r.original_chars == len(r.original)

    def test_reversible_retrieve(self):
        c = Compressor(max_chars=4000)
        original = _tool_output(300)
        r = c.compress(original)
        assert c.retrieve(r.token) == original  # 完整取回原文

    def test_retrieve_unknown_token_returns_none(self):
        c = Compressor()
        assert c.retrieve("nonexistent") is None


class TestCompressorEdgeCases:
    def test_empty_input(self):
        r = Compressor().compress("")
        assert r.compressed == ""
        assert r.saved_chars() == 0

    def test_none_input_safe(self):
        r = Compressor().compress(None)
        assert r.compressed == ""

    def test_short_output_not_worth_compressing(self):
        # 短输出 (< max_chars) 折叠标记开销 > 收益 → 回退原文
        short = "INFO ok\n" * 5
        r = Compressor(max_chars=4000).compress(short)
        assert r.compressed == short  # 不更短则回退

    def test_never_longer_than_original(self):
        # 任何输入, 压缩后都不应比原文长
        for n in (0, 1, 5, 50, 500, 5000):
            r = Compressor(max_chars=4000).compress(_tool_output(n))
            assert len(r.compressed) <= len(r.original)

    def test_non_string_input_coerced(self):
        r = Compressor().compress(12345)
        assert "12345" in r.compressed

    def test_compress_text_convenience(self):
        r = compress_text(_tool_output(400), max_chars=4000)
        for needle in _CRITICAL_NEEDLES:
            assert needle in r.compressed

    def test_disable_collapse_keeps_lines(self):
        # collapse_repeats=False → 不折叠重复 (但仍可头尾截断)
        c = Compressor(max_chars=4000, collapse_repeats=False)
        r = c.compress(_tool_output(500))
        assert r.repeated_lines_collapsed == 0


# ---------------------------------------------------------------------------
# ContextManager 接线 —— _slim_old_tools 升级
# ---------------------------------------------------------------------------

def _history(tool_out: str, keep_recent: int = 1) -> list[dict]:
    return [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "跑诊断"},
        {"role": "tool", "tool_call_id": "t1", "content": tool_out},
        {"role": "user", "content": "继续"},
    ]


class TestContextManagerToolCompression:
    def test_old_tool_output_compressed_with_fidelity(self):
        cm = ContextManager(keep_recent=1)
        tool_out = _tool_output(2000)
        before = len(tool_out)
        slimmed = cm._slim_old_tools(_history(tool_out))
        after = len(slimmed[2]["content"])
        assert after < before * 0.1  # 压掉 >90%
        for needle in _CRITICAL_NEEDLES:  # 保真: 关键行不丢
            assert needle in slimmed[2]["content"]

    def test_stats_track_compression(self):
        cm = ContextManager(keep_recent=1)
        cm._slim_old_tools(_history(_tool_output(2000)))
        s = cm.stats()
        assert s["tools_compressed"] >= 1
        assert s["tool_chars_saved"] > 10000

    def test_disable_compression_keeps_original(self):
        cm = ContextManager(keep_recent=1, compress_tools=False)
        tool_out = _tool_output(2000)
        slimmed = cm._slim_old_tools(_history(tool_out))
        assert slimmed[2]["content"] == tool_out  # 关闭 → 原样
        assert cm.stats()["tools_compressed"] == 0

    def test_recent_tool_output_not_touched(self):
        # keep_recent 大 → 末尾附近的 tool 输出不压缩 (近期上下文最宝贵)
        cm = ContextManager(keep_recent=10)
        tool_out = _tool_output(2000)
        slimmed = cm._slim_old_tools(_history(tool_out, keep_recent=10))
        assert slimmed[2]["content"] == tool_out

    def test_short_tool_output_not_touched(self):
        # 短输出 (< 200 字符) 不值得压缩
        cm = ContextManager(keep_recent=1)
        short = "INFO ok\n" * 3
        slimmed = cm._slim_old_tools(_history(short))
        assert slimmed[2]["content"] == short


# ---------------------------------------------------------------------------
# JSON 结构化压缩 (对标 Headroom 招牌: 重复 JSON 数组 90%+)
# ---------------------------------------------------------------------------

class TestJsonCompression:
    def test_isomorphic_object_array_collapsed(self):
        """同构对象数组 (仅 ts 递变) → 结构摘要, 90%+ 压缩。"""
        import json

        logs = [{"ts": i, "level": "INFO", "msg": "hit", "size": 1024}
                for i in range(1000)]
        r = Compressor(max_chars=6000).compress(json.dumps(logs))
        assert r.json_items_collapsed >= 900
        assert r.ratio < 0.05  # 99%+ 压缩
        assert "同构对象" in r.compressed
        assert "恒定" in r.compressed  # 列出恒定字段
        assert "变化" in r.compressed  # 列出变化字段

    def test_identical_array_collapsed(self):
        """完全重复的数组元素 → ×N 折叠。"""
        import json

        arr = [{"type": "A", "v": 1}] * 500 + [{"type": "B", "v": 2}] * 500
        r = Compressor(max_chars=6000).compress(json.dumps(arr))
        assert r.json_items_collapsed >= 900
        assert r.ratio < 0.05

    def test_json_collapsed_reversible(self):
        """JSON 压缩可逆: retrieve 取回原文。"""
        import json

        logs = [{"ts": i, "level": "INFO"} for i in range(500)]
        original = json.dumps(logs)
        c = Compressor(max_chars=6000)
        r = c.compress(original)
        assert c.retrieve(r.token) == original

    def test_non_json_unaffected(self):
        """非 JSON 文本不走 JSON 路径 (json_items_collapsed=0)。"""
        r = Compressor(max_chars=6000).compress("INFO ok\n" * 500)
        assert r.json_items_collapsed == 0
        assert r.repeated_lines_collapsed > 0  # 仍走行折叠

    def test_small_json_untouched(self):
        """小 JSON (< 8 元素) 不压缩 (避免过度折叠)。"""
        import json

        r = Compressor(max_chars=6000).compress(json.dumps([{"a": 1}, {"a": 2}]))
        assert r.json_items_collapsed == 0

    def test_truncated_json_falls_back_to_lines(self):
        """非法/截断 JSON 安全回退到行折叠 (不崩)。"""
        broken = '{"a": 1, "b": [1, 2, 3'  # 截断
        r = Compressor(max_chars=6000).compress(broken)
        assert r.json_items_collapsed == 0
        assert isinstance(r.compressed, str)

    def test_json_scalar_fields_in_summary(self):
        """结构摘要里保留恒定字段的值 (level=INFO / size=1024)。"""
        import json

        logs = [{"ts": i, "level": "INFO", "size": 1024} for i in range(200)]
        r = Compressor(max_chars=6000).compress(json.dumps(logs))
        assert "INFO" in r.compressed
        assert "1024" in r.compressed
