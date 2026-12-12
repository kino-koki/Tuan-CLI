"""`tuan plugin marketplace` 测试: 清单解析 / 校验 / 发现 / CLI 端到端。

全部使用本地 fixture (tmp_path 造 ``.claude-plugin/marketplace.json`` +
相对路径插件目录), 不触网。覆盖:
- PluginSource.parse 各 source 类型 + 非法类型报错;
- 保留名校验 / 重名 / 未知 key 只警告不拒绝;
- relative 越界防护;
- validate_marketplace 返回值;
- CLI add/validate 端到端 (TUAN_HOME 隔离, 不污染真实用户目录)。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tuan_cli.ecosystem.marketplace import (
    COMMUNITY_RESERVED_NAMES,
    OFFICIAL_RESERVED_NAMES,
    MarketplaceError,
    MarketplaceManifest,
    PluginEntry,
    PluginSource,
    describe_source,
    discover_plugins,
    load_marketplace,
    marketplace_root_from_manifest_file,
    resolve_relative_source,
    validate_marketplace,
)


def _write(p: Path, text: str):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


# ---------------------------------------------------------------------------
# PluginSource.parse
# ---------------------------------------------------------------------------
def test_source_parse_relative_string():
    src = PluginSource.parse("plugins/foo")
    assert src.kind == "relative"
    assert src.path == "plugins/foo"


def test_source_parse_rejects_empty_string():
    with pytest.raises(MarketplaceError):
        PluginSource.parse("   ")


def test_source_parse_github():
    src = PluginSource.parse({"source": "github", "repo": "kino-koki/Tuan-Skills"})
    assert src.kind == "github"
    assert src.repo == "kino-koki/Tuan-Skills"
    assert src.branch == ""  # 默认无分支


def test_source_parse_github_branch():
    src = PluginSource.parse(
        {"source": "github", "repo": "a/b", "branch": "dev"})
    assert src.branch == "dev"


def test_source_parse_git_subdir():
    src = PluginSource.parse(
        {"source": "git-subdir", "url": "https://github.com/a/mono", "path": "tools/p"})
    assert src.kind == "git-subdir"
    assert src.url == "https://github.com/a/mono"
    assert src.subdir == "tools/p"


def test_source_parse_url_archive_npm_command():
    assert PluginSource.parse({"source": "url", "url": "https://x/y.zip"}).kind == "url"
    assert PluginSource.parse({"source": "archive", "url": "https://x/y.tar.gz"}).kind == "archive"
    npm = PluginSource.parse({"source": "npm", "package": "@scope/p"})
    assert npm.kind == "npm" and npm.url == "@scope/p"
    cmd = PluginSource.parse({"source": "command", "command": "make", "mode": "link"})
    assert cmd.kind == "command" and cmd.mode == "link"


def test_source_parse_rejects_bad_type():
    with pytest.raises(MarketplaceError):
        PluginSource.parse({"source": "bogus", "repo": "x"})


def test_source_parse_rejects_missing_repo():
    with pytest.raises(MarketplaceError):
        PluginSource.parse({"source": "github"})


def test_describe_source():
    assert describe_source(PluginSource.parse("p/a")) == "relative:p/a"
    assert describe_source(PluginSource.parse(
        {"source": "github", "repo": "a/b"})) == "github:a/b"


# ---------------------------------------------------------------------------
# PluginEntry / MarketplaceManifest 解析
# ---------------------------------------------------------------------------
def test_entry_unknown_keys_ignored():
    entry = PluginEntry.from_dict(
        {"name": "x", "source": "sub", "extraField": 1})
    assert entry.unknown_keys == ["extraField"]


def test_entry_requires_name_and_source():
    with pytest.raises(MarketplaceError):
        PluginEntry.from_dict({"source": "sub"})
    with pytest.raises(MarketplaceError):
        PluginEntry.from_dict({"name": "x"})


def test_manifest_unknown_top_key_ignored():
    m = MarketplaceManifest.from_dict(
        {"name": "mkt", "owner": "o", "plugins": [], "bogus": 1})
    assert m.unknown_keys == ["bogus"]


def test_manifest_requires_name():
    with pytest.raises(MarketplaceError):
        MarketplaceManifest.from_dict({"owner": "o", "plugins": []})


def test_manifest_plugins_must_be_list():
    with pytest.raises(MarketplaceError):
        MarketplaceManifest.from_dict({"name": "m", "plugins": "not-list"})


# ---------------------------------------------------------------------------
# 保留名 / 校验
# ---------------------------------------------------------------------------
def test_reserved_official_names_present():
    # 官方 14 个 (对齐 CC 文档)
    assert len(OFFICIAL_RESERVED_NAMES) == 14
    assert "claude-code-marketplace" in OFFICIAL_RESERVED_NAMES
    assert "anthropic-plugins" in OFFICIAL_RESERVED_NAMES
    assert len(COMMUNITY_RESERVED_NAMES) == 3
    assert "claude-community" in COMMUNITY_RESERVED_NAMES


def test_validate_rejects_reserved_name():
    m = MarketplaceManifest.from_dict(
        {"name": "anthropic-plugins", "owner": "o", "plugins": []})
    ok, msgs = validate_marketplace(m)
    assert not ok
    assert any("保留名" in x for x in msgs)


def test_validate_rejects_duplicate_plugin():
    m = MarketplaceManifest.from_dict(
        {"name": "mkt", "owner": "o",
         "plugins": [{"name": "a", "source": "s"}, {"name": "a", "source": "s"}]})
    ok, msgs = validate_marketplace(m)
    assert not ok
    assert any("重名" in x for x in msgs)


def test_validate_unknown_keys_warn_only():
    m = MarketplaceManifest.from_dict(
        {"name": "mkt", "owner": "o", "bogus": 1,
         "plugins": [{"name": "a", "source": "s", "extra": 2}]})
    ok, msgs = validate_marketplace(m)
    assert ok  # 未知 key 不拒
    assert any("未知顶层字段" in x for x in msgs)
    assert any("未知字段" in x for x in msgs)


# ---------------------------------------------------------------------------
# 加载 / root 推断 / relative 越界
# ---------------------------------------------------------------------------
def test_marketplace_root_from_manifest_file(tmp_path: Path):
    mf = tmp_path / ".claude-plugin" / "marketplace.json"
    _write(mf, "{}")
    root = marketplace_root_from_manifest_file(mf)
    assert root is not None
    assert root == tmp_path.resolve()


def test_marketplace_root_from_wrong_shape(tmp_path: Path):
    assert marketplace_root_from_manifest_file(
        tmp_path / "marketplace.json") is None
    assert marketplace_root_from_manifest_file(
        tmp_path / ".claude-plugin" / "other.json") is None


def test_load_marketplace_relative_resolution(tmp_path: Path):
    _write(tmp_path / ".claude-plugin" / "marketplace.json", json.dumps({
        "name": "mkt", "owner": "o",
        "plugins": [{"name": "a", "source": "sub"}],
    }))
    _write(tmp_path / "sub" / "plugin.json", json.dumps(
        {"name": "a", "version": "0.1.0"}))
    m = load_marketplace(tmp_path / ".claude-plugin" / "marketplace.json")
    assert m.root is not None and m.root == tmp_path.resolve()
    discovered = discover_plugins(m)
    assert len(discovered) == 1
    entry, local = discovered[0]
    assert entry.name == "a"
    assert local is not None
    assert local.name == "sub"
    assert (local / "plugin.json").is_file()


def test_relative_escape_root_rejected(tmp_path: Path):
    _write(tmp_path / ".claude-plugin" / "marketplace.json", json.dumps({
        "name": "mkt", "owner": "o",
        "plugins": [{"name": "a", "source": "../outside"}],
    }))
    m = load_marketplace(tmp_path / ".claude-plugin" / "marketplace.json")
    with pytest.raises(MarketplaceError) as ei:
        resolve_relative_source(m.plugins[0], m.root)
    assert "越出" in str(ei.value)


def test_discover_non_relative_has_none_path(tmp_path: Path):
    _write(tmp_path / ".claude-plugin" / "marketplace.json", json.dumps({
        "name": "mkt", "owner": "o",
        "plugins": [{"name": "a",
                     "source": {"source": "github", "repo": "x/y"}}],
    }))
    m = load_marketplace(tmp_path / ".claude-plugin" / "marketplace.json")
    discovered = discover_plugins(m)
    assert discovered[0][0].source.kind == "github"
    assert discovered[0][1] is None


def test_load_missing_file(tmp_path: Path):
    with pytest.raises(MarketplaceError):
        load_marketplace(tmp_path / "nope.json")


def test_load_bad_json(tmp_path: Path):
    f = tmp_path / ".claude-plugin" / "marketplace.json"
    _write(f, "{not json")
    with pytest.raises(MarketplaceError):
        load_marketplace(f)


# ---------------------------------------------------------------------------
# CLI 端到端 (TUAN_HOME 隔离)
# ---------------------------------------------------------------------------
def _make_fixture(tmp_path: Path) -> Path:
    """造一个含 relative 插件 + 一个越界 relative 的清单。"""
    _write(tmp_path / ".claude-plugin" / "marketplace.json", json.dumps({
        "name": "mkt-cli", "owner": "o",
        "plugins": [
            {"name": "demo-a", "source": "plugin-a"},
            {"name": "demo-b", "source": "../outside"},
        ],
    }))
    _write(tmp_path / "plugin-a" / "plugin.json", json.dumps(
        {"name": "demo-a", "version": "0.1.0"}))
    return tmp_path


def test_cli_validate(tmp_path: Path, monkeypatch):
    from tuan_cli.cli.cmd_services import _plugin_cmd_marketplace
    import types

    root = _make_fixture(tmp_path)
    monkeypatch.setenv("TUAN_HOME", str(tmp_path / "tuan-home"))
    args = types.SimpleNamespace(marketplace_cmd="validate", source=str(root))
    assert _plugin_cmd_marketplace(None, args) == 0


def test_cli_validate_rejects_reserved(tmp_path: Path, monkeypatch):
    from tuan_cli.cli.cmd_services import _plugin_cmd_marketplace
    import types

    _write(tmp_path / ".claude-plugin" / "marketplace.json", json.dumps({
        "name": "anthropic-plugins", "owner": "o", "plugins": [],
    }))
    monkeypatch.setenv("TUAN_HOME", str(tmp_path / "tuan-home"))
    args = types.SimpleNamespace(marketplace_cmd="validate", source=str(tmp_path))
    assert _plugin_cmd_marketplace(None, args) == 1


def test_cli_add_list_only(tmp_path: Path, monkeypatch):
    from tuan_cli.cli.cmd_services import _plugin_cmd_marketplace
    import types

    root = _make_fixture(tmp_path)
    monkeypatch.setenv("TUAN_HOME", str(tmp_path / "tuan-home"))
    args = types.SimpleNamespace(marketplace_cmd="add", source=str(root),
                                 plugin=None, list_only=True)
    # 越界条目在 discover 阶段报错, 返回 1 (不安装)
    assert _plugin_cmd_marketplace(None, args) == 1


def test_cli_add_install_e2e(tmp_path: Path, monkeypatch):
    from tuan_cli.cli.cmd_services import (
        _get_plugin_manager,
        _plugin_cmd_marketplace,
    )
    import types

    # 只含合法 relative 插件 (无越界)
    _write(tmp_path / ".claude-plugin" / "marketplace.json", json.dumps({
        "name": "mkt-cli", "owner": "o",
        "plugins": [{"name": "demo-a", "source": "plugin-a"}],
    }))
    _write(tmp_path / "plugin-a" / "plugin.json", json.dumps(
        {"name": "demo-a", "version": "0.1.0", "description": "A"}))
    monkeypatch.setenv("TUAN_HOME", str(tmp_path / "tuan-home"))

    mgr = _get_plugin_manager()
    args = types.SimpleNamespace(marketplace_cmd="add", source=str(tmp_path),
                                 plugin=None, list_only=False)
    assert _plugin_cmd_marketplace(mgr, args) == 0
    # 插件已安装到隔离的 plugins 目录
    installed = tmp_path / "tuan-home" / "plugins" / "demo-a"
    assert installed.is_dir()
    assert (installed / "plugin.json").is_file()


def test_cli_add_filter_plugin(tmp_path: Path, monkeypatch):
    from tuan_cli.cli.cmd_services import (
        _get_plugin_manager,
        _plugin_cmd_marketplace,
    )
    import types

    _write(tmp_path / ".claude-plugin" / "marketplace.json", json.dumps({
        "name": "mkt-cli", "owner": "o",
        "plugins": [
            {"name": "demo-a", "source": "plugin-a"},
            {"name": "demo-b", "source": "plugin-b"},
        ],
    }))
    _write(tmp_path / "plugin-a" / "plugin.json", json.dumps(
        {"name": "demo-a", "version": "0.1.0"}))
    _write(tmp_path / "plugin-b" / "plugin.json", json.dumps(
        {"name": "demo-b", "version": "0.1.0"}))
    monkeypatch.setenv("TUAN_HOME", str(tmp_path / "tuan-home"))

    mgr = _get_plugin_manager()
    args = types.SimpleNamespace(marketplace_cmd="add", source=str(tmp_path),
                                 plugin=["demo-b"], list_only=False)
    assert _plugin_cmd_marketplace(mgr, args) == 0
    assert (tmp_path / "tuan-home" / "plugins" / "demo-b").is_dir()
    # demo-a 未安装 (被过滤)
    assert not (tmp_path / "tuan-home" / "plugins" / "demo-a").exists()
