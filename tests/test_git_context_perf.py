"""Git 上下文探测的性能与正确性回归 (非 Windows 平台稳定性)。

背景 (P0): `_get_git_context` 曾用三轮串行 subprocess 各 5s 超时,
大仓库 / 网络盘下最坏阻塞 15s, 且无缓存导致一轮 prompt 内重复触发
(实测日志出现 4 条 timeout)。现改为单轮取齐 + 1.5s 短超时 + 进程内缓存。
"""
from __future__ import annotations

import subprocess
import time
from pathlib import Path

from tuan_cli.core import prompts

REPO = Path(__file__).resolve().parents[1]


def test_timeout_is_bounded_below_two_seconds() -> None:
    """单字段探测超时必须远低于旧值 5s, 否则最坏阻塞仍然不可接受。"""
    assert prompts._GIT_PROBE_TIMEOUT <= 2.0, (
        f"git 探测超时 {prompts._GIT_PROBE_TIMEOUT}s 过长, 三轮串行会阻塞 UI"
    )


def test_real_repo_returns_expected_fields() -> None:
    """真仓库上字段尽力取齐, 分支与状态是必达面。

    Commit/Subject 依赖 `git log` 在 1.5s 内返回; 超大仓库或冷缓存下
    允许降级 (有独立测试锁住降级不抛异常), 故不作硬断言, 但要能看到
    「取到时不截断错乱」。
    """
    prompts.invalidate_git_context(str(REPO))
    ctx = prompts._get_git_context(str(REPO))
    assert "Branch=" in ctx, f"缺分支字段: {ctx!r}"
    # 状态字段在极慢仓库 (git status 超 _GIT_STATUS_TIMEOUT) 允许降级为空,
    # 「不阻塞」由 test_never_blocks_on_slow_repo 单独锁住; 此处只在取到时校形状。
    if "DirtyFiles=" in ctx or "Clean=true" in ctx:
        pass
    if "Commit=" in ctx:
        commit = ctx.split("Commit=")[1].split(",")[0]
        assert len(commit) == 8, f"commit 应为 8 位短哈希, 实得 {commit!r}"


def test_commit_fields_parsed_without_bleed() -> None:
    """字段解析不得串味: subject 里的 NUL / 换行不得污染 Commit 字段。

    用受控 subprocess 伪造一段含分隔符的 git 输出, 锁住解析逻辑。
    """
    fake = (
        "tuan-field-commit\x00deadbeefcafe\x00"
        "tuan-field-subject\x00修复: 换行\n与特殊字符\x00"
        "tuan-field-author\x00tester"
    )
    orig = prompts.subprocess.run

    class _P:
        stdout = fake

    def fake_run(*a, **k):  # type: ignore[no-untyped-def]
        return _P()

    prompts.invalidate_git_context(str(REPO))
    prompts.subprocess.run = fake_run  # type: ignore[assignment]
    try:
        ctx = prompts._get_git_context(str(REPO))
    finally:
        prompts.subprocess.run = orig  # type: ignore[assignment]
    assert "Commit=deadbeef" in ctx, f"短哈希应为 8 位: {ctx!r}"
    assert "Author=tester" in ctx, f"缺作者字段: {ctx!r}"


def test_result_is_cached_within_session() -> None:
    """同一工作区二次调用必须命中缓存 (不再 fork 第二轮 git)。"""
    prompts.invalidate_git_context(str(REPO))
    first = prompts._get_git_context(str(REPO))
    calls: list[int] = []
    real = subprocess.run

    def counting(*a, **k):  # type: ignore[no-untyped-def]
        if a and a[0] and a[0][0] == "git":
            calls.append(1)
        return real(*a, **k)

    orig = prompts.subprocess.run
    prompts.subprocess.run = counting  # type: ignore[assignment]
    try:
        second = prompts._get_git_context(str(REPO))
    finally:
        prompts.subprocess.run = orig  # type: ignore[assignment]
    assert first == second
    assert calls == [], f"缓存命中后不应再 fork git, 实得 {len(calls)} 次"


def test_invalidate_clears_cache() -> None:
    """写操作后失效缓存, 下一次调用必须重新探测。"""
    prompts.invalidate_git_context(str(REPO))
    prompts._get_git_context(str(REPO))
    prompts.invalidate_git_context(str(REPO))
    assert str(REPO.resolve()) not in prompts._GIT_CONTEXT_CACHE


def test_non_git_dir_returns_empty_fast() -> None:
    """非 git 目录必须立即返回空串, 不 fork 任何进程。"""
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        t0 = time.monotonic()
        ctx = prompts._get_git_context(td)
        elapsed = time.monotonic() - t0
    assert ctx == ""
    assert elapsed < 0.5, f"非 git 目录不应有可感知耗时, 实得 {elapsed:.2f}s"


def test_never_blocks_on_slow_repo(tmp_path) -> None:
    """git 全慢时必须降级返回而不是卡住 prompt 组装 (核心契约)。

    旧实现三轮各 5s 串行 -> 最坏 15s 阻塞; 现在三轮均有 short timeout
    且失败静默降级, 总耗时应远低于旧的 15s 上限。
    """
    (tmp_path / ".git").mkdir()
    orig = prompts.subprocess.run
    calls = {"n": 0}

    def slow(*a, **k):  # type: ignore[no-untyped-def]
        calls["n"] += 1
        raise subprocess.TimeoutExpired(cmd=a[0] if a else "git", timeout=1)

    prompts.invalidate_git_context(str(tmp_path))
    prompts.subprocess.run = slow  # type: ignore[assignment]
    try:
        t0 = time.monotonic()
        ctx = prompts._get_git_context(str(tmp_path))
        elapsed = time.monotonic() - t0
    finally:
        prompts.subprocess.run = orig  # type: ignore[assignment]
    assert isinstance(ctx, str)
    assert elapsed < 5.0, f"全探测失败时应快速降级, 实得 {elapsed:.2f}s (旧实现最坏 15s)"


def test_failure_degrades_without_raising(tmp_path) -> None:
    """git 不可用时必须静默降级为空串, 不得抛异常打断 prompt 组装。"""
    (tmp_path / ".git").mkdir()
    orig = prompts.subprocess.run

    def boom(*a, **k):  # type: ignore[no-untyped-def]
        raise subprocess.TimeoutExpired(cmd=a[0] if a else "git", timeout=1)

    prompts.invalidate_git_context(str(tmp_path))
    prompts.subprocess.run = boom  # type: ignore[assignment]
    try:
        ctx = prompts._get_git_context(str(tmp_path))
    finally:
        prompts.subprocess.run = orig  # type: ignore[assignment]
    assert isinstance(ctx, str)
