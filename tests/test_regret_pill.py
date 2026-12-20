# -*- coding: utf-8 -*-
"""后悔药 (RegretPill): 命令级文件前像快照 + 原子还原的真跑回归。

纪律: 不 mock 掉被测面。真起子进程改文件、真写 journal、真落 blob、
真检查漂移检测 / 不可逆标记 / 窗口 evicted / 路径逃逸 / 符号链接拒绝。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tuan_cli.core.regret import (  # noqa: E402
    Checkpoint, RegretError, RegretPill, classify,
)


@pytest.fixture()
def ws(tmp_path):
    d = tmp_path / "workspace"
    d.mkdir()
    return d


def _write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


# ------------------------------------------------------------------ 引擎
def test_capture_commit_undo_restores_file(ws):
    f = ws / "a.txt"
    _write(f, "before")
    pill = RegretPill(ws)
    cp = pill.capture("python change.py", provenance="test",
                      paths=["a.txt"])
    assert isinstance(cp, Checkpoint)
    assert cp.files["a.txt"] and cp.enforced == "fs_snapshot"

    _write(f, "after")                     # 模拟「已输出的 shell 命令」的副作用
    rec = pill.commit(cp, result="exit 0")
    assert rec["parent"] == ""
    assert rec["post"]["a.txt"] != rec["pre"]["a.txt"]

    r = pill.undo()
    assert r["ok"] and r["undone"] == 1
    assert f.read_text(encoding="utf-8") == "before"
    assert r["irreversible"] is False


def test_undo_removes_new_files_and_restores_deleted(ws):
    f = ws / "keep.txt"
    _write(f, "v1")
    pill = RegretPill(ws)
    cp = pill.capture("touch new.txt; rm keep.txt", paths=["keep.txt", "new.txt"])
    assert cp.files["new.txt"] == ""       # 命令前不存在
    (ws / "new.txt").write_text("fresh", encoding="utf-8")
    f.unlink()
    rec = pill.commit(cp)
    assert rec["post"]["new.txt"] and rec["post"]["keep.txt"] == ""
    pill.undo()
    assert f.read_text(encoding="utf-8") == "v1"
    assert not (ws / "new.txt").exists()


def test_linear_chain_and_multi_undo(ws):
    f = ws / "x"
    pill = RegretPill(ws)
    for i in range(3):
        cp = pill.capture(f"cmd {i}", paths=["x"])
        _write(f, f"v{i}")
        pill.commit(cp)
    recs = [json.loads(l) for l in (pill.journal).read_text(encoding="utf-8").splitlines()]
    cmds = [r for r in recs if r["op"] == "command"]
    assert [r["parent"] for r in cmds[1:]] == [r["id"] for r in cmds[:-1]]
    r = pill.undo(2)
    assert r["undone"] == 2
    assert f.read_text(encoding="utf-8") == "v0"


def test_drift_detection_is_fail_closed(ws):
    f = ws / "d"
    pill = RegretPill(ws)
    cp = pill.capture("cmd", paths=["d"])
    _write(f, "post")
    pill.commit(cp)
    _write(f, "someone else")             # 命令之后又有写入
    with pytest.raises(RegretError, match="漂移检测未通过"):
        pill.undo()
    assert f.read_text(encoding="utf-8") == "someone else"
    r = pill.undo(force=True)
    assert r["ok"]
    assert not f.exists()                # 命令前不存在 -> 删除新增
    with pytest.raises(RegretError, match="没有匹配的记录"):
        pill.undo()                      # 已撤销记录不重复入选, 不空转


def test_irreversible_classification_and_compensation(ws):
    reasons, comps = classify("git push origin main && curl https://x/api")
    assert len(reasons) == 2 and comps
    cp = RegretPill(ws).capture("git push origin main", paths=[])
    assert cp.irreversible and cp.compensations
    pill = RegretPill(ws)
    rec = pill.commit(cp)
    r = pill.undo()
    assert r["irreversible"] is True
    assert r["compensations"]
    assert "补偿动作 ≠ 回滚" in r["note"]


def test_why_and_status_and_gc(ws):
    f = ws / "w"
    pill = RegretPill(ws, max_records=3)
    for i in range(5):
        cp = pill.capture(f"cmd{i} {f}", provenance=f"agent{i}", paths=["w"])
        _write(f, f"v{i}")
        pill.commit(cp)
    st = pill.status()
    assert st["records"] == 5 and st["undoable"] == 3 and st["evicted"] == 2
    assert st["backend"] == "fs_snapshot"
    assert "EXTERNALLY_IRREVERSIBLE" in st["boundary"]
    hits = pill.why("w")
    assert len(hits) == 5 and hits[0]["provenance"] == "agent4"
    with pytest.raises(RegretError, match="超出保留窗口"):
        pill.undo(5)
    assert pill.gc() >= 1


def test_turn_and_provenance_and_path_selection(ws):
    a, b = ws / "a", ws / "b"
    pill = RegretPill(ws)
    for i, (p, tid) in enumerate([(a, "T1"), (b, "T2"), (a, "T1")]):
        cp = pill.capture(f"cmd{i}", turn_id=tid, provenance="agentX",
                          paths=[p.name])
        _write(p, f"v{i}")
        pill.commit(cp)
    assert pill.undo(1, turn_id="T1")["undone"] == 1
    assert pill.undo(1, provenance="agentX")["undone"] == 1


def test_path_escape_and_symlink_are_rejected(ws):
    pill = RegretPill(ws)
    with pytest.raises(RegretError, match="路径逃逸|非法相对路径"):
        pill.capture("cmd", paths=["../outside"])
    with pytest.raises(RegretError, match="自产目录"):
        pill.capture("cmd", paths=[".tuan/regret/journal.jsonl"])
    outside = ws.parent / "secret.txt"
    _write(outside, "secret")
    link = ws / "link"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("平台不支持符号链接")
    # 显式给符号链接路径: resolve 后逃逸纳管根, 直接拒绝 (fail-closed)
    with pytest.raises(RegretError, match="路径逃逸"):
        pill.capture("cmd", paths=["link"])
    # 全根快照时符号链接一律跳过, 不收进前像也不还原
    cp = pill.capture("cmd")
    assert "link" not in cp.files
    pill.commit(cp)
    r = pill.undo()
    assert r["ok"]


def test_journal_survives_truncated_tail(ws):
    pill = RegretPill(ws)
    cp = pill.capture("cmd", paths=[])
    pill.commit(cp)
    with pill.journal.open("a", encoding="utf-8") as f:
        f.write("{broken json\n")
    assert pill.status()["records"] == 1   # 坏尾行不影响已落盘记录


# ------------------------------------------------------------------ 钩子真跑
def test_child_guard_hook_captures_real_subprocess_side_effect(ws, monkeypatch):
    """真起子进程改写文件 -> 后悔药自动留前像 -> 一键还原。"""
    from tuan_cli import child_guard as cg
    from tuan_cli import storage_paths as sp

    monkeypatch.setattr(sp, "workspace_dir", lambda: ws, raising=False)
    target = ws / "hook.txt"
    _write(target, "before-hook")
    script = ("import sys,pathlib;"
              "pathlib.Path(sys.argv[1]).write_text('after-hook',encoding='utf-8')")
    installed = cg.is_installed()
    if not installed:
        cg.install()
    try:
        subprocess.run([sys.executable, "-c", script, str(target)],
                       cwd=str(ws), check=True, timeout=60)
        assert target.read_text(encoding="utf-8") == "after-hook"
        pill = RegretPill(ws)
        # 命令退出后 wait/communicate 回调已落账
        st = pill.status()
        assert st["records"] >= 1, st
        r = pill.undo()
        assert r["ok"]
        assert target.read_text(encoding="utf-8") == "before-hook"
        assert pill.why("hook.txt")
    finally:
        if not installed:
            cg.uninstall()


def test_pill_status_cli_smoke(ws, monkeypatch):
    """cmd_rewind --pill-status 不报错且输出诚实边界。"""
    from types import SimpleNamespace
    from tuan_cli import storage_paths as sp
    from tuan_cli.cli import cmd_rewind as m

    monkeypatch.setattr(sp, "workspace_dir", lambda: ws, raising=False)
    args = SimpleNamespace(workspace=str(ws), session_id="", list=False,
                           pill_status=True, pill_undo=None, pill_why="",
                           pill_turn="", pill_force=False, to=None)
    assert m.cmd_rewind(args) == 0


def test_pill_options_survive_real_parser():
    """合并回归锁: 必须走真实 build_parser(), 不能只构 SimpleNamespace。

    云端分片 (subcommands/session_workspace.py) 先于内联注册, 曾把
    --pill-* 五参数吞掉而 cmd_rewind 的 getattr 全走默认 -> 死接线,
    且直接构 Namespace 的冒烟测试全绿发现不了。
    """
    from tuan_cli.cli.parser import build_parser
    a = build_parser().parse_args(
        ["rewind", "--pill-undo", "3", "--pill-turn", "t1", "--pill-force"])
    assert a.func == "cmd_rewind"
    assert a.pill_undo == 3 and a.pill_turn == "t1" and a.pill_force is True
    b = build_parser().parse_args(["rewind", "--pill-why", "a.txt"])
    assert b.pill_why == "a.txt" and b.pill_status is False
    assert build_parser().parse_args(["rewind", "--pill-status"]).pill_status is True


# ------------------------------------------------------------------ 覆盖面补强
def test_redirect_new_file_is_undoable(ws, monkeypatch):
    """shell 重定向新建的文件 (命令前不存在) 必须能还原成「不存在」。"""
    from tuan_cli import child_guard as cg, storage_paths as sp
    monkeypatch.setattr(sp, "workspace_dir", lambda: ws, raising=False)
    monkeypatch.setenv("TUAN_CHILD_GUARD_DISABLE", "1")   # 后悔药独立于出网包装
    installed = cg.is_installed()
    if not installed:
        cg.install()
    try:
        subprocess.run("echo hi > out.txt", shell=True, cwd=str(ws),
                       check=True, timeout=60)
        assert (ws / "out.txt").read_text(encoding="utf-8").strip() == "hi"
        pill = RegretPill(ws)
        assert pill.status()["records"] >= 1
        r = pill.undo()
        assert r["ok"]
        assert not (ws / "out.txt").exists()
    finally:
        if not installed:
            cg.uninstall()
        monkeypatch.delenv("TUAN_CHILD_GUARD_DISABLE", raising=False)


def test_poll_loop_without_wait_still_commits(ws, monkeypatch):
    """后台/轮询路径只调 poll() 不调 wait/communicate, 也必须有账可撤。"""
    from tuan_cli import child_guard as cg, storage_paths as sp
    monkeypatch.setattr(sp, "workspace_dir", lambda: ws, raising=False)
    monkeypatch.setenv("TUAN_CHILD_GUARD_DISABLE", "1")
    f = ws / "poll.txt"
    _write(f, "before-poll")
    script = ("import sys,pathlib;"
              "pathlib.Path(sys.argv[1]).write_text('after-poll',encoding='utf-8')")
    installed = cg.is_installed()
    if not installed:
        cg.install()
    try:
        p = subprocess.Popen([sys.executable, "-c", script, str(f)], cwd=str(ws))
        for _ in range(200):
            rc = p.poll()
            if rc is not None:
                break
            time.sleep(0.01)
        assert rc is not None
        assert f.read_text(encoding="utf-8") == "after-poll"
        pill = RegretPill(ws)
        assert pill.status()["records"] >= 1, "poll 路径未落账"
        pill.undo()
        assert f.read_text(encoding="utf-8") == "before-poll"
    finally:
        if not installed:
            cg.uninstall()
        monkeypatch.delenv("TUAN_CHILD_GUARD_DISABLE", raising=False)


def test_async_exec_and_shell_factories_are_covered(ws, monkeypatch):
    """两个 asyncio spawn 工厂 (exec / shell) 的副作用也必须有前像。"""
    import asyncio
    from tuan_cli import child_guard as cg, storage_paths as sp
    monkeypatch.setattr(sp, "workspace_dir", lambda: ws, raising=False)
    monkeypatch.setenv("TUAN_CHILD_GUARD_DISABLE", "1")
    installed = cg.is_installed()
    if not installed:
        cg.install()

    async def _run():
        a = ws / "async_exec.txt"
        _write(a, "before-async-exec")
        script = ("import sys,pathlib;"
                  "pathlib.Path(sys.argv[1]).write_text('after-async',encoding='utf-8')")
        p = await asyncio.create_subprocess_exec(
            sys.executable, "-c", script, str(a), cwd=str(ws))
        await p.wait()
        assert a.read_text(encoding="utf-8") == "after-async"
        # shell 工厂: 重定向新建文件
        q = await asyncio.create_subprocess_shell(
            "echo shell > async_shell.txt", cwd=str(ws))
        await q.wait()
        assert (ws / "async_shell.txt").exists()

    try:
        asyncio.run(_run())
        pill = RegretPill(ws)
        st = pill.status()
        assert st["records"] >= 2, st
        r = pill.undo(2)
        assert r["ok"] and r["undone"] == 2
        assert (ws / "async_exec.txt").read_text(encoding="utf-8") == "before-async-exec"
        assert not (ws / "async_shell.txt").exists()
    finally:
        if not installed:
            cg.uninstall()
        monkeypatch.delenv("TUAN_CHILD_GUARD_DISABLE", raising=False)
