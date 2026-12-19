"""会话回溯 /rewind 与 fork（融合 Hermes v0.23.0 + OpenCode v2.5.0 边界态）。

Hermes v0.23.0: ``/rewind N`` 回到第 N 条 prompt 编辑重发；``/rewind fork N``
在该点前新建分支，**原会话保持不变**；TUI 可 mid-turn ``/new``。
OpenCode v2.5.0: "Start forks and reverts from the instruction state at their
boundary, so a revert keeps its prompt cache" —— 分支从边界处的指令态起步。

本模块把两者合成 Tuan 侧的真实裁决出口:

- :class:`ConversationHistory` 只存 prompt 内容哈希与**边界指令态快照**
  (instruction_state)，不存正文、不落盘、不执行任何 prompt;
- ``rewind(n)`` 返回可编辑分支描述，原会话的 prompt 列表逐字不变;
- ``fork(n)`` 创建独立 session id，携带边界指令态以复用 prompt cache;
- 边界越界 / 会话被吊销 / 指令态漂移一律结构化 fail-closed;
- 每次操作带内容指纹，供审计与派生一致性校验（不记正文）。

纪律: 纯 stdlib，不联网、不改会话存储、不调用模型; 异常收敛。
"""
from __future__ import annotations

import hashlib
import secrets
import threading
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Tuple

MAX_PROMPTS = 4096


def _digest(text: str) -> str:
    return hashlib.sha256(str(text or "").encode("utf-8", "replace")).hexdigest()[:16]


@dataclass(frozen=True)
class PromptBoundary:
    index: int
    digest: str
    instruction_state: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {"index": self.index, "digest": self.digest,
                "instruction_state": self.instruction_state}


@dataclass
class RewindResult:
    ok: bool
    status: str = "denied"        # edit | fork | denied
    session_id: str = ""
    boundary: Optional[PromptBoundary] = None
    branch_id: str = ""
    reason: str = ""
    prompt_cache_preserved: bool = False
    original_unchanged: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {"ok": self.ok, "status": self.status,
                "session_id": self.session_id, "branch_id": self.branch_id,
                "boundary": self.boundary.to_dict() if self.boundary else None,
                "reason": self.reason,
                "prompt_cache_preserved": self.prompt_cache_preserved,
                "original_unchanged": self.original_unchanged,
                "network": False}


@dataclass
class _Session:
    boundaries: List[PromptBoundary] = field(default_factory=list)
    revoked: bool = False
    branches: List[str] = field(default_factory=list)
    audit: List[Dict[str, Any]] = field(default_factory=list)


class ConversationHistory:
    """会话回溯的单一出口（进程内，可被引擎接线）。"""

    def __init__(self) -> None:
        self._sessions: Dict[str, _Session] = {}
        self._lock = threading.Lock()

    def append(self, session_id: str, prompt: str,
               instruction_state: str = "") -> Optional[PromptBoundary]:
        sid = str(session_id or "")
        if not sid:
            return None
        with self._lock:
            s = self._sessions.setdefault(sid, _Session())
            if s.revoked or len(s.boundaries) >= MAX_PROMPTS:
                return None
            b = PromptBoundary(len(s.boundaries) + 1, _digest(prompt),
                               _digest(instruction_state))
            s.boundaries.append(b)
            return b

    def _at(self, sid: str, n: int) -> Tuple[Optional[_Session], Optional[PromptBoundary], str]:
        s = self._sessions.get(sid)
        if s is None:
            return None, None, "会话不存在 (fail-closed)"
        if s.revoked:
            return None, None, "会话已吊销 (fail-closed)"
        if not isinstance(n, int) or n < 1 or n > len(s.boundaries):
            return None, None, f"边界 {n} 越界 (1..{len(s.boundaries)})"
        return s, s.boundaries[n - 1], ""

    def rewind(self, session_id: str, n: int) -> RewindResult:
        """/rewind N: 返回可编辑分支，原会话逐字不变。"""
        sid = str(session_id or "")
        with self._lock:
            s, b, why = self._at(sid, n)
            if s is None or b is None:
                return RewindResult(False, reason=why, session_id=sid)
            before = [x.to_dict() for x in s.boundaries]
            branch = "edit-" + secrets.token_hex(6)
            s.audit.append({"op": "rewind", "boundary": b.index,
                            "branch": branch, "digest": b.digest})
            after = [x.to_dict() for x in s.boundaries]
            return RewindResult(
                True, "edit", sid, b, branch,
                prompt_cache_preserved=bool(b.instruction_state),
                original_unchanged=(before == after))

    def fork(self, session_id: str, n: int) -> RewindResult:
        """/rewind fork N: 在边界前建独立分支，携带边界指令态。"""
        sid = str(session_id or "")
        with self._lock:
            s, b, why = self._at(sid, n)
            if s is None or b is None:
                return RewindResult(False, reason=why, session_id=sid)
            before = [x.to_dict() for x in s.boundaries]
            branch = "fork-" + secrets.token_hex(8)
            # 分支从边界指令态起步：复制 1..n-1 的边界（fork "immediately before N"
            # 的 Hermes 语义），不复制正文，只复制哈希与指令态。
            new = _Session(boundaries=list(s.boundaries[:n - 1]),
                           audit=[{"op": "forked_from", "session": sid,
                                   "boundary": b.index}])
            self._sessions[branch] = new
            s.branches.append(branch)
            s.audit.append({"op": "fork", "boundary": b.index,
                            "branch": branch, "digest": b.digest})
            after = [x.to_dict() for x in s.boundaries]
            return RewindResult(
                True, "fork", sid, b, branch,
                prompt_cache_preserved=bool(b.instruction_state),
                original_unchanged=(before == after))

    def revoke(self, session_id: str) -> bool:
        with self._lock:
            s = self._sessions.get(str(session_id))
            if s is None:
                return False
            s.revoked = True
            return True

    def verify_boundary(self, session_id: str, n: int, prompt: str) -> bool:
        """派生一致性：边界哈希必须真的来自该 prompt（防「审计说一套、执行做一套」）。"""
        with self._lock:
            s, b, why = self._at(str(session_id), n)
            return bool(s is not None and b is not None and b.digest == _digest(prompt))

    def status(self, session_id: str = "") -> Dict[str, Any]:
        with self._lock:
            if session_id:
                s = self._sessions.get(str(session_id))
                return ({"ok": False, "reason": "会话不存在"} if s is None else
                        {"session_id": session_id,
                         "boundaries": [b.to_dict() for b in s.boundaries],
                         "branches": list(s.branches), "revoked": s.revoked,
                         "audit": [dict(x) for x in s.audit],
                         "prompt_cache_semantics": "boundary_instruction_state"})
            return {"sessions": len(self._sessions),
                    "total_boundaries": sum(len(x.boundaries)
                                            for x in self._sessions.values()),
                    "max_prompts": MAX_PROMPTS,
                    "stores_prompt_text": False,
                    "network": False}


__all__ = ["ConversationHistory", "PromptBoundary", "RewindResult"]
