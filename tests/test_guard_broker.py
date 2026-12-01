"""安全继承: broker 裁决 + shell 钩子真的阻断。

这些用例锁的是"机制", 不是某个具体规则 (规则在 tests/test_effects_layer.py)。
"""

from __future__ import annotations

import os
import subprocess

import pytest


def test_decide_refuses_redline_without_any_model() -> None:
    from tuan_cli.guard.policy import Decision, decide

    v = decide("git push --force", "/tmp")
    assert v.decision is Decision.DENY and v.rule == "R-REDLINE"


def test_decide_is_deterministic() -> None:
    from tuan_cli.guard.policy import decide

    a = decide("pip install requests", "/tmp", ask_policy="deny")
    b = decide("pip install requests", "/tmp", ask_policy="deny")
    assert (a.decision, a.rule) == (b.decision, b.rule)


def test_ask_policy_is_the_only_switch() -> None:
    from tuan_cli.guard.policy import Decision, decide

    assert decide("pip install requests", "/tmp", ask_policy="deny").decision is Decision.DENY
    assert decide("pip install requests", "/tmp", ask_policy="allow").decision is Decision.ALLOW


def test_broker_roundtrip_allow_and_deny(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("TUAN_HOME", str(tmp_path))
    from tuan_cli.guard import broker as b
    from tuan_cli.guard.client import check_command

    b.stop_broker()
    rt = b.ensure_broker(allow_dirs=[str(tmp_path)])
    ok, msg = check_command("ls -la", str(tmp_path), runtime=rt)
    assert ok, msg
    denied, msg2 = check_command("rm -rf /", str(tmp_path), runtime=rt)
    assert not denied and "R-" in msg2
    b.stop_broker()


def test_broker_rejects_wrong_token(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("TUAN_HOME", str(tmp_path))
    from tuan_cli.guard.broker import GuardBroker

    br = GuardBroker(allow_dirs=[str(tmp_path)])
    port = br.start()
    import socket

    with socket.create_connection(("127.0.0.1", port), timeout=3) as s:
        s.sendall(b"PING wrong-token\n")
        assert b"BAD-TOKEN" in s.recv(200)
    br.stop()


@pytest.mark.skipif(os.name != "posix", reason="BASH_ENV 只在 POSIX bash 生效")
def test_shim_blocks_command_in_child_bash(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("TUAN_HOME", str(tmp_path))
    from tuan_cli.guard import broker as b
    from tuan_cli.guard.client import guard_env

    b.stop_broker()
    env = guard_env(dict(os.environ))
    assert env.get("BASH_ENV")
    r = subprocess.run(["bash", "-c", "git push --force; echo REACHED"],
                       env=env, capture_output=True, text=True, timeout=30)
    assert "REACHED" not in r.stdout  # 真的没跑到下一句: 钩子 exit 了
    r2 = subprocess.run(["bash", "-c", "echo alive"], env=env,
                        capture_output=True, text=True, timeout=30)
    assert r2.returncode == 0 and "alive" in r2.stdout
    b.stop_broker()


def test_broker_has_bounded_inflight(tmp_path, monkeypatch) -> None:
    """并发上限存在且真的会满: 满了按拒绝 (fail-closed), 不无限堆线程。"""
    monkeypatch.setenv("TUAN_HOME", str(tmp_path))
    from tuan_cli.guard.broker import GuardBroker, _MAX_INFLIGHT

    br = GuardBroker(allow_dirs=[str(tmp_path)])
    br.start()
    try:
        assert all(br._srv.slot_acquire() for _ in range(_MAX_INFLIGHT))
        assert br._srv.slot_acquire() is False
    finally:
        for _ in range(_MAX_INFLIGHT):
            br._srv.slot_release()
        br.stop()
