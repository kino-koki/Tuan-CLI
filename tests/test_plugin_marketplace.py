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
    check_sha256_pin,
    describe_source,
    discover_plugins,
    fetch_entry_source,
    load_marketplace,
    marketplace_root_from_manifest_file,
    normalize_pin,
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


# ---------------------------------------------------------------------------
# parser 树可达性 (真注册者 kernel_models.py, 防"接错文件"回归)
# ---------------------------------------------------------------------------
def test_parser_plugin_marketplace_reachable():
    """`tuan plugin marketplace add|validate` 必须从 build_parser 可达。

    曾误接到 parser_commands.py 的旧内联 plugin 块 (被 _DedupSub 跳过),
    导致 CLI 报无效子命令。此测试锁定真注册者 kernel_models.py。
    """
    from tuan_cli.cli.parser import build_parser

    parser = build_parser()
    args = parser.parse_args(["plugin", "marketplace", "validate", "some/path"])
    assert args.plugin_cmd == "marketplace"
    assert args.marketplace_cmd == "validate"
    assert args.source == "some/path"

    args = parser.parse_args(
        ["plugin", "marketplace", "add", "url", "--list-only"])
    assert args.plugin_cmd == "marketplace"
    assert args.marketplace_cmd == "add"
    assert args.source == "url"
    assert args.list_only is True


def test_parser_plugin_marketplace_rejects_bad_sub():
    """未知 marketplace 子命令应由 argparse 拒绝 (required=True)。"""
    from tuan_cli.cli.parser import build_parser

    parser = build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args(["plugin", "marketplace", "bogus"])


# ---------------------------------------------------------------------------
# sha256 pin (来源固定)
# ---------------------------------------------------------------------------
def test_normalize_pin():
    assert normalize_pin("") == ""
    assert normalize_pin("  ").strip() == "" or normalize_pin("  ") == ""
    assert normalize_pin("sha256:" + "a" * 64) == "a" * 64
    assert normalize_pin("A" * 64) == "a" * 64
    with pytest.raises(MarketplaceError):
        normalize_pin("not-a-hash")
    with pytest.raises(MarketplaceError):
        normalize_pin("sha256:short")


def test_check_sha256_pin_match():
    import hashlib
    data = b"hello plugin"
    digest = hashlib.sha256(data).hexdigest()
    assert check_sha256_pin(data, digest) == digest


def test_check_sha256_pin_mismatch():
    import hashlib
    data = b"hello plugin"
    wrong = hashlib.sha256(b"other").hexdigest()
    with pytest.raises(MarketplaceError) as ei:
        check_sha256_pin(data, wrong)
    assert "校验失败" in str(ei.value)


def test_entry_pin_parsed_from_sha256_key():
    e = PluginEntry.from_dict(
        {"name": "x", "source": "sub", "sha256": "ab" * 32})
    assert e.pin == "ab" * 32
    e2 = PluginEntry.from_dict({"name": "x", "source": "sub", "pin": "cd" * 32})
    assert e2.pin == "cd" * 32


def test_validate_rejects_bad_pin_format():
    m = MarketplaceManifest.from_dict(
        {"name": "mkt", "owner": "o",
         "plugins": [{"name": "a", "source": "sub", "sha256": "not-hex"}]})
    ok, msgs = validate_marketplace(m)
    assert not ok
    assert any("sha256 pin 格式非法" in x for x in msgs)


def test_fetch_entry_source_url_pin_ok(tmp_path: Path):
    """url 源 + 正确 pin: 下载校验通过并解压出插件目录。"""
    import hashlib
    import zipfile

    # 造插件目录 → 打成 zip → file:// URL
    plugin_dir = tmp_path / "plug"
    plugin_dir.mkdir()
    _write(plugin_dir / "plugin.json", json.dumps(
        {"name": "pin-plugin", "version": "0.1.0"}))
    zip_path = tmp_path / "plug.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        for f in plugin_dir.rglob("*"):
            zf.write(f, f.relative_to(plugin_dir))
    digest = hashlib.sha256(zip_path.read_bytes()).hexdigest()

    entry = PluginEntry.from_dict({
        "name": "pin-plugin",
        "source": {"source": "url", "url": f"file://{zip_path.as_posix()}"},
        "sha256": digest,
    })
    dest = tmp_path / "out"
    dest.mkdir()
    plugin_root = fetch_entry_source(entry, dest, root=tmp_path)
    assert plugin_root.is_dir()
    assert (plugin_root / "plugin.json").is_file()


def test_fetch_entry_source_url_pin_mismatch(tmp_path: Path):
    """url 源 + 错误 pin: 抛 MarketplaceError, 不产出插件。"""
    import hashlib
    import zipfile

    plugin_dir = tmp_path / "plug"
    plugin_dir.mkdir()
    _write(plugin_dir / "plugin.json", json.dumps(
        {"name": "pin-plugin", "version": "0.1.0"}))
    zip_path = tmp_path / "plug.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        for f in plugin_dir.rglob("*"):
            zf.write(f, f.relative_to(plugin_dir))
    wrong = hashlib.sha256(b"totally different").hexdigest()

    entry = PluginEntry.from_dict({
        "name": "pin-plugin",
        "source": {"source": "url", "url": f"file://{zip_path.as_posix()}"},
        "sha256": wrong,
    })
    dest = tmp_path / "out"
    dest.mkdir()
    with pytest.raises(MarketplaceError) as ei:
        fetch_entry_source(entry, dest, root=tmp_path)
    assert "sha256 校验失败" in str(ei.value)
