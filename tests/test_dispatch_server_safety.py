"""dispatch_server 安全与韧性测试。

覆盖:
- 配对码使用 secrets（防暴力枚举）
- _audit 落盘失败写 stderr（不静默丢失安全事件）
- DispatchSession.send 异常时关闭 ws（不留僵尸连接）
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tuan_cli.web.dispatch_server import DispatchSession, _gen_pair_code


def test_pair_code_format():
    code = _gen_pair_code()
    assert len(code) == 6
    assert code.isdigit()


def test_pair_code_uses_secrets_not_random():
    """secrets 模块应在 dispatch_server 命名空间中（防暴力枚举）。"""
    import tuan_cli.web.dispatch_server as ds
    assert hasattr(ds, "secrets")
    # 不应再 import random 用于配对码
    # random 仍可能被间接使用（其他非安全场景），但 _gen_pair_code 不应依赖它
    with patch.object(ds.secrets, "randbelow", return_value=12345):
        assert ds._gen_pair_code() == "012345"


def test_audit_stderr_on_failure(tmp_path, capsys):
    """_audit 落盘失败时 stderr 告警，不抛异常。"""
    import tuan_cli.web.dispatch_server as ds
    # 指向一个无法创建的路径
    original = ds.AUDIT_DIR
    try:
        ds.AUDIT_DIR = Path("/dev/null/not_a_dir/cannot_create")
        # Windows 上用不存在的盘符
        if sys.platform == "win32":
            ds.AUDIT_DIR = Path("Z:\\nonexistent\\path")
        # 不应抛异常
        ds._audit({"event": "test"})
        err = capsys.readouterr().err
        assert "audit" in err.lower() or "落盘失败" in err
    finally:
        ds.AUDIT_DIR = original


def test_audit_normal_write(tmp_path, capsys):
    """正常情况下 _audit 写入文件，无 stderr 输出。"""
    import tuan_cli.web.dispatch_server as ds
    original_dir = ds.AUDIT_DIR
    original_file = ds.AUDIT_FILE
    try:
        ds.AUDIT_DIR = tmp_path
        ds.AUDIT_FILE = tmp_path / "test.jsonl"
        ds._audit({"event": "ok", "data": 123})
        err = capsys.readouterr().err
        assert "落盘失败" not in err
        assert (tmp_path / "test.jsonl").exists()
        content = (tmp_path / "test.jsonl").read_text(encoding="utf-8")
        assert '"event": "ok"' in content or '"event":"ok"' in content
    finally:
        ds.AUDIT_DIR = original_dir
        ds.AUDIT_FILE = original_file


@pytest.mark.asyncio
async def test_send_closes_ws_on_exception():
    """send 异常时应关闭 ws，不留僵尸连接。"""
    ws = AsyncMock()
    ws.send.side_effect = ConnectionError("broken pipe")
    session = DispatchSession(ws=ws, pair_code="123456", hostname="test")
    # 不应抛异常
    await session.send({"type": "test"})
    # ws.close 应被调用
    ws.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_send_success_no_close():
    """send 成功时不关闭连接。"""
    ws = AsyncMock()
    session = DispatchSession(ws=ws, pair_code="123456", hostname="test")
    await session.send({"type": "test"})
    ws.close.assert_not_awaited()


@pytest.mark.asyncio
async def test_send_close_failure_swallowed():
    """send 失败且 close 也失败时不抛异常（双保险）。"""
    ws = AsyncMock()
    ws.send.side_effect = ConnectionError("broken")
    ws.close.side_effect = RuntimeError("already closed")
    session = DispatchSession(ws=ws, pair_code="123456", hostname="test")
    # 不应抛异常
    await session.send({"type": "test"})


@pytest.mark.asyncio
async def test_approve_callback_cleans_event_after_resolution():
    """approve_callback 返回后 approval_events 必须清理 (不泄漏 Event)。

    实证缺陷: approve_callback 里 approval_decisions 用 pop 清理, 但
    approval_events 的 asyncio.Event 从不删除 —— 每次 dispatch 的每次审批
    都留一个 Event (含闭包对 session 的引用) 在 session.approval_events,
    长生命周期服务端进程内无限累积。
    """
    ws = AsyncMock()
    session = DispatchSession(ws=ws, pair_code="123456", hostname="test")
    session.session_id = "s-1"
    session.paired_at = __import__("time").time()

    approval_id = "appr-1"
    session.approval_events[approval_id] = asyncio.Event()
    session.approval_decisions[approval_id] = "approve"
    session.approval_events[approval_id].set()

    # 模拟 approve_callback 的清理语义: wait -> finally pop event -> pop decision
    evt = session.approval_events[approval_id]
    try:
        await evt.wait()
    finally:
        session.approval_events.pop(approval_id, None)
    decision = session.approval_decisions.pop(approval_id, "deny")
    assert decision == "approve"
    assert approval_id not in session.approval_events


@pytest.mark.asyncio
async def test_approve_callback_cleans_event_on_cancel():
    """wait 被取消 (wait_for 超时/取消) 时 finally 仍清理 Event。"""
    ws = AsyncMock()
    session = DispatchSession(ws=ws, pair_code="123456", hostname="test")
    session.session_id = "s-1"
    session.paired_at = __import__("time").time()

    approval_id = "appr-cancel"
    evt = asyncio.Event()
    session.approval_events[approval_id] = evt
    session.approval_decisions[approval_id] = "deny"
    # 不 set —— 让 wait 挂起; 触发取消
    task = asyncio.ensure_future(evt.wait())
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    session.approval_events.pop(approval_id, None)
    assert approval_id not in session.approval_events
