# -*- coding: utf-8 -*-
"""v56: 短期工作记忆层「真接线」回归锁。

v54 实现了 WorkingMemory 并注册成 kernel 服务, 但主 prompt 构建路径
(core/prompts.build_task_context ← core/agent.py / core/agent_turn.py) 与
tools/memory_tool.memory_recall 从未取它 —— 短期记忆只在 `/memory short`
与 `/memory recall` 里可见, Agent 对话完全不消费, 属于「注册了却没接线」。

本组测试锁住: 主链路注入、旧行为不变、自定义后端兼容、工具召回同源,
以及两处调用点真的把 working_memory 传进 build_task_context。
"""
from __future__ import annotations

import ast
import inspect
from pathlib import Path

from tuan_cli.core.prompts import build_task_context
from tuan_cli.memory.store import MemoryStore
from tuan_cli.memory.working_memory import WorkingMemory

ROOT = Path(__file__).resolve().parent.parent


def _store(tmp_path: Path) -> MemoryStore:
    return MemoryStore(tmp_path, fts_enabled=True)


def test_build_task_context_injects_working_layer(tmp_path: Path) -> None:
    """working 传入时, 短期条目以 [短期] 注入首条 user 前的任务上下文。"""
    store = _store(tmp_path)
    wm = WorkingMemory(capacity=4, ttl=600)
    eid = wm.add("本轮约定用 oliveink 作为强调色", kind="feedback")
    assert eid is not None
    out = build_task_context("强调色怎么定", memory_store=store, working=wm)
    assert "[短期]" in out, "短期层必须可机器校验地出现在注入上下文里"
    assert "oliveink" in out
    assert "短期 1 条" in out


def test_working_none_is_byte_identical_to_legacy(tmp_path: Path) -> None:
    """working=None 时与 v53 行为逐字一致 (旧调用方不受影响)。"""
    store = _store(tmp_path)
    store.append_memory("部署脚本藏在 scripts/deploy.ps1")
    wm = WorkingMemory(capacity=4, ttl=600)
    wm.add("不该出现的短期条目 XYZMARK")
    legacy = build_task_context("今天天气怎么样", memory_store=store)
    explicit_none = build_task_context("今天天气怎么样", memory_store=store,
                                       working=None)
    assert legacy == explicit_none
    assert "[短期]" not in legacy
    assert "XYZMARK" not in legacy
    assert "deploy.ps1" in legacy, "长期召回不得因新增参数退化"


def test_short_layer_not_persisted(tmp_path: Path) -> None:
    """注入短期层不写长期库: 会话级、不落盘。"""
    store = _store(tmp_path)
    wm = WorkingMemory(capacity=4, ttl=600)
    wm.add("仅会话内可见的临时约定")
    build_task_context("临时约定", memory_store=store, working=wm)
    assert not any("仅会话内可见" in h.get("content", "")
                   for h in store.search("仅会话内可见", limit=10)), \
        "短期层注入绝不能污染长期记忆库"


def test_custom_backend_without_working_param_is_safe(tmp_path: Path) -> None:
    """自定义存储后端 (recall_context 无 working 形参) 传入 working 不炸。"""
    class Legacy:
        def recall_context(self, task: str, limit: int = 5) -> str:
            return "[与任务相关的记忆]\n- legacy hit"

    out = build_task_context("任意任务", memory_store=Legacy(),
                             working=WorkingMemory(capacity=2, ttl=60))
    assert "legacy hit" in out
    assert "[短期]" not in out, "后端不支持时诚实降级, 不假装注入"


def test_memory_recall_tool_consumes_same_working_layer(tmp_path: Path) -> None:
    """memory_recall 工具与主 prompt 消费同一个 working_memory 单例。"""
    from tuan_cli.tools.base import ToolContext
    from tuan_cli.tools.memory_tool import memory_recall

    store = _store(tmp_path)
    wm = WorkingMemory(capacity=4, ttl=600)
    wm.add("工具侧也应看见的短期事实 TOOLMARK")

    class Kernel:
        def require(self, name: str):
            assert name == "memory_store"
            return store

        def get(self, name: str):
            return wm if name == "working_memory" else None

    out = memory_recall(ToolContext(kernel=Kernel(), workspace=str(tmp_path)),
                        "短期事实")
    assert "[短期]" in out and "TOOLMARK" in out, \
        "工具召回必须与 /memory recall、主 prompt 同源"


def test_agent_call_sites_pass_working(tmp_path: Path) -> None:
    """两个主链路调用点真的把 working_memory 服务传进 build_task_context。"""
    for rel in ("tuan_cli/core/agent.py", "tuan_cli/core/agent_turn.py"):
        tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
        calls = [n for n in ast.walk(tree)
                 if isinstance(n, ast.Call)
                 and getattr(n.func, "id", None) == "build_task_context"]
        assert calls, f"{rel} 必须调用 build_task_context"
        passed = False
        for c in calls:
            kws = {k.arg: k.value for k in c.keywords}
            w = kws.get("working")
            if w is None:
                continue
            src = ast.unparse(w)
            if "working_memory" in src and "kernel" in src:
                passed = True
        assert passed, f"{rel} 必须从 kernel 取 working_memory 并传入"


def test_prompt_signature_exposes_working() -> None:
    """build_task_context 的 working 形参是公开接口, 且默认 None。"""
    params = inspect.signature(build_task_context).parameters
    assert "working" in params
    assert params["working"].default is None
