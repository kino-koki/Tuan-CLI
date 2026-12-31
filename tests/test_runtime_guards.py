"""v71 回归: 三个真运行时 Bug 候选的 None 守卫。

1. ``space/office_regions._editor`` 的 xlsx 分支此前把可能 None 的 ``part``
   直接当 str 返回; 调用方 ``self._zip.read(part)`` 会 TypeError 而不是按
   设计走 OFC-002。修后缺 part 返回 ``("", None)``, ``apply`` 如实判红。
2. ``_slide_no`` 与 pptx 序号解析不再裸调 ``re.search(...).group()``。
3. ``video_token_pipeline`` 缺帧路径改为显式判断, 不靠 BytesIO(None) 抛
   TypeError 再被 except 吞掉 (该路径需要 numpy/PIL, 这里只锁静态契约与
   _png_bytes 返回 None 时的语义, 不强制依赖可选 extra)。

纯 stdlib, 不依赖模型/网络。
"""
from __future__ import annotations

import io
import unittest
import zipfile
from unittest import mock

from tuan_cli.space.office_regions import (
    OfficeRegionResolver, Region, _slide_no,
)


def _minimal_xlsx() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/workbook.xml", "<workbook/>")
        z.writestr(
            "xl/worksheets/sheet1.xml",
            "<worksheet><sheetData><row><c r=\"A1\"><is><t>hi</t></is></c>"
            "</row></sheetData></worksheet>")
    return buf.getvalue()


class TestOfficeRegionsNoneGuards(unittest.TestCase):
    def setUp(self) -> None:
        self.resolver = OfficeRegionResolver(_minimal_xlsx(), "xlsx")

    def test_editor_with_part_returns_real_part_and_editor(self) -> None:
        t = Region("cell:A1", "xlsx", "hi", "fp",
                   {"ref": "A1", "part": "xl/worksheets/sheet1.xml"})
        part, editor = self.resolver._editor(t)
        self.assertEqual(part, "xl/worksheets/sheet1.xml")
        self.assertIsInstance(editor, dict)

    def test_editor_without_part_returns_empty_and_none_editor(self) -> None:
        """缺 part 时不再把 None 当 str 返回 (调用方 zip.read(None) 会崩)。"""
        t = Region("cell:A1", "xlsx", "hi", "fp", {"ref": "A1"})
        part, editor = self.resolver._editor(t)
        self.assertEqual(part, "")
        self.assertIsNone(editor)

    def test_apply_without_part_takes_of_c002_not_typeerror(self) -> None:
        """真跑 apply: 缺 part 必须按设计的 OFC-002 判红, 不是 TypeError。"""
        t = Region("cell:A1", "xlsx", "hi", "fp", {"ref": "A1"})
        with mock.patch.object(self.resolver, "resolve", return_value=t):
            out = self.resolver.apply("cell:A1", "changed")
        self.assertFalse(out["ok"])
        self.assertEqual(out["rule"], "OFC-002")
        self.assertIn("无法定位 XML 节点", out["reason"])

    def test_slide_no_has_none_guard(self) -> None:
        self.assertEqual(_slide_no("ppt/slides/slide12.xml"), 12)
        self.assertEqual(_slide_no("not-a-slide"), 0)


class TestVideoTokenPipelineMissingFrame(unittest.TestCase):
    def test_missing_frame_is_explicit_path(self) -> None:
        """源码里缺帧必须是显式判断, 不再由 BytesIO(None) 的异常驱动。"""
        import inspect
        from tuan_cli.tools.cua import video_token_pipeline as vtp
        src = inspect.getsource(vtp)
        self.assertIn("if b is None", src)
        self.assertIn("raw += bytes(w * h * 3)", src)


if __name__ == "__main__":
    unittest.main()
