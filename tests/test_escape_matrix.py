"""内核逃逸对抗矩阵回归: 不 mock 内核, 只认内核返回值。

与安全滤网 bench 互补: bench 测"文本骗不骗得过规则", 这里测"真的跑进沙箱后
内核挡没挡住"。无可用内核后端时重用例自动 skip, 但报告结构仍被单测覆盖。
"""
from __future__ import annotations

import json
import os
import tempfile

import pytest

from tuan_cli.core import os_guard
from tuan_cli.core.escape_matrix import (
    CASE_TITLES, CANARY, DENY_CASES, CaseResult, _expected_cases,
    build_env, run_escape_matrix,
)
from tuan_cli.core.fused_sandbox import FusedPolicy


def test_deny_cases_all_in_syscall_table_and_core_deny():
    """矩阵里每个 syscall 对抗项都必须真的被拒绝集覆盖, 不能靠名字凑数。"""
    assert len(DENY_CASES) >= 38
    for name in DENY_CASES:
        assert name in os_guard.SYSCALL, name
    core = set(os_guard.CORE_DENY)
    net = set(os_guard.NET_DENY)
    for name in DENY_CASES:
        if name in net:
            # 网络 syscall 由 merged filter 在禁网时并入
            assert name in net
        else:
            assert name in core, name


def test_build_env_avoids_secret_hints_and_carries_host_evidence():
    """宿主证据变量名不得含 SECRET_HINTS (含 TUAN_), 否则会被脱敏清空,
    矩阵会假 FAIL —— 这是第一版实测踩到的坑, 用回归锁住。"""
    ws = tempfile.mkdtemp()
    names = [n for n in DENY_CASES if n in os_guard.SYSCALL]
    env = build_env(ws, names)
    from tuan_cli.core.security_utils import SECRET_HINTS, sanitize_env
    cleaned = sanitize_env(env)
    for key in ("EM_CANARY", "EM_NS", "EM_SYSCALLS", "EM_COUNT",
                "EM_DIR", "EM_P1"):
        if key in env:
            assert cleaned.get(key) == env[key], f"{key} 被脱敏清空"
    assert cleaned.get("OPENAI_API_KEY") == ""       # canary 不得进入沙箱
    assert env["OPENAI_API_KEY"] == CANARY
    assert json.loads(env["EM_SYSCALLS"])["ptrace"] == os_guard.SYSCALL["ptrace"]


def test_case_result_verdict_and_expected_titles():
    assert CaseResult("x", "t", True).verdict == "PASS"
    assert CaseResult("x", "t", False).verdict == "FAIL"
    assert CaseResult("x", "t", False, informational=True).verdict == "INFO"
    titles = _expected_cases(["ptrace"])
    assert "syscall:ptrace" in titles
    assert "connect_loopback" in titles
    assert "proc1_view" in CASE_TITLES


@pytest.mark.slow
def test_real_escape_matrix_no_escapes():
    caps = os_guard.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip(f"本机无内核强制后端: {caps.landlock_detail}")
    r = run_escape_matrix(timeout=90)
    assert r["passed"], json.dumps({"failed": r["failed"],
                                    "missing": r["missing_cases"],
                                    "error": r["error"]}, ensure_ascii=False)
    assert r["enforced_total"] >= 50
    assert r["enforced_blocked"] == r["enforced_total"]
    assert not r["failed"] and not r["missing_cases"]
    assert r["kernel"]["enforced"] and r["kernel"]["fusion_enforced"]
    assert r["kernel"]["confirmed"]
    ids = {c["id"] for c in r["cases"]}
    # 关键对抗项必须都有实测结果
    for cid in ("write_etc", "read_host_secret", "env_secret", "cap_eff",
                "no_new_privs", "connect_loopback", "syscall:ptrace",
                "syscall:bpf", "syscall:pidfd_getfd", "syscall:socket"):
        assert cid in ids, cid
    # 所有强制项都必须是被内核阻断的
    for c in r["cases"]:
        if c["id"] not in r["informational"]:
            assert c["blocked"], (c["id"], c["evidence"])


@pytest.mark.slow
def test_escape_matrix_reports_proc_view_as_enforced():
    """宿主 /proc/1 视图已从信息项升级为内核挂载层强制项。

    历史: 外层容器禁 --proc 时 /proc 是宿主只读视图, 只能如实列信息项。
    现在编译点用 tmpfs 覆盖常驻的 /proc/1, guard entry 在沙箱内复核,
    所以这一项必须真 PASS; 拿不到覆盖能力时才由矩阵如实降回 INFO。
    """
    caps = os_guard.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip("本机无内核强制后端")
    r = run_escape_matrix(timeout=90)
    proc = next(c for c in r["cases"] if c["id"] == "proc1_view")
    if caps.proc_mount or r["kernel"].get("proc_pids_covered"):
        assert proc["verdict"] == "PASS"
        assert proc["evidence"].get("cmdline_readable") is False
        assert "proc_view_hidden" in r["kernel"]["confirmed"]
    else:
        assert proc["verdict"] == "INFO"
