"""深度融入第四轮测试: 重新盘点发现的缺口能力。

覆盖:
- gitignore_templates.py: CodeArts codebot 按语言 .gitignore 模板注册表
- codearts_mcp_market.py: CodeArts MCP 市场目录 + MCP 服务器管理 (反编译端点)

测试不依赖外部网络 (REST 查询用 mock 验证 URL 构造/错误处理)。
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


class MockToolContext:
    def __init__(self, workspace=None):
        self.workspace = workspace or str(WORKSPACE / ".decompiler")
        self.session = None


@pytest.fixture
def ctx():
    return MockToolContext()


# ============================================================ gitignore

class TestGitignoreTemplates:
    def test_list_all_8_templates(self, ctx):
        from tuan_cli.tools.gitignore_templates import gitignore_template_list

        data = json.loads(gitignore_template_list(ctx))
        assert len(data) == 8
        langs = {d["language"] for d in data}
        assert {"C", "C++", "Go", "Java", "JavaScript", "Other", "Python", "TypeScript"} == langs
        assert all(d["lines"] > 0 for d in data)

    def test_read_python_template(self, ctx):
        from tuan_cli.tools.gitignore_templates import gitignore_template_read

        out = gitignore_template_read(ctx, "python")
        assert "__pycache__/" in out
        assert "*.py[cod]" in out
        assert ".venv" in out

    def test_read_case_insensitive(self, ctx):
        from tuan_cli.tools.gitignore_templates import gitignore_template_read

        out = gitignore_template_read(ctx, "TYPESCRIPT")
        assert out.startswith("#") or "node_modules" in out or "dist" in out

    def test_read_unknown_language(self, ctx):
        from tuan_cli.tools.gitignore_templates import gitignore_template_read

        assert "未知语言" in gitignore_template_read(ctx, "cobol")

    def test_generate_merges_and_dedupes(self, ctx):
        from tuan_cli.tools.gitignore_templates import gitignore_generate

        out = gitignore_generate(ctx, "python,python")
        assert "# ===== python =====" in out
        assert "__pycache__/" in out
        assert out.count("__pycache__/") == 1  # 去重

    def test_generate_multi_language(self, ctx):
        from tuan_cli.tools.gitignore_templates import gitignore_generate

        out = gitignore_generate(ctx, "python,typescript")
        assert "# ===== python =====" in out
        assert "# ===== typescript =====" in out
        assert out.count("# ===== ") == 2

    def test_generate_requires_language(self, ctx):
        from tuan_cli.tools.gitignore_templates import gitignore_generate

        assert "至少提供一种语言" in gitignore_generate(ctx, "")

    def test_generate_reports_unknown(self, ctx):
        from tuan_cli.tools.gitignore_templates import gitignore_generate

        out = gitignore_generate(ctx, "python,cobol")
        assert "cobol" in out  # 未识别语言提示

    def test_generate_custom_header(self, ctx):
        from tuan_cli.tools.gitignore_templates import gitignore_generate

        out = gitignore_generate(ctx, "go", header="MY HEADER")
        assert out.startswith("MY HEADER")


# ============================================================ codearts mcp market

class TestCodeArtsMcpMarket:
    def test_catalog_has_endpoints(self, ctx):
        from tuan_cli.tools.codearts_mcp_market import codearts_mcp_market_catalog

        data = json.loads(codearts_mcp_market_catalog(ctx))
        assert data["market_base"].endswith("/v1/mcps")
        assert "categories" in data["endpoints"]
        assert data["endpoints"]["detail"]["path"] == "/:manifestId/detail"
        assert "installMcp" in data["controller"]["server_ops"]
        assert "tools/list" in data["controller"]["protocol_ops"]

    def test_query_bad_endpoint(self, ctx):
        from tuan_cli.tools.codearts_mcp_market import codearts_mcp_market_query

        assert "不支持的 endpoint" in codearts_mcp_market_query(ctx, endpoint="bogus")

    def test_query_detail_requires_manifest(self, ctx):
        from tuan_cli.tools.codearts_mcp_market import codearts_mcp_market_query

        assert "manifest_id" in codearts_mcp_market_query(ctx, endpoint="detail")

    def test_query_builds_detail_url(self, ctx, monkeypatch):
        """detail 端点 URL 构造正确 (用 mock http 验证, 不触网)。"""
        import tuan_cli.tools.codearts_mcp_market as mm

        captured = {}
        def fake_get(url, timeout):
            captured["url"] = url
            return 200, '{"ok": true}'
        monkeypatch.setattr(mm, "_http_get", fake_get)
        out = mm.codearts_mcp_market_query(ctx, endpoint="detail", manifest_id="abc123")
        assert captured["url"].endswith("/abc123/detail")
        assert "200" in out

    def test_query_builds_ranklist_url(self, ctx, monkeypatch):
        import tuan_cli.tools.codearts_mcp_market as mm

        captured = {}
        def fake_get(url, timeout):
            captured["url"] = url
            return 200, '{"list": []}'
        monkeypatch.setattr(mm, "_http_get", fake_get)
        mm.codearts_mcp_market_query(ctx, endpoint="rankList_index", count=5, tag_id="t1")
        assert "count=5" in captured["url"]
        assert "tagId=t1" in captured["url"]

    def test_query_network_error(self, ctx, monkeypatch):
        import tuan_cli.tools.codearts_mcp_market as mm

        def fake_get(url, timeout):
            return 0, "[网络错误] blocked"
        monkeypatch.setattr(mm, "_http_get", fake_get)
        assert "网络错误" in mm.codearts_mcp_market_query(ctx, endpoint="categories")

    def test_settings_read_missing(self, tmp_path, monkeypatch, ctx):
        from tuan_cli.tools.codearts_mcp_market import codearts_mcp_settings_read

        ws = tmp_path / "proj"
        ws.mkdir()
        data = json.loads(codearts_mcp_settings_read(ctx, str(ws)))
        assert data["exists"] is False
        assert data["servers"] == []

    def test_settings_write_then_read(self, tmp_path, monkeypatch, ctx):
        from tuan_cli.tools.codearts_mcp_market import (
            codearts_mcp_settings_write, codearts_mcp_settings_read,
        )

        ws = tmp_path / "proj"
        ws.mkdir()
        servers = {"my-server": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-x"]}}
        out = json.loads(codearts_mcp_settings_write(ctx, json.dumps(servers), str(ws)))
        assert out["written"] is True
        assert out["servers"] == 1
        read = json.loads(codearts_mcp_settings_read(ctx, str(ws)))
        assert read["exists"] is True
        assert read["servers"]["my-server"]["command"] == "npx"
        # 配置文件确实落在 .codeartsdoer/mcp/
        assert (ws / ".codeartsdoer" / "mcp" / "mcp_settings.json").exists()

    def test_settings_write_merges_not_deletes(self, tmp_path, ctx):
        from tuan_cli.tools.codearts_mcp_market import (
            codearts_mcp_settings_write, codearts_mcp_settings_read,
        )

        ws = tmp_path / "proj"
        ws.mkdir()
        codearts_mcp_settings_write(ctx, json.dumps({"a": {"command": "x"}}), str(ws))
        codearts_mcp_settings_write(ctx, json.dumps({"b": {"command": "y"}}), str(ws))
        read = json.loads(codearts_mcp_settings_read(ctx, str(ws)))
        assert set(read["servers"]) == {"a", "b"}  # 合并新增, 不删 a

    def test_settings_write_bad_json(self, tmp_path, ctx):
        from tuan_cli.tools.codearts_mcp_market import codearts_mcp_settings_write

        ws = tmp_path / "proj"
        ws.mkdir()
        assert "不是合法 JSON" in codearts_mcp_settings_write(ctx, "{bad", str(ws))

    def test_settings_write_requires_workspace(self, ctx):
        from tuan_cli.tools.codearts_mcp_market import codearts_mcp_settings_write

        # MockToolContext(workspace="") 会因 `workspace or 默认` 回落到 .decompiler,
        # 故构造后显式置空, 真正模拟「无 workspace」场景。
        empty_ctx = MockToolContext()
        empty_ctx.workspace = ""
        assert "未提供 workspace" in codearts_mcp_settings_write(empty_ctx, "{}")

    def test_settings_status_reports_surface(self, tmp_path, ctx):
        from tuan_cli.tools.codearts_mcp_market import codearts_mcp_settings_status

        ws = tmp_path / "proj"
        ws.mkdir()
        data = json.loads(codearts_mcp_settings_status(ctx, str(ws)))
        assert data["config_exists"] is False
        assert "tools/list" in data["protocol_surface"]["protocol_ops"]

    def test_http_get_handles_httperror(self):
        import tuan_cli.tools.codearts_mcp_market as mm

        class FakeResp:
            def __init__(self, code, body): self.code = code; self.fp = None
            def read(self): return body.encode()
        class FakeHTTPError(Exception):
            def __init__(self, code, body): self.code = code; self.fp = None
        # 直接调用真实 _http_get 对不存在的 host, 应返回错误而非抛出
        status, body = mm._http_get("http://127.0.0.1:1/nope", timeout=2)
        assert status in (0, 200, 404, 502)  # 连接拒绝 → status 0
        assert isinstance(body, str)


# ============================================================ 插件注册

class TestRound4PluginRegistration:
    def test_both_plugins_in_builtin(self):
        from tuan_cli.tools import builtin_tool_plugins

        names = {getattr(p, "name", "") for p in builtin_tool_plugins()}
        assert "deep_integration.gitignore_templates" in names
        assert "deep_integration.codearts_mcp_market" in names

    def test_in_production_kernel(self):
        from tuan_cli.app import build_kernel

        k = build_kernel()
        reg = k.get("tool_registry")
        tools = {t.name for t in reg._tools.values()}
        assert "gitignore_generate" in tools
        assert "codearts_mcp_market_query" in tools
        assert "codearts_mcp_settings_write" in tools
