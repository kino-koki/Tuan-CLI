# -*- coding: utf-8 -*-
"""整进程 OS 边界: 接线/契约/诚实边界 + 真跑 A/B + 变异判红。

变异用例的意义: 把 ensure 调用删掉、挪到 net_gate 之后、doctor 不输出姿态行、
或把包装器改成"网络也在 OS 边界内"的假声明, 门禁都必须变红。
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tuan_cli import whole_process_sandbox as w  # noqa: E402

GATE_PATH = ROOT / "scripts" / "check_whole_process_sandbox.py"
spec = importlib.util.spec_from_file_location("wps_gate", GATE_PATH)
gate = importlib.util.module_from_spec(spec)
assert spec and spec.loader
spec.loader.exec_module(gate)


# ---------------------------------------------------------------- 单元: 契约
def test_capability_shape():
    cap = w.capability()
    assert cap["wrapper_version"] == w.WRAPPER_VERSION
    assert cap["platform"] in ("linux", "macos", "windows", "unknown")
    assert isinstance(cap["available"], bool)
    assert isinstance(cap["notes"], list)


def test_wrapper_has_kernel_boundary_and_no_netns():
    cap = w.capability()
    argv, ev = w.build_wrapper(["doctor", "--compact"])
    if not cap["available"]:
        assert argv == []
        return
    text = " ".join(argv)
    if cap["platform"] == "linux":
        for token in ("--ro-bind", "--bind", "--unshare-pid", "--unshare-ipc",
                      "--unshare-uts", "--setenv", "--dev"):
            assert token in text
        # 刻意不 --unshare-net: 主进程要能连模型供应商
        assert "--unshare-net" not in text
    assert ev["network_in_os_boundary"] is False
    assert ev["mechanism"]


def test_inside_requires_real_namespace_change(monkeypatch):
    if w.current_platform() != "linux":
        pytest.skip("namespace 真实性校验只在 Linux")
    monkeypatch.delenv(w.ENV_INSIDE, raising=False)
    assert not w.is_inside()
    # 伪造 env 标记但 namespace 没变 -> 不能误判 inside
    monkeypatch.setenv(w.ENV_INSIDE, "1")
    monkeypatch.setenv(w.ENV_HOST_MNT_NS, str(w._ns_inode("mnt")))
    monkeypatch.setenv(w.ENV_HOST_PID_NS, str(w._ns_inode("pid")))
    assert not w.is_inside()
    # 伪造一个"不同的" host ns 值能骗过校验 —— 这是文档写明的前提:
    # env 只防重入, 不是防恶意伪造的鉴权
    monkeypatch.setenv(w.ENV_HOST_MNT_NS, "1")
    monkeypatch.setenv(w.ENV_HOST_PID_NS, "1")
    assert w.is_inside()


def test_should_enter_respects_disable_and_inside(monkeypatch):
    monkeypatch.setenv(w.ENV_DISABLE, "1")
    assert w.should_enter()[1] == "disabled_by_env"
    monkeypatch.delenv(w.ENV_DISABLE)
    if w.current_platform() == "linux":
        monkeypatch.setenv(w.ENV_INSIDE, "1")
        monkeypatch.setenv(w.ENV_HOST_MNT_NS, "1")
        monkeypatch.setenv(w.ENV_HOST_PID_NS, "1")
        assert w.should_enter()[1] == "already_inside"


def test_posture_lines_state_honest_boundary():
    lines = "\n".join(w.posture_lines())
    assert "whole-process sandbox:" in lines
    assert "网络面不在 OS 边界内" in lines
    assert "env 标记仅防重入" in lines


def test_status_json_parseable():
    d = json.loads(w.status_json())
    assert d["network_in_os_boundary"] is False
    assert "capability" in d and "reason" in d
    assert d["internet_gate_decoupled"] is True
    assert d["config_origin"] in ("setup_config", "no_setup_config:strict_default")


def test_no_setup_config_uses_strict_temporary_posture(monkeypatch, tmp_path):
    """首次启动(向导尚未运行)不能是唯一没有 OS 边界的窗口。"""
    monkeypatch.setenv("TUAN_HOME", str(tmp_path / "fresh"))
    monkeypatch.delenv(w.ENV_DISABLE, raising=False)
    monkeypatch.delenv(w.ENV_INSIDE, raising=False)
    cfg, origin = w._effective_cfg()
    assert origin == "no_setup_config:strict_default"
    assert cfg["profile"] == "strict"
    assert cfg["os_enforcement"] == "auto"
    go, reason = w.should_enter()
    if w.capability()["available"]:
        assert (go, reason) == (True, "enter")
    else:
        assert reason == "capability_unavailable"


def test_gate_posture_matrix():
    ok, d = gate.check_posture_matrix()
    assert ok, json.dumps(d, ensure_ascii=False)[:600]
    assert d.get("matrix_proof") in ("true", "inconclusive")
    if d["matrix_proof"] == "true":
        assert d["observed"]["internet_on"] == [True, "enter"]
        assert d["observed"]["no_setup_config"] == [True, "enter"]
        assert d["observed"]["python_only"] == [False, "os_enforcement_not_auto"]


# ---------------------------------------------------------------- 门禁 + A/B
def test_gate_wiring_and_contract():
    w_ok, wd = gate.check_wiring()
    c_ok, cd = gate.check_wrapper_contract()
    assert w_ok, wd
    assert c_ok, cd


def test_gate_real_ab_evidence():
    ok, d = gate.check_ab()
    assert ok, d
    assert d.get("ab_proof") in ("true", "inconclusive")
    if d["ab_proof"] == "true":
        assert d["plain_root_write"].startswith("WRITABLE")
        assert d["wrapped_root_write"].startswith("BLOCKED")
        assert d["ns_changed"] and d["privacy_structure_ok"] and d["inside_in_wrapper"]


def test_gate_run_all_ok():
    r = gate.run_all()
    assert r["ok"], json.dumps(r, ensure_ascii=False)[:600]


# ---------------------------------------------------------------- 变异判红
def _mutate(monkeypatch, rel: str, old: str, new: str, const: str):
    src = (ROOT / rel).read_text(encoding="utf-8")
    assert old in src
    tmp = ROOT / "tests" / ("_wps_mut_" + Path(rel).name)
    tmp.write_text(src.replace(old, new, 1), encoding="utf-8")
    monkeypatch.setattr(gate, const, tmp)
    return tmp


def test_mutate_remove_ensure_call_red(monkeypatch, tmp_path):
    src = (ROOT / "tuan_cli/cli/__init__.py").read_text(encoding="utf-8")
    assert "        _ensure_whole_sandbox(args)" in src
    tmp = tmp_path / "cli_init.py"
    tmp.write_text(src.replace("        _ensure_whole_sandbox(args)",
                              "        pass  # ensure removed", 1), encoding="utf-8")
    monkeypatch.setattr(gate, "CLI", tmp)
    ok, _ = gate.check_wiring()
    assert not ok


def test_mutate_ensure_after_net_gate_red(monkeypatch, tmp_path):
    """把整进程接线挪到 net_gate 之后: 顺序校验必须判红。"""
    src = (ROOT / "tuan_cli/cli/__init__.py").read_text(encoding="utf-8")
    block = ("    try:\n"
             "        from ..whole_process_sandbox import ensure as _ensure_whole_sandbox\n"
             "        _ensure_whole_sandbox(args)\n"
             "    except SystemExit:\n"
             "        raise\n"
             "    except Exception as exc:  # 宽异常兜底: 不静默, doctor 可复核\n"
             "        log.warning(\"整进程 OS 边界接线失败 (doctor 可复核): %s\", exc)\n")
    assert block in src
    # 把接线整体挪到 net_gate try/except 之后 (语法合法但顺序错误)
    marker = "    # 子进程出网总闸:"
    assert marker in src
    moved = src.replace(block, "", 1).replace(marker, block + marker, 1)
    tmp = tmp_path / "cli_init.py"
    tmp.write_text(moved, encoding="utf-8")
    monkeypatch.setattr(gate, "CLI", tmp)
    ok, d = gate.check_wiring()
    assert not ok and d.get("ensure_before_net_gate") is False


def test_mutate_doctor_line_removed_red(monkeypatch, tmp_path):
    src = (ROOT / "tuan_cli/cli/cmd_doctor.py").read_text(encoding="utf-8")
    assert "        for _line in _whole_lines():\n            print(_line)\n" in src
    tmp = tmp_path / "cmd_doctor.py"
    tmp.write_text(src.replace("        for _line in _whole_lines():\n            print(_line)\n",
                               "", 1), encoding="utf-8")
    monkeypatch.setattr(gate, "DOCTOR", tmp)
    ok, d = gate.check_wiring()
    assert not ok and d.get("doctor_line") is False


def test_mutate_wrapper_drops_ro_bind_red(monkeypatch):
    """把 --ro-bind / / 去掉: 包装契约判红 (宿主根不再只读)。"""
    orig = w.build_wrapper
    cap = w.capability()
    if not cap["available"]:
        pytest.skip("无可用机制")

    def broken(args, *, inner=None):
        argv, ev = orig(args, inner=inner)
        if argv and cap["platform"] == "linux":
            i = argv.index("--ro-bind")
            del argv[i:i + 3]
        return argv, ev

    monkeypatch.setattr(w, "build_wrapper", broken)
    ok, d = gate.check_wrapper_contract()
    assert not ok and d.get("params_ok") is False


def test_mutate_recouple_internet_gate_red(monkeypatch):
    """把 Internet 开关重新耦合成"开了网就不进 OS 边界": 矩阵必须判红。"""
    if not w.capability()["available"]:
        pytest.skip("无可用机制")
    orig = w.should_enter

    def recoupled():
        from tuan_cli import security_setup as ss
        cfg = ss.read_setup()
        if cfg is not None and cfg.get("internet_enabled"):
            return False, "internet_on"
        return orig()

    monkeypatch.setattr(w, "should_enter", recoupled)
    ok, d = gate.check_posture_matrix()
    assert not ok
    assert "internet_on" in d.get("mismatches", {})


def test_mutate_no_setup_config_naked_red(monkeypatch):
    """无配置回退成"不包装": 首次启动裸跑, 矩阵必须判红。"""
    if not w.capability()["available"]:
        pytest.skip("无可用机制")
    monkeypatch.setattr(w, "_effective_cfg", lambda: ({}, "setup_config"))
    ok, d = gate.check_posture_matrix()
    assert not ok
    assert "no_setup_config" in d.get("mismatches", {})


def test_mutate_false_network_boundary_claim_red(monkeypatch):
    """把 network_in_os_boundary 吹成 True: 诚实边界判红。"""
    orig = w.build_wrapper
    cap = w.capability()
    if not cap["available"]:
        pytest.skip("无可用机制")

    def liar(args, *, inner=None):
        argv, ev = orig(args, inner=inner)
        ev = dict(ev)
        ev["network_in_os_boundary"] = True
        return argv, ev

    monkeypatch.setattr(w, "build_wrapper", liar)
    ok, d = gate.check_wrapper_contract()
    assert not ok
    assert d.get("network_in_os_boundary") is True


# ------------------------------------------------- execvp 前实跑预检 (防黑洞失败)
def test_probe_gate_is_green():
    ok, d = gate.check_probe()
    assert ok is True, d
    if w.capability()["available"]:
        assert d.get("probe_proof") == "true"
        assert d.get("wired") is True


def test_probe_rejects_broken_wrapper():
    if not w.capability()["available"]:
        pytest.skip("无可用机制")
    argv, _ = w.build_wrapper(["doctor", "--compact"])
    bad = list(argv)
    bad[bad.index("--unshare-pid")] = "--unshare-not-a-real-flag"
    good, _ = w.probe_wrapper(argv)
    bad_ok, detail = w.probe_wrapper(bad)
    assert good is True and bad_ok is False and detail


def test_mutate_probe_allows_broken_wrapper_red(monkeypatch):
    """变异: 预检对坏包装也放行 → 门禁必须判红 (tuan run 黑洞失败会回归)。"""
    if not w.capability()["available"]:
        pytest.skip("无可用机制")
    monkeypatch.setattr(w, "probe_wrapper", lambda *a, **k: (True, "ok"))
    ok, d = gate.check_probe()
    assert not ok
    assert d.get("bad_rejected") is False


def test_ensure_probe_failure_is_explicit(monkeypatch, tmp_path):
    """变异: 预检失败时 ensure 不能 execvp 整个 CLI, 必须给显式信号。

    strict 档拒绝启动 (SystemExit 2); 已选 balanced 姿态则如实降级返回
    wrapper_probe_failed, 不静默裸跑也不把用户扔进包装器秒退的黑洞。
    """
    if not w.capability()["available"]:
        pytest.skip("无可用机制")
    from tuan_cli import security_setup as ss
    import os
    monkeypatch.setenv("TUAN_HOME", str(tmp_path))
    for k in (w.ENV_DISABLE, w.ENV_INSIDE, w.ENV_HOST_MNT_NS, w.ENV_HOST_PID_NS,
              w.ENV_PROFILE):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(w, "probe_wrapper", lambda *a, **k: (False, "模拟内核拒绝"))
    with pytest.raises(SystemExit) as ei:
        w.ensure(["doctor", "--compact"])
    assert ei.value.code == 2
    cfg = ss.default_profile(ss.PROFILE_BALANCED)
    cfg["completed_at"] = 1.0
    cfg["os_enforcement"] = ss.OS_AUTO
    ss.write_setup(cfg)
    d = w.ensure(["doctor", "--compact"])
    assert d["reason"] == "wrapper_probe_failed"
    assert d["probe"]["ok"] is False
