"""v73 回归: 三个确凿的真运行时契约 bug。

1. ``cua/text_observation.TextLocator.signature()`` 曾引用不存在的
   ``self.nodes`` (类里只有 ``self.observation``) → 调用必 AttributeError。
   既有测试只覆盖 TextualObservation.signature(), 没覆盖到这里。
2. ``mediaengine/nodes_ext`` 的两个 VAE lambda 写成了 ``(Latent(...))``
   —— 括号只是分组, 返回**裸 Latent** 而非 tuple。引擎
   ``engine.py:299`` 做 ``tuple(out)`` 会抛 TypeError 让整个 job 失败。
3. ``coze_browser.is_semantic_action`` / ``is_visual_action`` 的
   ``and values`` / ``and keys`` 在空 list 时短路返回 ``[]`` 本身,
   让声明为 bool 的校验函数返回 list (falsy 但类型不诚实)。

纯 stdlib + 项目内模块, 不依赖模型/网络。
"""
from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest import mock

from tuan_cli.tools.cua import text_observation as to
from tuan_cli.tools import coze_browser as cb
from tuan_cli.mediaengine import nodes_ext as ne


class TestTextLocatorSignature(unittest.TestCase):
    def test_signature_uses_observation_nodes_not_missing_attribute(self) -> None:
        Observation = __import__(
            "tuan_cli.tools.cua.perception", fromlist=["Observation"]).Observation
        view = to.TextualObservation.from_observation(
            Observation(None, ax_tree=[{"name": "目标1",
                                        "box": {"x": 10, "y": 20, "w": 40, "h": 20}}]))
        locator = to.TextLocator(view)
        # 修复前: AttributeError: 'TextLocator' object has no attribute 'nodes'
        sig = locator.signature()
        self.assertIsInstance(sig, str)
        self.assertEqual(len(sig), 16)
        self.assertEqual(sig, view.signature())
        self.assertEqual(sig, locator.signature())  # 幂等

    def test_default_locator_signature_is_stable(self) -> None:
        a, b = to.TextLocator(), to.TextLocator()
        self.assertEqual(a.signature(), b.signature())


class TestVaeHandlersReturnTuple(unittest.TestCase):
    def test_vae_encode_handlers_return_one_element_tuple(self) -> None:
        handlers = {s.ntype: fn for s, fn in ne.SPECS_EXT}
        fake_frame = SimpleNamespace(width=64, height=48)
        resolved = {"pixels": object(), "vae": object()}
        with mock.patch.object(ne, "_frame", return_value=fake_frame):
            for name in ("vae_encode", "vae_encode_for_inpaint"):
                out = handlers[name](resolved, None)
                # 修复前是裸 Latent, engine.py 的 tuple(out) 会 TypeError
                self.assertIsInstance(out, tuple, name)
                self.assertEqual(len(out), 1, name)
                self.assertEqual(out[0].width, 8, name)
                self.assertEqual(out[0].height, 6, name)


class TestBrowserValidatorsReturnStrictBool(unittest.TestCase):
    def test_semantic_select_empty_values_returns_false_not_list(self) -> None:
        out = cb.is_semantic_action(
            {"engine": "semantic", "name": "select", "ref": "r1", "values": []})
        # 修复前 `and values` 短路返回 [] 本身 (falsy 但不是 bool)
        self.assertIs(out, False)

    def test_semantic_select_non_empty_values_returns_true(self) -> None:
        out = cb.is_semantic_action(
            {"engine": "semantic", "name": "select", "ref": "r1",
             "values": ["a", "b"]})
        self.assertIs(out, True)

    def test_visual_keypress_empty_keys_returns_false_not_list(self) -> None:
        out = cb.is_visual_action(
            {"engine": "visual", "name": "keypress", "keys": []})
        self.assertIs(out, False)

    def test_visual_keypress_non_empty_keys_returns_true(self) -> None:
        out = cb.is_visual_action(
            {"engine": "visual", "name": "keypress", "keys": ["Ctrl"]})
        self.assertIs(out, True)


if __name__ == "__main__":
    unittest.main()
