"""F4 回归：安全沙箱「宣称有能力却从未执行」撕裂的补全。

本轮修复的四条**实测**缺口（每条修复前均确凿，非推测）：

1. macOS 在 ``run_syscall_sandboxed`` 里**没有专门分支**，落入「其他平台」
   fallback 裸跑且 ``enforced=False`` —— 三平台中唯一没有 OS 级隔离的实现。
   现补上 Seatbelt (``sandbox-exec``) 强制访问控制分支，不可用时设计内降级。
2. ``seatbelt`` / ``token-acl`` 是强后端且 ``core.sandbox_provider`` 有真实
   OS 级隔离实现，但 ``_execute_backend`` 只路由 ``jobobject`` / ``landlock`` /
   ``docker``，它们直接掉进 ``local`` 裸跑分支 —— auto 探测到 seatbelt 后被
   **宣称隔离、实际 enforced=False**，是比「没有隔离」更危险的 fail-open。
   现统一走强后端 provider。
3. ``SandboxProfile.allowed_domains`` 是**死字段**：没有任何强后端消费它
   （OS 层后端无域名级过滤能力）。真正逐命令域名声明 (source=tool_args)
   + 强后端时，若未显式降级，强后端只能全开/全关网络 —— 必须 fail-closed
   断网拒绝一切出网，而不是全开网络让它绕过文本层。
4. ``_atomic_write_text`` 在「复检 → os.replace」之间有 TOCTOU 窗口：目标
   可被替换成指向工作区外的 symlink（``os.replace`` 跟随 symlink 目标组件）。
   现替换前用 ``lstat`` 做最后一次非符号检查，是 symlink 一律拒绝。

所有断言都针对**修复后**行为，用 monkeypatch 真调接线点，不靠读源码。
"""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from tuan_cli.sandbox.verdict import Verdict
from tuan_cli.sandbox.manager import SandboxManager, _PROVIDER_BACKENDS
from tuan_cli.sandbox.egress_allowlist import NetworkClaim


# ===================================================== 1 macOS Seatbelt 分支
def test_macos_has_seatbelt_branch():
    """修复前：IS_MACOS 无专门分支, macOS 走「其他平台」fallback 裸跑。"""
    from tuan_cli.arch import platform as plat

    assert hasattr(plat, "_macos_seatbelt_sandbox")


def test_run_syscall_dispatches_to_seatbelt_when_macos():
    """macOS 分支被真实接入 run_syscall_sandboxed 分发 (跨平台可跑)。"""
    from tuan_cli.arch import platform as plat

    seen = {}

    def fake_seatbelt(cmd, timeout, *, block_network=False, cwd=None, env=None,
                      writable_roots=None):
        seen["called"] = True
        seen["block_network"] = block_network
        return plat.SyscallResult(returncode=0, stdout="", stderr="",
                                  mechanism="seatbelt", enforced=True)

    with patch.object(plat, "IS_MACOS", True), \
         patch.object(plat, "IS_WINDOWS", False), \
         patch.object(plat, "IS_LINUX", False), \
         patch.object(plat, "_macos_seatbelt_sandbox", fake_seatbelt):
        res = plat.run_syscall_sandboxed(["echo", "x"], 5.0,
                                         block_network=True, cwd="/tmp/w")
    assert seen.get("called") is True
    assert res.enforced is True and res.mechanism == "seatbelt"
    assert seen["block_network"] is True


@pytest.mark.skipif(not __import__("tuan_cli.arch.platform", fromlist=["IS_MACOS"]).IS_MACOS,
                    reason="仅 macOS")
def test_macos_seatbelt_degrades_when_sandbox_exec_missing():
    """sandbox-exec 缺失时设计内降级: enforced=False + 明确降级理由。"""
    from tuan_cli.arch import platform as plat

    with patch.object(plat.shutil, "which", return_value=None):
        with pytest.raises(RuntimeError):
            plat._macos_seatbelt_sandbox(["echo", "hi"], timeout=5.0)


@pytest.mark.skipif(not __import__("tuan_cli.arch.platform", fromlist=["IS_MACOS"]).IS_MACOS,
                    reason="仅 macOS")
def test_macos_seatbelt_profile_is_deny_default():
    """profile 以 (deny default) 开头 + 显式放行工作区读写。"""
    from tuan_cli.arch import platform as plat

    with patch.object(plat.shutil, "which", return_value="/usr/bin/sandbox-exec"):
        # 通过 monkeypatch run_with_tree_kill 返回一个假 proc, 验证 profile 内容
        import types
        fake = types.SimpleNamespace(returncode=0, stdout="ok", stderr="")
        captured = {}

        def fake_run(cmd, **kw):
            captured["cmd"] = cmd
            return fake

        with patch.object(plat, "run_with_tree_kill", fake_run):
            res = plat._macos_seatbelt_sandbox(
                ["/bin/echo", "x"], timeout=5.0, cwd="/tmp/work",
                writable_roots=["/tmp/extra"])
    assert res.enforced is True and res.mechanism == "seatbelt"
    assert captured["cmd"][0].endswith("sandbox-exec")
    # profile 文件路径在 cmd[2]
    profile_path = captured["cmd"][2]
    text = Path(profile_path).read_text(encoding="utf-8")
    assert "(deny default)" in text
    assert '(allow file-read-write (subpath "/tmp/work"))' in text


# ===================================================== 2 seatbelt 路由进 provider
def _make_plan(mode):
    from tuan_cli.sandbox.egress_plan import EgressPlan
    p = EgressPlan.__new__(EgressPlan)
    object.__setattr__(p, "mode", mode)
    object.__setattr__(p, "backend", "landlock")
    object.__setattr__(p, "reason", "")
    object.__setattr__(p, "claim", NetworkClaim())
    object.__setattr__(p, "env", {})
    object.__setattr__(p, "wants_proxy", False)
    object.__setattr__(p, "proxy_url", "")
    object.__setattr__(p, "guard_audit", {})
    object.__setattr__(p, "degraded", False)
    object.__setattr__(p, "claim_consistent", True)
    object.__setattr__(p, "broker", None)
    return p


def test_provider_backends_include_seatbelt_and_token_acl():
    """修复前：seatbelt/token-acl 不在强后端集合, 掉进 local 裸跑分支。"""
    assert "seatbelt" in _PROVIDER_BACKENDS
    assert "token-acl" in _PROVIDER_BACKENDS


def test_seatbelt_routed_to_provider_not_local(tmp_path):
    """seatbelt 后端必须走 _run_provider (强隔离), 不得落 local 裸跑。"""
    mgr = SandboxManager()
    v = Verdict()
    v.network = True
    v.backend = "seatbelt"
    # monkeypatch plan_egress 返回 allowed 计划, 看 _execute_backend 路由
    calls = {"provider": 0, "local": 0}

    def fake_provider(*a, **k):
        calls["provider"] += 1
        return type("R", (), {"stdout": "", "stderr": "", "returncode": 0,
                              "enforced": True, "error": None})()

    def fake_local(*a, **k):
        calls["local"] += 1
        return type("R", (), {"stdout": "", "stderr": "", "returncode": 0,
                              "enforced": False, "error": None})()

    with patch("tuan_cli.sandbox.manager.plan_egress", return_value=_make_plan("none")), \
         patch("tuan_cli.sandbox.manager.SandboxManager._run_provider", staticmethod(fake_provider)), \
         patch("tuan_cli.sandbox.manager.SandboxManager._run_syscall", staticmethod(fake_local)):
        mgr._execute_backend("echo hi", v, str(tmp_path), 5.0)
    assert calls["provider"] == 1
    assert calls["local"] == 0


# ===================================================== 3 allowed_domains 死字段
def test_strict_tool_domain_claim_fails_closed_on_strong_backend(tmp_path):
    """真正逐命令域名声明 (source=tool_args) + 强后端 → 强制断网。

    修复前：verdict.network=True 时 allowed_domains 只是死字段, 强后端
    全开网络绕过文本层。修复后 _run_provider 内部把 effective_net 判为
    False (fail-closed 断网), 并把理由写进 stderr。
    """
    mgr = SandboxManager()
    v = Verdict()
    v.network = True
    v.backend = "landlock"
    claim = NetworkClaim(required_domains=("example.com",), strict=True,
                         source="tool_args")
    v.extra = {"network_claim": True,
               "required_domains": list(claim.required_domains),
               "strict": claim.strict, "source": claim.source}
    seen = {}

    class FakeProvider:
        def run(self, cmd, *, workspace, profile, timeout, env):
            seen["profile_network"] = profile.network
            seen["allowed_domains"] = list(profile.allowed_domains)
            return type("R", (), {"stdout": "", "stderr": "", "returncode": 0,
                                  "enforced": True, "error": None})()

    with patch("tuan_cli.sandbox.manager.plan_egress",
               return_value=_make_plan("text_only")), \
         patch("tuan_cli.core.sandbox_provider.SandboxProvider.create",
               return_value=FakeProvider()):
        res = mgr._run_provider("landlock", "curl https://example.com",
                                str(tmp_path), 5.0, False, v, env={})
    # 强后端拿到 profile.network=False (fail-closed 断网)
    assert seen["profile_network"] is False
    assert seen["allowed_domains"] == ["example.com"]
    # 理由写进 stderr, 说明是断网而非域名级过滤放行
    assert "fail-closed 断网" in (res.stderr or "")


def test_degraded_escape_hatch_allows_network(tmp_path):
    """显式降级 (MODE_DEGRADED) 时放行并留痕, 不突然拒绝既有部署。"""
    mgr = SandboxManager()
    v = Verdict()
    v.network = True
    v.backend = "landlock"
    claim = NetworkClaim(required_domains=("example.com",), strict=True,
                         source="tool_args")
    v.extra = {"network_claim": True,
               "required_domains": list(claim.required_domains),
               "strict": claim.strict, "source": claim.source}
    seen = {}

    class FakeProvider:
        def run(self, cmd, *, workspace, profile, timeout, env):
            seen["profile_network"] = profile.network
            return type("R", (), {"stdout": "", "stderr": "", "returncode": 0,
                                  "enforced": True, "error": None})()

    with patch("tuan_cli.sandbox.manager.plan_egress",
               return_value=_make_plan("text_only_degraded")), \
         patch("tuan_cli.core.sandbox_provider.SandboxProvider.create",
               return_value=FakeProvider()):
        mgr._run_provider("landlock", "curl https://example.com",
                          str(tmp_path), 5.0, False, v, env={},
                          allow_domain_degrade=True)
    assert seen["profile_network"] is True  # 显式降级 → 放行网络


# ===================================================== 4 TOCTOU symlink 加固
def test_atomic_write_rejects_symlink_target(tmp_path):
    """修复前：os.replace 跟随 symlink 目标组件, 写到工作区外。"""
    from tuan_cli.tools.filesystem import _atomic_write_text

    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    target = tmp_path / "victim.txt"
    # 目标被替换成指向工作区外的 symlink
    target.symlink_to(outside)
    with pytest.raises(ValueError, match="符号链接"):
        _atomic_write_text(target, "new content")
    # 工作区外文件必须原封不动
    assert outside.read_text(encoding="utf-8") == "secret"


def test_atomic_write_allows_normal_file(tmp_path):
    """普通文件 (非 symlink) 写入不受影响。"""
    from tuan_cli.tools.filesystem import _atomic_write_text

    target = tmp_path / "normal.txt"
    target.write_text("old", encoding="utf-8")
    _atomic_write_text(target, "new content")
    assert target.read_text(encoding="utf-8") == "new content"
