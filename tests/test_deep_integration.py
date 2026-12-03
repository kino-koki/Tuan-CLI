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
        from tuan_cli.tools.computer_use import set_clipboard, get_clipboard

        result = set_clipboard("test-content")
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
