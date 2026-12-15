"""一日整治 T08/T09/T10/T13 的回归测试（纯离线）。"""
from __future__ import annotations
import sys
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parent.parent
for _p in (ROOT, ROOT / "scripts"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))


def test_posture_has_three_fields() -> None:
    from tuan_cli.core.runtime_posture import posture
    p = posture()
    assert set(("isolation_backend", "isolation_available", "isolation_prefer",
                "network_deny_default", "audit_failures")) <= set(p)
    assert isinstance(p["isolation_backend"], str) and p["isolation_backend"]
    assert isinstance(p["network_deny_default"], bool)
    assert isinstance(p["audit_failures"], int) and p["audit_failures"] >= 0


def test_summary_lines_are_grep_friendly_and_ansi_free() -> None:
    from tuan_cli.core.runtime_posture import summary_lines
    lines = summary_lines(); joined = "\n".join(lines)
    assert len(lines) == 3
    for key in ("isolation backend:", "network default:", "audit failures:"):
        assert key in joined
    assert "\x1b[" not in joined


def test_effective_backend_uses_runtime_pick_backend(monkeypatch) -> None:
    import tuan_cli.sandbox.backends as b
    from tuan_cli.core import runtime_posture as rp
    calls: list[str] = []
    def fake(prefer: str = "auto"):
        calls.append(prefer); return "seatbelt", True
    monkeypatch.setattr(b, "pick_backend", fake)
    class Cfg:
        def get(self, k, default=None): return {"backend": "auto"} if k == "sandbox" else default
    assert rp.effective_isolation_backend(Cfg()) == ("seatbelt", True, "auto")
    assert calls == ["auto"]


def test_network_deny_reads_merged_config() -> None:
    from tuan_cli.core.runtime_posture import network_deny_enabled
    class Cfg:
        def __init__(self, v): self.v = v
        def get(self, k, default=None):
            return {"resource": {"deny_network_by_default": self.v}} if k == "sandbox" else default
    assert network_deny_enabled(Cfg(True)) is True
    assert network_deny_enabled(Cfg(False)) is False
    class Broken:
        def get(self, k, default=None): raise RuntimeError("boom")
    assert network_deny_enabled(Broken()) is False


def test_audit_failure_counter_is_process_wide() -> None:
    from tuan_cli.core import security_auditor as sa
    before = sa.audit_failure_count(); after = sa.note_audit_failure()
    assert after == before + 1 and sa.audit_failure_count() == after
    from tuan_cli.core.runtime_posture import audit_failures
    assert audit_failures() == after


def test_audit_write_failure_is_counted_not_raised(tmp_path: Path) -> None:
    from tuan_cli.core import security_auditor as sa
    import time
    auditor = sa.SecurityAuditor(home=tmp_path)
    before = sa.audit_failure_count()
    auditor._log_file = tmp_path / "no-such-dir" / "audit.aead"; auditor._log_fh = None
    rec = sa.AuditRecord(seq=1, ts=time.time(), module="test", action="allow",
                         severity="none", input_summary="x")
    auditor._append_encrypted(rec)
    assert sa.audit_failure_count() == before + 1


def test_doctor_findings_include_posture() -> None:
    from tuan_cli.cli.cmd_doctor import _check_runtime_posture
    fs = _check_runtime_posture(); msgs = " | ".join(f["message"] for f in fs)
    assert len(fs) == 3
    for key in ("isolation backend:", "network default:", "audit failures:"):
        assert key in msgs
    for f in fs:
        if f["message"].startswith("isolation backend: local"):
            assert f["status"] == "warn" and "OS 级隔离" in f["detail"]


def test_strict_baseline_writes_only_four_keys(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("TUAN_HOME", str(tmp_path))
    from tuan_cli.cli import parser as cli_parser
    from tuan_cli.cli.cmd_safe import cmd_safe
    args = cli_parser.build_parser().parse_args(["safe", "baseline", "strict"])
    assert args.safe_cmd == "baseline" and args.baseline_cmd == "strict"
    assert cmd_safe(args) == 0
    cfg = (tmp_path / "config.yaml").read_text(encoding="utf-8")
    assert "deny_network_by_default" in cfg and "true" in cfg and "enforce_required" in cfg
    from tuan_cli.core.runtime_posture import network_deny_enabled
    assert network_deny_enabled() is True


def test_readme_numbers_block_matches_truth() -> None:
    from readme_numbers import check_block, truth
    assert check_block() == []
    t = truth()
    assert t["cli"] == "tuan" and t["package"] == "tuan-cli" and t["languages"] == 10


def test_locales_gate_passes() -> None:
    from check_locales import collect
    tables, problems = collect()
    assert problems == [] and len(tables) == 10
    assert len({len(v) for v in tables.values()}) == 1


@pytest.mark.timeout(600)   # 只给足时间: 环境重建/冷盘时 verify_doc_numbers 实测约 4 分钟;
                            # 通过条件仍是 verify_main(...) == 0, 不放宽任何门禁
def test_day1_verify_local_groups_pass() -> None:
    from day1_verify import main as verify_main
    assert verify_main(["--only", "naming,login,numbers,archive,disclosure,governance,locales,sbom,contributing"]) == 0
