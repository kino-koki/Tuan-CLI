# -*- coding: utf-8 -*-
"""B7 八项真补齐回归: 市场/sha256 固定/owner 通配/init-validate/plugin LSP/
LSP client/符号导航/ultrareview 信任门控。

核销: 策略 fail-closed、zip 内容固定与 zip-slip、跨命令真接线、LSP 协议
真跑、绝不冒充语义、信任门控绝不绕过, 以及 8 条 catalog 翻 aligned。
"""
from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest

from tuan_cli.codeintel.lsp_client import LspClient, decode_frames, encode_frame
from tuan_cli.codeintel.plugin_lsp import (
    LspSpec, build_client, list_plugin_lsp, lsp_spec_from_manifest,
)
from tuan_cli.codeintel.symbols import SymbolIndex, fallback_from_source
from tuan_cli.codeintel.ultrareview import ultrareview
from tuan_cli.ecosystem.marketplace import (
    MarketplaceClient, MarketplaceEntry, MarketplaceError, MarketplacePolicy,
    extract_pinned_archive, owner_wildcard_match, verify_archive_sha,
)
from tuan_cli.ecosystem.scaffold import eval_plugin, init_plugin, validate_plugin


# ================================================================ 策略 / 通配
def test_owner_wildcard_semantics():
    assert owner_wildcard_match("kino-koki/*", "kino-koki/Tuan-Skills") is True
    assert owner_wildcard_match("kino-koki/*", "other/repo") is False
    assert owner_wildcard_match("*", "any/repo") is True
    assert owner_wildcard_match("kino-koki/Tuan-Skills", "kino-koki/Tuan-Skills") is True
    assert owner_wildcard_match("kino-koki/Tuan-Skills", "kino-koki/Other") is False
    assert owner_wildcard_match("kino-koki", "kino-koki/Any") is True
    for bad in ("*/repo", "kino*/x", "", "kino-koki/**"):
        with pytest.raises(MarketplaceError):
            owner_wildcard_match(bad, "kino-koki/repo")


def test_policy_blocked_beats_strict_and_strict_is_fail_closed():
    p = MarketplacePolicy(strict_known=["kino-koki/*"], blocked=["evil/*"])
    assert p.check("kino-koki/repo")["allowed"] is True
    assert p.check("evil/repo")["reason"] == "blocked_marketplace"
    assert p.check("other/repo")["reason"] == "not_in_strict_known"
    assert p.check("bad")["reason"] == "invalid_source"
    assert MarketplacePolicy().check("other/repo")["allowed"] is True


def test_invalid_pattern_never_silently_allows():
    p = MarketplacePolicy(strict_known=["*/repo"])
    # 坏 pattern 在 strict 里应造成「不匹配」→ 拒绝, 而不是静默放行
    assert p.check("kino-koki/repo")["allowed"] is False
    assert p.status()["wildcards_supported"] == "owner/*"


# ================================================================ 发现 / sha256 固定
def _registry(payload, source="kino-koki/Market"):
    return {"url": f"https://raw.githubusercontent.com/{source}/main/registry.json",
            "bytes": json.dumps(payload).encode("utf-8"), "source": source}


def _zip_bytes(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for n, c in files.items():
            zf.writestr(n, c)
    return buf.getvalue()


def _entry(name="demo", sha="", source="kino-koki/Market", path="plugins/demo"):
    return MarketplaceEntry(name=name, source=source, version="1.0.0",
                            path=path, sha256=sha)


def test_verify_archive_sha_truth_table():
    data = b"zipbytes"
    good = hashlib.sha256(data).hexdigest()
    assert verify_archive_sha(data, good) == good
    assert verify_archive_sha(data, "sha256:" + good) == good
    for bad in ("", "deadbeef", "g" * 64, hashlib.sha256(b"other").hexdigest()):
        with pytest.raises(MarketplaceError):
            verify_archive_sha(data, bad)
    with pytest.raises(MarketplaceError):
        verify_archive_sha(b"", good)


def test_extract_pinned_archive_and_zip_slip(tmp_path):
    z = _zip_bytes({"repo-main/plugins/demo/SKILL.md": "skill",
                    "repo-main/plugins/demo/plugin.json": "{}"})
    sha = hashlib.sha256(z).hexdigest()
    res = extract_pinned_archive(z, sha, tmp_path / "out", subpath="plugins/demo")
    assert res["ok"] and res["digest"] == sha and res["files"] == 2
    assert (tmp_path / "out" / "SKILL.md").is_file()
    evil = _zip_bytes({"../escape.txt": "x", "repo-main/a.md": "a"})
    esha = hashlib.sha256(evil).hexdigest()
    with pytest.raises(MarketplaceError) as e:
        extract_pinned_archive(evil, esha, tmp_path / "evil", subpath="")
    assert "zip-slip" in str(e.value) or "归档解压失败" in str(e.value)
    assert not (tmp_path / "escape.txt").exists()


def test_discover_filters_by_policy_and_degrades_honestly(tmp_path):
    reg = _registry({"plugins": [
        {"name": "ok", "source": "kino-koki/A", "sha256": "a" * 64},
        {"name": "bad", "source": "evil/B", "sha256": "b" * 64}]})
    fetched = {}
    def fetch(url):
        fetched[url] = True
        return reg["bytes"] if url == reg["url"] else None
    c = MarketplaceClient(tmp_path / "plugins",
                          policy=MarketplacePolicy(strict_known=["kino-koki/*"],
                                                   blocked=["evil/*"]),
                          fetcher=fetch)
    d = c.discover(reg["url"], source=reg["source"])
    assert d["status"] == "ok" and len(d["entries"]) == 1
    assert d["entries"][0]["name"] == "ok" and fetched
    assert c.discover(reg["url"], source="evil/Market")["status"] == "blocked_marketplace"
    def offline(_u):
        return None
    c2 = MarketplaceClient(tmp_path / "p", fetcher=offline)
    assert c2.discover(reg["url"], source=reg["source"])["degraded"] is True
    def broken(_u):
        return b"{broken"
    c3 = MarketplaceClient(tmp_path / "p", fetcher=broken)
    assert c3.discover(reg["url"], source=reg["source"])["status"] == "bad_registry"


def test_install_requires_real_sha256_pin_and_rejects_drift(tmp_path):
    z = _zip_bytes({"repo-main/plugins/demo/SKILL.md": "v1"})
    sha = hashlib.sha256(z).hexdigest()
    c = MarketplaceClient(tmp_path / "plugins", fetcher=lambda _u: z)
    assert c.install(_entry())["status"] == "missing_sha256_pin"
    r = c.install(_entry(sha=sha))
    assert r["ok"] and r["status"] == "installed" and r["digest"] == sha
    pin = json.loads((tmp_path / "plugins" / "demo" / ".pinned.json").read_text())
    assert pin["sha256"] == sha and pin["source"] == "kino-koki/Market"
    # 内容漂移但 pin 字符串不变 → 校验失败, 不落盘
    c2 = MarketplaceClient(tmp_path / "plugins", fetcher=lambda _u: z + b"MUTATED")
    r2 = c2.install(_entry(sha=sha))
    assert r2["ok"] is False and r2["status"] == "pin_or_archive_rejected"
    assert "sha256 不匹配" in r2["reason"]
    st = c.status()
    assert st["install_hook"] == "never_executed" and st["auto_approve"] is False


def test_update_is_honest_about_up_to_date(tmp_path):
    z = _zip_bytes({"repo-main/plugins/demo/SKILL.md": "v1"})
    sha = hashlib.sha256(z).hexdigest()
    c = MarketplaceClient(tmp_path / "plugins", fetcher=lambda _u: z)
    c.install(_entry(sha=sha))
    assert c.update(_entry(sha=sha))["status"] == "up_to_date"
    c2 = MarketplaceClient(tmp_path / "plugins", fetcher=lambda _u: z)
    new_sha = hashlib.sha256(z + b"x").hexdigest()
    assert c2.update(_entry(sha=new_sha))["status"] == "pin_or_archive_rejected"


def test_default_fetcher_is_https_only():
    from tuan_cli.ecosystem.marketplace import _default_fetcher
    with pytest.raises(MarketplaceError):
        _default_fetcher("http://example.com/x")


# ================================================================ 脚手架 / 校验
def test_init_creates_compliant_skeleton_without_overwrite(tmp_path):
    r = init_plugin(tmp_path, "myplug", description="demo")
    assert r["ok"] and r["hook"] == "never_executed"
    v = validate_plugin(Path(r["path"]))
    assert v["ok"] is True, v["issues"]
    assert v["manifest"]["name"] == "myplug" and v["manifest"]["domains"] == ["files.read"]
    (Path(r["path"]) / "SKILL.md").write_text("KEEP", encoding="utf-8")
    r2 = init_plugin(tmp_path, "myplug")
    assert "SKILL.md" in r2["skipped"]
    assert (Path(r["path"]) / "SKILL.md").read_text() == "KEEP"
    assert init_plugin(tmp_path, "bad/name")["ok"] is False


def test_validate_rejects_traversal_unknown_domain_bad_semver(tmp_path):
    d = tmp_path / "p"
    d.mkdir()
    (d / "plugin.json").write_text(json.dumps({
        "name": "p", "version": "nope",
        "skills": [{"name": "s", "path": "../../etc/passwd"}]}), encoding="utf-8")
    (d / "INTEGRITY.json").write_text(json.dumps({
        "permission_domains": ["files.read", "evil.superuser"]}), encoding="utf-8")
    v = validate_plugin(d)
    assert v["ok"] is False
    assert any("semver" in i for i in v["issues"])
    assert any("非法路径" in i or "路径越界" in i for i in v["issues"])
    assert any("未知权限域" in i for i in v["issues"])
    assert validate_plugin(tmp_path / "missing")["status"] == "not_a_directory"


def test_validate_checks_lsp_declaration_shape(tmp_path):
    d = tmp_path / "p"; d.mkdir()
    (d / "plugin.json").write_text(json.dumps({
        "name": "p", "version": "1.0.0", "skills": [],
        "metadata": {"lsp": {"command": 123}}}), encoding="utf-8")
    assert any("command" in i for i in validate_plugin(d)["issues"])
    (d / "plugin.json").write_text(json.dumps({
        "name": "p", "version": "1.0.0", "skills": [],
        "metadata": {"lsp": {"command": "pyright-langserver --stdio"}}}), encoding="utf-8")
    v = validate_plugin(d)
    assert v["manifest"]["lsp_declared"] is True and v["ok"] is True


def test_eval_is_static_and_never_executes_hooks(tmp_path):
    r = init_plugin(tmp_path, "p")
    e = eval_plugin(Path(r["path"]))
    assert e["executed_hooks"] == 0 and e["network"] is False
    assert "静态评估" in e["honest"] and e["digest"].startswith("sha256:")


# ================================================================ LSP client
class ScriptedTransport:
    """协议级假传输: 按请求方法返回预置响应/通知 (真跑请求编排)。"""
    def __init__(self, responses=None, notifications=None):
        self.responses = responses or {}
        self.q = list(notifications or [])
        self.sent = []
        self.closed = False

    def send(self, obj):
        self.sent.append(obj)
        r = self.responses.get(obj.get("method"))
        if r is not None:
            self.q.append({"jsonrpc": "2.0", "id": obj.get("id"), "result": r})

    def recv(self, timeout=0.1):
        return self.q.pop(0) if self.q else None

    def close(self):
        self.closed = True


def test_frame_roundtrip_and_half_packet():
    f = encode_frame({"jsonrpc": "2.0", "id": 1, "method": "x"})
    assert f.startswith(b"Content-Length: ")
    msgs, rest = decode_frames(f[:10])
    assert msgs == [] and rest == f[:10]
    msgs, rest = decode_frames(f + b"Content-Length: 2\r\n\r\n{}")
    assert len(msgs) == 2 and msgs[0]["id"] == 1
    bad, _ = decode_frames(b"Content-Length: xyz\r\n\r\njunk" + f)
    assert bad == [{"jsonrpc": "2.0", "id": 1, "method": "x"}]


def test_lsp_client_real_protocol_flow():
    t = ScriptedTransport(
        responses={"initialize": {"capabilities": {"documentSymbolProvider": True}},
                   "textDocument/documentSymbol": [{"name": "f", "kind": 12,
                                                    "range": {"start": {"line": 1, "character": 0},
                                                              "end": {"line": 1, "character": 9}}}],
                   "textDocument/definition": [{"uri": "file:///a.py",
                                                "range": {"start": {"line": 3, "character": 2},
                                                          "end": {"line": 3, "character": 5}}}]},
        notifications=[{"jsonrpc": "2.0", "method": "textDocument/publishDiagnostics",
                        "params": {"uri": "file:///a.py", "diagnostics": [
                            {"severity": 1, "message": "type error"},
                            {"severity": 2, "message": "warning"}]}}])
    c = LspClient(t, workspace="/tmp/ws")
    assert c.available and not c.status()["initialized"]
    init = c.initialize()
    assert init["ok"] and init["capabilities"]["documentSymbolProvider"] is True
    assert c.document_symbols("file:///a.py")[0]["name"] == "f"
    assert c.definition("file:///a.py", 1, 4)[0]["uri"] == "file:///a.py"
    assert len(c.diagnostics("file:///a.py")) == 2
    assert c.status()["notifications"] >= 1
    c.shutdown()
    assert c.status()["closed"] is True and t.closed is True
    assert any(m.get("method") == "initialized" for m in t.sent)
    assert any(m.get("method") == "exit" for m in t.sent)


def test_lsp_client_fail_closed_without_transport():
    c = LspClient()
    assert c.initialize()["status"] == "no_transport"
    assert c.document_symbols("file:///a") == []
    assert c.status()["network"] is False


# ================================================================ 插件 LSP 声明
def test_lsp_spec_from_manifest_argv_and_bad_shapes():
    r = lsp_spec_from_manifest({"name": "p", "metadata": {
        "lsp": {"command": "pyright-langserver --stdio", "languages": ["python"]}}})
    assert r["ok"] and r["spec"].command == ["pyright-langserver", "--stdio"]
    assert r["spec"].languages == ["python"]
    assert lsp_spec_from_manifest({"name": "p"})["reason"] == "未声明 metadata.lsp"
    assert not lsp_spec_from_manifest({"metadata": {"lsp": {"command": 7}}})["ok"]
    assert not lsp_spec_from_manifest({"metadata": {"lsp": {"command": "a" * 600}}})["ok"]


def test_list_plugin_lsp_and_build_client_is_explicit(tmp_path):
    d = tmp_path / "plug"; d.mkdir()
    (d / "plugin.json").write_text(json.dumps({
        "name": "plug", "version": "1.0.0",
        "metadata": {"lsp": {"command": "echo hi"}}}), encoding="utf-8")
    rows = list_plugin_lsp(tmp_path)
    assert len(rows) == 1 and rows[0]["status"] == "declared"
    with patch("tuan_cli.codeintel.lsp_client.StdioTransport",
               return_value=ScriptedTransport(responses={"initialize": {"capabilities": {}}})) as sp:
        r = build_client(LspSpec(plugin="plug", command=["echo", "hi"]),
                         workspace=str(tmp_path))
        assert r["ok"] and r["status"] == "running"
        sp.assert_called_once()
        r["client"].shutdown()
    assert build_client(None, workspace=str(tmp_path))["status"] == "bad_spec"


# ================================================================ 符号导航
def test_symbol_index_flattens_hierarchy_and_navigates():
    t = ScriptedTransport(
        responses={"initialize": {"capabilities": {}},
                   "textDocument/documentSymbol": [
                       {"name": "Cls", "kind": 5,
                        "range": {"start": {"line": 0, "character": 0},
                                  "end": {"line": 9, "character": 0}},
                        "children": [{"name": "method", "kind": 6,
                                      "range": {"start": {"line": 2, "character": 4},
                                                "end": {"line": 2, "character": 10}}}]}],
                   "textDocument/definition": [{"uri": "file:///a.py",
                                                "targetUri": "file:///b.py",
                                                "targetRange": {"start": {"line": 7, "character": 1},
                                                                "end": {"line": 7, "character": 3}}}]},
        notifications=[{"jsonrpc": "2.0", "method": "textDocument/publishDiagnostics",
                        "params": {"uri": "file:///a.py", "diagnostics": [
                            {"severity": 1, "message": "type error"},
                            {"severity": 3, "message": "hint"}]}}])
    c = LspClient(t, workspace="/tmp"); c.initialize()
    idx = SymbolIndex(c)
    r = idx.load("file:///a.py")
    assert r["loaded"] == 2
    assert idx.find("method")[0]["container"] == "Cls"
    assert idx.goto_definition("file:///a.py", 2, 5)["targets"][0]["uri"] == "file:///b.py"
    assert len(idx.live_type_errors("file:///a.py")) == 1
    assert idx.status()["degraded"] is False
    c.shutdown()


def test_symbol_index_reload_replaces_and_fallback_is_honest(tmp_path):
    f = tmp_path / "a.py"
    f.write_text("def alpha():\n    pass\nclass Beta:\n    pass\n", encoding="utf-8")
    idx = SymbolIndex()
    assert idx.load("file:///a")["status"] == "no_lsp_client"
    assert idx.status()["degraded"] is True
    rows = fallback_from_source(f)
    assert len(rows) == 2 and all(r["degraded"] is True for r in rows)
    assert rows[0]["name"] == "alpha" and rows[1]["name"] == "Beta"


# ================================================================ ultrareview
def test_ultrareview_gate_rejects_untrusted_and_never_degrades(tmp_path):
    r = ultrareview(str(tmp_path), home=tmp_path.parent / (tmp_path.name + "_home"),
                    review_fn=lambda *_a: {"score": 100})
    assert r["ok"] is False and r["status"] == "workspace_not_trusted"
    assert "不偷偷降级" not in str(r) and "hint" in r


def test_ultrareview_explicit_trust_elevates_then_reviews(tmp_path):
    calls = []
    r = ultrareview(str(tmp_path), trust_workspace=True, home=tmp_path.parent / (tmp_path.name + "_home"),
                    review_fn=lambda ws, files, cats: calls.append((ws, cats)) or {"score": 91})
    assert r["ok"] is True and r["trust_elevated"] is True
    assert r["level"] == "trusted" and r["report"]["score"] == 91
    assert calls and calls[0][0] == str(tmp_path)
    assert r["shell_executed"] is False and r["network"] is False
    # 第二次不显式同意: 深度层写索引改变了工作区敏感面 → 信任衰减如实生效,
    # 门控拒绝且不偷偷降级 (这正是 --trust-workspace 不绕过信任的证据)。
    r2 = ultrareview(str(tmp_path), home=tmp_path.parent / (tmp_path.name + "_home"),
                     review_fn=lambda *_a: {"score": 92})
    assert r2["ok"] is False and r2["status"] == "workspace_not_trusted"


def test_ultrareview_review_failure_is_structured(tmp_path):
    def boom(*_a):
        raise RuntimeError("bad")
    r = ultrareview(str(tmp_path), trust_workspace=True, home=tmp_path.parent / (tmp_path.name + "_home"),
                    review_fn=boom)
    assert r["status"] == "review_failed" and r["reason"] == "RuntimeError"


# ================================================================ CLI 接线 / catalog
def test_cli_wiring_is_real_in_both_parsers():
    root = Path(__file__).resolve().parent.parent
    # v51: 命令面已拆到 subcommands/, 两个 parser 文件各自负责不同子命令,
    # 不再是「同一份接线复制两份」。改为: 每个文件都有真实 add_parser 调用,
    # 关键命令在两文件的并集里可定位 (仍不许只写在 cmd_ 里没进 parser)。
    sources = []
    for f in ("tuan_cli/cli/parser_commands.py",
              "tuan_cli/cli/subcommands/kernel_models.py"):
        s = (root / f).read_text(encoding="utf-8")
        assert "add_parser(" in s, f
        sources.append(s)
    joined = "\n".join(sources)
    assert 'add_parser("marketplace"' in joined
    assert 'add_parser("plugin-validate"' in joined
    e = (root / "tuan_cli/cli/cmd_ecosystem.py").read_text(encoding="utf-8")
    assert "_cmd_marketplace" in e and "_cmd_plugin_eval" in e
    p = (root / "tuan_cli/cli/parser_commands.py").read_text(encoding="utf-8")
    assert '"--ultrareview"' in p and '"--trust-workspace"' in p
    r = (root / "tuan_cli/cli/cmd_review_cli.py").read_text(encoding="utf-8")
    assert "ultrareview(" in r and "trust_workspace=" in r


@pytest.mark.parametrize("name", ["plugin_marketplace", "plugin_sha256_pin",
                                  "plugin_owner_wildcard", "plugin_init_validate",
                                  "plugin_lsp", "lsp", "symbols_navigation",
                                  "ultrareview"])
def test_catalog_b7_items_are_aligned(name):
    from tuan_cli.parity_claude import catalog as c, evidence
    m = next(x for x in c.MODULES if x.name == name)
    assert m.status == c.STATUS_ALIGNED
    assert evidence.missing_paths(m) == []
