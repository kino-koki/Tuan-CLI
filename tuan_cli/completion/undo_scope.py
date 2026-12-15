# -*- coding: utf-8 -*-
"""/undo 口径对齐 (P0 三件事之一): 让 shell 副作用进入可观测/可回滚范围, 并如实报边界。

仓库现状: `core/ledger.py::MutationLedger` 只对「经过账本的写」做快照与精确回滚;
shell 命令产生的文件树副作用不在账本里。各轮文档一直把它列为「/undo 口径」缺口,
且 FreeHand 的 /undo 也有同类边界(排除 ignored、>1MB、依赖目录、工作区外、网络副作用)。

本模块**不改 `core/ledger.py`、不改默认姿态**, 而是补一层 opt-in 的口径装置:

  U1 >1 MiB 文件不进快照(与 FreeHand 同口径, 1048576 字节边界)
  U2 .git / node_modules / .venv / __pycache__ / dist / build 等排除
  U3 工作区外路径不进范围(workspace 是唯一边界, 路径本身不是隔离)
  U4 网络副作用不可回滚(命令效应含 net -> unrecoverable)
  U5 后台/进程副作用不可回滚
  U6 可恢复面: 新增->删除, 删除->还原, 修改->还原(before 内容寻址)
  U7 口径如实: 存在 unrecoverable 时只准报 best-effort, 宣称 exact 判红

产出机器可读报告 + 判红门禁 + 真实回滚(写回 before 内容), 由工作区真实哈希差
分代码生成, 不手写「已回滚」结论。
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

try:
    from tuan_cli.effects.parse import analyze as effect_analyze
    _HAS_EFFECTS = True
except Exception:
    _HAS_EFFECTS = False

MAX_SNAPSHOT_BYTES = 1_048_576          # 1 MiB, 与 FreeHand 快照口径一致
EXCLUDED_DIRS = frozenset({".git", "node_modules", ".venv", "venv", "__pycache__",
                           "dist", "build", ".mypy_cache", ".pytest_cache", ".tox"})
BOUNDARY_RULES = ("U1 >1MiB", "U2 排除目录", "U3 工作区外", "U4 网络副作用",
                  "U5 进程副作用", "U6 三类可恢复面", "U7 口径如实")


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _command_effects(command: str) -> tuple[list[str], bool]:
    if not _HAS_EFFECTS:
        return [], True
    try:
        es = effect_analyze(command)
        return sorted({getattr(e.kind, "value", str(e.kind)) for e in es.effects}), \
               bool(getattr(es, "opaque", False))
    except Exception:
        return [], True


@dataclass
class Snapshot:
    files: dict[str, bytes] = field(default_factory=dict)
    hashes: dict[str, str] = field(default_factory=dict)
    excluded: list[tuple[str, str]] = field(default_factory=list)

    def to_meta(self) -> dict[str, Any]:
        return {"files": len(self.files), "bytes": sum(len(v) for v in self.files.values()),
                "excluded": [{"path": p, "rule": r} for p, r in self.excluded]}


def take_snapshot(workspace: str) -> Snapshot:
    """真实工作区快照; 排除项如实记录原因, 不静默跳过。"""
    ws = os.path.abspath(workspace)
    s = Snapshot()
    for base, dirs, files in os.walk(ws):
        kept = []
        for d in dirs:
            rel = os.path.relpath(os.path.join(base, d), ws)
            if d in EXCLUDED_DIRS or d.startswith(".git"):
                s.excluded.append((rel, "U2"))
            else:
                kept.append(d)
        dirs[:] = kept
        for f in files:
            p = os.path.join(base, f)
            rel = os.path.relpath(p, ws)
            try:
                if os.path.getsize(p) > MAX_SNAPSHOT_BYTES:
                    s.excluded.append((rel, "U1"))
                    continue
                with open(p, "rb") as fh:
                    data = fh.read()
            except OSError:
                s.excluded.append((rel, "U2"))
                continue
            s.files[rel] = data
            s.hashes[rel] = _sha(data)
    return s


@dataclass
class UndoEntry:
    turn: int
    command: str
    effects: list[str]
    opaque: bool
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    recoverable: list[str] = field(default_factory=list)
    unrecoverable: list[dict[str, str]] = field(default_factory=list)
    scope: str = "best-effort"
    sha_before: str = ""
    sha_after: str = ""
    ts: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {k: (v if k != "ts" else round(v, 3)) for k, v in self.__dict__.items()}


class ShellUndoLedger:
    """shell 副作用的口径装置: before -> (调用方执行命令) -> after -> 可选 undo。"""

    def __init__(self, workspace: str) -> None:
        self.workspace = os.path.abspath(workspace)
        os.makedirs(self.workspace, exist_ok=True)
        self.entries: list[UndoEntry] = []
        self._open: tuple[Snapshot, str, list[str], bool] | None = None
        self.events: list[dict[str, Any]] = []

    def before(self, command: str) -> dict[str, Any]:
        if self._open:
            return {"ok": False, "rule": "UNDO-001", "reason": "上一轮未 after"}
        kinds, opaque = _command_effects(command)
        self._open = (take_snapshot(self.workspace), command, kinds, opaque)
        return {"ok": True, "command": command, "effects": kinds, "opaque": opaque,
                "snapshot": self._open[0].to_meta()}

    def after(self) -> UndoEntry:
        if not self._open:
            raise RuntimeError("必须先 before()")
        before, command, kinds, opaque = self._open
        self._open = None
        now = take_snapshot(self.workspace)
        b, a = before.files, now.files
        added = sorted(set(a) - set(b))
        removed = sorted(set(b) - set(a))
        changed = sorted(k for k in set(b) & set(a) if b[k] != a[k])
        e = UndoEntry(len(self.entries) + 1, command, kinds, opaque,
                      added, removed, changed)
        # U4/U5: 网络/进程/不透明副作用 -> 整轮不可宣称精确
        bad = [{"rule": "U4", "reason": "命令效应含 net"}] if "net" in kinds else []
        if opaque:
            bad.append({"rule": "U5", "reason": "命令不透明, 副作用不可枚举"})
        # 排除项涉及的变更无法恢复
        excluded_paths = {p for p, _ in before.excluded + now.excluded}
        for rel in added + removed + changed:
            p = os.path.join(self.workspace, rel)
            too_big = os.path.isfile(p) and os.path.getsize(p) > MAX_SNAPSHOT_BYTES
            if rel in excluded_paths or too_big:
                bad.append({"rule": "U1/U2", "reason": "命中排除项: %s" % rel})
                continue
            e.recoverable.append(rel)
        # 被排除且已从树里消失的 before 文件也无法还原
        for rel in removed:
            if rel in excluded_paths and rel in e.recoverable:
                e.recoverable.remove(rel)
                bad.append({"rule": "U2", "reason": "删除文件在排除项: %s" % rel})
        e.unrecoverable = bad
        e.scope = "best-effort" if (bad or not e.recoverable) else "exact-in-workspace"
        e.sha_before = _sha(json.dumps(before.hashes, sort_keys=True).encode())
        e.sha_after = _sha(json.dumps(now.hashes, sort_keys=True).encode())
        self.entries.append(e)
        self.events.append({"kind": "shell.after", "turn": e.turn, "scope": e.scope,
                            "recoverable": len(e.recoverable),
                            "unrecoverable": len(e.unrecoverable)})
        # 保存 before 内容供真实回滚
        self._undo_payload = (before, now, e)
        return e

    def run(self, command: str,
            runner: Callable[[str, str], int] | None = None) -> UndoEntry:
        """便捷闭环; runner 由调用方注入, 默认只跑本地 shell(不额外发网络)。"""
        self.before(command)
        if runner is None:
            import subprocess
            r = subprocess.run(command, shell=True, cwd=self.workspace,
                               capture_output=True, timeout=60)
            rc = r.returncode
        else:
            rc = runner(command, self.workspace)
        e = self.after()
        self.events.append({"kind": "shell.rc", "turn": e.turn, "returncode": rc})
        return e

    def undo_last(self) -> dict[str, Any]:
        """真实回滚: 修改/删除写回 before 内容, 新增文件删除。"""
        if not hasattr(self, "_undo_payload") or not self.entries:
            return {"ok": False, "reason": "无可回滚轮次"}
        before, now, e = self._undo_payload
        done: list[str] = []
        for rel in e.recoverable:
            p = os.path.join(self.workspace, rel)
            if rel in e.added:
                try:
                    os.remove(p); done.append("delete:" + rel)
                except OSError:
                    pass
            elif rel in before.files:
                os.makedirs(os.path.dirname(p) or self.workspace, exist_ok=True)
                with open(p, "wb") as f:
                    f.write(before.files[rel])
                done.append("restore:" + rel)
        self.events.append({"kind": "shell.undo", "turn": e.turn, "done": len(done)})
        return {"ok": True, "turn": e.turn, "scope": e.scope, "restored": done,
                "unrecoverable": e.unrecoverable,
                "note": "仅回滚工作区内文件树; 网络/进程/排除项副作用不在范围内"}

    def report(self) -> dict[str, Any]:
        es = self.entries
        rec = sum(len(e.recoverable) for e in es)
        unrec = sum(len(e.unrecoverable) for e in es)
        return {
            "policy_version": "undo-scope-p0-1",
            "turns": len(es), "workspace": self.workspace,
            "snapshot_limit_bytes": MAX_SNAPSHOT_BYTES,
            "excluded_dirs": sorted(EXCLUDED_DIRS),
            "recoverable_paths": rec, "unrecoverable_findings": unrec,
            "exact_turns": sum(1 for e in es if e.scope == "exact-in-workspace"),
            "best_effort_turns": sum(1 for e in es if e.scope == "best-effort"),
            "coverage": round(rec / (rec + unrec), 4) if (rec + unrec) else None,
            "entries": [e.to_dict() for e in es[-8:]],
            "rules": list(BOUNDARY_RULES),
            "relation": "core/ledger.py 未改; 本层是 shell 副作用的 opt-in 口径装置",
            "honest": "存在 unrecoverable 时只准报 best-effort, 不宣称精确 /undo",
        }


class UndoScopeGate:
    """U7 判红门禁: 口径与证据不符直接 refused。"""

    def check(self, report: dict[str, Any], claim: str = "best-effort") -> dict[str, Any]:
        reasons: list[str] = []
        if claim == "exact":
            if report["unrecoverable_findings"] > 0:
                reasons.append("U7 存在不可恢复项却宣称 exact")
            if report["best_effort_turns"] > 0:
                reasons.append("U7 存在 best-effort 轮次却宣称 exact")
            if not report["turns"]:
                reasons.append("U7 无实测轮次, 不得宣称 exact")
        if claim not in ("exact", "best-effort"):
            reasons.append("U7 未知口径: %s" % claim)
        if report["turns"] and report["coverage"] is None:
            reasons.append("U7 覆盖率缺失")
        return {"ok": not reasons, "refused": bool(reasons), "reasons": reasons,
                "claim": claim, "recommended_scope":
                "best-effort" if report["unrecoverable_findings"] else
                "exact-in-workspace",
                "advice": "改默认姿态/宣称精确回滚需先消除 U1-U5 边界并三平台回归"}


def doctor(workspace: str | None = None) -> dict[str, Any]:
    import tempfile
    led = ShellUndoLedger(workspace or tempfile.mkdtemp(prefix="undo-scope-"))
    r = led.report()
    g = UndoScopeGate().check(r, "exact")
    return {"policy_version": "undo-scope-p0-1", "report": r,
            "gate_example": g, "rules": list(BOUNDARY_RULES),
            "effects_linked": _HAS_EFFECTS,
            "honest": "装置可执行; 未改 core/ledger.py 与默认姿态, "
                      "P0 三件事的「/undo 口径」只推进到可观测与可判红"}
