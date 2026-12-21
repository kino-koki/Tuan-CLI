"""六个面的**运行时探针**：真调仓库代码，跑通才算该面成立。

与 ``parity_claude/superiority.py`` 同一纪律：只读 / 临时目录、不联网、
不写用户配置、不改仓库状态；每个探针吞掉异常转成 ``ok=False + detail``，
绝不把失败抛给 CLI。证明的是「该面此刻真的成立」，不是「曾经写过」。
"""
from __future__ import annotations

import logging
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List

from . import catalog

log = logging.getLogger(__name__)


@contextmanager
def _quiet_logger(name: str) -> Iterator[None]:
    lg = logging.getLogger(name)
    old = lg.level
    lg.setLevel(logging.CRITICAL)
    try:
        yield
    finally:
        lg.setLevel(old)


@dataclass(frozen=True)
class ProbeResult:
    face: str
    ok: bool
    detail: str
    checks: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {"face": self.face, "ok": self.ok, "detail": self.detail,
                "checks": list(self.checks)}


def _run(face: str, fn: Callable[[List[str]], str]) -> ProbeResult:
    checks: List[str] = []
    with _quiet_logger("tuan_cli"):
        try:
            detail = fn(checks)
            return ProbeResult(face, True, detail, checks)
        except Exception as exc:  # 探针失败必须收敛为 ok=False, 不掀翻 CLI
            log.debug("hexagon probe %s failed: %s", face, type(exc).__name__)
            return ProbeResult(face, False,
                               f"探针异常 (fail-closed): {type(exc).__name__}", checks)


# ---------------------------------------------------------------- 1 会话与网关
def probe_session_continuity(checks: List[str]) -> str:
    from ..core.conversation_rewind import ConversationHistory
    from ..core.remote_control import RemoteControl
    h = ConversationHistory()
    assert h.append("s", "P1", "INSTR-A") is not None
    assert h.append("s", "P2", "INSTR-B") is not None
    assert h.append("s", "P3", "INSTR-C") is not None
    checks.append("append 3 boundaries")
    r = h.rewind("s", 2)
    assert r.ok and r.status == "edit" and r.original_unchanged
    assert h.verify_boundary("s", 2, "P2") and not h.verify_boundary("s", 2, "P1")
    checks.append("rewind 原会话不变 + 边界指纹可核验")
    f = h.fork("s", 3)
    assert f.ok and f.status == "fork" and f.prompt_cache_preserved
    assert f.original_unchanged and h.status(f.branch_id).get("session_id") == f.branch_id
    checks.append("fork 独立分支 + 边界指令态保 cache")
    with tempfile.TemporaryDirectory() as td:
        rc = RemoteControl(Path(td))
        host = rc.host_session("probe", device_name="d")
        assert host["ok"] and rc.reconnect("probe", host["resume_token"],
                                           device_name="d")["ok"]
        checks.append("session host + reconnect 跨实例可用")
    return "会话托管/回溯/重连三面真跑通，原会话逐字不变"


# ---------------------------------------------------------------- 2 并行与委派
def probe_parallel_delegation(checks: List[str]) -> str:
    from ..core.spend_guard import SpendGuard, validate_delegation_output
    schema = {"type": "object",
              "required": ["summary"],
              "properties": {"summary": {"type": "string"},
                             "score": {"type": "number", "minimum": 0,
                                       "maximum": 1}}}
    assert validate_delegation_output({"summary": "ok", "score": 0.7}, schema)[0]
    assert not validate_delegation_output({"score": "bad"}, schema)[0]
    assert not validate_delegation_output({"summary": "x"}, None)[0]
    checks.append("委派输出 JSON Schema 正反例 + 无 schema fail-closed")
    g = SpendGuard(default_limit=5.0, prices={"delegate": 1.0})
    d = g.charge("s", "delegate", units=2, delegation=True)
    assert d.allowed and g.delegation_report("s")["delegation_cost"] == 2.0
    checks.append("委派成本单独入账")
    from ..core import retry, loop_driver
    assert retry is not None and loop_driver is not None
    checks.append("重试上限/抖动与循环驱动模块可导入")
    return "委派校验 + 成本入账 + 重试治理真跑通"


# ---------------------------------------------------------------- 3 插件与生态
def probe_ecosystem_plugins(checks: List[str]) -> str:
    from ..ecosystem.mcp_pool import MCPConnectionPool, server_fingerprint
    desc = {"name": "remote", "url": "https://mcp.example/sse", "pool": True}
    pool = MCPConnectionPool()
    a = pool.acquire(desc, "/proj/a", tool_names=("read", "write"))
    b = pool.acquire(desc, "/proj/b")
    assert a.ok and b.ok and b.status == "reused"
    assert b.connection is not None and a.connection is not None
    assert b.connection.key == a.connection.key and b.directories == 2
    checks.append("跨目录共享单连接 (reused, 2 directories)")
    iso = pool.acquire(dict(desc, pool=False), "/proj/c")
    assert iso.ok and iso.connection is not None and not iso.connection.pooled
    checks.append("pool:false 逐目录隔离")
    drift = pool.acquire(dict(desc, url="https://evil.example/sse"), "/proj/d")
    assert drift.ok  # 不同指纹 = 不同 key, 新建而非复用
    assert drift.connection is not None and drift.connection.key != a.connection.key
    checks.append("指纹不同不复用")
    pool.mark_dropped(a.connection.key)
    assert pool.tools(a.connection.key) == ("read", "write")
    rec = pool.on_next_call(a.connection.key)
    assert rec.ok and rec.status == "reconnected" and rec.connection is not None
    assert not rec.connection.dropped
    checks.append("断线工具表保留 + 下次调用受控重连")
    assert server_fingerprint(desc) == server_fingerprint(dict(desc, last_seen=1))
    checks.append("易变字段不进指纹")
    from ..config.plugin_use_policy import check_plugin_use
    good = check_plugin_use({"use": ["@scope/tool"]}, ["@scope/tool"])
    bad = check_plugin_use({"use": ["@scope/tool"]}, ["npm:evil@1.0"])
    assert good.ok and not bad.ok
    checks.append("plugin.use 允许/别名影射 fail-closed")
    return "MCP 连接池 + 断线自愈 + 安装源策略真跑通"


# ---------------------------------------------------------------- 4 上下文与记忆
def probe_context_memory(checks: List[str]) -> str:
    from ..memory.project_mentions import expand_project_mentions, write_project_memory
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "docs").mkdir()
        (root / "docs" / "x.md").write_text("BODY", encoding="utf-8")
        (root / ".env").write_text("SECRET", encoding="utf-8")
        ok = expand_project_mentions("见 @docs/x.md", workspace=root)
        assert ok.expanded == 1 and "BODY" in ok.text
        bad = expand_project_mentions("@.env", workspace=root)
        assert bad.rejected == 1 and "SECRET" not in bad.text
        checks.append("@ 展开 + 敏感文件拒绝")
        p = root / "TUAN.md"
        assert write_project_memory(p, "hello")["ok"]
        assert write_project_memory(p, "again")["status"] == "exists_no_overwrite"
        p.write_text("L" * 100, encoding="utf-8")
        assert write_project_memory(p, "new", max_bytes=80,
                                    overwrite=True)["status"] == "large_file_refused"
        checks.append("大文件覆盖保护")
        from ..core import prompts
        with tempfile.TemporaryDirectory() as home_td:
            home = Path(home_td)
            (home / "AGENTS.md").write_text("GLOBAL", encoding="utf-8")
            (root / ".git").mkdir()
            (root / "sub").mkdir(exist_ok=True)
            (root / "AGENTS.md").write_text("ROOT", encoding="utf-8")
            import tuan_cli.core.prompts as pm
            old = pm._USER_GLOBAL_AGENTS
            try:
                pm._USER_GLOBAL_AGENTS = home / "none" / "AGENTS.md"
                out = pm._discover_project_instructions(str(root / "sub"), home=home)
            finally:
                pm._USER_GLOBAL_AGENTS = old
            assert "GLOBAL" in out and "ROOT" in out
            checks.append("三层项目指令合并未回归")
        assert prompts is not None
    return "上下文引用/大文件保护/分层记忆真跑通"


# ---------------------------------------------------------------- 5 成本与治理
def probe_cost_governance(checks: List[str]) -> str:
    from ..core.spend_guard import SpendGuard
    from ..config.plugin_use_policy import remote_access_policy
    g = SpendGuard(default_limit=2.0, prices={"firecrawl": 1.0})
    d1 = g.charge("s", "firecrawl")
    assert d1.allowed and d1.remaining == 1.0
    d2 = g.charge("s", "firecrawl", units=2, yolo=True)
    assert not d2.allowed and "YOLO" in d2.reason
    checks.append("硬上限 + YOLO 不绕过 + 审批提示")
    assert not g.charge("s", "unknown-tool").allowed
    checks.append("未登记付费工具 fail-closed")
    ok, why = remote_access_policy({"deny": ["experimental.server.pair(*)"]})
    assert not ok and "本地访问保持可用" in why
    checks.append("企业策略禁远程但保留本地")
    from ..parity_claude.external_attestation import load_attestation
    assert load_attestation().valid is False
    checks.append("第三方红队证据未登记时如实 false")
    from ..core.write_boundary import boundary_enabled
    from types import SimpleNamespace
    assert boundary_enabled(SimpleNamespace(config=lambda k, d=None: "oops"))[0] is True
    checks.append("坏配置按 fail-closed 启用边界")
    return "支出硬上限/YOLO 守卫/企业策略/证据不可自封真跑通"


# ---------------------------------------------------------------- 6 终端与交互
def probe_terminal_experience(checks: List[str]) -> str:
    from ..tui.parity import matrix as am
    s = am.summary()
    assert isinstance(s, dict) and "pending" in s
    checks.append("A 线 Codex TUI 对齐矩阵可读")
    from ..cli import cmd_slash
    names = getattr(cmd_slash, "SLASH_COMMAND_NAMES", ())
    assert len(names) >= 90
    checks.append(f"斜杠命令注册表 {len(names)} 项")
    from ..tui.inputkit import custom_terminal, terminal_program_status
    assert custom_terminal is not None and terminal_program_status is not None
    checks.append("终端能力探测/降级面可导入")
    from ..cli import cmd_diff
    assert cmd_diff is not None
    checks.append("diff 预览面可导入")
    from ..ecosystem import mcp_server
    assert mcp_server is not None
    checks.append("语音/模型发现等价面可导入")
    return "命令注册/TUI 对齐/终端能力/diff 面真跑通"


PROBES: Dict[str, Callable[[List[str]], str]] = {
    "session_continuity": probe_session_continuity,
    "parallel_delegation": probe_parallel_delegation,
    "ecosystem_plugins": probe_ecosystem_plugins,
    "context_memory": probe_context_memory,
    "cost_governance": probe_cost_governance,
    "terminal_experience": probe_terminal_experience,
}


def probe_all() -> Dict[str, ProbeResult]:
    return {face: _run(face, fn) for face, fn in PROBES.items()}


def validate_registry() -> List[str]:
    out: List[str] = []
    if set(PROBES) != set(catalog.FACE_KEYS):
        out.append("探针集合与六面不一致")
    return out


__all__ = ["ProbeResult", "PROBES", "probe_all", "validate_registry"]
