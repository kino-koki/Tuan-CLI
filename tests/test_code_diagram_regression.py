"""v67 回归: code_diagram 工具 handler 的异常路径与路径分支。

背景: ``CodeDiagramPlugin._handler`` 的参数名 ``type`` 遮蔽了内建 ``type()``。
旧实现在 ``except`` 块里写 ``type(e).__name__`` —— 一旦真实异常发生, 这行本身
会抛 ``TypeError: 'str' object is not callable`` 并**逃出异常处理**, 工具崩溃
而不是返回约定的「错误：...」字符串。本测试锁死该因果, 防止改回去。

另外覆盖 ``source`` 为空、``path`` 指向文件时 ``Optional[Path]`` 分支的形状
(旧写法是 ``Path | str`` 联合, 空串分支下调用 ``.is_file()`` 在类型上不成立)。
纯 stdlib, 不依赖模型/网络。
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from tuan_cli.tools.code_diagram import CodeDiagramPlugin


class TestHandlerErrorPath(unittest.TestCase):
    def setUp(self) -> None:
        self.plugin = CodeDiagramPlugin()
        self.ctx = SimpleNamespace(workspace="")

    def test_syntax_error_returns_friendly_message_not_typeerror(self) -> None:
        """非法源码触发 SyntaxError, except 块必须返回 '错误：SyntaxError: ...'。"""
        out = self.plugin._handler(self.ctx, type="class", source="def (:")
        self.assertIsInstance(out, str)
        self.assertTrue(out.startswith("错误："), out)
        self.assertIn("SyntaxError", out)
        # 绝不能是旧 bug 的形状 (TypeError 逃出后被外层包装成别的文本)
        self.assertNotIn("'str' object is not callable", out)

    def test_unsupported_type_is_still_rejected(self) -> None:
        out = self.plugin._handler(self.ctx, type="nonsense")
        self.assertIn("不支持的图类型", out)

    def test_missing_source_returns_actionable_error(self) -> None:
        out = self.plugin._handler(self.ctx, type="class", path="")
        self.assertIn("需要 source 或 path", out)

    def test_path_to_python_file_supplies_source(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "sample.py"
            p.write_text("class Alpha:\n    pass\n", encoding="utf-8")
            out = self.plugin._handler(self.ctx, type="class", path=str(p))
        self.assertIn("classDiagram", out)
        self.assertIn("Alpha", out)

    def test_valid_source_renders_class_diagram(self) -> None:
        out = self.plugin._handler(
            self.ctx, type="class", source="class Beta(Alpha):\n    pass\n")
        self.assertIn("classDiagram", out)
        self.assertIn("Beta", out)


class TestArchitectureNoVariableReuse(unittest.TestCase):
    def test_architecture_diagram_returns_mermaid(self) -> None:
        """architecture_diagram 里 n/deps 曾跨循环复用不同形状, 改名后仍须可用。"""
        from tuan_cli.tools.code_diagram import architecture_diagram
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "__init__.py").write_text("", encoding="utf-8")
            (root / "a.py").write_text("import os\n", encoding="utf-8")
            out = architecture_diagram(root)
        self.assertIn("flowchart LR", out)


if __name__ == "__main__":
    unittest.main()
