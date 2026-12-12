"""IpcClient 启动路径的失败闭合与 stderr 排空回归。

背景 (长跑实测): 引擎子进程「启动即退出」时, 旧实现只等待 ready 事件
满 60s 才报错, 3 次重试 = 180s, 把整套件拖过 120s 超时线并直接中止;
同时 ``stderr=subprocess.PIPE`` 从不排空, 子进程写满管道缓冲后会阻塞在
write 上, 永远发不出 ready —— 表现为「未就绪」而非真实错误。

本文件锁定四条行为:
1. 早退立即失败, 且错误信息带 rc 与 stderr 尾部 (可诊断);
2. stderr 大量输出不会阻塞引擎就绪 (排空线程生效);
3. 就绪超时仍按 READY_TIMEOUT 生效 (进程活着但沉默);
4. stderr 尾部进错误信息前经过脱敏 (不泄露 API Key)。
"""
from __future__ import annotations

import sys
import time

import pytest

from tuan_cli.core.ipc_client import IpcClient, IpcError


def _write_engine(tmp_path, body: str) -> str:
    path = tmp_path / "engine_under_test.py"
    path.write_text(body, encoding="utf-8")
    return str(path)


def test_engine_exits_before_ready_fails_fast_with_stderr(tmp_path):
    """子进程崩溃退出: 必须立即失败, 不能干等 60s, 且带出 stderr。"""
    script = _write_engine(tmp_path, (
        "import sys\n"
        "sys.stderr.write('boom: missing dependency\\n')\n"
        "sys.stderr.flush()\n"
        "sys.exit(3)\n"
    ))
    client = IpcClient("broken", engine_path=script)
    t0 = time.monotonic()
    with pytest.raises(IpcError) as ei:
        client.start(retries=1)
    elapsed = time.monotonic() - t0
    client.close()
    msg = str(ei.value)
    assert "exited before ready" in msg
    assert "rc=3" in msg
    assert "boom: missing dependency" in msg
    # 旧实现会等满 60s; 这里必须远小于就绪窗口
    assert elapsed < 10, f"早退未被快速识别, 耗时 {elapsed:.1f}s"


def test_stderr_flood_does_not_block_ready(tmp_path):
    """子进程先写大量 stderr 再报 ready: 排空线程保证不被管道缓冲卡死。"""
    script = _write_engine(tmp_path, (
        "import json, sys\n"
        "for _ in range(20000):\n"
        "    sys.stderr.write('noise-' + 'x' * 96 + '\\n')\n"
        "sys.stderr.flush()\n"
        "sys.stdout.write(json.dumps({'ready': True}) + '\\n')\n"
        "sys.stdout.flush()\n"
        "for line in sys.stdin:\n"
        "    req = json.loads(line)\n"
        "    sys.stdout.write(json.dumps({'id': req['id'], 'ok': True, 'result': 'pong'}) + '\\n')\n"
        "    sys.stdout.flush()\n"
    ))
    client = IpcClient("flood", engine_path=script)
    t0 = time.monotonic()
    try:
        client.start(retries=1)
        elapsed = time.monotonic() - t0
        assert client.request("ping", {}, timeout=10) == "pong"
    finally:
        client.close()
    assert elapsed < 20, f"stderr 排空缺失导致就绪被阻塞, 耗时 {elapsed:.1f}s"


def test_silent_engine_times_out(monkeypatch, tmp_path):
    """进程活着但不发 ready: 按 READY_TIMEOUT 失败 (可 monkeypatch)。"""
    monkeypatch.setattr(IpcClient, "READY_TIMEOUT", 0.4)
    script = _write_engine(tmp_path, (
        "import sys, time\n"
        "time.sleep(30)\n"
    ))
    client = IpcClient("silent", engine_path=script)
    t0 = time.monotonic()
    with pytest.raises(IpcError) as ei:
        client.start(retries=1)
    elapsed = time.monotonic() - t0
    client.close()
    assert "did not become ready" in str(ei.value)
    assert elapsed < 10, f"READY_TIMEOUT 未生效, 耗时 {elapsed:.1f}s"


def test_stderr_summary_redacts_secrets(tmp_path):
    """stderr 尾部进错误信息前必须脱敏, 不能把 API Key 回显给用户。"""
    secret = "sk-live-" + "A1b2C3d4E5f6G7h8"
    script = _write_engine(tmp_path, (
        "import sys\n"
        f"sys.stderr.write('auth failed with key {secret}\\n')\n"
        "sys.stderr.flush()\n"
        "sys.exit(2)\n"
    ))
    client = IpcClient("leaky", engine_path=script)
    with pytest.raises(IpcError) as ei:
        client.start(retries=1)
    client.close()
    msg = str(ei.value)
    assert "auth failed" in msg
    assert secret not in msg, "stderr 尾部泄露了明文 API Key"
