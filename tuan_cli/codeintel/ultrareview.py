"""带工作区信任门控的深度审查 (B7 ``ultrareview`` 真补齐)。

CC: ``claude ultrareview --trust-workspace`` —— 深度审查会在被信任的工作区
里读全仓、跑更重的分析。Tuan 此前只有 ``cmd_review_cli.cmd_review`` 的普通
评审 (不查信任)。本模块把**信任门控前置**:

1. 先问 ``WorkspaceTrust.check_trust()``, 非 trusted 一律拒绝, 给可操作
   提示 (``tuan safe trust`` 类入口 / ``--trust-workspace`` 显式同意),
   **不偷偷降级成普通评审、不绕过信任**。
2. ``trust_workspace=True`` 时显式 ``set_trust(..., TrustLevel.TRUSTED)``
   并记录本次提升 (可查、不静默), 然后继续。
3. 深度层: 用 ``FastFileIndex`` 收集文件 (受 max_files 上限), 调注入的
   ``review_fn`` (默认 ``tools.code_review.code_review`` 纯逻辑), 汇总成
   结构化报告; 不执行 shell、不联网、不改盘。
4. 失败闭合: 信任读取异常 / 索引异常 / 评审异常一律收敛为结构化状态,
   不掀翻调用方。

CLI 接线: ``tuan review --ultrareview [--trust-workspace]``。
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

log = logging.getLogger(__name__)

MAX_FILES = 300


def ultrareview(workspace: str, *, trust_workspace: bool = False,
                home: Optional[Path] = None,
                review_fn: Optional[Callable[..., Any]] = None,
                categories: str = "security,logic,style,complexity") -> Dict[str, Any]:
    ws = str(Path(workspace).resolve())
    trust = None
    try:
        from ..core.workspace_trust import TrustLevel, WorkspaceTrust
        if home is None:
            from ..config.loader import home_dir
            home = Path(home_dir())
        trust = WorkspaceTrust(Path(home))
        level = trust.check_trust(ws)
    except (ImportError, OSError, ValueError, TypeError, AttributeError) as exc:
        return {"ok": False, "status": "trust_check_failed", "workspace": ws,
                "reason": type(exc).__name__}

    elevated = False
    if level != "trusted":
        if not trust_workspace:
            return {"ok": False, "status": "workspace_not_trusted",
                    "workspace": ws, "level": level,
                    "hint": "显式 --trust-workspace 同意信任该工作区, 或先用信任门控入口提升"}
        try:
            rec = trust.set_trust(ws, TrustLevel.TRUSTED)
            elevated = True
            # 以显式 set_trust 的返回记录为准; 立刻再 check_trust 会重算工作区
            # 指纹 (信任记录本身在工作区可见时) 触发 decay 自扰。
            level = str(getattr(rec, "level", TrustLevel.TRUSTED))
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            return {"ok": False, "status": "trust_elevation_failed",
                    "workspace": ws, "reason": type(exc).__name__}
        if level != "trusted":
            return {"ok": False, "status": "workspace_not_trusted",
                    "workspace": ws, "level": level}

    # ---- 深度层: 文件收集 + 评审 (全部只读) ----
    files: List[str] = []
    degraded = False
    try:
        from ..context.fast_index import FastFileIndex
        idx = FastFileIndex(ws, max_files=MAX_FILES)
        idx.build()
        for d in idx.find("*", limit=MAX_FILES):
            rel = str(d.get("rel") or d.get("path") or "")
            if rel:
                files.append(rel)
    except (ImportError, OSError, ValueError, TypeError, AttributeError) as exc:
        degraded = True
        log.debug("ultrareview: 索引不可用, 降级为工作区根评审: %s",
                  type(exc).__name__)

    report: Any = None
    try:
        if review_fn is None:
            from ..tools.code_review import code_review
            from ..tools.base import ToolContext
            ctx = ToolContext(kernel=None, workspace=ws)
            report = code_review(ctx, files=",".join(files[:MAX_FILES]),
                                 categories=categories)
        else:
            report = review_fn(ws, files, categories)
    except (ImportError, OSError, ValueError, TypeError, AttributeError,
            RuntimeError) as exc:
        return {"ok": False, "status": "review_failed", "workspace": ws,
                "reason": type(exc).__name__, "level": level,
                "trust_elevated": elevated}

    return {"ok": True, "status": "ok", "workspace": ws, "level": level,
            "trust_elevated": elevated, "files": len(files),
            "degraded_index": degraded, "categories": categories,
            "report": _summarize(report),
            "shell_executed": False, "network": False,
            "honest": "信任门控前置; 未 trusted 一律拒绝, 不降级绕过"}


def _summarize(report: Any) -> Dict[str, Any]:
    """评审结果可能是 dataclass / dict / str, 统一成可机读摘要。"""
    if report is None:
        return {}
    if isinstance(report, dict):
        return {k: v for k, v in report.items()
                if isinstance(v, (str, int, float, bool))}
    out: Dict[str, Any] = {}
    for key in ("score", "issues", "files_reviewed", "summary"):
        v = getattr(report, key, None)
        if isinstance(v, (str, int, float, bool)):
            out[key] = v
        elif isinstance(v, list):
            out[key] = len(v)
    return out or {"text": str(report)[:2000]}


__all__ = ["ultrareview"]
