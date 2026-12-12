"""深度融入第四轮测试: 四个 Agent 应用的原生运行时委派层 (native_runtime.py)。

覆盖:
- codearts_kernel_*: CodeArts agentkernel (opencode fork) CLI 面 + headless 委派
- trae_*: Trae ai-agent / ctx-cli ContextFS 面 (CFS_TOKEN 门控)
- coze_browser_*: Coze 浏览器语义运行时 CLI 面
- zcode_cua_runtime_*: ZCode 原生 CUA 助手运行时探测
- 插件注册: builtin_tool_plugins() + 生产内核 build_kernel()

测试不依赖真实二进制存在: 用 TUAN_* 环境变量把路径指向临时目录/不存在路径,
验证探测、门控与委派链路的契约行为。
"""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

import pytest

WORKSPACE = Path(__file__).resolve().parent.parent
if str(WORKSPACE) not in sys.path:
    sys.path.insert(0, str(WORKSPACE))


class MockToolContext:
    def __init__(self):
        self.workspace = str(WORKSPACE / ".decompiler")
        self.session = None


@pytest.fixture
def ctx():
    return MockToolContext()


# ============================================================ 定位器契约

class TestLocators:
    def test_env_override_wins_when_exists(self, tmp_path, monkeypatch):
        import tuan_cli.tools.native_runtime as nr

        fake = tmp_path / "agentkernel.exe"
        fake.write_bytes(b"PK\x03\x04")
        monkeypatch.setenv("TUAN_CODEARTS_AGENTKERNEL", str(fake))
        assert nr._codearts_exe() == fake

    def test_env_override_missing_falls_to_default(self, tmp_path, monkeypatch):
        import tuan_cli.tools.native_runtime as nr

        monkeypatch.setenv("TUAN_CODEARTS_AGENTKERNEL", str(tmp_path / "nope.exe"))
        # 默认路径存在则回落, 否则 None
        exe = nr._codearts_exe()
        assert exe is None or exe.exists()

    def test_node_env_override(self, tmp_path, monkeypatch):
        import tuan_cli.tools.native_runtime as nr

        fake = tmp_path / "node.exe"
        fake.write_bytes(b"")
        monkeypatch.setenv("TUAN_NODE", str(fake))
        assert nr._node() == str(fake)

    def test_node_none_when_absent(self, monkeypatch):
        import tuan_cli.tools.native_runtime as nr

        monkeypatch.setenv("TUAN_NODE", "")
        monkeypatch.setattr(nr.shutil, "which", lambda name: None)
        assert nr._node() is None


# ============================================================ CodeArts 内核

class TestCodeArtsKernel:
    def test_cli_surface_catalog(self, ctx):
        import tuan_cli.tools.native_runtime as nr

        data = json.loads(nr.codearts_kernel_cli(ctx))
        assert data["binary"].endswith("exe (opencode fork)")
        assert any("run [message..]" in s for s in data["headless"])
        assert set(data["mcp"]) == {"add", "list", "auth [name]", "logout [name]", "debug <name>"}
        assert data["providers"] == ["list", "login [url]", "logout"]

    def test_status_unavailable(self, tmp_path, monkeypatch, ctx):
        import tuan_cli.tools.native_runtime as nr

        monkeypatch.setenv("TUAN_CODEARTS_AGENTKERNEL", str(tmp_path / "missing.exe"))
        assert "不可用" in nr.codearts_kernel_status(ctx)

    def test_run_requires_message(self, ctx):
        import tuan_cli.tools.native_runtime as nr

        out = nr.codearts_kernel_run(ctx, message="", command="")
        assert "请提供 message" in out

    def test_run_bad_binary(self, tmp_path, monkeypatch, ctx):
        import tuan_cli.tools.native_runtime as nr

        monkeypatch.setenv("TUAN_CODEARTS_AGENTKERNEL", str(tmp_path / "missing.exe"))
        assert "不可用" in nr.codearts_kernel_run(ctx, message="hi")

    def test_mcp_bad_action(self, tmp_path, monkeypatch, ctx):
        import tuan_cli.tools.native_runtime as nr

        exe = tmp_path / "fake.exe"
        exe.write_bytes(b"")
        monkeypatch.setenv("TUAN_CODEARTS_AGENTKERNEL", str(exe))
        out = nr.codearts_kernel_mcp(ctx, action="bogus")
        assert "不支持的 action" in out

    def test_agents_bad_action(self, tmp_path, monkeypatch, ctx):
        import tuan_cli.tools.native_runtime as nr

        exe = tmp_path / "fake.exe"
        exe.write_bytes(b"")
        monkeypatch.setenv("TUAN_CODEARTS_AGENTKERNEL", str(exe))
        out = nr.codearts_kernel_agents(ctx, action="bogus")
        assert "不支持的 action" in out

    def test_providers_bad_action(self, tmp_path, monkeypatch, ctx):
        import tuan_cli.tools.native_runtime as nr

        exe = tmp_path / "fake.exe"
        exe.write_bytes(b"")
        monkeypatch.setenv("TUAN_CODEARTS_AGENTKERNEL", str(exe))
        out = nr.codearts_kernel_providers(ctx, action="bogus")
        assert "不支持的 action" in out

    def test_delegation_reaches_subprocess(self, tmp_path, monkeypatch, ctx):
        """委派链路真实落到子进程: 在 _run_proc 边界捕获 argv, 断言透传 (跨平台)。"""
        import tuan_cli.tools.native_runtime as nr

        fake = tmp_path / "agentkernel.exe"
        fake.write_bytes(b"")  # 仅需存在; 真正的进程边界由 _run_proc 捕获
        monkeypatch.setenv("TUAN_CODEARTS_AGENTKERNEL", str(fake))
        captured: dict[str, list[str]] = {}

        def _fake_run_proc(args, timeout=60.0, env_extra=None):
            captured["args"] = list(args)
            return 0, "ARGS=" + " ".join(args[1:])

        monkeypatch.setattr(nr, "_run_proc", _fake_run_proc)
        out = nr.codearts_kernel_run(
            ctx, message="hello task", model="p/m", continue_session="true", fork="true",
            pure="true", timeout=30,
        )
        assert captured["args"][0] == str(fake)
        assert "ARGS=" in out
        assert "--model p/m" in out
        assert "--continue" in out
        assert "--fork" in out
        assert "--pure" in out
        assert "hello task" in out
        assert "--print-logs" in out

    def test_command_overrides_message(self, tmp_path, monkeypatch, ctx):
        import tuan_cli.tools.native_runtime as nr

        fake = tmp_path / "agentkernel.exe"
        fake.write_bytes(b"")
        monkeypatch.setenv("TUAN_CODEARTS_AGENTKERNEL", str(fake))

        def _fake_run_proc(args, timeout=60.0, env_extra=None):
            return 0, "ARGS=" + " ".join(args[1:])

        monkeypatch.setattr(nr, "_run_proc", _fake_run_proc)
        out = nr.codearts_kernel_run(ctx, message="ignored", command="subcmd", timeout=30)
        assert "--command subcmd" in out
        assert "ignored" not in out


# ============================================================ Trae ai-agent

class TestTrae:
    def test_runtime_catalog(self, ctx):
        import tuan_cli.tools.native_runtime as nr

        data = json.loads(nr.trae_runtime_catalog(ctx))
        assert "ContextFS CLI" in data["ctx_cli"]
        assert data["commands"][0].startswith("ls ")
        assert "CFS_TOKEN" in data["auth"]
        assert "socket 40005" in data["tool_host"]

    def test_status_unavailable(self, tmp_path, monkeypatch, ctx):
        import tuan_cli.tools.native_runtime as nr

        monkeypatch.setenv("TUAN_TRAE_AI_AGENT", str(tmp_path / "missing"))
        monkeypatch.setenv("TUAN_TRAE_CTX_CLI", str(tmp_path / "ctx-cli.exe"))
        out = json.loads(nr.trae_runtime_status(ctx))
        assert out["available"] is False
        assert out["ctx_cli_available"] is False

    def test_status_reports_binaries(self, ctx):
        """本机真实安装路径下, 四个原生 DLL 应全部存在。"""
        import tuan_cli.tools.native_runtime as nr

        if nr._trae_ai_agent_dir() is None:
            pytest.skip("Trae ai-agent 未安装")
        out = json.loads(nr.trae_runtime_status(ctx))
        assert out["available"] is True
        assert set(out["binaries"]) == {"ai_agent.dll", "harness.dll", "toolhost.dll", "sscronet.dll"}

    def test_ctxfs_requires_token(self, tmp_path, monkeypatch, ctx):
        import tuan_cli.tools.native_runtime as nr

        exe = tmp_path / "ctx-cli.exe"
        exe.write_bytes(b"")
        monkeypatch.setenv("TUAN_TRAE_CTX_CLI", str(exe))
        monkeypatch.delenv("CFS_TOKEN", raising=False)
        monkeypatch.delenv("TUAN_CFS_TOKEN", raising=False)
        assert "未授权" in nr.trae_ctxfs_exec(ctx, action="ls", path="x")

    def test_ctxfs_bad_action(self, tmp_path, monkeypatch, ctx):
        import tuan_cli.tools.native_runtime as nr

        exe = tmp_path / "ctx-cli.exe"
        exe.write_bytes(b"")
        monkeypatch.setenv("TUAN_TRAE_CTX_CLI", str(exe))
        monkeypatch.setenv("CFS_TOKEN", "t")
        assert "不支持的 action" in nr.trae_ctxfs_exec(ctx, action="bogus")

    def test_ctxfs_missing_binary(self, tmp_path, monkeypatch, ctx):
        import tuan_cli.tools.native_runtime as nr

        monkeypatch.setenv("TUAN_TRAE_CTX_CLI", str(tmp_path / "missing.exe"))
        assert "不可用" in nr.trae_ctxfs_exec(ctx, action="ls")

    def test_ctxfs_passes_token_env(self, tmp_path, monkeypatch, ctx):
        """Token 经环境变量传递, 不经 shell (防注入)。在 _run_proc 边界校验 env。"""
        import tuan_cli.tools.native_runtime as nr

        fake = tmp_path / "ctx-cli.exe"
        fake.write_bytes(b"")
        monkeypatch.setenv("TUAN_TRAE_CTX_CLI", str(fake))
        monkeypatch.delenv("CFS_TOKEN", raising=False)
        monkeypatch.setenv("TUAN_CFS_TOKEN", "secret-token-123")
        captured: dict[str, dict] = {}

        def _fake_run_proc(args, timeout=60.0, env_extra=None):
            captured["env_extra"] = dict(env_extra or {})
            token = (env_extra or {}).get("CFS_TOKEN")
            return 0, f"TOKEN_SET={bool(token)}\nARGS=" + " ".join(args[1:])

        monkeypatch.setattr(nr, "_run_proc", _fake_run_proc)
        out = nr.trae_ctxfs_exec(ctx, action="grep", path="d", pattern="p", timeout=30)
        assert captured["env_extra"].get("CFS_TOKEN") == "secret-token-123"
        assert "TOKEN_SET=True" in out
        assert "grep p d" in out
        assert "secret-token-123" not in out  # token 不入输出


# ============================================================ Coze 浏览器

class TestCozeBrowser:
    def test_runtime_catalog(self, ctx):
        import tuan_cli.tools.native_runtime as nr

        data = json.loads(nr.coze_browser_runtime_catalog(ctx))
        assert any(s.startswith("goto") for s in data["nav"])
        assert any("drag" in s for s in data["act"])
        assert "dialog" in data["wait"]
        assert "dev-session" in data["core"][3]

    def test_status_reports_missing_node(self, tmp_path, monkeypatch, ctx):
        import tuan_cli.tools.native_runtime as nr

        monkeypatch.setenv("TUAN_COZE_BROWSER_RUNTIME", str(tmp_path / "missing"))
        monkeypatch.setenv("TUAN_COZE_BROWSER_CLI", str(tmp_path / "cli.js"))
        monkeypatch.setattr(nr.shutil, "which", lambda name: None)
        monkeypatch.setenv("TUAN_NODE", "")
        out = json.loads(nr.coze_browser_runtime_status(ctx))
        assert out["available"] is False
        assert out["node"] is None

    def test_cli_requires_node(self, tmp_path, monkeypatch, ctx):
        import tuan_cli.tools.native_runtime as nr

        monkeypatch.setenv("TUAN_COZE_BROWSER_CLI", str(tmp_path / "cli.js"))
        monkeypatch.setattr(nr.shutil, "which", lambda name: None)
        monkeypatch.setenv("TUAN_NODE", "")
        assert "不可用" in nr.coze_browser_cli(ctx, command="status")

    def test_cli_delegates_argv(self, tmp_path, monkeypatch, ctx):
        import tuan_cli.tools.native_runtime as nr

        cli = tmp_path / "cli.js"
        cli.write_text("x")
        fake_node = tmp_path / "node.exe"
        fake_node.write_bytes(b"")
        monkeypatch.setenv("TUAN_COZE_BROWSER_CLI", str(cli))
        monkeypatch.setenv("TUAN_NODE", str(fake_node))

        def _fake_run_proc(args, timeout=60.0, env_extra=None):
            return 0, "ARGS=" + " ".join(args[1:])

        monkeypatch.setattr(nr, "_run_proc", _fake_run_proc)
        out = nr.coze_browser_cli(ctx, command="tab list", json_output=True, timeout=30)
        assert "ARGS=" in out
        assert "--json" in out
        assert "tab list" in out

    def test_cli_session_flag(self, tmp_path, monkeypatch, ctx):
        import tuan_cli.tools.native_runtime as nr

        cli = tmp_path / "cli.js"
        cli.write_text("x")
        fake_node = tmp_path / "node.exe"
        fake_node.write_bytes(b"")
        monkeypatch.setenv("TUAN_COZE_BROWSER_CLI", str(cli))
        monkeypatch.setenv("TUAN_NODE", str(fake_node))

        def _fake_run_proc(args, timeout=60.0, env_extra=None):
            return 0, "ARGS=" + " ".join(args[1:])

        monkeypatch.setattr(nr, "_run_proc", _fake_run_proc)
        out = nr.coze_browser_cli(ctx, command="status", session="/tmp/s.json", timeout=30)
        assert "--session /tmp/s.json" in out

    def test_doc_missing_binary(self, tmp_path, monkeypatch, ctx):
        import tuan_cli.tools.native_runtime as nr

        monkeypatch.setenv("TUAN_COZE_BROWSER_CLI", str(tmp_path / "missing.js"))
        assert "不可用" in nr.coze_browser_runtime_doc(ctx)


# ============================================================ ZCode CUA

class TestZCodeCua:
    def test_catalog(self, ctx):
        import tuan_cli.tools.native_runtime as nr

        data = json.loads(nr.zcode_cua_runtime_catalog(ctx))
        assert data["package"] == "@zcode/zcode-cua"
        assert data["version"] == "0.6.5"
        assert data["transport"] == "windows_named_pipe_broker"
        assert "click" in data["surface"]

    def test_status_missing(self, tmp_path, monkeypatch, ctx):
        import tuan_cli.tools.native_runtime as nr

        monkeypatch.setenv("TUAN_ZCODE_CUA_HELPER", str(tmp_path / "missing"))
        monkeypatch.setenv("TUAN_ZCODE_CUA_HELPER_JS", str(tmp_path / "missing.js"))
        out = json.loads(nr.zcode_cua_runtime_status(ctx))
        assert out["available"] is False
        assert out["addon_available"] is False

    def test_status_reads_manifest(self, tmp_path, monkeypatch, ctx):
        import tuan_cli.tools.native_runtime as nr

        d = tmp_path / "cua-helper"
        (d / "dist").mkdir(parents=True)
        (d / "build" / "Release").mkdir(parents=True)
        (d / "dist" / "windows-helper.js").write_text("x")
        (d / "build" / "Release" / "ax_native.node").write_bytes(b"")
        manifest = {
            "schemaVersion": 1, "packageName": "@zcode/zcode-cua",
            "packageVersion": "0.6.5", "platform": "win32", "arch": "x64",
            "entry": "dist/windows-helper.js", "addon": "build/Release/ax_native.node",
        }
        (d / "runtime-manifest.json").write_text(json.dumps(manifest))
        monkeypatch.setenv("TUAN_ZCODE_CUA_HELPER", str(d))
        monkeypatch.setenv("TUAN_ZCODE_CUA_HELPER_JS", str(d / "dist" / "windows-helper.js"))
        out = json.loads(nr.zcode_cua_runtime_status(ctx))
        assert out["available"] is True
        assert out["addon_available"] is True
        assert out["manifest"]["packageName"] == "@zcode/zcode-cua"


# ============================================================ 插件注册与内核

class TestPluginRegistration:
    def test_in_builtin_tool_plugins(self):
        from tuan_cli.tools import builtin_tool_plugins

        names = {getattr(p, "name", "") for p in builtin_tool_plugins()}
        assert "deep_integration.native_runtime" in names

    def test_plugin_registers_all_tools(self):
        from tuan_cli.core.kernel import Kernel
        from tuan_cli.tools import ToolRegistryPlugin
        from tuan_cli.tools.native_runtime import NativeRuntimePlugin

        k = Kernel()
        k.register(ToolRegistryPlugin())
        k.register(NativeRuntimePlugin())
        k.activate_all()
        reg = k.require("tool_registry")
        tools = {t.name for t in reg._tools.values()}
        expected = {
            "codearts_kernel_status", "codearts_kernel_run", "codearts_kernel_mcp",
            "codearts_kernel_agents", "codearts_kernel_providers", "codearts_kernel_cli",
            "trae_runtime_status", "trae_ctxfs_exec", "trae_runtime_catalog",
            "coze_browser_runtime_status", "coze_browser_cli", "coze_browser_runtime_doc",
            "coze_browser_runtime_catalog",
            "zcode_cua_runtime_status", "zcode_cua_runtime_catalog",
        }
        assert expected <= tools
        # 委派/写类工具必须标记 dangerous (触发确认流程)
        assert reg._tools["codearts_kernel_run"].dangerous is True
        assert reg._tools["trae_ctxfs_exec"].dangerous is True
        assert reg._tools["coze_browser_cli"].dangerous is True
        assert reg._tools["codearts_kernel_status"].dangerous is False

    def test_native_runtime_in_production_kernel(self):
        """生产内核 build_kernel() 必须真实接入反编译能力 (不只在测试目录注册)。"""
        from tuan_cli.app import build_kernel

        k = build_kernel()
        # Kernel.plugins 返回 dict[name, Plugin], 须遍历 .values() 取插件对象
        assert any(getattr(p, "name", "") == "deep_integration.native_runtime"
                   for p in k.plugins.values())
        reg = k.get("tool_registry")
        tools = {t.name for t in reg._tools.values()}
        assert "codearts_kernel_run" in tools
        assert "coze_browser_cli" in tools
        assert "trae_ctxfs_exec" in tools

    def test_output_cleaning_strips_ansi(self, tmp_path, monkeypatch, ctx):
        """进程输出里的 ANSI/控制字符须被 _clean 剥离 (在 _run_proc 边界注入, 跨平台)。"""
        import tuan_cli.tools.native_runtime as nr

        fake = tmp_path / "agentkernel.exe"
        fake.write_bytes(b"")
        monkeypatch.setenv("TUAN_CODEARTS_AGENTKERNEL", str(fake))

        def _fake_run_proc(args, timeout=60.0, env_extra=None):
            # 注入 ANSI 色码 + BEL 控制字符, 模拟真实子进程的终端转义输出
            return 0, "\x1b[31mred text\x1b[0m\x07cleaned\n"

        monkeypatch.setattr(nr, "_run_proc", _fake_run_proc)
        out = nr.codearts_kernel_status(ctx)
        assert "\\x1b" not in out
        assert "\x1b" not in out
        assert "\x07" not in out
        assert "red text" in out
        assert "cleaned" in out
