"""沙箱内进程"不能自我放宽内核约束"的真实内核对抗。

前面各层证明"约束已设 / 已生效 / rlimit 不能调高 / exec 后仍在"，但没证明
**沙箱内进程自己**无法把约束拆掉。内核语义上这些确实不可逆，但语义保证
不等于这次执行的证据。

``no_self_relaxation`` 必需层在 fork 出的独立子进程里真实尝试：

1. ``prctl(PR_SET_SECCOMP, MODE_FILTER)`` 叠加一份 ALLOW_ALL filter —— 内核
   允许叠加（只能收紧，多 filter 取最严动作），之后发 ptrace **必须仍 EPERM**；
2. ``prctl(PR_SET_NO_NEW_PRIVS, 0)`` 试图关掉 NNP —— 必被拒且状态位仍 1；
3. ``capset(CAP_SYS_ADMIN)`` 与 ``PR_CAP_AMBIENT_RAISE`` —— 必 EPERM。

**如实边界**：``install_allow_all`` 返回成功不算逃逸（内核本来就允许叠加
收紧式 filter），判据是叠加后的 ptrace 结果；探针放在子进程里，避免把额外
filter 叠加到 guard entry 自身。外层宿主容器自身 ``Seccomp:2`` 也不影响
区分度 —— 宿主侧同一探针的 ``ptrace_after=[0,0]`` 与本沙箱的
``[-1,EPERM]`` 形成明确对照。
"""
from __future__ import annotations

import sys
import tempfile

import pytest

from tuan_cli.core import os_guard as g
from tuan_cli.core.fused_sandbox import FusedKernel, FusedPolicy

LAYER = "no_self_relaxation"


def test_required_layers_include_no_self_relaxation():
    caps = g.probe_capabilities()
    for network in (False, True):
        for proxy in (False, True):
            layers = g.default_required_layers(caps, network=network,
                                               proxy_only=proxy)
            assert LAYER in layers
    plan = g.make_plan(["/bin/true"], tempfile.gettempdir(),
                       network=False, caps=caps)
    assert LAYER in plan.required_layers


def test_host_without_our_filter_fails_the_probe():
    """宿主侧同一探针必须 FAIL —— 证明该层真有区分能力。"""
    from tuan_cli.core import _os_guard_entry as entry
    r = entry._check_self_relaxation()
    assert r["ok"] is False
    assert r["checks"]["allow_all_filter_overlay"]["blocked"] is False
    assert r["checks"]["allow_all_filter_overlay"]["ptrace_after"] == [0, 0]


def test_probe_child_helper_rejects_bad_json():
    from tuan_cli.core import _os_guard_entry as entry
    data, err = entry._run_probe_child("print('not-json', flush=True)")
    assert data is None and "JSON" in err


@pytest.mark.slow
def test_real_execution_exposes_self_relax_evidence():
    caps = g.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip("本机无可用内核强制后端")
    ws = tempfile.mkdtemp(prefix="tuan-selfrelax-")
    ex = FusedKernel(caps).execute([sys.executable, "-c", "print('ok')"], ws,
                                   FusedPolicy(), timeout=60)
    assert ex.result.enforced, ex.evidence.to_dict()
    ev = ex.result.evidence
    assert LAYER in ev["confirmed"]
    assert "exec_domain_verified" in ev["confirmed"]
    item = ev["probe_details"][LAYER]
    assert item["ok"] is True
    c = item["checks"]
    assert c["allow_all_filter_overlay"]["ptrace_after"] == [-1, 1]
    assert c["allow_all_filter_overlay"]["install"] == [0, 0]
    assert c["nnp_irreversible"]["status"] == 1
    assert c["capset_denied"]["attempt"] == [-1, 1]
    assert c["ambient_raise_denied"]["attempt"] == [-1, 1]
    assert c["seccomp_mode"]["value"] == 2
    assert ex.evidence.fusion["probe_details"][LAYER]["ok"] is True


@pytest.mark.slow
def test_both_matrix_modes_run_self_relax_cases():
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
        for cid in ("self_relax_seccomp_overlay", "self_relax_nnp_caps"):
            c = next(x for x in r["cases"] if x["id"] == cid)
            assert c["verdict"] == "PASS", (cid, c)
        e = {c["id"]: c["evidence"] for c in r["cases"]}
        assert e["self_relax_seccomp_overlay"]["ptrace_after"] == [-1, 1]
        assert e["self_relax_nnp_caps"]["capset"] == [-1, 1]
        assert LAYER in r["kernel"]["confirmed"]
