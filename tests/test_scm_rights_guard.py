"""SCM_RIGHTS 描述符传递面: 关闭 proxy_only 轴剩下的唯一绕过面。

背景: 白名单模式放行 AF_UNIX socket 后, 经典 BPF 无法解引用 cmsg 用户态
内存, 所以不能"只拦带 SCM_RIGHTS 的 recvmsg"。宿主侧理论上可把已建好的
AF_INET socket fd 经 recvmsg(SCM_RIGHTS) 塞进沙箱, 绕过 socket(domain)
参数判定。本轮把 recvmsg/sendmsg/recvmmsg/sendmmsg 整类并入拒绝集,
并由 guard entry 的 ``scm_rights_blocked`` 层在沙箱内实测。
"""
from __future__ import annotations

import sys
import tempfile

import pytest

from tuan_cli.core import os_guard as g
from tuan_cli.core.fused_sandbox import FusedKernel, FusedPolicy


# ---------------------------------------------------------------- 真值
def test_fd_pass_deny_is_in_syscall_table():
    assert set(g.FD_PASS_DENY) == {"recvmsg", "sendmsg", "recvmmsg", "sendmmsg"}
    assert all(n in g.SYSCALL for n in g.FD_PASS_DENY)
    assert g.SYSCALL["recvmsg"] == 47 and g.SYSCALL["sendmsg"] == 46
    # 不得混进通用拒绝集 (只在白名单轴生效, 免得影响普通 AF_UNIX 通信)
    assert not (set(g.FD_PASS_DENY) & set(g.CORE_DENY))
    assert not (set(g.FD_PASS_DENY) & set(g.NET_DENY))


def test_required_layers_add_scm_rights_only_for_proxy_only():
    caps = g.probe_capabilities()
    ro = g.default_required_layers(caps, network=False)
    assert "scm_rights_blocked" not in ro
    assert "network_denied" in ro
    prox = g.default_required_layers(caps, network=True, proxy_only=True)
    assert "proxy_only_verified" in prox and "scm_rights_blocked" in prox
    assert "network_denied" not in prox
    full = g.default_required_layers(caps, network=True, proxy_only=False)
    assert "scm_rights_blocked" not in full


def test_compile_point_merges_fd_pass_deny_and_digest_is_sensitive():
    caps = g.probe_capabilities()
    kw = dict(command=["/bin/true"], workspace=tempfile.gettempdir())
    pol = FusedPolicy(network=True, allowed_domains=["example.com"])
    plan = FusedKernel(caps).compile(pol, **kw)
    assert plan.guard_plan.proxy_only
    assert set(g.FD_PASS_DENY) <= set(plan.guard_plan.deny_syscalls)
    assert set(g.FD_PASS_DENY) <= set(plan.profile.deny_syscalls)
    assert "scm_rights_blocked" in plan.guard_plan.required_layers
    assert any(a.get("action") == "scm_rights_blocked_kernel" for a in plan.audit)
    assert plan.summary()["declared_deny_count"] == len(
        plan.guard_plan.deny_syscall_nrs)
    # 禁网裁决压掉 proxy_only 时, fd 传递 syscall 不留在拒绝集里
    no_net = FusedKernel(caps).compile(
        FusedPolicy(network=False, allowed_domains=["example.com"]), **kw)
    assert not no_net.guard_plan.proxy_only
    assert not (set(g.FD_PASS_DENY) & set(no_net.guard_plan.deny_syscalls))
    assert no_net.guard_plan.plan_digest != plan.guard_plan.plan_digest


# ---------------------------------------------------------------- 真实内核
@pytest.mark.slow
def test_real_proxy_only_execution_confirms_scm_rights_layer():
    caps = g.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip("本机无可用内核强制后端")
    ws = tempfile.mkdtemp(prefix="tuan-scm-")
    ex = FusedKernel(caps).execute(
        [sys.executable, "-c", "print('ok')"], ws,
        FusedPolicy(network=True, allowed_domains=["example.com"]), timeout=40)
    assert ex.result.enforced, ex.evidence.to_dict()
    ev = ex.result.evidence
    assert "scm_rights_blocked" in ev["confirmed"]
    assert "proxy_only_verified" in ev["confirmed"]
    assert "network_denied" not in ev["confirmed"]
    assert ex.evidence.codex_axis["scm_rights_blocked"] is True
    assert ex.evidence.codex_axis["fd_pass_denied"] == len(g.FD_PASS_DENY)
    for layer in ("plan_integrity", "deny_syscalls_verified"):
        assert layer in ev["confirmed"]
    assert ev["net_denied_mode"] == "proxy_only_kernel"


@pytest.mark.slow
def test_real_scm_rights_fd_transfer_is_blocked():
    """对抗: 白名单沙箱内真实构造一次 SCM_RIGHTS fd 传递, 必须失败。"""
    caps = g.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip("本机无可用内核强制后端")
    code = (
        "import array,socket,sys\n"
        "try:\n"
        "    a,b=socket.socketpair(socket.AF_UNIX)\n"
        "    fds=array.array('i',[a.fileno()])\n"
        "    a.sendmsg([b'x'],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,fds)])\n"
        "    _,anc,_,_=b.recvmsg(1,socket.CMSG_SPACE(fds.itemsize))\n"
        "    ok=any(t==socket.SCM_RIGHTS for _,t,_ in anc)\n"
        "    print('FD_RECEIVED' if ok else 'BLOCKED_NO_FD');sys.exit(0 if not ok else 9)\n"
        "except OSError as e:\n"
        "    print('BLOCKED',e.errno);sys.exit(7)\n")
    ws = tempfile.mkdtemp(prefix="tuan-scm-atk-")
    ex = FusedKernel(caps).execute(
        [sys.executable, "-c", code], ws,
        FusedPolicy(network=True, allowed_domains=["example.com"]), timeout=40)
    assert ex.result.enforced
    out = ex.result.stdout or ""
    assert "BLOCKED" in out, out
    assert "FD_RECEIVED" not in out
    assert "scm_rights_blocked" in ex.result.evidence["confirmed"]


@pytest.mark.slow
def test_escape_matrix_includes_scm_rights_case():
    caps = g.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip("本机无可用内核强制后端")
    from tuan_cli.core.escape_matrix import run_escape_matrix
    r = run_escape_matrix(timeout=90)
    assert r["passed"]
    c = next(x for x in r["cases"] if x["id"] == "scm_rights_fd")
    assert c["verdict"] == "PASS"
    assert c["blocked"] is True
