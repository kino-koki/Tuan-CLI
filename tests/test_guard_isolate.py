"""隔离执行 ("疏"的那条路): 参数构造正确, 拿不到后端时不假装隔离。"""

from __future__ import annotations

import os

import pytest

from tuan_cli.guard.isolate import available, build_bwrap_argv, run


def _argv(tmp_path, **kw):
    return build_bwrap_argv("rm -rf build", str(tmp_path), bwrap="/usr/bin/bwrap", **kw).argv


def test_bwrap_argv_mounts_root_ro_and_workspace_rw(tmp_path) -> None:
    argv = _argv(tmp_path)
    assert argv[:1] == ["/usr/bin/bwrap"]
    assert "--ro-bind" in argv and "/" in argv
    # 工作区必须是可写 bind, 而不是整根可写
    idx = argv.index("--bind")
    assert argv[idx + 1] == str(tmp_path) and argv[idx + 2] == str(tmp_path)
    assert argv[-3:] == ["sh", "-c", "rm -rf build"]


def test_bwrap_argv_unshares_net_by_default(tmp_path) -> None:
    assert "--unshare-net" in _argv(tmp_path)
    assert "--unshare-net" not in _argv(tmp_path, allow_net=True)


def test_bwrap_argv_extra_writable_roots(tmp_path) -> None:
    extra = tmp_path / "cache"
    extra.mkdir()
    argv = _argv(tmp_path, writable_roots=[str(extra)])
    assert str(extra) in argv


def test_workspace_root_is_not_rebound_writable(tmp_path) -> None:
    """cwd 是 `/` 时不能再 bind 成可写 —— 那等于完全没隔离。"""
    plan = build_bwrap_argv("true", "/", bwrap="/usr/bin/bwrap")
    assert "--bind" not in plan.argv


def test_without_bwrap_it_says_so_instead_of_pretending(tmp_path) -> None:
    if available():
        pytest.skip("本机装了 bwrap, 这条只锁'没有后端'的语义")
    plan = build_bwrap_argv("true", str(tmp_path), bwrap=None)
    assert plan.backend == "none" and "bubblewrap" in plan.reason
    rc, msg = run("true", str(tmp_path))
    assert rc == 2 and "bubblewrap" in msg
