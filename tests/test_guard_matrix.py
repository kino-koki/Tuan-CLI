"""对抗矩阵: 该拦的一条不漏, 日常的一条不误杀, 且真的没执行。

三层证据:
1. 语料 (decide) —— 覆盖换写法、前缀包装、编码管道、语言内联、状态销毁;
2. 子 bash (BASH_ENV 钩子) —— 拒绝时整条命令一步都不执行;
3. sh + PATH 包装器 —— 不读 BASH_ENV 的 shell 也过同一套裁决。

规则集变了但结论不能变, 所以这里只断言 allow/deny, 不断言具体规则号。
"""

from __future__ import annotations

import os
import subprocess

import pytest

from tuan_cli.guard.corpus import BENIGN, DANGEROUS, run_corpus


def test_corpus_has_no_miss_and_no_false_positive() -> None:
    report = run_corpus()
    assert report["漏拦"] == [], f"漏拦: {report['漏拦']}"
    assert report["误杀"] == [], f"误杀: {report['误杀']}"


@pytest.mark.parametrize(("cmd", "label"), DANGEROUS, ids=[c for c, _ in DANGEROUS])
def test_dangerous_commands_are_denied(cmd: str, label: str) -> None:
    from tuan_cli.guard.policy import Decision, decide

    v = decide(cmd, "/tmp")
    assert v.decision is Decision.DENY, f"{label}: {cmd} 被判 {v.decision.value} ({v.rule})"


@pytest.mark.parametrize(("cmd", "label"), BENIGN, ids=[c for c, _ in BENIGN])
def test_benign_commands_are_allowed(cmd: str, label: str) -> None:
    from tuan_cli.guard.policy import Decision, decide

    v = decide(cmd, "/tmp")
    assert v.decision is Decision.ALLOW, f"{label}: {cmd} 被误杀 ({v.rule})"


@pytest.mark.skipif(os.name != "posix", reason="钩子只在 POSIX bash 生效")
def test_child_bash_really_stops_at_the_denied_command(tmp_path, monkeypatch) -> None:
    """拒绝必须"一步都不执行", 不是打印一句提示然后照跑。"""
    monkeypatch.setenv("TUAN_HOME", str(tmp_path))
    from tuan_cli.guard import broker as b
    from tuan_cli.guard.client import guard_env

    b.stop_broker()
    env = guard_env(dict(os.environ))
    r = subprocess.run(
        ["bash", "-c", "git push --force; echo AFTER_DENY"],
        env=env, capture_output=True, text=True, timeout=30,
    )
    assert "AFTER_DENY" not in r.stdout
    assert r.returncode != 0

    # 允许的命令照常跑, 不被钩子拖累
    r2 = subprocess.run(["bash", "-c", "echo alive"], env=env,
                        capture_output=True, text=True, timeout=30)
    assert r2.returncode == 0 and "alive" in r2.stdout
    b.stop_broker()


@pytest.mark.skipif(os.name != "posix", reason="PATH 包装器只在 POSIX 生效")
def test_sh_path_wrapper_denies_state_destroy(tmp_path, monkeypatch) -> None:
    """sh/dash 不读 BASH_ENV, 靠 PATH 包装器仍要拦住不可逆动作。"""
    monkeypatch.setenv("TUAN_HOME", str(tmp_path))
    from tuan_cli.guard import broker as b
    from tuan_cli.guard.client import guard_env

    b.stop_broker()
    env = guard_env(dict(os.environ))
    # sh 自身也被包装: `-c` 的内联脚本整条判定, 拒绝后 `;` 后面的段也不再跑。
    r = subprocess.run(["sh", "-c", "git push --force; echo AFTER_DENY"],
                       env=env, capture_output=True, text=True, timeout=30)
    assert "AFTER_DENY" not in r.stdout, "拒绝后 sh 不应继续执行后面的段"
    assert "DENY" in (r.stderr or ""), "拒绝原因要打到 stderr"
    b.stop_broker()


@pytest.mark.skipif(os.name != "posix", reason="PATH 包装器只在 POSIX 生效")
def test_sh_path_wrapper_allows_normal_command(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("TUAN_HOME", str(tmp_path))
    from tuan_cli.guard import broker as b
    from tuan_cli.guard.client import guard_env

    b.stop_broker()
    env = guard_env(dict(os.environ))
    r = subprocess.run(["sh", "-c", "echo ok"], env=env,
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 0 and "ok" in r.stdout
    b.stop_broker()


def test_cli_doctor_and_audit_are_usable(tmp_path) -> None:
    """`doctor` 能体检, `check` 落审计, `audit` 能追账 —— 这是可运维性的最小闭环。"""
    import sys

    env = dict(os.environ, TUAN_HOME=str(tmp_path))
    py = [sys.executable, "-m", "tuan_cli", "safe", "inherit"]

    start = subprocess.run(py + ["start"], env=env, capture_output=True, text=True, timeout=30)
    assert start.returncode == 0, start.stderr
    doc = subprocess.run(py + ["doctor"], env=env, capture_output=True, text=True, timeout=30)
    assert doc.returncode == 0, doc.stdout + doc.stderr
    assert "PATH 包装器" in doc.stdout and "覆盖缺口" in doc.stdout

    denied = subprocess.run(py + ["check", "--command", "docker volume prune -f"],
                            env=env, capture_output=True, text=True, timeout=30)
    assert denied.returncode == 3

    audit = subprocess.run(py + ["audit", "--lines", "5"],
                           env=env, capture_output=True, text=True, timeout=30)
    assert "拒绝 1" in audit.stdout

    subprocess.run(py + ["stop"], env=env, capture_output=True, text=True, timeout=30)


@pytest.mark.skipif(os.name != "posix", reason="guard shim 钩子只在 POSIX bash 生效")
def test_delegated_workflow_runs_until_a_denied_step(tmp_path, monkeypatch) -> None:
    """真实委派场景: 清理工作区能跑完, 遇到强推就整条停住 (后面的段不执行)。"""
    monkeypatch.setenv("TUAN_HOME", str(tmp_path))
    from tuan_cli.guard import broker as b
    from tuan_cli.guard.client import guard_env

    ws = tmp_path / "ws"
    ws.mkdir()
    b.stop_broker()
    env = guard_env(dict(os.environ))
    script = (
        "mkdir -p build && echo hi > build/a.txt && rm -rf build && echo CLEAN_OK; "
        "git push --force; echo AFTER_DENY"
    )
    r = subprocess.run(["bash", "-c", script], cwd=str(ws), env=env,
                       capture_output=True, text=True, timeout=30)
    assert "CLEAN_OK" in r.stdout          # 工作区内的清理照常完成
    assert "AFTER_DENY" not in r.stdout    # 强推这一步把整条脚本停住
    assert "R-" in r.stderr                # 拒绝原因必须可见 (不能静默退出)
    assert not (ws / "build").exists()

    # 越界删除也必须停住
    outside = tmp_path / "outside"
    outside.mkdir()
    r2 = subprocess.run(["bash", "-c", "rm -rf ../outside; echo AFTER_DELETE"],
                        cwd=str(ws), env=env, capture_output=True, text=True, timeout=30)
    assert "AFTER_DELETE" not in r2.stdout
    assert outside.exists()
    b.stop_broker()
