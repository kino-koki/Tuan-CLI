"""SafetyEngine 模式编译缓存回归 (性能 + 行为不变)。

模式库有 513 条 CRITICAL, 超过 ``re`` 的 512 条内部缓存上限; 旧实现每次
``score()`` 都重新编译 600+ 条模式 (实测 ~350ms/命令)。本文件锁定:
- 同一 pattern 只编译一次 (缓存命中同一对象);
- 缓存不改变判定结果 (良性 / 高危 / 强推)。
"""
from __future__ import annotations

from tuan_cli.ext.safety_score import SafetyEngine, _compiled


def test_compiled_cache_reuses_pattern_object():
    a = _compiled(r"\brm\s+-rf\b")
    b = _compiled(r"\brm\s+-rf\b")
    assert a is b


def test_compiled_accepts_precompiled_pattern():
    import re
    p = re.compile("abc", re.IGNORECASE)
    assert _compiled(p) is p


def test_score_results_unchanged():
    eng = SafetyEngine()
    benign = eng.score({"command": "ls -la", "type": "shell"})
    assert benign["risk"] == "none"
    critical = eng.score({"command": "shutdown -h now", "type": "shell"})
    assert critical["risk"] == "critical" and critical["block"] is True
    force = eng.score({"command": "git push --force origin main", "type": "shell"})
    assert force["risk"] == "critical" and force["block"] is True


def test_repeated_scoring_is_cheap():
    """第二次起不应重新编译整库: 20 次调用应远低于首轮 350ms/命令量级。"""
    import time
    eng = SafetyEngine()
    eng.score({"command": "ls", "type": "shell"})  # warm
    cmds = ["ls -la", "git status", "rm -rf build", "echo hi"] * 5
    t0 = time.perf_counter()
    for c in cmds:
        eng.score({"command": c, "type": "shell"})
    elapsed = time.perf_counter() - t0
    assert elapsed < 3.0, f"20 次评分耗时 {elapsed:.2f}s, 编译缓存可能失效"
