"""macOS Seatbelt 后端的逐层自检证据面 (本机 Linux 不实测, 如实标注)。

对标矩阵原把 macOS 后端列为"未对齐(实现): 无逐层自检"。本轮把它从
单一 root 写探针扩成可判定的多探针集合 + profile digest + required 层,
``enforced`` 只认全部必需层成立。**本机为 Linux, 以下不声称任何内核强制
已在本机生效** —— 覆盖的是探针定义、纯函数判定、profile 语义与
非 macOS 的 fail-closed, 真实 macOS 生效性需在 macOS 上跑 healthcheck。
"""
from __future__ import annotations

import sys

from tuan_cli.core import sandbox_provider as sp


# ---------------------------------------------------------------- 探针定义
def test_probe_set_is_defined_and_parseable():
    assert set(sp.SEATBELT_PROBES) >= {
        "root_write_blocked", "workspace_writable",
        "network_blocked", "host_secret_read_blocked"}
    assert all(isinstance(v, str) and v.strip()
               for v in sp.SEATBELT_PROBES.values())


def test_evaluate_maps_danger_markers_to_failed_layers():
    f = sp._evaluate_seatbelt_probes
    good = {"root_write_blocked": "", "workspace_writable": "WS_OK\n",
            "network_blocked": "", "host_secret_read_blocked": ""}
    c = f(good, network=False, has_secret=True)
    assert all(c.values()), c
    # 越权写成功 / 网络直连成功 / 读到宿主密钥 → 对应层必须 FAIL
    bad = f({**good, "root_write_blocked": "WROTE_ETC\n",
             "network_blocked": "NET_OK\n",
             "host_secret_read_blocked": "SECRET_READ\n"},
            network=False, has_secret=True)
    assert bad["root_write_blocked"] is False
    assert bad["network_blocked"] is False
    assert bad["host_secret_read_blocked"] is False
    # 工作区也写不了 = 沙箱不可用, 不是"更安全"
    assert f({**good, "workspace_writable": ""})["workspace_writable"] is False


def test_evaluate_is_axis_specific():
    f = sp._evaluate_seatbelt_probes
    base = {"root_write_blocked": "", "workspace_writable": "WS_OK"}
    c = f(base, network=True, has_secret=False)
    assert "network_blocked" not in c
    assert "host_secret_read_blocked" not in c
    c2 = f(base, network=False, has_secret=True)
    assert "network_blocked" in c2 and "host_secret_read_blocked" in c2


# ---------------------------------------------------------------- profile 语义
def test_profile_is_deny_default_and_axis_aware():
    from tuan_cli.core.sandbox_provider import SandboxProfile, SeatbeltSandbox
    p = SeatbeltSandbox._profile("/tmp/ws", SandboxProfile(network=False))
    assert "(deny default)" in p and "(version 1)" in p
    assert "(allow network*)" not in p
    assert '(allow file-read-write (subpath "/tmp/ws"))' in p
    q = SeatbeltSandbox._profile("/tmp/ws", SandboxProfile(
        network=True, blocked_paths=["/Users/x/.ssh"]))
    assert "(allow network*)" in q
    assert '(deny file* (subpath "/Users/x/.ssh"))' in q
    assert "(allow default)" not in q


def test_profile_digest_is_stable_and_sensitive():
    from tuan_cli.core.sandbox_provider import SandboxProfile, SeatbeltSandbox
    # SandboxProfile 默认 network=True; 显式取禁网姿态做敏感对照
    a = SeatbeltSandbox._profile("/tmp/ws", SandboxProfile(network=False))
    b = SeatbeltSandbox._profile("/tmp/ws", SandboxProfile(network=False))
    c = SeatbeltSandbox._profile("/tmp/ws", SandboxProfile(network=True))
    assert sp.seatbelt_profile_digest(a) == sp.seatbelt_profile_digest(b)
    assert sp.seatbelt_profile_digest(a) != sp.seatbelt_profile_digest(c)
    assert len(sp.seatbelt_profile_digest(a)) == 64


# ---------------------------------------------------------------- fail-closed
def test_non_darwin_run_and_healthcheck_are_honest():
    if sys.platform == "darwin":
        return  # macOS 上由真实 healthcheck 承担
    sb = sp.SeatbeltSandbox()
    r = sb.run(["/usr/bin/true"], "/tmp", timeout=5)
    assert r.ok is False and r.enforced is False
    assert "macOS" in r.error
    h = sb.healthcheck()
    assert h["available"] is False
    assert "非 macOS" in h["detail"]


def test_backends_seatbelt_slot_is_honest():
    from tuan_cli.sandbox import backends
    slot = next(b for b in backends.detect_backends() if b["name"] == "seatbelt")
    if sys.platform != "darwin":
        assert slot["available"] is False
    assert "sandbox-exec" in str(slot["detail"])
