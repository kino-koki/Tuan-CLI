"""符号级导航与实时诊断 (B7 ``symbols_navigation`` 真补齐)。

`context/fast_index.py` 是文件级快速索引 (find/rank/related), 没有符号级
导航与实时类型错误。本模块接 LSP client 的三类信号:

- ``textDocument/documentSymbol`` → 递归展开成扁平 ``SymbolRecord``
  (name/kind/uri/range/selectionRange/container);
- ``textDocument/definition`` → ``goto_definition``;
- ``textDocument/publishDiagnostics`` → ``live_type_errors`` (severity==1)
  与 ``diagnostics``。

LSP 不可用时提供**降级** ``fallback_from_source``: 正则从源码抓
def/class/function/const 定义, 如实标 ``degraded=True``, 绝不冒充
LSP 的语义精度; 不联网、不执行 server 返回的内容。
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

log = logging.getLogger(__name__)

MAX_SYMBOLS = 4096
MAX_DIAGNOSTICS = 1024
_DEF_RE = re.compile(
    r"^\s*(?:async\s+)?(?:def|class|function|func|const|let|var|struct|interface|enum)\s+"
    r"([A-Za-z_][A-Za-z0-9_]*)", re.M)


@dataclass
class SymbolRecord:
    name: str
    kind: Any
    uri: str
    line: int = 0
    character: int = 0
    end_line: int = 0
    end_character: int = 0
    container: str = ""
    degraded: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {"name": self.name, "kind": self.kind, "uri": self.uri,
                "line": self.line, "character": self.character,
                "end_line": self.end_line, "end_character": self.end_character,
                "container": self.container, "degraded": self.degraded}


def _range(d: Dict[str, Any], key: str = "range") -> tuple[int, int, int, int]:
    r = (d.get(key) or {}) if isinstance(d, dict) else {}
    try:
        s, e = r.get("start") or {}, r.get("end") or {}
        return (int(s.get("line", 0)), int(s.get("character", 0)),
                int(e.get("line", 0)), int(e.get("character", 0)))
    except (TypeError, ValueError, AttributeError):
        return (0, 0, 0, 0)


class SymbolIndex:
    """符号表 + 诊断视图; client 可注入 (协议级真跑测试用)。"""

    def __init__(self, client: Any = None) -> None:
        self.client = client
        self.symbols: List[SymbolRecord] = []
        self.loaded_uris: List[str] = []
        self.queries = 0
        self.degraded = False

    @property
    def available(self) -> bool:
        return self.client is not None and getattr(self.client, "available", False)

    def load(self, uri: str) -> Dict[str, Any]:
        """从 LSP documentSymbol 载入; 不可用或空结果如实标 degraded。"""
        self.queries += 1
        if not self.available:
            self.degraded = True
            return {"ok": False, "status": "no_lsp_client", "loaded": 0}
        try:
            raw = self.client.document_symbols(uri)
        except (OSError, ValueError, TypeError, AttributeError, RuntimeError) as exc:
            self.degraded = True
            return {"ok": False, "status": "request_failed", "loaded": 0,
                    "reason": type(exc).__name__}
        rows: List[SymbolRecord] = []
        self._flatten(raw, uri, "", rows)
        # 同一 uri 重新载入时替换旧的非降级条目 (不重复堆叠)
        cached = [s for s in self.symbols if s.uri != uri or s.degraded]
        self.symbols = (cached + rows)[-MAX_SYMBOLS:]
        if uri not in self.loaded_uris:
            self.loaded_uris.append(uri)
        return {"ok": bool(rows), "status": "loaded" if rows else "empty",
                "loaded": len(rows)}

    def _flatten(self, items: Any, uri: str, container: str,
                 out: List[SymbolRecord]) -> None:
        for d in (items or [])[:MAX_SYMBOLS]:
            if not isinstance(d, dict):
                continue
            name = str(d.get("name") or "")
            if not name:
                continue
            # DocumentSymbol: range/selectionRange; SymbolInformation: location
            loc = d.get("location") or {}
            eff_uri = str((loc.get("uri") if isinstance(loc, dict) else "") or uri)
            line, ch, el, ec = _range(d)
            if isinstance(loc, dict) and loc.get("range"):
                line, ch, el, ec = _range(loc)
            out.append(SymbolRecord(name=name, kind=d.get("kind"),
                                    uri=eff_uri, line=line, character=ch,
                                    end_line=el, end_character=ec,
                                    container=container))
            children = d.get("children")
            if isinstance(children, list):
                self._flatten(children, eff_uri, name, out)

    def find(self, name: str, *, kind: Any = None) -> List[Dict[str, Any]]:
        q = str(name or "").lower()
        return [s.to_dict() for s in self.symbols
                if q in s.name.lower() and (kind is None or s.kind == kind)]

    def goto_definition(self, uri: str, line: int,
                        character: int) -> Dict[str, Any]:
        if not self.available:
            return {"ok": False, "status": "no_lsp_client", "targets": []}
        try:
            raw = self.client.definition(uri, line, character)
        except (OSError, ValueError, TypeError, AttributeError, RuntimeError) as exc:
            return {"ok": False, "status": "request_failed", "targets": [],
                    "reason": type(exc).__name__}
        targets = []
        for t in (raw or [])[:64]:
            if not isinstance(t, dict):
                continue
            u = str(t.get("targetUri") or t.get("uri") or "")
            l, c, _, _ = _range(t, "targetRange" if "targetRange" in t else "range")
            targets.append({"uri": u, "line": l, "character": c})
        return {"ok": bool(targets), "status": "ok" if targets else "not_found",
                "targets": targets}

    def diagnostics(self, uri: str) -> List[Dict[str, Any]]:
        if not self.available:
            return []
        try:
            # v72: client 是动态注入 (Any), diagnostics 真返回 list[dict]。
            found: list[dict[str, Any]] = self.client.diagnostics(uri)[:MAX_DIAGNOSTICS]
            return found
        except (OSError, ValueError, TypeError, AttributeError, RuntimeError):
            return []

    def live_type_errors(self, uri: str) -> List[Dict[str, Any]]:
        """实时类型/编译错误 (LSP severity==1 = Error)。"""
        return [d for d in self.diagnostics(uri)
                if isinstance(d, dict) and int(d.get("severity", 3) or 3) == 1]

    def status(self) -> Dict[str, Any]:
        return {"available": self.available, "symbols": len(self.symbols),
                "loaded_uris": list(self.loaded_uris), "queries": self.queries,
                "degraded": self.degraded, "network": False}


def fallback_from_source(path: Path, *, uri: str = "") -> List[Dict[str, Any]]:
    """LSP 不可用时的正则降级; 如实标 degraded, 不冒充语义精度。"""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except (OSError, ValueError, TypeError):
        return []
    u = str(uri or Path(path).resolve().as_uri())
    out: List[Dict[str, Any]] = []
    for m in list(_DEF_RE.finditer(text))[:MAX_SYMBOLS]:
        line = text.count("\n", 0, m.start())
        out.append(SymbolRecord(name=m.group(1), kind="regex_fallback",
                                uri=u, line=line,
                                character=m.start() - (text.rfind("\n", 0, m.start()) + 1),
                                degraded=True).to_dict())
    return out


__all__ = ["SymbolIndex", "SymbolRecord", "fallback_from_source"]
