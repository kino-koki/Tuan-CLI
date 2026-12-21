"""项目记忆的 ``@`` 文件提及与写入保护 (B4 ``claude_md_memory`` 真补齐)。

``core/prompts.py::_discover_project_instructions`` 已实现与 Claude Code
CLAUDE.md 语义等价的**多层项目指令**(用户全局层 / 项目祖先层 / 工作区根,
由远及近合并 + 单文件字节上限)。此前仍缺两块:

1. **@ 文件提及**: CC 允许指令里写 ``@docs/conventions.md``, 宿主把文件内容
   展开进上下文。本模块提供 ``expand_project_mentions`` —— 路径穿越防护、
   敏感文件黑名单、单文件/总量/递归深度上限、循环检测; 不解析文件内容里
   的任何指令语义, 只做受控文本展开。
2. **大文件覆盖保护**: CC 2.1.312 修过「大 CLAUDE.md 被覆盖」的问题。
   ``write_project_memory`` 对已存在的大文件默认拒绝覆盖, 只提供追加语义;
   ``/init`` 既有「已存在不覆盖」策略在此有了单一可核验出口。

纪律: 纯 stdlib, 不联网、不执行任何文件内容、不写用户态之外的路径;
失败一律结构化收敛 (拒绝并留原因), 不抛到提示词组装主链路。
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

log = logging.getLogger(__name__)

# 负向后视排除 email / @@ 转义; @# 是 core.cross_session 的会话引用, 不归本层。
_MENTION_RE = re.compile(r"(?<![\w@])@([A-Za-z0-9_.\-/]{1,181})")
_SENSITIVE_NAMES = frozenset({
    ".env", ".env.local", ".npmrc", ".pypirc", ".netrc", "id_rsa", "id_ed25519",
    "credentials", "credentials.json", "secrets.json", "shadow", "passwd",
})
_SENSITIVE_SUFFIXES = frozenset({".pem", ".key", ".p12", ".pfx", ".keystore"})
_SKIP_DIR_PARTS = frozenset({".git", ".ssh", "node_modules", "__pycache__",
                             ".aws", ".gnupg"})
MAX_FILE_BYTES = 16 * 1024
MAX_TOTAL_BYTES = 64 * 1024
MAX_MENTIONS = 32
MAX_DEPTH = 2
LARGE_FILE_THRESHOLD = 32 * 1024


@dataclass
class MentionRecord:
    raw: str
    resolved: str = ""
    status: str = "rejected"       # expanded | rejected
    reason: str = ""
    bytes_count: int = 0
    depth: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {"raw": self.raw, "resolved": self.resolved,
                "status": self.status, "reason": self.reason,
                "bytes": self.bytes_count, "depth": self.depth}


@dataclass
class ExpandResult:
    text: str
    mentions: List[MentionRecord] = field(default_factory=list)
    total_bytes: int = 0
    truncated: bool = False

    @property
    def expanded(self) -> int:
        return sum(1 for m in self.mentions if m.status == "expanded")

    @property
    def rejected(self) -> int:
        return sum(1 for m in self.mentions if m.status == "rejected")

    def to_dict(self) -> Dict[str, Any]:
        return {"expanded": self.expanded, "rejected": self.rejected,
                "total_bytes": self.total_bytes, "truncated": self.truncated,
                "mentions": [m.to_dict() for m in self.mentions],
                "network": False}


def _safe_target(raw: str, workspace: Path,
                 roots: Sequence[Path]) -> tuple[Optional[Path], str]:
    """把 @ 提及解析成工作区(或显式授权根)内的真实文件; 任何疑点一律拒绝。"""
    s = str(raw or "").replace("\\", "/").rstrip("/.,;:)")
    if not s or s.startswith("/") or ".." in s.split("/") or ":" in s:
        return None, "非法路径"
    parts = [p for p in s.split("/") if p]
    if not parts or any(p in _SKIP_DIR_PARTS for p in parts):
        return None, "路径落在跳过目录"
    leaf = parts[-1].lower()
    if leaf in _SENSITIVE_NAMES or any(leaf.endswith(x) for x in _SENSITIVE_SUFFIXES):
        return None, "敏感文件不允许 @ 展开"
    candidates = [workspace, *roots]
    for root in candidates:
        try:
            target = (root / s).resolve()
            if not str(target).startswith(str(root.resolve())):
                continue
            if target.is_file():
                return target, ""
        except (OSError, ValueError, RuntimeError):
            continue
    return None, "文件不存在或越界"


def _read_capped(path: Path, cap: int) -> tuple[str, int, bool]:
    try:
        raw = path.read_bytes()
    except (OSError, ValueError):
        return "", 0, False
    size = len(raw)
    if size > cap:
        return (raw[:cap].decode("utf-8", "replace").strip() +
                "\n…(@ 引用文件过大已截断)"), size, True
    return raw.decode("utf-8", "replace").strip(), size, False


def expand_project_mentions(text: str, *, workspace: str | Path,
                            allowed_roots: Sequence[str | Path] = (),
                            max_file_bytes: int = MAX_FILE_BYTES,
                            max_total_bytes: int = MAX_TOTAL_BYTES,
                            max_depth: int = MAX_DEPTH,
                            ) -> ExpandResult:
    """展开指令文本里的 ``@path``; 不改动非提及内容, 失败一律结构化留痕。"""
    ws = Path(workspace).resolve() if str(workspace) else Path.cwd()
    roots = [Path(r).resolve() for r in allowed_roots]
    result = ExpandResult(text=str(text or ""))
    seen: set[str] = set()
    cap = max(1, int(max_file_bytes))
    total_cap = max(1, int(max_total_bytes))
    depth_cap = max(0, min(3, int(max_depth)))

    def _expand(body: str, depth: int) -> str:
        if depth > depth_cap or len(result.mentions) >= MAX_MENTIONS:
            return body

        def repl(m: "re.Match[str]") -> str:
            raw = m.group(1)
            if raw.startswith("#") or len(result.mentions) >= MAX_MENTIONS:
                return m.group(0)
            target, why = _safe_target(raw, ws, roots)
            if target is None:
                result.mentions.append(MentionRecord(raw=raw, reason=why, depth=depth))
                return f"[已拒绝 @ 引用: {why}]"
            key = str(target)
            if key in seen:
                result.mentions.append(
                    MentionRecord(raw=raw, resolved=key, reason="循环引用", depth=depth))
                return "[已拒绝 @ 引用: 循环引用]"
            if result.total_bytes >= total_cap:
                result.truncated = True
                result.mentions.append(
                    MentionRecord(raw=raw, resolved=key, reason="总量上限", depth=depth))
                return "[已拒绝 @ 引用: 总量上限]"
            seen.add(key)
            content, size, cut = _read_capped(target, cap)
            if not content:
                result.mentions.append(
                    MentionRecord(raw=raw, resolved=key, reason="文件不可读", depth=depth))
                return "[已拒绝 @ 引用: 文件不可读]"
            room = max(0, total_cap - result.total_bytes)
            if len(content) > room:
                content, cut = content[:room], True
            if cut and "过大已截断" not in content:
                content = content[:max(0, room - 24)] + "\n…(@ 引用文件过大已截断)"
            result.total_bytes += len(content)
            if cut:
                result.truncated = True
            result.mentions.append(MentionRecord(
                raw=raw, resolved=key, status="expanded", bytes_count=size,
                reason="已截断" if cut else "", depth=depth))
            block = f"[引用文件: {m.group(0)[1:]}]\n{content}\n[/引用文件]"
            return _expand(block, depth + 1) if depth < depth_cap else block

        return _MENTION_RE.sub(repl, body)

    result.text = _expand(result.text, 0)
    return result


def write_project_memory(path: str | Path, content: str, *,
                         max_bytes: int = LARGE_FILE_THRESHOLD,
                         overwrite: bool = False,
                         append: bool = False) -> Dict[str, Any]:
    """写入项目记忆文件, 带大文件覆盖保护 (CC 2.1.312 同类问题)。

    - 已存在且体积 >= max_bytes: 一律拒绝覆盖/追加, 留 ``large_file_refused``;
    - 已存在且 overwrite=False 且 append=False: 拒绝 (与 /init 既有策略一致);
    - append=True: 追加分节而非整体覆盖, 且总大小不得越界;
    - 其余走原子写, 不执行文件内任何内容。
    """
    p = Path(path)
    try:
        exists = p.is_file()
        old = p.read_bytes() if exists else b""
    except (OSError, ValueError) as exc:
        return {"ok": False, "status": "read_failed", "reason": type(exc).__name__}
    if exists and len(old) >= int(max_bytes):
        return {"ok": False, "status": "large_file_refused",
                "bytes": len(old), "max_bytes": int(max_bytes),
                "reason": "大项目记忆文件禁止覆盖; 请显式人工拆分"}
    if exists and not overwrite and not append:
        return {"ok": False, "status": "exists_no_overwrite", "bytes": len(old)}
    try:
        body = (old.decode("utf-8", "replace").rstrip() +
                "\n\n" + str(content or "").strip() + "\n") if (exists and append) \
            else str(content or "")
        data = body.encode("utf-8")
        if len(data) >= int(max_bytes):
            return {"ok": False, "status": "size_limit", "bytes": len(data),
                    "max_bytes": int(max_bytes)}
        from ..core.atomicio import atomic_write_text
        atomic_write_text(p, body)
    except (OSError, ValueError, TypeError, ImportError) as exc:
        return {"ok": False, "status": "write_failed", "reason": type(exc).__name__}
    return {"ok": True, "status": "appended" if append else "written",
            "path": str(p), "bytes": len(data),
            "large_file_overwrite_protected": True}


__all__ = ["ExpandResult", "MentionRecord", "expand_project_mentions",
           "write_project_memory"]
