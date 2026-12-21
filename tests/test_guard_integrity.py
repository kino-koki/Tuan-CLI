"""每次执行的证据强度回归: 计划完整性 + 声明拒绝集实探针。

与逃逸矩阵 (独立 CLI 手动跑全量对抗) 的区别: 这两层下沉到**每一次**内核执行,
不靠人工触发。回答的是:
  - 沙箱里读到的 plan 是不是宿主编译点写的那份 (而非被替换过的一份)
  - 我声称拒绝的 syscall 是不是真的被内核 EPERM 拒绝 (而非只有 Seccomp:2)
"""
from __future__ import annotations

import importlib.util
import json
import os
import tempfile
from pathlib import Path

import pytest

from tuan_cli.core import os_guard as g
from tuan_cli.core.fused_sandbox import FusedKernel, FusedPolicy


def _entry():
    path = Path(g.__file__).parent / "_os_guard_entry.py"
    spec = importlib.util.spec_from_file_location("_guard_entry_integrity", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _plan(workspace=None, **kw):
    return g.make_plan(["/bin/true"], workspace or tempfile.gettempdir(),
                       network=False, caps=g.probe_capabilities(force=True), **kw)


# ================================================================ digest
def test_digest_covers_all_decision_fields():
    plan = _plan()
    d = plan.to_dict()
    assert len(plan.plan_digest) == 64
    assert plan.plan_digest == g.compute_plan_digest(d)
    # 任何一个会改变执行语义的字段被改, 摘要都必须变
    changes = {
        "fs_mode": "read-only", "network": True, "argv": ["/bin/sh"],
        "deny_syscalls": [], "deny_syscall_nrs": {},
        "required_layers": [], "landlock": True, "rlimits": {},
        "hidden_expect": {"/etc": 99}, "workspace": "/tmp/other",
    }
    for field, value in changes.items():
        tampered = dict(d); tampered[field] = value
        assert g.compute_plan_digest(tampered) != plan.plan_digest, field


def test_write_produces_self_consistent_plan(tmp_path: Path):
    plan = _plan(str(tmp_path))
    out = tmp_path / "plan.json"
    plan.write(str(out))
    written = json.loads(out.read_text(encoding="utf-8"))
    assert written["plan_digest"] == plan.plan_digest
    assert g.compute_plan_digest(written) == written["plan_digest"]
    # 宿主写的 = 编译点算的; guard entry 重算也应得到同一个值
    entry = _entry()
    assert entry._check_plan_integrity(written)["ok"]


def test_entry_plan_integrity_detects_tampering():
    entry = _entry()
    plan = _plan().to_dict()
    plan["plan_digest"] = g.compute_plan_digest(plan)
    assert entry._check_plan_integrity(plan)["ok"]
    for field, value in (("fs_mode", "read-only"), ("network", True),
                         ("deny_syscall_nrs", {}), ("argv", ["/bin/false"])):
        bad = dict(plan); bad[field] = value
        assert not entry._check_plan_integrity(bad)["ok"], field
    # 缺 digest 也不算证实
    nod = dict(plan); nod.pop("plan_digest")
    assert not entry._check_plan_integrity(nod)["ok"]


# ================================================================ 拒绝集实探针
def test_entry_deny_probe_requires_all_declared_syscalls_denied():
    entry = _entry()
    plan = _plan().to_dict()
    nrs = plan["deny_syscall_nrs"]
    assert len(nrs) >= 38

    def all_denied(nr, *args):
        return -1, 1  # EPERM
    entry._sys = all_denied
    ok = entry._check_deny_syscalls(plan)
    assert ok["ok"] and ok["verified_count"] == ok["declared_count"] == len(nrs)

    # 漏掉一个 syscall → 整层失败, 且给出具体名字/errno
    def one_leaks(nr, *args):
        return (-22, 22) if nr == nrs["bpf"] else (-1, 1)  # -EINVAL=未生效
    entry._sys = one_leaks
    bad = entry._check_deny_syscalls(plan)
    assert not bad["ok"]
    assert any(x["name"] == "bpf" and x["errno"] == 22 for x in bad["not_denied"])

    # 空拒绝集不算证实 (不能靠"没声明"冒充安全)
    assert not entry._check_deny_syscalls({"deny_syscall_nrs": {}})["ok"]


def test_deny_syscall_nrs_is_single_source_of_truth():
    """plan 里的 nr 必须来自 os_guard.SYSCALL, 不复制第二张表。"""
    plan = _plan()
    assert plan.deny_syscall_nrs == {
        n: g.SYSCALL[n] for n in plan.deny_syscalls if n in g.SYSCALL}
    assert "bpf" in plan.deny_syscall_nrs and "pidfd_getfd" in plan.deny_syscall_nrs


def test_new_layers_are_required_by_default():
    plan = _plan()
    assert "plan_integrity" in plan.required_layers
    assert "deny_syscalls_verified" in plan.required_layers
    # read-only 轴同样要求这两层, 不能因切轴而丢证据
    ro = _plan(fs_mode="read-only")
    assert {"plan_integrity", "deny_syscalls_verified"} <= set(ro.required_layers)


# ================================================================ 真实内核执行
@pytest.mark.slow
def test_real_execution_confirms_both_new_layers():
    caps = g.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip(f"本机无内核强制后端: {caps.landlock_detail}")
    ws = tempfile.mkdtemp(prefix="tuan-integrity-")
    ex = FusedKernel(caps).execute(["/bin/true"], ws, FusedPolicy(), timeout=40)
    assert ex.result.enforced, ex.evidence.to_dict()
    confirmed = ex.result.evidence["confirmed"]
    assert "plan_integrity" in confirmed
    assert "deny_syscalls_verified" in confirmed
    assert ex.result.evidence["plan_digest_match"] is True
    assert ex.evidence.codex_axis["deny_syscalls_verified"]
    assert ex.evidence.codex_axis["plan_integrity"]
    assert ex.evidence.codex_axis["declared_deny_count"] >= 38
    assert ex.evidence.fusion["plan_digest_match"] is True


@pytest.mark.slow
def test_escape_matrix_still_passes_with_new_layers():
    """新增必需层后, 完整对抗矩阵不能出现证据缺口。"""
    caps = g.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip("本机无内核强制后端")
    from tuan_cli.core.escape_matrix import run_escape_matrix
    r = run_escape_matrix(timeout=90)
    assert r["passed"], json.dumps({"failed": r["failed"],
                                    "missing": r["missing_cases"]}, ensure_ascii=False)
    assert "plan_integrity" in r["kernel"]["confirmed"]
    assert "deny_syscalls_verified" in r["kernel"]["confirmed"]
