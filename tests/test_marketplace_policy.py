"""``plugin_owner_wildcard`` 回归: marketplace 来源策略 (owner/* 通配)。

B7 推进 plugin_owner_wildcard GAP→PARTIAL。marketplace_policy.py 已实现
strictKnownMarketplaces / blockedMarketplaces 的 owner 通配匹配并接入
``tuan plugin marketplace add`` 安装路径 (marketplace 本体 + github 条目)。

本文件把策略核心 (normalize_identity / _match_one / matches_any / check)
与接线语义 (check_marketplace / check_plugin_repo / from_config) 逐一锁定,
全部不触网、不依赖真实权重, 用纯函数 + mock config 验证。
"""
from __future__ import annotations

import pytest

from tuan_cli.ecosystem.marketplace_policy import (
    MarketplacePolicy,
    matches_any,
    normalize_identity,
)


# ---------------------------------------------------------------------------
# normalize_identity
# ---------------------------------------------------------------------------
def test_normalize_identity_basic():
    assert normalize_identity("anthropics/claude-code") == "anthropics/claude-code"
    assert normalize_identity("Anthropics/Claude-Code") == "anthropics/claude-code"
    assert normalize_identity("  anthropics/claude-code  ") == "anthropics/claude-code"


def test_normalize_identity_prefixes():
    assert normalize_identity("github:anthropics/claude-code") == "anthropics/claude-code"
    assert normalize_identity("https://github.com/anthropics/claude-code") == "anthropics/claude-code"
    assert normalize_identity("http://github.com/anthropics/claude-code") == "anthropics/claude-code"


def test_normalize_identity_trailing_git_and_slash():
    assert normalize_identity("anthropics/claude-code.git") == "anthropics/claude-code"
    assert normalize_identity("anthropics/claude-code/") == "anthropics/claude-code"


def test_normalize_identity_empty():
    assert normalize_identity("") == ""
    assert normalize_identity(None) == ""
    assert normalize_identity("   ") == ""


# ---------------------------------------------------------------------------
# matches_any: owner 通配
# ---------------------------------------------------------------------------
def test_owner_wildcard_hit():
    assert matches_any(["anthropics/*"], "anthropics/claude-code")
    assert matches_any(["anthropics/*"], "anthropics/other-plugin")


def test_owner_wildcard_miss():
    assert not matches_any(["anthropics/*"], "other/repo")
    # owner/* 命中该 owner 身份本身 (无 repo 时按 owner 前缀判定, 设计语义)
    assert matches_any(["anthropics/*"], "anthropics")


def test_wildcard_normalized_forms():
    # "/*" 经 normalize_identity 归一为 "*", 匹配任何身份 (与 "*" 同义)
    assert matches_any(["/*"], "anthropics/claude-code")


def test_wildcard_star_matches_all():
    assert matches_any(["*"], "any/repo")
    assert matches_any(["*"], "single")


def test_exact_owner_only():
    # 纯 owner 模式 = 该 owner 下的全部仓库 (与 owner/* 同义, 设计语义)
    assert matches_any(["anthropics"], "anthropics")
    assert matches_any(["anthropics"], "anthropics/claude-code")
    assert not matches_any(["anthropics"], "other/claude-code")


def test_exact_owner_repo():
    assert matches_any(["anthropics/claude-code"], "anthropics/claude-code")
    assert not matches_any(["anthropics/claude-code"], "anthropics/other")


def test_github_prefix_owner_wildcard():
    assert matches_any(["github:anthropics/*"], "anthropics/foo")


def test_case_insensitive():
    assert matches_any(["ANTHROPICS/*"], "anthropics/foo")
    assert matches_any(["anthropics/*"], "ANTHROPICS/foo")


def test_empty_pattern_never_matches():
    assert not matches_any([""], "a/b")
    assert not matches_any(["   "], "a/b")
    assert not matches_any([], "a/b")


# ---------------------------------------------------------------------------
# MarketplacePolicy.check: blocked 优先 / strict 白名单
# ---------------------------------------------------------------------------
def test_check_no_restriction_allows():
    p = MarketplacePolicy()
    assert p.check(["a/b"]) == (True, "")


def test_check_blocked_rejects():
    p = MarketplacePolicy(blocked=("evil/*",))
    ok, why = p.check(["evil/repo"])
    assert ok is False
    assert "blockedMarketplaces" in why


def test_check_blocked_takes_priority_over_strict():
    p = MarketplacePolicy(strict_known=("good/*",), blocked=("good/x",))
    ok, why = p.check(["good/x"])
    assert ok is False
    assert "blockedMarketplaces" in why


def test_check_strict_allow():
    p = MarketplacePolicy(strict_known=("good/*",))
    assert p.check(["good/plugin"]) == (True, "")


def test_check_strict_deny():
    p = MarketplacePolicy(strict_known=("good/*",))
    ok, why = p.check(["bad/plugin"])
    assert ok is False
    assert "strictKnownMarketplaces" in why


def test_check_multiple_candidates_any_allow():
    p = MarketplacePolicy(strict_known=("good/*",))
    assert p.check(["unknown/x", "good/y"]) == (True, "")


def test_check_multiple_candidates_all_blocked():
    p = MarketplacePolicy(blocked=("evil/*",))
    ok, why = p.check(["evil/a", "evil/b"])
    assert ok is False


def test_check_ignores_empty_candidates():
    # strict 白名单非空时, 空候选无法命中 → 拒绝 (fail-closed 语义)
    p = MarketplacePolicy(strict_known=("good/*",))
    ok, why = p.check(["", "  "])
    assert ok is False
    assert "strictKnownMarketplaces" in why


def test_check_no_candidates_unrestricted():
    # 无限制策略 + 空候选 → 允许 (无约束可拒绝)
    p = MarketplacePolicy()
    assert p.check(["", "  "]) == (True, "")


# ---------------------------------------------------------------------------
# MarketplacePolicy.check_marketplace / check_plugin_repo
# ---------------------------------------------------------------------------
def test_check_marketplace_owner_wildcard():
    p = MarketplacePolicy(strict_known=("anthropics/*",))
    assert p.check_marketplace(owner="anthropics") == (True, "")
    ok, why = p.check_marketplace(owner="someone-else")
    assert ok is False


def test_check_plugin_repo():
    p = MarketplacePolicy(blocked=("evil/*",))
    assert p.check_plugin_repo("evil/repo")[0] is False
    assert p.check_plugin_repo("good/repo")[0] is True


def test_check_marketplace_explicit_source_github():
    p = MarketplacePolicy(strict_known=("anthropics/*",))
    # 显式 github source 也参与匹配 (当 owner 为空时)
    assert p.check_marketplace(owner="", source="anthropics/claude-code") == (True, "")


# ---------------------------------------------------------------------------
# MarketplacePolicy.from_config: 配置读取 + 失败传播 (fail-closed)
# ---------------------------------------------------------------------------
class _FakeConfig:
    """模拟 Config 对象 (仅需 .get)."""

    def __init__(self, data: dict):
        self._data = data

    def get(self, key, default=None):
        return self._data.get(key, default)


def test_from_config_reads_keys():
    cfg = _FakeConfig({
        "plugins.strictKnownMarketplaces": ["anthropics/*"],
        "plugins.blockedMarketplaces": ["evil/*"],
    })
    p = MarketplacePolicy.from_config(cfg)
    assert p.strict_known == ("anthropics/*",)
    assert p.blocked == ("evil/*",)


def test_from_config_missing_keys_unrestricted():
    p = MarketplacePolicy.from_config(_FakeConfig({}))
    assert p.strict_known == () and p.blocked == ()


def test_from_config_none_is_unrestricted():
    p = MarketplacePolicy.from_config(None)
    assert p.strict_known == () and p.blocked == ()


def test_from_config_wrong_type_ignored():
    cfg = _FakeConfig({
        "plugins.strictKnownMarketplaces": "not-a-list",
        "plugins.blockedMarketplaces": 123,
    })
    p = MarketplacePolicy.from_config(cfg)
    assert p.strict_known == () and p.blocked == ()


def test_from_config_filters_non_string():
    cfg = _FakeConfig({
        "plugins.strictKnownMarketplaces": ["good/*", 42, ""],
    })
    p = MarketplacePolicy.from_config(cfg)
    assert p.strict_known == ("good/*",)


def test_from_config_get_raises_propagates():
    """配置对象 .get 抛异常必须传播 (调用方 fail-closed 拒绝, 不静默放宽)."""
    class _Boom:
        def get(self, key, default=None):
            raise RuntimeError("config unavailable")

    with pytest.raises(RuntimeError):
        MarketplacePolicy.from_config(_Boom())


# ---------------------------------------------------------------------------
# 策略快照不可变
# ---------------------------------------------------------------------------
def test_policy_is_frozen():
    p = MarketplacePolicy(blocked=("x",))
    with pytest.raises(Exception):
        p.blocked = ("y",)  # type: ignore[misc]
