"""可选 MicroVM 档位: 真实能力探测与 fail-closed 路由。

对标矩阵原把 MicroVM 列为"未对齐(实现)"。本轮补的是**能力探测档位**:
真实检查 /dev/kvm + 候选 VMM + 版本自检, 任一环拿不到证据即
available=False 并带可读 reason; 即使探测齐备也如实写明"启动自检未实现,
不宣称后端可用"。绝不因目录里有 /dev/kvm 就冒充已实现隔离。
"""
from __future__ import annotations

import sys

from tuan_cli.core import microvm_probe as mp
from tuan_cli.sandbox import backends


def test_probe_returns_structured_honest_result():
    p = mp.probe_microvm(run_healthcheck=False)
    assert p["backend"] == "microvm"
    assert p["platform"] == sys.platform
    for k in ("kvm_present", "kvm_rw", "vmm", "vmm_path", "vmm_version",
              "healthcheck", "reason", "available"):
        assert k in p, k
    # 拿不到完整证据时绝不宣称可用
    assert p["available"] is False
    assert p["reason"], "不可用必须带可读原因"
    if not sys.platform.startswith("linux"):
        assert "非 Linux" in p["reason"]
    elif not p["kvm_present"]:
        assert "/dev/kvm" in p["reason"]


def test_version_executable_is_not_claimed_as_microvm():
    p = mp.probe_microvm(run_healthcheck=True)
    # 版本可执行只证明二进制能跑; 当前实现明确 fail-closed
    assert p["available"] is False
    if p["vmm"]:
        assert "启动自检" in p["reason"] or "fail-closed" in p["reason"]


def test_detect_backends_exposes_microvm_slot_honestly():
    names = [b["name"] for b in backends.detect_backends()]
    assert "microvm" in names
    assert names.index("microvm") < names.index("bwrap-hardened"), \
        "MicroVM 档位在强度降序中应排在硬化后端之前"
    slot = next(b for b in backends.detect_backends() if b["name"] == "microvm")
    assert slot["available"] == mp.microvm_available()
    assert "kvm=" in str(slot["detail"])
    if not slot["available"]:
        assert "不可用" in str(slot["detail"])


def test_pick_backend_microvm_is_fail_closed():
    name, ok = backends.pick_backend("microvm")
    assert name == "microvm"
    assert ok == mp.microvm_available(), "不得把'探测过'当成'可用'"
    # auto 永不落到未通过自检的 microvm 上
    auto, auto_ok = backends.pick_backend("auto")
    assert auto_ok
    assert auto != "microvm" or mp.microvm_available()


def test_microvm_detail_is_descriptive():
    d = mp.microvm_detail()
    assert "kvm=" in d and d.strip()
