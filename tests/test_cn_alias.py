"""简体中文快捷命令别名 (~汉字) 的单元测试。

钉死两条契约:
1. 仅简体中文 (zh-CN) 生效; 其他语言下 `~` 输入原样交回, 不会被吞。
2. `~中文词 [参数]` → `/命令 [参数]`; 未知词原样返回, 由调用方提示。
"""
from __future__ import annotations

import pytest

from tuan_cli.cli.cn_alias import (
    CN_ALIASES,
    alias_help_text,
    expand_cn_alias,
    is_cn_alias_active,
    is_cn_alias_candidate,
)
from tuan_cli.i18n import get_language, set_language


@pytest.fixture(autouse=True)
def _restore_language():
    prev = get_language()
    yield
    set_language(prev)


def test_alias_translates_known_word_under_zh_cn():
    set_language("zh-CN")
    assert is_cn_alias_active() is True
    assert expand_cn_alias("~帮助") == "/help"
    assert expand_cn_alias("~模型") == "/model"
    assert expand_cn_alias("~撤销") == "/undo"


def test_alias_preserves_arguments():
    set_language("zh-CN")
    assert expand_cn_alias("~模型 gpt-4o") == "/model gpt-4o"
    assert expand_cn_alias("  ~模式 plan  ") == "/mode plan"


def test_unknown_alias_returned_unchanged_for_caller_to_hint():
    set_language("zh-CN")
    assert expand_cn_alias("~未知词") == "~未知词"
    assert is_cn_alias_candidate("~未知词") is True  # 形状像别名, 但词未知


def test_inactive_outside_zh_cn():
    set_language("en")
    assert is_cn_alias_active() is False
    # 非简体中文: 原样返回, 不翻译, 也不被当作别名候选
    assert expand_cn_alias("~帮助") == "~帮助"
    assert is_cn_alias_candidate("~帮助") is False


def test_non_alias_input_passthrough():
    set_language("zh-CN")
    assert expand_cn_alias("/help") == "/help"
    assert expand_cn_alias("普通聊天文本") == "普通聊天文本"
    assert is_cn_alias_candidate("普通聊天文本") is False


def test_alias_table_and_help_are_populated():
    assert "帮助" in CN_ALIASES and CN_ALIASES["帮助"] == "help"
    text = alias_help_text()
    assert "~帮助" in text and "/help" in text
