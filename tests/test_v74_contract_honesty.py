"""v74 回归: 契约诚实 + 一个真 None 崩溃守卫。

1. ``space/cocreate.CoCreate.confirm`` 曾对 ``db.one(artifact)`` 的返回值
   不做检查直接 ``art["path"]`` —— patch 处于 preview 但 artifact 被删 /
   跨 space 时是真 ``TypeError``。修后如实返回判红。
2. ``core/sandbox_provider.SandboxProvider.run`` 抽象基类曾声明
   ``command: list[str]``, 但 6 个具体实现与底层 ``run_with_tree_kill``
   都接受 ``str | list[str]``; 契约应写真实形状。
3. ``tools/web_gui._resolve_output`` 用 ``getattr(ctx, ...)`` 容忍 None,
   注解现为 ``ToolContext | None``; 真跑一次确认相对路径落到 cwd。
4. ``tools/cua/audio_token.unified_payload`` 的 content 注解收窄后,
   prompt 文本项 / 统计文本项 / 图片项三项内容不得丢失或重排。

纯 stdlib + 项目内模块, 不依赖模型/网络/Playwright。
"""
from __future__ import annotations

import inspect
import unittest
from pathlib import Path
from types import SimpleNamespace

from tuan_cli.space.cocreate import CoCreate


class _FakeDB:
    """只实现 confirm 走得到的路径: patch 在 preview, artifact 缺失。"""

    def __init__(self) -> None:
        self.one_calls: list[str] = []

    def one(self, sql: str, params: tuple = ()):  # noqa: ANN001
        self.one_calls.append(sql)
        if "PATCH" in sql.upper() and "ARTIFACT" not in sql.upper():
            return {"id": "p1", "state": "preview", "artifact_id": "gone",
                    "merged": "new content"}
        return None  # artifact 查询: 行已不存在

    def uid(self, prefix: str) -> str:
        return prefix + "new"

    def tx(self):  # 修复后不应被调用
        raise AssertionError("artifact 缺失时不得进入 put_artifact/tx")


class TestCoCreateConfirmMissingArtifact(unittest.TestCase):
    def test_missing_artifact_returns_refusal_not_typeerror(self) -> None:
        db = _FakeDB()
        cc = CoCreate(db, "sp1")
        out = cc.confirm("p1", by="human")
        # 修复前: TypeError: 'NoneType' object is not subscriptable
        self.assertFalse(out["ok"])
        self.assertEqual(out["reason"], "artifact not found for patch")
        self.assertEqual(len(db.one_calls), 2)

    def test_patch_not_preview_still_refused(self) -> None:
        db = _FakeDB()
        db.one = lambda sql, params=(): {"id": "p1", "state": "applied"}  # type: ignore[method-assign]
        cc = CoCreate(db, "sp1")
        out = cc.confirm("p1")
        self.assertFalse(out["ok"])
        self.assertEqual(out["reason"], "patch not in preview")


class TestSandboxProviderRunContract(unittest.TestCase):
    def test_abstract_run_accepts_str_or_list(self) -> None:
        from tuan_cli.core.sandbox_provider import SandboxProvider
        sig = inspect.signature(SandboxProvider.run)
        ann = sig.parameters["command"].annotation
        self.assertIn("str", str(ann))
        self.assertIn("list", str(ann))


class TestWebGuiResolveOutput(unittest.TestCase):
    def test_none_ctx_is_honest_and_relative_path_resolves(self) -> None:
        from tuan_cli.tools.web_gui import _resolve_output
        p = _resolve_output(None, "v74_probe/report.json", "ignored")
        self.assertIsInstance(p, Path)
        self.assertTrue(p.is_absolute())
        self.assertTrue(str(p).endswith("v74_probe/report.json"))
        p.parent.rmdir()  # 清理 _resolve_output 创建的空目录


class TestAudioTokenContentOrder(unittest.TestCase):
    def test_three_content_items_survive_annotation(self) -> None:
        from tuan_cli.tools.cua.audio_token import unified_payload
        d = unified_payload([], ["AAAA"], prompt="你好")
        c = d["messages"][0]["content"]
        self.assertEqual([x["type"] for x in c], ["text", "text", "image_url"])
        self.assertEqual(c[0]["text"], "你好")
        self.assertEqual(c[2]["image_url"]["url"], "data:image/png;base64,AAAA")


if __name__ == "__main__":
    unittest.main()
