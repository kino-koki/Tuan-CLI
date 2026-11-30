# -*- coding: utf-8 -*-
"""审计目录权限回归: 历史遗留的 0600 目录必须被自愈成 0700。

背景: 旧版 ``SecurityAuditor`` 把**文件**的 0600 权限套在**目录**上, 目录失去
x 位后连所有者都进不去, Linux 上审计写入全部 EACCES (Windows 侥幸没事)。
代码改了还不够 —— 已经跑过旧版本的用户机器上目录仍是 0600, 所以必须自愈。
"""
from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

import pytest


pytestmark = pytest.mark.skipif(os.name == "nt", reason="Windows 由 ACL 管控, 0600 目录不阻塞")


def _mode(p: Path) -> int:
    return stat.S_IMODE(p.stat().st_mode)


def test_auditor_heals_poisoned_dir_mode(tmp_path: Path) -> None:
    from tuan_cli.core.security_auditor import SecurityAuditor

    audit_dir = tmp_path / "audit"
    audit_dir.mkdir()
    os.chmod(audit_dir, 0o600)  # 旧版本留下的坏状态
    assert _mode(audit_dir) == 0o600

    auditor = SecurityAuditor(home=tmp_path)
    assert _mode(audit_dir) == 0o700
    # 能真的写进去, 而不是"看起来修好了"
    auditor.record("effects", "test.heal", "info", "heal-check")


def test_audit_store_heals_poisoned_dir_mode(tmp_path: Path) -> None:
    from tuan_cli.audit.store import AuditStore

    audit_dir = tmp_path / "audit"
    audit_dir.mkdir()
    os.chmod(audit_dir, 0o600)

    store = AuditStore(tmp_path)
    assert _mode(audit_dir) == 0o700
    store.log("test.heal", {"ok": True})
    assert (audit_dir / "audit.log").exists()  # 真的落盘了, 不是降级成仅内存


def test_private_dir_helper_is_idempotent(tmp_path: Path) -> None:
    from tuan_cli.core.security_utils import ensure_private_dir

    d = tmp_path / "x"
    ensure_private_dir(d, 0o700)
    assert _mode(d) == 0o700
    os.chmod(d, 0o750)
    ensure_private_dir(d, 0o700)
    assert _mode(d) == 0o700
