"""B2 回归: assess_command 对 egress_allowlist 评估异常 fail-closed 拒绝。

实证缺陷: assess_tool 对 evaluate_claim 包了 try/except (fail-closed 返回
拒绝), 但 assess_command 对应位置**裸调** evaluate_claim / _extract_domains
—— 若评估抛异常 (如未来 normalize_domain 对极长/特殊输入抛 UnicodeError),
assess_command 会异常穿透到 run_shell 隔离选路, 而不是收敛成 fail-closed
拒绝, 与 assess_tool 行为不一致。

本测试断言: 评估异常时 assess_command 返回 Action.DENY (fail-closed),
不抛异常, 且 last_allowlist 写入拒绝记录。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tuan_cli.sandbox.manager import SandboxManager, _extract_domains  # noqa: E402
from tuan_cli.sandbox.verdict import Action  # noqa: E402


class FakeCtx:
    def __init__(self):
        self.workspace = ""
        self.workspace_trust_level = "local"
        self.plan_mode = False
        self.yolo = False
        self.safety_severity = None
        self.kernel = None


def test_assess_command_evaluate_claim_exception_fails_closed(monkeypatch):
    import tuan_cli.sandbox.manager as M

    m = SandboxManager({"enabled": True})

    def boom_claim(*a, **k):
        raise RuntimeError("claim boom")
    monkeypatch.setattr(M, "evaluate_claim", boom_claim)

    v = m.assess_command("curl https://evil.example/x", FakeCtx())
    assert v.action == Action.DENY, "评估异常必须 fail-closed 为 DENY"
    assert "fail-closed" in (v.reason or "").lower() or "fail-closed" in (v.reason or "")
    assert m.last_allowlist["allowed"] is False


def test_assess_command_normal_path_unchanged():
    """正常路径行为不变 (回归守卫): 命令执行仍返回非 DENY。"""
    m = SandboxManager({"enabled": True})
    v = m.assess_command("echo hello", FakeCtx())
    # 正常 echo 不应被 egress 断言拒绝
    assert v.action != Action.DENY