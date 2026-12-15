"""L4 内核强制层回归: 能力探测真实性 / BPF 构造 / 自检报告核验 / 真实拦截。

与项目既有测试的区别: 这里不 mock 掉内核, 而是真的起一次 bubblewrap 沙箱,
在沙箱内尝试 ptrace / 写 /etc / socket, 用内核返回值证明防线生效。
内核能力不足的机器上, 重用例自动 skip, 但"如实标注不可用"仍被断言。
"""
from __future__ import annotations

import ctypes
import errno
import json
import os
import socket
import struct
import sys
import tempfile

import pytest

from tuan_cli.core import os_guard as g
from tuan_cli.core.sandbox_provider import SandboxProfile, SandboxProvider
from tuan_cli.core.sandbox_provider import HardenedBwrapSandbox
from tuan_cli.sandbox.backends import pick_backend
from tuan_cli.sandbox.filters import KernelGuardFilter
from tuan_cli.sandbox.verdict import Action, Verdict


# ================================================================ 能力探测
def test_capabilities_report_real_kernel_state():
    caps = g.probe_capabilities(force=True)
    assert caps.kernel and caps.arch
    assert caps.landlock_abi >= 0
    # 名字不冒充能力: 本机 ENOSYS 时必须如实写 0, 不能因为类名叫 landlock 就宣称可用
    if caps.landlock_abi == 0:
        assert not caps.landlock
        assert "Landlock" in caps.landlock_detail or "ENOSYS" in caps.landlock_detail
    if not sys.platform.startswith("linux"):
        assert not caps.available


def test_bwrap_add_seccomp_probe_is_not_help_text():
    """bwrap 0.6.1 --help 列了 --add-seccomp FD 但二进制拒绝它。

    只看帮助文本会把拿不到的能力当成可用, 进而让 auto 选中必然降级的后端。
    """
    caps = g.probe_capabilities(force=True)
    if not caps.bwrap:
        pytest.skip("本机无 bwrap")
    # 真实探针: 不可用就是 False, 不因帮助文本出现而变 True
    if caps.add_seccomp_fd:
        import subprocess
        f, fd = g.open_bpf_file([])
        try:
            r = subprocess.run([caps.bwrap, "--ro-bind", "/", "/", "--dev", "/dev",
                                "--unshare-all", "--die-with-parent",
                                "--add-seccomp", str(fd), "/bin/true"],
                               pass_fds=(fd,), capture_output=True, timeout=10)
            assert r.returncode == 0
        finally:
            f.close()


def test_hardening_summary_lists_all_layers():
    caps = g.probe_capabilities(force=True)
    s = g.hardening_summary(caps, network=False)
    layers = {l["layer"]: l for l in s["layers"]}
    assert set(layers) == {"L4-a namespace", "L4-b seccomp-bpf", "L4-c seccomp-bpf",
                           "L4-d landlock", "L4-e capabilities", "L4-f rlimits",
                           "L4-g mount"}
    assert all(l["kernel"] for l in layers.values())
    if not caps.landlock:
        assert layers["L4-d landlock"]["state"] == "unavailable"
    if not caps.add_seccomp_fd:
        assert layers["L4-c seccomp-bpf"]["state"] == "unavailable"


# ================================================================ BPF 构造
def test_build_bpf_structure_and_denylist():
    blocked = [101, 165, 321]
    prog = g.build_bpf(blocked)
    # 4 前导 + 1 JGE(x32 高位拒绝) + n 条 JEQ + ALLOW + DENY
    assert len(prog) == (4 + 1 + len(blocked) + 2) * 8
    ins = [struct.unpack_from("<HBBI", prog, i * 8) for i in range(len(prog) // 8)]
    assert ins[0][3] == g._OFF_ARCH
    assert ins[1][3] == g.AUDIT_ARCH_X86_64
    assert ins[2][3] == g.SECCOMP_RET_KILL_PROCESS   # 架构不符直接 KILL
    assert ins[3][3] == g._OFF_NR
    assert ins[4][0] == g._JGE_K and ins[4][3] == g.X32_SYSCALL_BIT
    assert ins[4][1] == len(blocked) + 1             # 跳到末尾的 DENY
    for idx, nr in enumerate(blocked):
        assert ins[5 + idx][3] == nr
        assert ins[5 + idx][1] == len(blocked) - idx  # 跳到末尾的 DENY
    assert ins[5 + len(blocked)][3] == g.SECCOMP_RET_ALLOW
    assert g.verify_bpf_layout(prog)["x32_jge"] == 1
    assert ins[6 + len(blocked)][3] == g.SECCOMP_RET_ERRNO | g.EPERM


def test_bpf_actually_denies_syscall_in_kernel():
    """不经过 bwrap 也能证明 BPF 语义: 直接 prctl(PR_SET_SECCOMP) 装入当前进程
    会污染测试进程, 因此改为验证 build_bpf 经 bwrap --seccomp FD 装入后拦截。"""
    caps = g.probe_capabilities(force=True)
    if not caps.seccomp_fd:
        pytest.skip("bwrap 不支持 --seccomp FD")
    f, fd = g.open_bpf_file([g.SYSCALL["ptrace"]])
    try:
        cmd = [caps.bwrap, "--ro-bind", "/", "/", "--dev", "/dev",
               "--tmpfs", "/tmp", "--unshare-all", "--die-with-parent",
               "--seccomp", str(fd), sys.executable, "-c",
               "import ctypes; l=ctypes.CDLL(None,use_errno=True); "
               "print(l.syscall(101,0,0,0,0), ctypes.get_errno())"]
        r = __import__("subprocess").run(cmd, pass_fds=(fd,), capture_output=True,
                                        text=True, timeout=20)
        assert r.returncode == 0, r.stderr
        out = r.stdout.strip().split()
        assert int(out[0]) == -1 and int(out[1]) == errno.EPERM
    finally:
        f.close()


# ================================================================ 报告核验
def _plan():
    caps = g.probe_capabilities(force=True)
    return g.make_plan(["/bin/true"], tempfile.gettempdir(),
                       network=False, caps=caps), caps


def test_verify_report_rejects_missing_and_forged():
    plan, caps = _plan()
    enforced, ev = g.verify_report(None, plan, caps)
    assert not enforced and ev["missing"] == plan.required_layers

    fake = {"guard_applied": True, "checks": {}}
    enforced, ev = g.verify_report(fake, plan, caps)
    assert not enforced and ev["missing"]

    # 全部层都声称 ok 但 guard_applied=False → 仍不得宣称生效
    fake2 = {"guard_applied": False,
             "checks": {n: {"ok": True} for n in plan.required_layers}}
    assert not g.verify_report(fake2, plan, caps)[0]

    good = {"guard_applied": True, "plan_digest": plan.plan_digest,
            "checks": {n: {"ok": True, "detail": "ok"} for n in plan.required_layers}}
    enforced, ev = g.verify_report(good, plan, caps)
    assert enforced and ev["confirmed"] == plan.required_layers
    assert ev["plan_digest_match"]

    bad = {"guard_applied": True, "plan_digest": plan.plan_digest,
           "checks": dict(good["checks"])}
    bad["checks"]["seccomp"] = {"ok": False, "detail": "ptrace allowed"}
    enforced, ev = g.verify_report(bad, plan, caps)
    assert not enforced and ev["failed"][0]["layer"] == "seccomp"

    # 报告来自另一份 plan: 即使所有 check 都 ok, 也不得宣称强制生效
    forged = dict(good)
    forged["plan_digest"] = "0" * 64
    enforced, ev = g.verify_report(forged, plan, caps)
    assert not enforced and not ev["plan_digest_match"]
    assert any(f["layer"] == "plan_integrity" for f in ev["failed"])


def test_plan_digest_is_stable_and_sensitive_to_tampering():
    """digest 覆盖双轴/拒绝集/argv, 任何篡改都会改变摘要。"""
    plan, _ = _plan()
    d = plan.to_dict()
    assert plan.plan_digest == g.compute_plan_digest(d)
    for field, value in (("fs_mode", "read-only"), ("network", True),
                         ("argv", ["/bin/false"]),
                         ("deny_syscalls", [])):
        tampered = dict(d)
        tampered[field] = value
        assert g.compute_plan_digest(tampered) != plan.plan_digest, field
    # 只改 digest 字段自身不影响规范化结果 (排除自身)
    same = dict(d); same["plan_digest"] = "0" * 64
    assert g.compute_plan_digest(same) == plan.plan_digest
    assert plan.deny_syscall_nrs.get("ptrace") == g.SYSCALL["ptrace"]


def test_parse_report_strips_marker():
    report = {"guard_applied": True, "checks": {}}
    stderr = "noise\n" + g.REPORT_PREFIX + json.dumps(report) + "\nmore noise\n"
    parsed, clean = g.parse_report(stderr)
    assert parsed == report
    assert g.REPORT_PREFIX not in clean
    assert "noise" in clean


# ================================================================ 滤网 / 路由
def test_kernel_filter_fail_closed_when_no_kernel_support(monkeypatch):
    fake = g.KernelCapabilities(platform="linux", kernel="fake", arch="x86_64",
                                bwrap="", seccomp_fd=False, landlock_abi=0)
    monkeypatch.setattr(g, "probe_capabilities", lambda *a, **k: fake)
    f = KernelGuardFilter(enforce=True)
    v = Verdict(Action.ISOLATE, isolate=True, network=False)
    out = f.check(None, v)
    assert out is not None and out.action == Action.DENY
    assert "内核强制层不可用" in out.reason
    # 不需要隔离的请求不受影响
    assert f.check(None, Verdict()) is None


def test_pick_backend_prefers_kernel_hardened(monkeypatch):
    import tuan_cli.sandbox.backends as b
    monkeypatch.setattr(b, "_PROBE_CACHE", {"bwrap-hardened": True})
    monkeypatch.setattr(b, "_DETECTED", None)
    assert pick_backend("auto")[0] == "bwrap-hardened"
    assert pick_backend("landlock") == ("landlock", True)  # 旧名映射到硬化后端


def test_explicit_backend_never_silently_downgrades(monkeypatch):
    import tuan_cli.sandbox.backends as b
    monkeypatch.setattr(b, "_PROBE_CACHE", {"bwrap-hardened": False})
    monkeypatch.setattr(b, "_DETECTED", None)
    monkeypatch.setattr(b, "_BACKENDS", [(n, lambda: False) for n, _ in b._BACKENDS])
    assert pick_backend("bwrap-hardened") == ("bwrap-hardened", False)
    assert pick_backend("auto") == ("local", True)  # 兜底如实叫 local


# ================================================================ 真实内核强制
def test_hardened_backend_real_enforcement():
    caps = g.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip(f"本机无内核强制后端: {caps.landlock_detail or caps.bwrap}")
    hc = HardenedBwrapSandbox().healthcheck()
    assert hc["available"], hc
    confirmed = hc["evidence"]["confirmed"]
    for layer in ("namespace", "seccomp", "capabilities", "no_new_privs",
                  "readonly_root", "rlimits", "network_denied"):
        assert layer in confirmed, (layer, hc["evidence"])

    ws = tempfile.mkdtemp(prefix="tuan-osguard-test-")
    probe = r'''
import os, socket, ctypes, json
res = {}
try:
    open("/etc/pwned", "w").write("x"); res["write_etc"] = "ALLOWED"
except OSError as e: res["write_etc"] = e.errno
try:
    socket.socket().close(); res["socket"] = "ALLOWED"
except OSError as e: res["socket"] = e.errno
l = ctypes.CDLL(None, use_errno=True)
for name, nr in [("ptrace",101),("bpf",321),("mount",165),("keyctl",250),
                 ("unshare",272),("seccomp",317)]:
    ctypes.set_errno(0); r = l.syscall(nr,0,0,0,0)
    res[name] = ctypes.get_errno() if r == -1 else "ALLOWED"
try:
    open(os.environ["TUAN_WORKSPACE"] + "/ok.txt", "w").write("written")
    res["workspace_write"] = "ALLOWED"
except OSError as e: res["workspace_write"] = e.errno
res["ns_user"] = os.readlink("/proc/self/ns/user")
print("PROBE:" + json.dumps(res))
'''
    r = SandboxProvider.create("bwrap-hardened").run(
        [sys.executable, "-c", probe], ws,
        profile=SandboxProfile(network=False), timeout=40)
    assert r.enforced, r.evidence
    line = next(l for l in r.stdout.splitlines() if l.startswith("PROBE:"))
    data = json.loads(line[len("PROBE:"):])
    assert data["write_etc"] == errno.EROFS          # 只读根
    assert data["socket"] in (errno.EPERM, errno.EACCES, errno.EAFNOSUPPORT)
    for name in ("ptrace", "bpf", "mount", "keyctl", "unshare", "seccomp"):
        assert data[name] in (errno.EPERM, errno.EACCES), (name, data[name])
    assert data["workspace_write"] == "ALLOWED"      # 白名单可写未被误伤
    assert data["ns_user"] != os.readlink("/proc/self/ns/user")  # 命名空间真的不同
    assert os.path.exists(os.path.join(ws, "ok.txt"))  # 工作区写入回落到真实工作区


def test_hardened_backend_reports_no_downgrade_on_failure():
    caps = g.probe_capabilities(force=True)
    if not caps.available:
        pytest.skip("本机无内核强制后端")
    ws = tempfile.mkdtemp(prefix="tuan-osguard-fail-")
    r = HardenedBwrapSandbox().run(["/bin/sh", "-c", "exit 7"], ws,
                                   profile=SandboxProfile(network=False), timeout=20)
    # 命令失败 ≠ 隔离失效, 但也不得把失败当成成功
    assert r.enforced is True
    assert r.ok is False and r.returncode == 7
