# -*- coding: utf-8 -*-
"""P0-3: 出厂默认拒绝出网 + 一次性迁移开关的回归。

清单 B9 / P0-3 指出 ``sandbox.resource.deny_network_by_default`` 出厂 false，
且同一布尔值在 defaults / ResourceFilter 默认参数 / build_chain 兜底 /
runtime_posture 兜底各写一份，翻值时极易漏一处形成第二真源。本测试把
"单一真源 + 迁移通道 + 不误伤本地命令"钉死。
"""
from __future__ import annotations

import logging

import pytest

from tuan_cli._policy_defaults import (
    DEFAULT_DENY_NETWORK_BY_DEFAULT,
    LEGACY_NETWORK_ALLOW_KEY,
)
from tuan_cli.config.defaults import DEFAULT_CONFIG
from tuan_cli.sandbox.filters import Payload, ResourceFilter, build_chain


def test_factory_default_is_deny():
    assert DEFAULT_DENY_NETWORK_BY_DEFAULT is True
    res = DEFAULT_CONFIG["sandbox"]["resource"]
    assert res["deny_network_by_default"] is True
    assert res[LEGACY_NETWORK_ALLOW_KEY] is False


def test_resource_filter_no_arg_uses_factory_default():
    """无参实例化不能悄悄退回 false (旧第二真源)。"""
    rf = ResourceFilter()
    v = rf.check(Payload(text=["curl https://example.com"]))
    assert v is not None
    assert v.network is False
    assert v.isolate is True


def test_build_chain_without_resource_section_uses_factory_default():
    chain = build_chain(None)
    rf = chain.resource
    assert rf is not None
    v = rf.check(Payload(text=["wget http://example.com/a"]))
    assert v.network is False and v.isolate is True


def test_explicit_false_still_honored():
    """用户显式设 false 必须生效 (不把迁移变成硬编码)。"""
    rf = ResourceFilter(deny_network_by_default=False)
    v = rf.check(Payload(text=["curl https://example.com"]))
    assert v is None or v.network is not False


def test_local_command_not_affected():
    """本地命令不因出厂禁网被误伤: 不设 network=False / isolate。"""
    v = ResourceFilter().check(Payload(text=["pytest -q tests/"]))
    assert v is not None
    assert v.network is not False
    assert v.isolate is not True


def test_runtime_posture_reports_deny_by_default(monkeypatch):
    from tuan_cli.core import runtime_posture as rp

    monkeypatch.setattr(rp, "_config", lambda: None)
    # 空 cfg 时按出厂常量兜底, 不得回落 false
    assert rp.network_deny_enabled({}) is True
    assert "deny (deny_network_by_default=true)" in "\n".join(
        rp.summary_lines({}))


def test_legacy_migration_switch_flips_back_with_warning(tmp_path, monkeypatch, caplog):
    """legacy_network_allow=true → deny 翻回 false, 且必须留弃用警告。"""
    from tuan_cli.config.loader import Config

    monkeypatch.setenv("TUAN_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text(
        "sandbox:\n  resource:\n    legacy_network_allow: true\n",
        encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="tuan_cli.config.loader"):
        cfg = Config()
    assert cfg.get("sandbox.resource.deny_network_by_default") is False
    assert any("DEPRECATED" in r.message and "legacy_network_allow" in r.message
               for r in caplog.records)


def test_no_migration_switch_keeps_deny(tmp_path, monkeypatch):
    from tuan_cli.config.loader import Config

    monkeypatch.setenv("TUAN_HOME", str(tmp_path))
    cfg = Config()
    assert cfg.get("sandbox.resource.deny_network_by_default") is True
    assert cfg.get("sandbox.resource.legacy_network_allow") is False


def test_explicit_deny_false_without_switch_still_works(tmp_path, monkeypatch):
    """不用迁移开关、直接显式关, 也是合法的用户意图。"""
    from tuan_cli.config.loader import Config

    monkeypatch.setenv("TUAN_HOME", str(tmp_path))
    (tmp_path / "config.yaml").write_text(
        "sandbox:\n  resource:\n    deny_network_by_default: false\n",
        encoding="utf-8")
    assert Config().get("sandbox.resource.deny_network_by_default") is False


def test_security_schema_warns_on_explicit_downgrade():
    """校验器把 false 表述为'显式降级'而非'出厂默认'。"""
    from tuan_cli.config import security_schema as ss

    errors, warnings = ss.validate_security_config(
        {"sandbox": {"resource": {"deny_network_by_default": False}}})
    assert not errors
    assert any("显式降级" in w for w in warnings)
