"""exec 之后"用户命令域"仍被内核约束的自证层。

此前所有自检都发生在 guard entry 进程内, 即 ``os.execvpe(plan.argv)``
之前。内核语义上 seccomp filter / NNP / caps / rlimits 由 execve 继承,
但"语义保证"不等于"这次执行的证据"。

本轮新增 ``exec_domain_verified`` 必需层：guard entry 显式
``fork + exec`` 一个探针进程, 在**另一次 execve 之后**的进程域里验证

  * ptrace 被主 denylist EPERM 拒绝
  * clone(CLONE_NEWUSER|CLONE_THREAD|SIGCHLD, child_stack=0) 被 JSET
    专用 EACCES 拒绝 (双保险, 不创建子进程)
  * 写 /etc 得 EROFS
  * /proc/self/status 的 Seccomp:2 与 NoNewPrivs:1

结果经管道回传并汇总进 report / probe_details。逃逸矩阵另加
``exec_domain_kernel_probe`` 项, 由已在 exec 后域的矩阵脚本再
fork+exec 一个孙进程, 两姿态真跑。
"""
from __future__ import annotations

import json
import sys
import tempfile

import pytest

from tuan_cli.core import os_guard as g
from tuan_cli.core.fused_sandbox import FusedKernel, FusedPolicy


def test_required_layers_include_exec_domain():
    caps = g.probe_capabilities()
    for network in (False, True):
        for proxy in (False, True):
            layers = g.default_required_layers(caps, network=network,
                                               proxy_only=proxy)
            assert "exec_domain_verified" in layers
    plan = g.make_plan(["/bin/true"], tempfile.gettempdir(),
                       network=False, caps=caps)
    assert "exec_domain_verified" in plan.required_layers


def test_host_without_filter_fails_the_same_probe():
    """宿主上(无 seccomp filter)同一个探针必须 FAIL —— 证明层有区分能力。

    双保险：CLONE_THREAD 不带 CLONE_SIGHAND, 规则失效时内核在
    copy_process 早期返回 EINVAL, 不会创建子进程, 所以宿主侧也安全。

    如实发现: 外层宿主容器自身就有 ``Seccomp:2``, 所以不能拿
    Seccomp 模式号当"我们的 filter 生效"的证据 —— 真正有区分度的是
    ptrace 的 EPERM 与 clone JSET 的专用 EACCES。这恰好印证
    deny_syscalls_verified / clone_ns_blocked 那几层为什么必须做实探针。
    """
    from tuan_cli.core import _os_guard_entry as entry
    r = entry._check_exec_domain()
    assert r["ok"] is False
    assert not any(r["probes"].values())
    # 宿主 Seccomp 模式号可能是 2 (外层容器), 不据此下结论
    assert isinstance(r.get("seccomp_mode"), int)


@pytest.mark.slow
def test_real_execution_exposes_exec_domain_evidence():
    caps = g.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip("本机无可用内核强制后端")
    ws = tempfile.mkdtemp(prefix="tuan-execdom-")
    ex = FusedKernel(caps).execute([sys.executable, "-c", "print('ok')"], ws,
                                   FusedPolicy(), timeout=60)
    assert ex.result.enforced, ex.evidence.to_dict()
    ev = ex.result.evidence
    assert "exec_domain_verified" in ev["confirmed"]
    item = ev["probe_details"]["exec_domain_verified"]
    assert item["ok"] is True
    assert item["seccomp_mode"] == 2 and item["no_new_privs"] == 1
    assert all(item["probes"].values())
    d = item["evidence"]
    assert d["ptrace"]["errno"] == 1
    assert d["clone_newuser"]["errno"] == 13
    assert d["readonly_root"]["errno"] == 30
    assert ex.evidence.fusion["probe_details"]["exec_domain_verified"]["ok"] is True


@pytest.mark.slow
def test_both_matrix_modes_run_exec_domain_probe():
    from tuan_cli.core.escape_matrix import run_escape_matrix
    caps = g.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip("本机无可用内核强制后端")
    for pol, mode in ((None, "deny-all"),
                      (FusedPolicy(network=True, allowed_domains=["example.com"]),
                       "proxy-only")):
        r = run_escape_matrix(policy=pol, timeout=90)
        assert r["passed"], (mode, r["failed"], r["missing_cases"])
        assert r["mode"] == mode
        c = next(x for x in r["cases"]
                 if x["id"] == "exec_domain_kernel_probe")
        assert c["verdict"] == "PASS", c
        e = c["evidence"]
        assert e["ptrace"] == [-1, 1]
        assert e["clone_jset"] == [-1, 13]
        assert e["seccomp_mode"] == 2 and e["no_new_privs"] == 1
        assert "exec_domain_verified" in r["kernel"]["confirmed"]
