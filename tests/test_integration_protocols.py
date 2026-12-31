"""深度融入第四轮测试: 反编译目录/协议面模块 (Python 重写)。

覆盖 (全部为只读目录/协议面, 可离线校验):
- coze_browser_protocol.py: Coze 浏览器运行时 RPC v3.0.0 + aria + recorder
- coze_device_protocol.py: Coze DesktopCommandType + tree-sitter shell 语法绑定
- zcode_model_catalog.py: ZCode 模型能力描述符目录 (zcode-builtin.json)
- trae_sandbox.py: Trae 原生沙箱执行器 CLI 面
- trae_git_ai.py: git-ai 运行时 CLI + 控制套接字协议
- zcode_settings_sync.py: 跨 Agent 生态同步引擎路径表
- zcode_emulator_catalog.py: ZCode Android/iOS 模拟器 MCP 全工具面
- trae_integrations.py: integrations-extended 外部服务面
- trae_browser_bridge.py: 浏览器控制桥协议 (TCP+XOR+HMAC)
- trae_im_bridge.py: 飞书/微信 IM 机器人桥
- zcode_sites.py: Sites 静态站点托管 CLI/API
- zcode_cli_ext.py: ZCode CLI 非 run/serve 子命令面
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

WORKSPACE = Path(__file__).resolve().parent.parent
if str(WORKSPACE) not in sys.path:
    sys.path.insert(0, str(WORKSPACE))


class MockToolContext:
    def __init__(self, workspace=None):
        self.workspace = workspace or str(WORKSPACE / ".decompiler")
        self.session = None


@pytest.fixture
def ctx():
    return MockToolContext()


def _loads(out):
    return json.loads(out)


# ============================================================ coze_browser_protocol

class TestCozeBrowserProtocol:
    def test_catalog_shape(self, ctx):
        from tuan_cli.tools.coze_browser_protocol import coze_browser_protocol_catalog
        d = _loads(coze_browser_protocol_catalog(ctx))
        assert d["protocol_version"] == "3.0.0"
        assert len(d["rpc_methods"]) == 18
        assert "tabs.list" in d["rpc_methods"] and "browser.step" in d["rpc_methods"]
        assert len(d["cdp_whitelist"]) == 45
        assert len(d["error_codes"]) == 20
        assert d["handshake"] == ["browser-runtime-init", "browser-runtime-ready",
                                  "browser-runtime-error"]
        assert d["step_timeout_ms"] == 15000

    def test_aria_catalog(self, ctx):
        from tuan_cli.tools.coze_browser_protocol import coze_browser_aria_catalog
        d = _loads(coze_browser_aria_catalog(ctx))
        assert d["snapshot_modes"] == ["default", "ai", "codegen", "autoexpect"]
        assert "role" in d["aria_node_fields"]
        assert "iframeDepths" in d["aria_node_fields"]
        assert d["ref_token_format"] == "[ref=eN]"

    def test_recorder_catalog(self, ctx):
        from tuan_cli.tools.coze_browser_protocol import coze_browser_recorder_catalog
        d = _loads(coze_browser_recorder_catalog(ctx))
        assert "recording" in d["recorder_modes"]
        assert "ariaSnapshot" in d["action_wire_keys"]
        assert "click" in d["action_names"]

    def test_runtime_version(self, ctx):
        from tuan_cli.tools.coze_browser_protocol import coze_browser_runtime_version
        d = _loads(coze_browser_runtime_version(ctx))
        assert d["protocol_version"] == "3.0.0"
        assert isinstance(d["files"], dict)

    def test_plugin_registered(self):
        from tuan_cli.tools import builtin_tool_plugins
        names = {getattr(p, "name", "") for p in builtin_tool_plugins()}
        assert "deep_integration.coze_browser_protocol" in names


# ============================================================ coze_device_protocol

class TestCozeDeviceProtocol:
    def test_catalog(self, ctx):
        from tuan_cli.tools.coze_device_protocol import coze_device_protocol_catalog
        d = _loads(coze_device_protocol_catalog(ctx))
        assert d["desktop_command_types"] == {
            "Bash": 1, "ReadFile": 2, "WriteFile": 3, "EditFile": 4,
            "UploadFile": 5, "CuaTool": 6, "CuaBash": 7, "BuaBash": 8,
        }
        assert d["handler_dispatch"]["Bash"] == "handleBash"
        assert d["cua_error_codes"]["invalid_payload"] == 400
        assert "device:connect-agent" in d["connect_agent"]["channel"]

    def test_connect_agent_catalog(self, ctx):
        from tuan_cli.tools.coze_device_protocol import coze_connect_agent_catalog
        d = _loads(coze_connect_agent_catalog(ctx))
        assert d["package"] == "@coze/bridge"
        assert "npmjs" in d["registry_whitelist"]
        assert d["dist_tag"] == "latest"

    def test_tree_sitter_status(self, ctx):
        from tuan_cli.tools.coze_device_protocol import coze_tree_sitter_status
        d = _loads(coze_tree_sitter_status(ctx, verbose=False))
        assert isinstance(d["available"], bool)
        if not d["available"]:
            # Coze 资源目录缺失: 降级返回不含 grammars, 只断言不可用结构
            assert d.get("resources_dir") is None
            return
        assert set(d["grammars"]) == {"bash", "batch", "powershell"}

    def test_plugin_registered(self):
        from tuan_cli.tools import builtin_tool_plugins
        names = {getattr(p, "name", "") for p in builtin_tool_plugins()}
        assert "deep_integration.coze_device_protocol" in names


# ============================================================ zcode_model_catalog

class TestZCodeModelCatalog:
    def test_catalog(self, ctx, monkeypatch):
        import tuan_cli.tools.zcode_model_catalog as zc
        # 用 .decompiler 下可能存在的 zcode-builtin 副本不存在时, 走环境覆盖或标记不可用
        data = zc._load()
        if data is None:
            # 无源文件: 应返回不可用提示而非崩溃
            out = zc.zcode_model_catalog(ctx)
            assert "不可用" in out or "zcode-builtin" in out
            return
        out = _loads(zc.zcode_model_catalog(ctx))
        assert out["schemaVersion"] == 1
        assert out["revision"] >= 1
        assert out["sections"]["modelRules"] > 0

    def test_query_requires_arg(self, ctx):
        from tuan_cli.tools.zcode_model_catalog import zcode_model_query
        assert "至少提供" in zcode_model_query(ctx)

    def test_query_unknown_model(self, ctx):
        from tuan_cli.tools.zcode_model_catalog import zcode_model_query
        out = zcode_model_query(ctx, model_id="no-such-model-xyz")
        # 应返回 JSON 而非报错
        if out.startswith("["):
            return
        d = _loads(out)
        assert d["model_id"] == "no-such-model-xyz"

    def test_plugin_registered(self):
        from tuan_cli.tools import builtin_tool_plugins
        names = {getattr(p, "name", "") for p in builtin_tool_plugins()}
        assert "deep_integration.zcode_model_catalog" in names


# ============================================================ trae_sandbox

class TestTraeSandbox:
    def test_status_shape(self, ctx):
        from tuan_cli.tools.trae_sandbox import trae_sandbox_status
        d = _loads(trae_sandbox_status(ctx))
        assert "available" in d
        assert "sandbox_impl" in d

    def test_cli_catalog(self, ctx):
        from tuan_cli.tools.trae_sandbox import trae_sandbox_cli
        d = _loads(trae_sandbox_cli(ctx))
        assert "environment-check" in d["commands"]
        assert "exec" in d["commands"]
        assert d["sandbox_impl_values"] == ["ffi"]
        assert "aiep_ipc.dll" in d["native_modules"]

    def test_exec_requires_command(self, ctx):
        from tuan_cli.tools.trae_sandbox import trae_sandbox_exec
        out = trae_sandbox_exec(ctx, command_line="")
        assert "command_line" in out

    def test_plugin_registered(self):
        from tuan_cli.tools import builtin_tool_plugins
        names = {getattr(p, "name", "") for p in builtin_tool_plugins()}
        assert "deep_integration.trae_sandbox" in names


# ============================================================ trae_git_ai

class TestTraeGitAi:
    def test_status(self, ctx):
        from tuan_cli.tools.trae_git_ai import git_ai_status
        d = _loads(git_ai_status(ctx))
        assert "available" in d

    def test_cli_catalog(self, ctx):
        from tuan_cli.tools.trae_git_ai import git_ai_cli
        d = _loads(git_ai_cli(ctx))
        assert d["binary"] == "git-ai.exe"
        assert d["min_version"] == "1.5.2"
        assert len(d["runtime_targets"]) == 6
        assert d["checkpoint_sources"] == ["trae", "known_human", "ai_tab"]

    def test_control_socket_catalog(self, ctx):
        from tuan_cli.tools.trae_git_ai import git_ai_control_socket_catalog
        d = _loads(git_ai_control_socket_catalog(ctx))
        assert "ping" in d and "daemon.status" in d
        assert "contribution_reporting.snapshot" in d

    def test_checkpoint_bad_source(self, ctx):
        from tuan_cli.tools.trae_git_ai import git_ai_checkpoint
        out = git_ai_checkpoint(ctx, source="bogus", input_text="x")
        # 未安装二进制时先报不可用; 安装了二进制则校验 source 白名单
        assert "不支持的 source" in out or "不可用" in out

    def test_daemon_bad_action(self, ctx):
        from tuan_cli.tools.trae_git_ai import git_ai_daemon
        out = git_ai_daemon(ctx, action="bogus")
        assert "不支持的 action" in out or "不可用" in out

    def test_plugin_registered(self):
        from tuan_cli.tools import builtin_tool_plugins
        names = {getattr(p, "name", "") for p in builtin_tool_plugins()}
        assert "deep_integration.trae_git_ai" in names


# ============================================================ zcode_settings_sync

class TestZCodeSettingsSync:
    def test_catalog(self, ctx):
        from tuan_cli.tools.zcode_settings_sync import settings_sync_catalog
        d = _loads(settings_sync_catalog(ctx))
        assert d["agent_count"] == 16
        assert {"claudeCode", "codexCli", "traeCn", "qwenCode", "goose"} <= set(d["agents"])
        assert set(d["kinds"]) == {"skills", "commands", "plugins", "mcp"}
        assert d["mcp"]["claudeCode"]["format"] == "mcpServersJson"
        assert d["mcp"]["codexCli"]["format"] == "codexToml"
        assert "agents" in d["mcp"]

    def test_agent_requires_name(self, ctx):
        from tuan_cli.tools.zcode_settings_sync import settings_sync_agent
        assert "请提供 agent" in settings_sync_agent(ctx)

    def test_agent_unknown(self, ctx):
        from tuan_cli.tools.zcode_settings_sync import settings_sync_agent
        assert "未知生态" in settings_sync_agent(ctx, agent="bogus")

    def test_agent_trae(self, ctx):
        from tuan_cli.tools.zcode_settings_sync import settings_sync_agent
        d = _loads(settings_sync_agent(ctx, agent="trae"))
        assert d["agent"] == "trae"
        assert d["skills"] == [".trae", "skills"]

    def test_detect(self, ctx, tmp_path):
        from tuan_cli.tools.zcode_settings_sync import settings_sync_detect
        home = tmp_path / "home"
        home.mkdir()
        (home / ".claude" / "skills").mkdir(parents=True)
        d = _loads(settings_sync_detect(ctx, home_dir=str(home)))
        assert d["ecosystems_present"] >= 1
        assert d["skills_detect"]["claudeCode"]["exists"] is True

    def test_plugin_registered(self):
        from tuan_cli.tools import builtin_tool_plugins
        names = {getattr(p, "name", "") for p in builtin_tool_plugins()}
        assert "deep_integration.zcode_settings_sync" in names


# ============================================================ zcode_emulator_catalog

class TestZCodeEmulatorCatalog:
    def test_catalog(self, ctx):
        from tuan_cli.tools.zcode_emulator_catalog import zcode_emulator_catalog
        d = _loads(zcode_emulator_catalog(ctx))
        assert d["android"]["tool_count"] == 23
        assert d["ios"]["tool_count"] == 20
        assert "android_build_and_run" in d["android"]["tools"]
        assert "ios_ui_type_text" in d["ios"]["tools"]
        assert "sdk_path" in d["android"]["user_config"]

    def test_query_bad_platform(self, ctx):
        from tuan_cli.tools.zcode_emulator_catalog import zcode_emulator_query
        assert "仅支持" in zcode_emulator_query(ctx, platform="windows")

    def test_query_tool(self, ctx):
        from tuan_cli.tools.zcode_emulator_catalog import zcode_emulator_query
        d = _loads(zcode_emulator_query(ctx, tool="build_and_run"))
        assert d["tool_matches"]["android"] == ["android_build_and_run"]
        assert d["tool_matches"]["ios"] == ["ios_build_and_run"]

    def test_query_requires_arg(self, ctx):
        from tuan_cli.tools.zcode_emulator_catalog import zcode_emulator_query
        assert "请提供" in zcode_emulator_query(ctx)

    def test_plugin_registered(self):
        from tuan_cli.tools import builtin_tool_plugins
        names = {getattr(p, "name", "") for p in builtin_tool_plugins()}
        assert "deep_integration.zcode_emulator_catalog" in names


# ============================================================ trae_integrations

class TestTraeIntegrations:
    def test_catalog(self, ctx):
        from tuan_cli.tools.trae_integrations import trae_integrations_catalog
        d = _loads(trae_integrations_catalog(ctx))
        assert d["supabase"]["base_url"] == "https://api.supabase.com"
        assert "listProjects" in d["supabase"]["methods"]
        assert "icube.figma.transform" == d["figma_d2c"]["transform_command"]
        assert "lark-cli" == d["lark_cli"]["package"]

    def test_endpoints_unknown(self, ctx):
        from tuan_cli.tools.trae_integrations import trae_integrations_endpoints
        assert "未知服务" in trae_integrations_endpoints(ctx, service="bogus")

    def test_endpoints_supabase(self, ctx):
        from tuan_cli.tools.trae_integrations import trae_integrations_endpoints
        d = _loads(trae_integrations_endpoints(ctx, service="supabase"))
        assert "GET /v1/organizations" in d["confirmed_endpoints"]

    def test_plugin_registered(self):
        from tuan_cli.tools import builtin_tool_plugins
        names = {getattr(p, "name", "") for p in builtin_tool_plugins()}
        assert "deep_integration.trae_integrations" in names


# ============================================================ trae_browser_bridge

class TestTraeBrowserBridge:
    def test_status_shape(self, ctx):
        from tuan_cli.tools.trae_browser_bridge import trae_browser_bridge_status
        d = _loads(trae_browser_bridge_status(ctx))
        assert "available" in d
        assert "listen" in d

    def test_auth_catalog(self, ctx):
        from tuan_cli.tools.trae_browser_bridge import trae_browser_bridge_auth_catalog
        d = _loads(trae_browser_bridge_auth_catalog(ctx))
        assert d["version"] == "0.2.0"
        assert d["listen"] == "TCP 127.0.0.1:19234"
        assert d["auth"]["xor_mask_key"] == "browser-bridge-xor-mask-key"
        assert d["auth"]["fields"] == ["_auth.timestamp", "_auth.nonce", "_auth.signature"]
        assert "HMAC" in d["auth"]["signature"]

    def test_probe_unavailable_clean(self, ctx, monkeypatch):
        import tuan_cli.tools.trae_browser_bridge as bb
        monkeypatch.setattr(bb, "_bridge_exe", lambda: None)
        out = bb.trae_browser_bridge_probe(ctx)
        assert "不可用" in out

    def test_plugin_registered(self):
        from tuan_cli.tools import builtin_tool_plugins
        names = {getattr(p, "name", "") for p in builtin_tool_plugins()}
        assert "deep_integration.trae_browser_bridge" in names


# ============================================================ trae_im_bridge

class TestTraeImBridge:
    def test_catalog(self, ctx):
        from tuan_cli.tools.trae_im_bridge import trae_im_bridge_catalog
        d = _loads(trae_im_bridge_catalog(ctx))
        assert "icube.imBridge.feishu.login" in d["feishu"]["commands"]
        assert "icube.imBridge.wx.reply" in d["wx"]["commands"]
        assert d["wx"]["sdk"] == "openclaw-weixin (iLink)"
        assert "/echo" in d["wx"]["slash_commands"]
        assert "POST open-apis/im/v1/messages" in d["feishu"]["lark"]["im"]

    def test_endpoints_unknown(self, ctx):
        from tuan_cli.tools.trae_im_bridge import trae_im_bridge_endpoints
        assert "仅支持" in trae_im_bridge_endpoints(ctx, platform="slack")

    def test_endpoints_wx(self, ctx):
        from tuan_cli.tools.trae_im_bridge import trae_im_bridge_endpoints
        d = _loads(trae_im_bridge_endpoints(ctx, platform="wx"))
        assert "wx" in d and "feishu" not in d

    def test_plugin_registered(self):
        from tuan_cli.tools import builtin_tool_plugins
        names = {getattr(p, "name", "") for p in builtin_tool_plugins()}
        assert "deep_integration.trae_im_bridge" in names


# ============================================================ zcode_sites

class TestZCodeSites:
    def test_cli_catalog(self, ctx):
        from tuan_cli.tools.zcode_sites import zcode_sites_cli_catalog
        d = _loads(zcode_sites_cli_catalog(ctx))
        assert len(d["cli_subcommands"]) == 13
        assert "deploy" in d["cli_subcommands"] and "analytics" in d["cli_subcommands"]
        assert d["mcp_tools"] == ["rename_site", "set_site_badge", "delete_site"]

    def test_api_catalog(self, ctx):
        from tuan_cli.tools.zcode_sites import zcode_sites_api_catalog
        d = _loads(zcode_sites_api_catalog(ctx))
        assert d["sites"]["list_create"] == "GET|POST /api/v1/sites"
        assert "deployments" in d

    def test_status_shape(self, ctx):
        from tuan_cli.tools.zcode_sites import zcode_sites_status
        d = _loads(zcode_sites_status(ctx))
        assert "cli_script" in d and "mcp_server" in d
        assert "auth_configured" in d

    def test_plugin_registered(self):
        from tuan_cli.tools import builtin_tool_plugins
        names = {getattr(p, "name", "") for p in builtin_tool_plugins()}
        assert "deep_integration.zcode_sites" in names


# ============================================================ zcode_cli_ext

class TestZCodeCliExt:
    def test_catalog(self, ctx):
        from tuan_cli.tools.zcode_cli_ext import zcode_cli_catalog
        d = _loads(zcode_cli_catalog(ctx))
        assert "doctor" in d["subcommands"] and "plugins" in d["subcommands"]
        assert d["plugin_actions"] == ["list", "install", "uninstall", "enable",
                                       "disable", "update", "validate"]
        assert "--output-format" in d["global_options"]

    def test_subcommands_requires(self, ctx):
        from tuan_cli.tools.zcode_cli_ext import zcode_cli_subcommands
        d = _loads(zcode_cli_subcommands(ctx))
        assert "doctor" in d

    def test_subcommand_unknown(self, ctx):
        from tuan_cli.tools.zcode_cli_ext import zcode_cli_subcommands
        assert "未知子命令" in zcode_cli_subcommands(ctx, subcommand="bogus")

    def test_invoke_unknown_subcommand(self, ctx):
        from tuan_cli.tools.zcode_cli_ext import zcode_cli_invoke
        assert "未知子命令" in zcode_cli_invoke(ctx, subcommand="bogus")

    def test_plugin_registered(self):
        from tuan_cli.tools import builtin_tool_plugins
        names = {getattr(p, "name", "") for p in builtin_tool_plugins()}
        assert "deep_integration.zcode_cli_ext" in names


# ============================================================ 生产内核接线

class TestRound4KernelWiring:
    def test_all_round4_plugins_in_builtin(self):
        from tuan_cli.tools import builtin_tool_plugins
        names = {getattr(p, "name", "") for p in builtin_tool_plugins()}
        expected = {
            "deep_integration.coze_browser_protocol",
            "deep_integration.coze_device_protocol",
            "deep_integration.zcode_model_catalog",
            "deep_integration.trae_sandbox",
            "deep_integration.trae_git_ai",
            "deep_integration.zcode_settings_sync",
            "deep_integration.zcode_emulator_catalog",
            "deep_integration.trae_integrations",
            "deep_integration.trae_browser_bridge",
            "deep_integration.trae_im_bridge",
            "deep_integration.zcode_sites",
            "deep_integration.zcode_cli_ext",
        }
        assert expected <= names

    def test_in_production_kernel(self):
        from tuan_cli.app import build_kernel
        k = build_kernel()
        reg = k.get("tool_registry")
        tools = {t.name for t in reg._tools.values()}
        for name in [
            "coze_browser_protocol_catalog", "coze_device_protocol_catalog",
            "zcode_model_catalog", "trae_sandbox_cli", "git_ai_cli",
            "settings_sync_catalog", "zcode_emulator_catalog",
            "trae_integrations_catalog", "trae_browser_bridge_auth_catalog",
            "trae_im_bridge_catalog", "zcode_sites_api_catalog", "zcode_cli_catalog",
        ]:
            assert name in tools
