"""B2 回归: 出网代理 (EgressProxy) 生命周期。

实证缺陷: _execute_backend 在 plan.wants_proxy 时启动 EgressProxy 并赋给
self._last_proxy, 但**从不停止它** —— daemon 线程 + serve_forever + 监听
套接字在每次带逐命令域名声明的执行后无限残留 (端口/线程泄漏)。egress_proxy
的 stop() 原本只有 __exit__ (context manager) 会调用, manager 未接线。

本测试断言: 执行结束后 finally 必调 ep.stop(), _last_proxy 置 None;
close() 幂等且对未启动代理安全。
"""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tuan_cli.sandbox.manager import SandboxManager  # noqa: E402


def _make_manager():
    return SandboxManager({"enabled": True})


class FakeProxy:
    """替代 EgressProxy: 记录 stop 调用次数, 模拟 env_overrides / audit。"""

    def __init__(self, claim=None):
        self.claim = claim
        self.stopped = 0
        self.started = 0

    def start(self):
        self.started += 1
        return "http://127.0.0.1:0"

    def stop(self):
        self.stopped += 1

    def audit(self):
        return [{"kind": "connect", "allowed": True}]

    @property
    def env_overrides(self):
        return {"HTTP_PROXY": "http://127.0.0.1:0"}


def test_execute_backend_stops_proxy_after_run(monkeypatch):
    """执行结束 (含提前 return) 后 finally 必停代理, _last_proxy 置 None。"""
    import tuan_cli.sandbox.manager as M
    from tuan_cli.sandbox.egress_allowlist import NetworkClaim
    from tuan_cli.sandbox.egress_plan import EgressPlan, MODE_PROXY

    fake = FakeProxy()
    monkeypatch.setattr(M, "EgressProxy", lambda claim=None: fake)

    # 构造一个走 _run_provider 分支的执行, 触发 wants_proxy
    m = _make_manager()
    monkeypatch.setattr(m, "_run_provider",
                        lambda *a, **k: MagicMock(returncode=0, stdout="", stderr=""))
    plan = EgressPlan(mode=MODE_PROXY, backend="landlock", reason="",
                      claim=NetworkClaim(("api.example",), True), env={"PATH": "x"},
                      wants_proxy=True)
    monkeypatch.setattr(M, "plan_egress", lambda *a, **k: plan)

    verdict = MagicMock(network=True, backend="landlock", extra={})
    res = m._execute_backend("echo hi", verdict, "g:\\tmp", 5.0)

    assert fake.stopped == 1, "finally 必须停止代理"
    assert m._last_proxy is None, "_last_proxy 停止后置 None"
    assert res is not None


def test_execute_backend_stops_proxy_on_exception(monkeypatch):
    """子进程执行抛异常时 finally 仍停代理 (fail-safe 清理)。"""
    import tuan_cli.sandbox.manager as M
    from tuan_cli.sandbox.egress_allowlist import NetworkClaim
    from tuan_cli.sandbox.egress_plan import EgressPlan, MODE_PROXY

    fake = FakeProxy()
    monkeypatch.setattr(M, "EgressProxy", lambda claim=None: fake)

    m = _make_manager()
    # _run_provider 抛异常, finally 仍执行
    def boom(*a, **k):
        raise RuntimeError("subprocess boom")
    monkeypatch.setattr(m, "_run_provider", boom)
    plan = EgressPlan(mode=MODE_PROXY, backend="landlock", reason="",
                      claim=NetworkClaim(("api.example",), True), env={"PATH": "x"},
                      wants_proxy=True)
    monkeypatch.setattr(M, "plan_egress", lambda *a, **k: plan)

    verdict = MagicMock(network=True, backend="landlock", extra={})
    with pytest.raises(RuntimeError):
        m._execute_backend("echo hi", verdict, "g:\\tmp", 5.0)
    assert fake.stopped == 1, "异常路径也必须停代理"
    assert m._last_proxy is None


def test_close_is_idempotent_and_safe():
    """close() 未启动代理 / 重复调用都安全。"""
    m = _make_manager()
    m.close()  # _last_proxy is None -> no-op
    m.close()
    # 手动挂一个 fake, close 应停它
    fake = FakeProxy()
    m._last_proxy = fake
    m.close()
    assert fake.stopped == 1
    assert m._last_proxy is None
    m.close()  # 再 close 幂等
    assert fake.stopped == 1