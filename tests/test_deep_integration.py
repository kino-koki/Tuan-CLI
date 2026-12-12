"""深度融入测试: ZCode / Coze / CodeArts Agent 能力 (Python 重写)。

覆盖:
- documents.py: 文档生成工具 (DOCX/PPTX/XLSX/PDF)
- computer_use.py: 计算机使用工具 (CUA)
- node_repl.py: JS 执行工具
- invoke.py: 新增委派工具 (zcode_run / coze_run / codearts_agent_run)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

WORKSPACE = Path(__file__).resolve().parent.parent
if str(WORKSPACE) not in sys.path:
    sys.path.insert(0, str(WORKSPACE))


# ---------------------------------------------------------------- fixtures

class MockToolContext:
    def __init__(self):
        self.workspace = str(WORKSPACE / ".decompiler")
        self.session = None


@pytest.fixture
def ctx():
    return MockToolContext()


# ---------------------------------------------------------------- documents

class TestDocuments:
    def test_create_xlsx(self, ctx, tmp_path):
        from tuan_cli.tools.documents import create_xlsx

        out = tmp_path / "test.xlsx"
        result = create_xlsx(ctx, "测试表", '[["Name", "Age"], ["Alice", 30]]', str(out))
        assert "已创建" in result
        assert out.exists()
        assert out.stat().st_size > 0

    def test_read_xlsx(self, ctx, tmp_path):
        from tuan_cli.tools.documents import create_xlsx, read_xlsx

        out = tmp_path / "test.xlsx"
        create_xlsx(ctx, "测试表", '[["Name", "Age"], ["Alice", 30]]', str(out))
        result = read_xlsx(ctx, str(out))
        data = json.loads(result)
        assert data[0] == ["Name", "Age"]
        assert data[1] == ["Alice", "30"]

    def test_create_docx(self, ctx, tmp_path):
        from tuan_cli.tools.documents import create_docx

        out = tmp_path / "test.docx"
        result = create_docx(ctx, "标题", "## 章节\n这是正文\n- 项目1", str(out))
        assert "已创建" in result
        assert out.exists()

    def test_create_pptx(self, ctx, tmp_path):
        from tuan_cli.tools.documents import create_pptx

        out = tmp_path / "test.pptx"
        result = create_pptx(ctx, "演示", "第一页|内容1\n第二页|内容2", str(out))
        assert "已创建" in result
        assert out.exists()

    def test_create_pdf(self, ctx, tmp_path):
        from tuan_cli.tools.documents import create_pdf

        out = tmp_path / "test.pdf"
        result = create_pdf(ctx, "测试PDF", "## 章节\n这是PDF内容", str(out))
        assert "已创建" in result
        assert out.exists()

    def test_missing_dependency(self, ctx):
        from tuan_cli.tools.documents import create_xlsx

        with patch("tuan_cli.tools.documents._has", return_value=False):
            result = create_xlsx(ctx, "test", "data", "test.xlsx")
        assert "缺少依赖" in result


# ---------------------------------------------------------------- computer_use

class TestComputerUse:
    def test_get_screen_size(self):
        from tuan_cli.tools.computer_use import get_screen_size

        w, h = get_screen_size()
        assert w > 0
        assert h > 0

    def test_move_mouse(self):
        from tuan_cli.tools.computer_use import move_mouse

        result = move_mouse(100, 100)
        assert "鼠标" in result

    def test_get_clipboard_set(self):
        import pytest

        from tuan_cli.tools.computer_use import set_clipboard, get_clipboard

        result = set_clipboard("test-content")
        if "无法打开剪贴板" in result:
            pytest.skip("当前会话无可用剪贴板 (无交互桌面 / 被其他进程占用)")
        assert "已设置" in result
        content = get_clipboard()
        assert content == "test-content"


# ---------------------------------------------------------------- node_repl

class TestNodeRepl:
    def test_node_available(self):
        from tuan_cli.tools.node_repl import node_available

        assert node_available() is True

    def test_run_js_basic(self):
        from tuan_cli.tools.node_repl import run_js

        result = run_js("const x = 2 + 3; return x * 10;")
        assert result == "50"

    def test_run_js_async(self):
        from tuan_cli.tools.node_repl import run_js

        result = run_js("const fs = await import('node:fs'); return fs.existsSync('README.md');")
        assert result in ("True", "False")

    def test_run_js_error(self):
        from tuan_cli.tools.node_repl import run_js

        result = run_js("throw new Error('test');")
        assert "test" in result


# ---------------------------------------------------------------- invoke

class TestInvoke:
    def test_zcode_cmd(self):
        from tuan_cli.ecosystem.invoke import _zcode_full_cmd

        cmd = _zcode_full_cmd()
        if cmd is not None:
            assert "zcode.cjs" in cmd[1]
            assert "-p" in cmd

    def test_coze_cmd(self):
        from tuan_cli.ecosystem.invoke import _coze_full_cmd

        cmd = _coze_full_cmd()
        if cmd is not None:
            assert "Coze" in cmd[0]

    def test_codearts_cmd(self):
        from tuan_cli.ecosystem.invoke import _codearts_full_cmd

        cmd = _codearts_full_cmd()
        if cmd is not None:
            assert "codearts" in cmd[0].lower()


# ---------------------------------------------------------------- visualize

class TestVisualize:
    def test_create_chart(self, tmp_path):
        from tuan_cli.tools.visualize import create_chart

        out = tmp_path / "chart.png"
        result = create_chart("bar", '{"labels":["A","B"],"values":[10,20]}', str(out))
        assert "已生成" in result
        assert out.exists()
        assert out.stat().st_size > 0

    def test_describe(self):
        from tuan_cli.tools.visualize import describe_data

        result = describe_data('[1,2,3,4,5]')
        data = json.loads(result)
        assert data["count"] == 5
        assert data["mean"] == 3.0


# ---------------------------------------------------------------- design

class TestDesign:
    def test_create_html_page(self):
        from tuan_cli.tools.design import create_html_page

        html = create_html_page("测试", '[{"title":"关于","body":"内容"}]', "modern")
        assert "<html" in html
        assert "测试" in html

    def test_create_skeleton(self):
        from tuan_cli.tools.design import create_design_skeleton

        html = create_design_skeleton("dashboard", "管理后台")
        assert "<html" in html
        assert "仪表盘" in html


# ---------------------------------------------------------------- code_analysis

class TestCodeAnalysis:
    def test_detect_language(self):
        from tuan_cli.tools.code_analysis import detect_language

        assert detect_language("test.py") == "python"
        assert detect_language("test.ts") == "typescript"

    def test_analyze_python(self, tmp_path):
        from tuan_cli.tools.code_analysis import analyze_code

        f = tmp_path / "test.py"
        f.write_text("import os\n\nclass A:\n    def __init__(self):\n        pass\n\ndef foo():\n    return 1\n")
        result = analyze_code(str(f))
        data = json.loads(result)
        assert data["language"] == "python"
        assert "os" in data["imports"]
        assert any(f["name"] == "foo" for f in data["functions"])
        assert any(c["name"] == "A" for c in data["classes"])


# ---------------------------------------------------------------- skill_creator

class TestSkillCreator:
    def test_create_skill(self, tmp_path):
        from tuan_cli.tools.skill_creator import create_skill

        out = tmp_path / "my-skill"
        result = create_skill("my-skill", "测试技能", "## 使用方法\n- 步骤1", str(out))
        assert "已创建" in result
        assert (out / "my-skill" / "SKILL.md").exists()

    def test_scan_skills(self, tmp_path):
        from tuan_cli.tools.skill_creator import scan_skills

        skill_dir = tmp_path / "skills"
        skill_dir.mkdir()
        (skill_dir / "SKILL.md").write_text("---\nname: test-skill\n---\n")
        result = scan_skills(str(skill_dir))
        assert "test-skill" in result


# ---------------------------------------------------------------- file_sync

class TestFileSync:
    def test_compare(self, tmp_path):
        from tuan_cli.tools.file_sync import compare_directories

        a = tmp_path / "a"
        b = tmp_path / "b"
        a.mkdir(); b.mkdir()
        (a / "same.txt").write_text("same")
        (b / "same.txt").write_text("same")
        (a / "only_a.txt").write_text("a")
        (b / "only_b.txt").write_text("b")
        result = compare_directories(str(a), str(b))
        data = json.loads(result)
        assert len(data["only_in_a"]) == 1
        assert len(data["only_in_b"]) == 1


# ---------------------------------------------------------------- simulator

class TestSimulator:
    def test_device_status(self):
        from tuan_cli.tools.simulator import device_status

        result = device_status()
        data = json.loads(result)
        assert "android" in data
        assert "ios" in data


# ---------------------------------------------------------------- image_search

class TestImageSearch:
    def test_image_info(self, tmp_path):
        from tuan_cli.tools.image_search import image_info

        # 使用 PIL 创建测试图片
        from PIL import Image
        img_path = tmp_path / "test.png"
        Image.new("RGB", (100, 50), "blue").save(img_path)
        result = image_info(str(img_path))
        data = json.loads(result)
        assert data["format"] == "PNG"
        assert data["width"] == 100


# ---------------------------------------------------------------- coze_daemon

class TestCozeDaemon:
    """反编译 Coze coze-daemon 守护进程控制工具 (Python 重写)。"""

    def test_daemon_discovery(self):
        from tuan_cli.tools.coze_daemon import _daemon_exe
        # 默认路径 (随 Coze 1.1.46 安装) 应可定位; 若环境变更则返回 None 亦合法。
        exe = _daemon_exe()
        assert exe is None or exe.exists()

    def test_version_shape(self):
        from tuan_cli.tools.coze_daemon import coze_daemon_version, _daemon_exe
        result = coze_daemon_version(None)
        if _daemon_exe() is None:
            assert result.startswith("[不可用]")
        else:
            # 版本形如 v0.0.21 或带前缀的可读文本
            assert isinstance(result, str) and len(result) > 0

    def test_status_shape(self):
        from tuan_cli.tools.coze_daemon import coze_daemon_status, _daemon_exe
        result = coze_daemon_status(None)
        if _daemon_exe() is None:
            assert result.startswith("[不可用]")
        else:
            assert isinstance(result, str) and len(result) > 0

    def test_diagnostics_json(self):
        from tuan_cli.tools.coze_daemon import coze_daemon_diagnostics, _daemon_exe
        result = coze_daemon_diagnostics(None, verbose=True)
        if _daemon_exe() is None:
            assert result.startswith("[不可用]")
        else:
            data = json.loads(result)
            assert "version" in data
            assert "status" in data
            assert "sandbox" in data

    def test_plugin_registered(self):
        from tuan_cli.tools import builtin_tool_plugins
        names = [type(p).__name__ for p in builtin_tool_plugins()]
        assert "CozeDaemonPlugin" in names

    def test_start_shape(self):
        from tuan_cli.tools.coze_daemon import coze_daemon_start, _daemon_exe
        result = coze_daemon_start(None)
        if _daemon_exe() is None:
            assert result.startswith("[不可用]")
        else:
            # 分离启动应返回 {started, pid} 或清晰错误。
            assert result.startswith("[错误]") or ("started" in result and "pid" in result)


# ---------------------------------------------------------------- coze_mcp_config

class TestCozeMcpConfig:
    """反编译 Coze MCP Server 配置适配工具 (Python 重写)。"""

    COZE_CFG = json.dumps({
        "mcpServers": {
            "fs": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "."], "env": {"A": "1"}},
            "fetch": {"command": "uvx", "args": ["mcp-server-fetch"]},
        }
    })

    def test_import_to_tuan(self):
        from tuan_cli.tools.coze_mcp_config import coze_mcp_import
        result = coze_mcp_import(None, self.COZE_CFG)
        servers = json.loads(result)
        assert isinstance(servers, list) and len(servers) == 2
        assert servers[0]["name"] == "fs"
        assert servers[0]["command"] == "npx"
        assert servers[0]["env"] == {"A": "1"}
        assert servers[1]["name"] == "fetch"

    def test_export_to_coze(self):
        from tuan_cli.tools.coze_mcp_config import coze_mcp_export
        tuan = json.dumps([
            {"name": "fs", "command": "npx", "args": ["-y", "x"], "env": {"A": "1"}},
        ])
        result = coze_mcp_export(None, tuan)
        data = json.loads(result)
        assert "mcpServers" in data
        assert "fs" in data["mcpServers"]
        assert data["mcpServers"]["fs"]["command"] == "npx"

    def test_roundtrip(self):
        from tuan_cli.tools.coze_mcp_config import coze_mcp_import, coze_mcp_export
        imported = coze_mcp_import(None, self.COZE_CFG)
        exported = coze_mcp_export(None, imported)
        data = json.loads(exported)
        assert set(data["mcpServers"].keys()) == {"fs", "fetch"}

    def test_validate_ok_and_bad(self):
        from tuan_cli.tools.coze_mcp_config import coze_mcp_validate
        ok = json.loads(coze_mcp_validate(None, self.COZE_CFG))
        assert ok["valid"] is True and ok["count"] == 2
        bad = json.loads(coze_mcp_validate(None, '{"mcpServers": {"x": {"args": []}}}'))
        assert bad["valid"] is False

    def test_plugin_registered(self):
        from tuan_cli.tools import builtin_tool_plugins
        names = [type(p).__name__ for p in builtin_tool_plugins()]
        assert "CozeMcpConfigPlugin" in names


# ---------------------------------------------------------------- zcode_cua

class TestZCodeCuaHelper:
    """反编译 ZCode 原生 Windows CUA 助手检测工具 (Python 重写)。"""

    def test_status_shape(self):
        from tuan_cli.tools.zcode_cua import zcode_cua_status
        result = zcode_cua_status(None)
        data = json.loads(result)
        assert "available" in data
        assert "root" in data or "reason" in data

    def test_available_returns_bool(self):
        from tuan_cli.tools.zcode_cua import zcode_cua_available
        data = json.loads(zcode_cua_available(None))
        assert isinstance(data["available"], bool)

    def test_plugin_registered(self):
        from tuan_cli.tools import builtin_tool_plugins
        names = [type(p).__name__ for p in builtin_tool_plugins()]
        assert "ZCodeCuaHelperPlugin" in names


# ---------------------------------------------------------------- zcode_plugins

class TestZCodePlugins:
    """反编译 ZCode 内置插件注册表工具 (Python 重写)。"""

    def test_list(self):
        from tuan_cli.tools.zcode_plugins import zcode_plugin_list, _packages_root
        result = json.loads(zcode_plugin_list(None))
        if _packages_root() is None:
            assert result.get("available") is False
        else:
            assert result["available"] is True
            assert result["count"] >= 18
            names = [p["name"] for p in result["plugins"]]
            for expected in ("browser-use", "documents", "computer-use", "design"):
                assert expected in names

    def test_info(self):
        from tuan_cli.tools.zcode_plugins import zcode_plugin_info, _packages_root
        if _packages_root() is None:
            assert zcode_plugin_info(None, "browser-use").startswith("[不可用]")
        else:
            result = json.loads(zcode_plugin_info(None, "browser-use"))
            assert result["found"] is True
            assert result["name"] == "browser-use"
            assert "version" in result

    def test_info_missing(self):
        from tuan_cli.tools.zcode_plugins import zcode_plugin_info, _packages_root
        if _packages_root() is not None:
            result = json.loads(zcode_plugin_info(None, "no-such-plugin"))
            assert result["found"] is False

    def test_plugin_registered(self):
        from tuan_cli.tools import builtin_tool_plugins
        names = [type(p).__name__ for p in builtin_tool_plugins()]
        assert "ZCodePluginsPlugin" in names


# ---------------------------------------------------------------- coze_capability

class TestCozeCapability:
    """反编译 Coze 能力目录工具 (Python 重写)。"""

    def test_catalog(self):
        from tuan_cli.tools.coze_capability import coze_capability_catalog
        data = json.loads(coze_capability_catalog(None))
        assert data["ipc_total"] >= 70
        assert "runtime" in data["ipc_groups"]
        assert "auth" in data["ipc_groups"]
        assert "renderer_features" in data

    def test_group(self):
        from tuan_cli.tools.coze_capability import coze_capability_group
        data = json.loads(coze_capability_group(None, "runtime"))
        assert data["group"] == "runtime"
        assert "runtime:getStatus" in data["channels"]
        data2 = json.loads(coze_capability_group(None, "mcp_config"))
        assert data2["group"] == "mcp_config"
        assert "feature" in data2

    def test_plugin_registered(self):
        from tuan_cli.tools import builtin_tool_plugins
        names = [type(p).__name__ for p in builtin_tool_plugins()]
        assert "CozeCapabilityPlugin" in names


# ---------------------------------------------------------------- codearts_api

class TestCodeArtsApi:
    """反编译 CodeArts Agent 云端 API 工具 (Python 重写)。"""

    def test_capability(self):
        from tuan_cli.tools.codearts_api import codearts_agent_capability
        data = json.loads(codearts_agent_capability(None))
        assert data["endpoint_total"] >= 40
        assert "chat" in data["groups"]
        assert "/v1/chat/chat" in data["groups"]["chat"]
        assert "/v1/code_file_review" in data["groups"]["code"]

    def test_unconfigured_message(self):
        from tuan_cli.tools.codearts_api import codearts_agent_chat, codearts_agent_list_tools
        # 未配置环境时应返回清晰提示而非崩溃。
        result = codearts_agent_chat(None, "hello")
        assert "[未配置]" in result or "[错误]" in result
        result2 = codearts_agent_list_tools(None, "all")
        assert "[未配置]" in result2 or "[错误]" in result2

    def test_client_configured_property(self):
        from tuan_cli.integrations.codearts_api import CodeArtsClient
        c = CodeArtsClient(base_url="https://x", token="t")
        assert c.configured is True
        c2 = CodeArtsClient()
        assert c2.configured is False

    def test_plugin_registered(self):
        from tuan_cli.tools import builtin_tool_plugins
        names = [type(p).__name__ for p in builtin_tool_plugins()]
        assert "CodeArtsApiPlugin" in names


# ---------------------------------------------------------------- coze_sandbox

class TestCozeSandbox:
    """反编译 Coze sandbox-exec 沙箱策略引擎 (Python 重写)。"""

    POLICY = json.dumps({
        "filesystem": {"mode": "workspaceWrite",
                       "writableRoots": [{"path": "C:/proj", "readOnlySubpaths": [".git"]}]},
        "network": {"mode": "restricted", "allowedHosts": ["api.coze.cn"]},
    })

    def test_validate_ok(self):
        from tuan_cli.tools.coze_sandbox import validate_sandbox_policy
        ok, errs = validate_sandbox_policy(json.loads(self.POLICY))
        assert ok and not errs

    def test_validate_bad_mode(self):
        from tuan_cli.tools.coze_sandbox import validate_sandbox_policy
        ok, errs = validate_sandbox_policy({"filesystem": {"mode": "bogus"},
                                            "network": {"mode": "open"}})
        assert not ok
        assert any("mode" in e for e in errs)

    def test_deny_overlap(self):
        from tuan_cli.tools.coze_sandbox import check_hardcoded_deny_overlap
        assert check_hardcoded_deny_overlap([{"path": "C:/proj"}], "C:/Users/u", "C:/work") == []
        hits = check_hardcoded_deny_overlap([{"path": "C:/work"}], "C:/Users/u", "C:/work")
        assert ".kube/config" in hits

    def test_path_against_deny(self):
        from tuan_cli.tools.coze_sandbox import check_path_against_deny
        hits = check_path_against_deny(["C:/work/.ssh/id_rsa", "C:/other"], "C:/Users/u", "C:/work")
        assert ".ssh" in hits

    def test_classify_block_denied_exec(self):
        from tuan_cli.tools.coze_sandbox import classify_user_command
        r = classify_user_command({"argv": ["C:/proj/run.bat"], "cwd": "C:/proj"},
                                  {"process": {"deniedExecutables": ["run.bat"]}},
                                  "C:/Users/u", "C:/proj")
        assert r["verdict"] == "block"
        assert any("deny" in x for x in r["reasons"])

    def test_classify_allow(self):
        from tuan_cli.tools.coze_sandbox import classify_user_command
        r = classify_user_command({"argv": ["C:/tools/echo.exe"], "cwd": "C:/proj"},
                                  {"process": {"allowExec": True}},
                                  "C:/Users/u", "C:/proj")
        assert r["verdict"] == "allow"
        assert r["cwd_writable"] is False

    def test_tool_validate(self):
        from tuan_cli.tools.coze_sandbox import coze_sandbox_policy_validate
        ok = json.loads(coze_sandbox_policy_validate(None, self.POLICY))
        assert ok["valid"] is True and ok["errors"] == []
        bad = json.loads(coze_sandbox_policy_validate(None, "{}"))
        assert bad["valid"] is False

    def test_catalog(self):
        from tuan_cli.tools.coze_sandbox import coze_sandbox_policy_catalog
        cat = json.loads(coze_sandbox_policy_catalog(None))
        assert len(cat["sandbox_types"]) == 5
        assert "windowsRestrictedToken" in cat["sandbox_types"]
        assert ".git" in cat["hardcoded_deny_paths"]

    def test_plugin_registered(self):
        from tuan_cli.tools import builtin_tool_plugins
        names = [type(p).__name__ for p in builtin_tool_plugins()]
        assert "CozeSandboxPlugin" in names


# ---------------------------------------------------------------- coze_browser

class TestCozeBrowser:
    """反编译 Coze 浏览器语义引擎协议 (Python 重写)。"""

    def test_observe(self):
        from tuan_cli.tools.coze_browser import build_observe, is_step_request
        req = build_observe("semantic")
        assert is_step_request(req)
        assert req["observation"] == "semantic"

    def test_semantic_act(self):
        from tuan_cli.tools.coze_browser import build_act_semantic, is_step_action
        req = build_act_semantic("click", "ref-1")
        assert is_step_action(req["action"])
        assert req["action"]["engine"] == "semantic"

    def test_visual_act(self):
        from tuan_cli.tools.coze_browser import build_act_visual, is_step_action
        req = build_act_visual("click", (10, 20))
        assert is_step_action(req["action"])
        assert req["action"]["point"] == {"x": 10, "y": 20}

    def test_invalid_observe(self):
        from tuan_cli.tools.coze_browser import is_step_request
        assert not is_step_request({"kind": "observe", "traceId": "x", "observation": "bad"})
        assert not is_step_request({"kind": "observe", "traceId": "", "observation": "semantic"})

    def test_tool_validate(self):
        from tuan_cli.tools.coze_browser import coze_browser_step_validate
        good = json.loads(coze_browser_step_validate(None, json.dumps(
            {"kind": "observe", "traceId": "t", "observation": "semantic"})))
        assert good["valid"] is True
        bad = json.loads(coze_browser_step_validate(None, '{"kind":"wait","traceId":"t","condition":{}}'))
        assert bad["valid"] is False

    def test_capabilities(self):
        from tuan_cli.tools.coze_browser import coze_browser_capabilities
        caps = json.loads(coze_browser_capabilities(None))
        assert "inspect" in caps["cli_commands"]
        assert "act" in caps["cli_commands"]
        assert "semantic" in caps["constants"]["observation_kinds"]

    def test_plugin_registered(self):
        from tuan_cli.tools import builtin_tool_plugins
        names = [type(p).__name__ for p in builtin_tool_plugins()]
        assert "CozeBrowserPlugin" in names


# ---------------------------------------------------------------- coze_eval

class TestCozeEval:
    """反编译 Coze eval 任务目录 (Python 重写)。"""

    def test_catalog(self):
        from tuan_cli.tools.coze_eval import coze_eval_catalog
        cat = json.loads(coze_eval_catalog(None))
        assert cat["task_total"] == 141
        assert cat["category_total"] == 12
        assert "chrome" in cat["categories"]
        assert "libreoffice_calc" in cat["categories"]

    def test_task(self):
        from tuan_cli.tools.coze_eval import coze_eval_task
        t = json.loads(coze_eval_task(None, "chrome"))
        assert t["count"] == 17
        miss = json.loads(coze_eval_task(None, "nope"))
        assert miss["found"] is False

    def test_evaluators(self):
        from tuan_cli.tools.coze_eval import coze_eval_evaluators
        evs = json.loads(coze_eval_evaluators(None))
        assert "exact_match" in evs["evaluators"]
        assert "compare_table" in evs["evaluators"]

    def test_plugin_registered(self):
        from tuan_cli.tools import builtin_tool_plugins
        names = [type(p).__name__ for p in builtin_tool_plugins()]
        assert "CozeEvalPlugin" in names


# ---------------------------------------------------------------- coze_infra

class TestCozeInfra:
    """反编译 Coze 基础设施适配 (Python 重写)。"""

    def test_download_validate(self):
        from tuan_cli.tools.coze_infra import validate_download_request
        ok, errs, norm = validate_download_request(
            {"taskId": "t1", "url": "https://x/a.zip", "fileName": "a.zip"})
        assert ok and not errs
        ok2, _, _ = validate_download_request({"taskId": "t1", "url": "ftp://x", "fileName": "a"})
        assert not ok2

    def test_unique_path(self, tmp_path):
        from tuan_cli.tools.coze_infra import resolve_unique_file_path
        p = tmp_path / "a.txt"
        p.write_text("x")
        up = resolve_unique_file_path(str(p))
        assert up.endswith("a (1).txt")

    def test_processed_file(self):
        from tuan_cli.tools.coze_infra import validate_processed_file
        ok, _ = validate_processed_file({"taskId": "t1", "savePath": "C:/o.bin", "data": b"123"})
        assert ok
        ok2, _ = validate_processed_file({"taskId": "t1", "savePath": "C:/o.bin", "data": b""})
        assert not ok2

    def test_catalog(self):
        from tuan_cli.tools.coze_infra import coze_infra_catalog
        cat = json.loads(coze_infra_catalog(None))
        assert "download" in cat["channel_groups"]
        assert "localSkills" in cat["channel_groups"]
        assert cat["download_constants"]["max_processed_file_bytes"] == 50 * 1024 * 1024

    def test_plugin_registered(self):
        from tuan_cli.tools import builtin_tool_plugins
        names = [type(p).__name__ for p in builtin_tool_plugins()]
        assert "CozeInfraPlugin" in names


# ---------------------------------------------------------------- zcode_cua_backend

class TestZCodeCuaBackend:
    """反编译 ZCode 原生 Windows CUA 后端操作目录 (Python 重写)。"""

    def test_catalog(self):
        from tuan_cli.tools.zcode_cua_backend import zcode_cua_backend_catalog
        cat = json.loads(zcode_cua_backend_catalog(None))
        assert cat["version"] == "0.6.5"
        assert "capture" in cat["operations"]
        assert "click" in cat["operations"]
        assert cat["control_protocol"] == "zcode-cua-windows-dev/v1"

    def test_operation(self):
        from tuan_cli.tools.zcode_cua_backend import zcode_cua_backend_operation
        op = json.loads(zcode_cua_backend_operation(None, "drag"))
        assert op["method"] == "drag"
        assert "path" in op["params"]
        miss = json.loads(zcode_cua_backend_operation(None, "nope"))
        assert miss["found"] is False

    def test_plugin_registered(self):
        from tuan_cli.tools import builtin_tool_plugins
        names = [type(p).__name__ for p in builtin_tool_plugins()]
        assert "ZCodeCuaBackendPlugin" in names


# ---------------------------------------------------------------- trae_chronicle

class TestTraeChronicle:
    """反编译 Trae chronicle 记忆仓库模型 (Python 重写)。"""

    def test_recent_bounds(self):
        from tuan_cli.tools.trae_chronicle import validate_recent_query
        q = validate_recent_query("2024-01-01T00:00:00Z", limit=99)
        assert q["limit"] == 12  # 上限裁剪

    def test_search_bounds(self):
        from tuan_cli.tools.trae_chronicle import validate_search_query
        q = validate_search_query("hello", limit=1)
        assert q["query"] == "hello"
        assert q["limit"] == 1

    def test_search_bad_query(self):
        from tuan_cli.tools.trae_chronicle import validate_search_query, ChronicleError
        with pytest.raises(ChronicleError):
            validate_search_query("")
        with pytest.raises(ChronicleError):
            validate_search_query("x" * 513)

    def test_memory_id(self):
        from tuan_cli.tools.trae_chronicle import validate_memory_id, ChronicleError
        assert validate_memory_id("abc-123") == "abc-123"
        with pytest.raises(ChronicleError):
            validate_memory_id("bad id")

    def test_time_range_invalid(self):
        from tuan_cli.tools.trae_chronicle import validate_recent_query, ChronicleError
        with pytest.raises(ChronicleError):
            validate_recent_query("not-a-date")

    def test_validate_tool(self):
        from tuan_cli.tools.trae_chronicle import trae_chronicle_validate_query
        r = json.loads(trae_chronicle_validate_query(None, "search", '{"query":"x","limit":99}'))
        assert r["valid"] and r["normalized"]["limit"] == 20
        bad = json.loads(trae_chronicle_validate_query(None, "search", '{"query":""}'))
        assert bad["valid"] is False

    def test_catalog(self):
        from tuan_cli.tools.trae_chronicle import trae_chronicle_catalog
        cat = json.loads(trae_chronicle_catalog(None))
        assert cat["provider"]["id"] == "chronicle"
        assert cat["guards"]["max_recent_limit"] == 12

    def test_plugin_registered(self):
        from tuan_cli.tools import builtin_tool_plugins
        names = [type(p).__name__ for p in builtin_tool_plugins()]
        assert "TraeChroniclePlugin" in names
