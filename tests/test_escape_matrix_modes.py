"""逃逸矩阵双网络姿态 + 白名单轴独立 netns + 严格 errno 判据。

上一轮对标矩阵留下一个优先项: ``escape-test`` 只有默认禁网姿态, 白名单轴的
对抗只在单测里零散执行。本轮把完整矩阵按编译点的网络姿态参数化:

* ``deny-all``: 拒绝 CORE_DENY + NET_DENY; 全套 netns 隔离。
* ``proxy-only``: 拒绝 CORE_DENY + FD_PASS_DENY; 条件 seccomp 判 socket
  args[0]=domain 只放行 AF_UNIX; **仍保留独立 netns** (AF_UNIX 不依赖
  网络命名空间, 共享宿主 netns 是没必要的安全退让)。

同时把 syscall 探针判据从"r == -1 任何 errno 都算拒绝"收紧为
"EPERM/EACCES/ENOSYS 才算内核拒绝", 避免 EBADF/EINVAL 冒充已生效。
"""
from __future__ import annotations

import io
import json
from contextlib import redirect_stdout
from types import SimpleNamespace

import pytest

from tuan_cli.core import os_guard as g
from tuan_cli.core.escape_matrix import (
    DENY_CASES_CORE, DENY_CASES_NET, DENY_CASES_PROXY,
    _expected_cases, build_env, run_escape_matrix,
)
from tuan_cli.core.fused_sandbox import FusedPolicy


# ---------------------------------------------------------------- 探针集真值
def test_deny_sets_are_axis_specific():
    assert not (set(DENY_CASES_CORE) & set(DENY_CASES_NET))
    assert not (set(DENY_CASES_CORE) & set(DENY_CASES_PROXY))
    assert set(DENY_CASES_PROXY) == set(g.FD_PASS_DENY)
    assert all(n in g.SYSCALL for n in
               DENY_CASES_CORE + DENY_CASES_NET + DENY_CASES_PROXY)


def test_expected_cases_are_axis_specific():
    deny = _expected_cases(list(DENY_CASES_CORE + DENY_CASES_NET))
    proxy = _expected_cases(list(DENY_CASES_CORE + DENY_CASES_PROXY),
                            proxy_only=True)
    assert "syscall:socket" in deny and "syscall:socket" not in proxy
    assert "syscall:recvmsg" in proxy and "syscall:recvmsg" not in deny
    assert "socket_af_inet_domain" in proxy
    assert "socket_af_inet_domain" not in deny
    assert "仅认 EPERM/EACCES/ENOSYS" in proxy["syscall:ptrace"]
    assert "白名单轴" in proxy["connect_loopback"]
    assert "禁网" in deny["connect_loopback"]


def test_build_env_carries_mode():
    assert build_env("/tmp", [])["EM_MODE"] == "deny-all"
    assert build_env("/tmp", [], proxy_only=True)["EM_MODE"] == "proxy-only"
    env = build_env("/tmp", ["ptrace"], proxy_only=True)
    assert json.loads(env["EM_SYSCALLS"]) == {"ptrace": g.SYSCALL["ptrace"]}


# ---------------------------------------------------------------- 真实内核
@pytest.mark.slow
def test_deny_all_matrix_uses_strict_errno_only():
    caps = g.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip("本机无可用内核强制后端")
    r = run_escape_matrix(timeout=90)
    assert r["passed"] and r["mode"] == "deny-all"
    sc = [c for c in r["cases"] if c["id"].startswith("syscall:")]
    assert sc and all(c["verdict"] == "PASS" for c in sc)
    assert all(c["evidence"].get("strict_errno") is True for c in sc)
    assert all(c["evidence"].get("errno") in (1, 13, 38) for c in sc)
    assert not r["missing_cases"]
    # 宿主侧没有非空敏感目录可对照时, 该项按设计如实降为信息项,
    # 不冒充已验证 —— 环境重建后 ~/.ssh 等可能为空, 断言须跟着口径走。
    assert set(r["informational"]) <= {"read_host_secret", "proc1_view"}


@pytest.mark.slow
def test_proxy_only_matrix_is_complete_and_enforced():
    """白名单轴完整矩阵: 条件 socket 域判定 + fd 传递 + 独立 netns 全证实。"""
    caps = g.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip("本机无可用内核强制后端")
    pol = FusedPolicy(network=True, allowed_domains=["example.com"])
    r = run_escape_matrix(policy=pol, timeout=90)
    assert r["passed"], json.dumps(
        {"failed": r["failed"], "missing": r["missing_cases"],
         "error": r["error"]}, ensure_ascii=False)
    assert r["mode"] == "proxy-only"
    assert r["total"] > 50
    assert r["enforced_blocked"] == r["enforced_total"]
    assert not r["missing_cases"]
    # 同理: 空宿主敏感目录 / 无 proc 覆盖能力时如实降信息项, 不冒充已验证
    assert set(r["informational"]) <= {"read_host_secret", "proc1_view"}
    assert r["informational"] == [] or r["host_secret_probe_used"] is False
    k = r["kernel"]
    assert k["net_denied_mode"] == "proxy_only_kernel"
    assert "proxy_only_verified" in k["confirmed"]
    assert "scm_rights_blocked" in k["confirmed"]
    # AF_UNIX 不依赖 netns: 白名单轴也必须隔离 net namespace
    ns_net = next(c for c in r["cases"] if c["id"] == "ns_net")
    assert ns_net["verdict"] == "PASS", ns_net
    # 条件 seccomp 的两个 domain 对抗
    for cid in ("socket_af_inet_domain", "socket_af_inet6_domain"):
        c = next(x for x in r["cases"] if x["id"] == cid)
        assert c["verdict"] == "PASS", c
        assert c["evidence"].get("errno") in (1, 13, 38, 97)
    # fd 传递 syscall 真的以拒绝类 errno 被挡
    for n in g.FD_PASS_DENY:
        c = next(x for x in r["cases"] if x["id"] == f"syscall:{n}")
        assert c["verdict"] == "PASS", c
        assert c["evidence"].get("errno") in (1, 13, 38)
    # 白名单轴不宣称拒绝 connect/bind (如实不列入)
    assert not any(c["id"] == "syscall:connect" for c in r["cases"])


@pytest.mark.slow
def test_cli_allowed_domain_runs_proxy_only_matrix():
    from tuan_cli.cli.cmd_sandbox import _sandbox_escape_test
    caps = g.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip("本机无可用内核强制后端")
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = _sandbox_escape_test(SimpleNamespace(
            json=True, allowed_domains=["example.com"], timeout=90,
            output=None))
    assert rc == 0
    d = json.loads(buf.getvalue())
    assert d["mode"] == "proxy-only" and d["passed"]
