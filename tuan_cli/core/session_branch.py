"""会话分支接线桥 —— 把 ``ConversationHistory`` 的裁决出口接进真实会话流。

背景 (v54 真修): :mod:`tuan_cli.core.conversation_rewind` 实现了 Hermes 风格
``/rewind N`` 编辑重发与 ``/rewind fork N`` 边界分支 (带 instruction_state 复用
prompt cache), 但此前**只被 parity 探针和测试调用** —— 真实 ``Agent.run()``
从不 append 边界, 斜杠 ``/rewind`` 也不调用它, 属于「文档说可被引擎接线,
实际没接线」。文件级 ``SessionStore.fork`` 是另一套实现, 两套分支互不感知。

本模块做四件真实的事:

1. ``ensure_history(kernel)``: kernel 级惰性单例 (与 memory_store 同模式)。
2. ``record_prompt(agent, prompt, ...)``: 每轮 user prompt 落边界 (只存哈希与
   指令态摘要, 不存正文、不落盘), 由 agent 主链路 fail-soft 调用。
3. ``rebuild_from_session(agent)``: **重启后**从当前会话 JSONL 的 user 事件
   离线重建边界, 让分支裁决不依赖进程内存 (真相源始终是 jsonl)。
4. ``fork_at_boundary(agent, n)``: 先经 ConversationHistory 做边界裁决
   (越界 / 吊销 / 指纹漂移 fail-closed), 再用真实 JSONL 计数换算出
   ``SessionStore.fork`` 的分支点, 生成持久化 child 会话, 并把
   ``session.branch_evidence`` 事件写进 child (digest / instruction_state /
   prompt_cache_preserved / boundary_verified), 供 ``/branch`` 与
   ``CrossSessionResolver.lineage`` 追踪。

纪律: 正文只以 SessionStore 的 jsonl 为唯一真值; 桥接层不复制、不打印正文,
不调用模型、不联网; 任何异常收敛为结构化结果, 绝不反噬主流程。
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from .conversation_rewind import ConversationHistory

log = logging.getLogger(__name__)

SERVICE = "conversation_history"
EVIDENCE_TYPE = "session.branch_evidence"


def ensure_history(kernel: Any) -> Optional[ConversationHistory]:
    """取 (或惰性注册) kernel 上的 ConversationHistory 单例。"""
    if kernel is None:
        return None
    try:
        h = kernel.get(SERVICE)
    except Exception as exc:  # noqa: BLE001 - kernel 形态异常时静默降级
        log.debug("ensure_history: kernel.get 失败: %s", exc)
        return None
    if h is None:
        h = ConversationHistory()
        try:
            kernel.provide(SERVICE, h, owner="session_branch")
        except Exception as exc:  # noqa: BLE001 - 注册失败时仍返回实例, 不反噬
            log.debug("ensure_history: 注册失败 (用进程内实例): %s", exc)
    return h  # type: ignore[no-any-return]  # kernel.get 返回 Any, 运行时为 ConversationHistory


def instruction_state_of(agent: Any) -> str:
    """边界指令态的稳定摘要 (不含正文); 用于 prompt cache 复用判定。

    只取可枚举的姿态字段 (mode / model / persona 是否存在), 拼接成短串,
    由 ConversationHistory.append 内部再取 digest 落盘。
    """
    try:
        config = getattr(agent, "config", None)
        mode = getattr(getattr(agent, "ctx", None), "mode", "") or ""
        if config is not None and hasattr(config, "get"):
            mode = mode or str(config.get("agent.mode", "") or "")
        model = getattr(getattr(agent, "model", None), "name", "") or ""
        persona = "persona" if getattr(agent, "persona", None) else "none"
        return "|".join(["v1", str(mode), str(model), persona])
    except Exception as exc:  # noqa: BLE001
        log.debug("instruction_state_of 降级为空: %s", exc)
        return ""


def record_prompt(agent: Any, prompt: str,
                  instruction_state: str = "") -> Optional[Dict[str, Any]]:
    """主链路接线点: 每轮 user prompt 追加一条边界 (fail-soft)。"""
    try:
        h = ensure_history(getattr(agent, "kernel", None))
        sid = getattr(getattr(agent, "session", None), "session_id", "") or ""
        if h is None or not sid:
            return None
        b = h.append(sid, prompt or "",
                     instruction_state or instruction_state_of(agent))
        return b.to_dict() if b else None
    except Exception as exc:  # noqa: BLE001 - 记忆/分支绝不反噬 Agent 主循环
        log.debug("record_prompt 失败 (已忽略): %s", exc)
        return None


def _current_file(agent: Any) -> Optional[Any]:
    from pathlib import Path
    f = getattr(getattr(agent, "session", None), "file", None)
    return Path(f) if f is not None else None


def _user_events(path: Any) -> list[Dict[str, Any]]:
    """读 jsonl, 返回 (user/assistant 混合序号, user 序号, 内容) 列表。

    仅用于边界换算与指纹校验; 内容不外泄到调用方结果里。
    """
    out: list[Dict[str, Any]] = []
    if path is None or not path.exists():
        return out
    try:
        with path.open("r", encoding="utf-8") as fh:
            for line in fh:
                try:
                    import json
                    rec = json.loads(line)
                except (ValueError, TypeError):
                    continue
                if not isinstance(rec, dict):
                    continue
                t = rec.get("type")
                if t in ("user", "assistant") and "message" in rec:
                    out.append({"mixed_index": len(out) + 1, "type": t,
                                "content": str(
                                    (rec.get("message") or {}).get("content", "") or "")})
    except OSError as exc:
        log.debug("_user_events 读取失败: %s", exc)
    return out


def rebuild_from_session(agent: Any) -> Dict[str, Any]:
    """重启后从真实 jsonl 重建边界 (真相源是 jsonl, 不是进程内存)。"""
    h = ensure_history(getattr(agent, "kernel", None))
    path = _current_file(agent)
    sid = getattr(getattr(agent, "session", None), "session_id", "") or ""
    if h is None or not sid or path is None:
        return {"ok": False, "reason": "无 kernel/会话", "boundaries": 0}
    events = _user_events(path)
    state = instruction_state_of(agent)
    prompts = [e for e in events if e["type"] == "user"]
    added = 0
    start = len(h.status(sid).get("boundaries", []))
    for p in prompts[start:]:
        if h.append(sid, p["content"], state) is not None:
            added += 1
    return {"ok": True, "session_id": sid, "boundaries": len(prompts),
            "rebuilt": added, "source": "jsonl"}


def _evidence(child: Any, digest: str, state: str,
              preserved: bool, verified: bool, boundary: int) -> Dict[str, Any]:
    ev = {"kind": "boundary_fork", "boundary": boundary,
          "boundary_digest": digest, "instruction_state": state,
          "prompt_cache_preserved": bool(preserved),
          "boundary_verified": bool(verified)}
    try:
        child.append(EVIDENCE_TYPE, ev)
    except Exception as exc:  # noqa: BLE001 - 证据写入失败如实标记
        log.debug("branch evidence 写入失败: %s", exc)
        ev["evidence_written"] = False
        return ev
    ev["evidence_written"] = True
    return ev


def read_evidence(store: Any) -> Dict[str, Any]:
    """读 child 会话里的分支证据事件 (无则空 dict)。"""
    path = getattr(store, "file", None)
    if path is None:
        return {}
    try:
        import json
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                try:
                    rec = json.loads(line)
                except (ValueError, TypeError):
                    continue
                if isinstance(rec, dict) and rec.get("type") == EVIDENCE_TYPE:
                    return {k: v for k, v in rec.items()
                            if k not in ("type", "ts")}
    except OSError as exc:
        log.debug("read_evidence 失败: %s", exc)
    return {}


def fork_at_boundary(agent: Any, n: int) -> Dict[str, Any]:
    """/rewind fork N 的真实裁决 + 持久化分支出口。"""
    h = ensure_history(getattr(agent, "kernel", None))
    sid = getattr(getattr(agent, "session", None), "session_id", "") or ""
    if h is None or not sid:
        return {"ok": False, "reason": "无 kernel/会话 (fail-closed)"}
    path = _current_file(agent)
    events = _user_events(path)
    prompts = [e for e in events if e["type"] == "user"]
    # 指纹校验前置: 裁决边界必须真的来自 jsonl 里该 prompt, 且**在调用
    # history.fork 之前**完成 —— 拒绝时不能在裁决出口里留下已创建的分支对象
    # (防「审计说一套、执行做一套」以及失败路径的副作用)。
    st = h.status(sid)
    # ConversationHistory.status(sid) 成功态没有 "ok" 键, 用 boundaries 判定
    if "boundaries" in st and n <= len(prompts):
        bs = st.get("boundaries", [])
        if n <= len(bs):
            import hashlib
            d = hashlib.sha256(
                prompts[n - 1]["content"].encode("utf-8", "replace")
            ).hexdigest()[:16]
            if bs[n - 1].get("digest") != d:
                return {"ok": False, "reason": "边界指纹漂移 (fail-closed)",
                        "status": "denied", "session_id": sid}
    # 边界裁决: 越界 / 吊销 / 指令态漂移一律结构化拒绝
    r = h.fork(sid, n)
    if not r.ok:
        return {"ok": False, "reason": r.reason, "status": r.status,
                "session_id": sid}
    if n > len(prompts):
        return {"ok": False, "reason": "边界超出真实会话流 (jsonl 与历史不一致)",
                "status": "denied", "session_id": sid}
    verified = h.verify_boundary(sid, n, prompts[n - 1]["content"])
    if not verified:
        return {"ok": False, "reason": "边界指纹漂移 (fail-closed)",
                "status": "denied", "session_id": sid}
    # 换算 SessionStore.fork 的分支点: 第 n 条 user 之前的 user/assistant 混合序号
    at = prompts[n - 1]["mixed_index"] - 1
    try:
        from ..memory.sessions import SessionStore
        store = getattr(getattr(agent, "session", None), "store", None)
        if store is None:
            store = SessionStore(path.parent.parent) if path is not None else None
        if store is None or path is None:
            return {"ok": False, "reason": "会话存储不可用 (fail-closed)",
                    "session_id": sid}
        store.file = path
        store.session_id = sid
        child = store.fork(at_message=at, note="boundary fork @%d" % n)
    except Exception as exc:  # noqa: BLE001 - 文件层异常收敛, 不反噬
        log.debug("fork_at_boundary 文件层失败: %s", exc)
        return {"ok": False, "reason": "文件层分叉失败 (fail-closed)",
                "session_id": sid, "status": "denied"}
    b = r.boundary
    ev = _evidence(child, b.digest if b else "",
                   b.instruction_state if b else "",
                   r.prompt_cache_preserved, verified, n)
    return {"ok": True, "status": "fork", "session_id": sid,
            "branch_id": child.session_id, "history_branch": r.branch_id,
            "boundary": n, "at_message": at,
            "prompt_cache_preserved": r.prompt_cache_preserved,
            "original_unchanged": r.original_unchanged,
            "boundary_verified": verified, "evidence": ev,
            "stores_prompt_text": False, "network": False}


def edit_at_boundary(agent: Any, n: int) -> Dict[str, Any]:
    """/rewind N (Hermes 编辑重发语义) 的裁决出口: 原会话逐字不变。"""
    h = ensure_history(getattr(agent, "kernel", None))
    sid = getattr(getattr(agent, "session", None), "session_id", "") or ""
    if h is None or not sid:
        return {"ok": False, "reason": "无 kernel/会话 (fail-closed)"}
    r = h.rewind(sid, n)
    d = r.to_dict()
    d["session_id"] = sid
    return d


def boundary_status(agent: Any) -> Dict[str, Any]:
    h = ensure_history(getattr(agent, "kernel", None))
    sid = getattr(getattr(agent, "session", None), "session_id", "") or ""
    if h is None or not sid:
        return {"ok": False, "reason": "无 kernel/会话"}
    return {"ok": True, **h.status(sid)}


__all__ = ["ensure_history", "record_prompt", "rebuild_from_session",
           "fork_at_boundary", "edit_at_boundary", "boundary_status",
           "read_evidence", "instruction_state_of"]
