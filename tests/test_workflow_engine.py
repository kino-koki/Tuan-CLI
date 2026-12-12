"""Coze 式工作流引擎 + 知识库/RAG 单元测试。

覆盖:
  - 图模型 JSON 往返、start/end 节点按 ntype 查找（而非固定 id "start"/"end"）
  - llm / variable / template / condition / answer / question 节点执行
  - build_default_engine 未注入回调时的优雅降级（不再抛"未注册处理器"）
  - 知识库分块、索引与 RAG 检索
"""

from __future__ import annotations

import pytest

from tuan_cli.workflow import (
    workflow_from_dict, workflow_to_dict, build_default_engine,
    NT_LLM, NT_CONDITION, NT_START, NT_END, NT_ANSWER,
)
from tuan_cli.workflow.model import Node, Workflow
from tuan_cli.workflow.engine import (
    EV_NODE_START, EV_NODE_FINISH, EV_ANSWER, EV_END, EV_ERROR,
)
from tuan_cli.knowledge import KnowledgeBase, HashEmbedding


def _simple_wf(nodes: list, edges: list, variables: list | None = None) -> dict:
    """构造 Coze 风格 workflow dict。"""
    return {"id": "t", "name": "t", "graph": {"nodes": nodes, "edges": edges},
            "variables": variables or []}


# ---------------------------------------------------------------- 图模型

def test_start_end_found_by_ntype_not_id():
    """start/end 节点 id 任意时仍能按 ntype 找到（修复前返回 None）。"""
    wf = workflow_from_dict(_simple_wf(
        nodes=[
            {"id": "n1", "ntype": "start", "data": {"inputs": [{"name": "topic"}]}},
            {"id": "n2", "ntype": "end", "data": {"outputs": [{"name": "out", "value": "x"}]}},
        ],
        edges=[{"source": "n1", "target": "n2"}],
    ))
    assert wf.start_node() is not None and wf.start_node().id == "n1"
    assert wf.end_node() is not None and wf.end_node().id == "n2"


def test_workflow_json_roundtrip():
    wf = workflow_from_dict(_simple_wf(
        nodes=[
            {"id": "s", "ntype": "start", "data": {"inputs": [{"name": "a"}]}},
            {"id": "e", "ntype": "end", "data": {"outputs": [{"name": "out", "value": "a"}]}},
        ],
        edges=[{"source": "s", "target": "e"}],
    ))
    back = workflow_to_dict(wf)
    assert back["graph"]["nodes"][0]["ntype"] == "start"
    assert back["graph"]["nodes"][1]["id"] == "e"
    assert back["graph"]["edges"][0]["source"] == "s"


def test_unknown_node_type_rejected():
    with pytest.raises(ValueError):
        Node(id="x", ntype="does_not_exist")


# ---------------------------------------------------------------- 节点执行

def test_llm_node_interpolates_and_runs():
    calls = []

    def llm_fn(model, messages, stream, temperature):
        calls.append((model, messages, stream, temperature))
        return "DeepSeek 助力 tuan"

    wf = workflow_from_dict(_simple_wf(
        nodes=[
            {"id": "n1", "ntype": "start", "data": {"inputs": [{"name": "topic"}]}},
            {"id": "n2", "ntype": "llm", "data": {"model": "deepseek-chat",
                                                 "prompt": "介绍{{topic}}", "output": "content"}},
            {"id": "n3", "ntype": "end", "data": {"outputs": [{"name": "out", "value": "n2.content"}]}},
        ],
        edges=[{"source": "n1", "target": "n2"}, {"source": "n2", "target": "n3"}],
    ))
    engine = build_default_engine(llm_fn=llm_fn)
    events = list(engine.run(wf, {"topic": "编程"}))
    final = next(ev.data.get("outputs", {}) for ev in events if ev.type == EV_END)
    assert final["out"] == "DeepSeek 助力 tuan"
    assert calls[0][0] == "deepseek-chat"
    assert calls[0][1] == [{"role": "user", "content": "介绍编程"}]  # 模板已插值


def test_condition_selects_matched_port():
    wf = workflow_from_dict(_simple_wf(
        nodes=[
            {"id": "n1", "ntype": "start", "data": {"inputs": []}},
            {"id": "v1", "ntype": "variable", "data": {"variables": [
                {"name": "greeting", "value": "你好，{{topic}}"}]}},
            {"id": "c1", "ntype": "condition", "data": {"variable": "greeting",
                "cases": [{"port": "yes", "operator": "contains", "value": "你好"},
                          {"port": "no", "operator": "contains", "value": "再见"}]}},
            {"id": "yes_end", "ntype": "end", "data": {"outputs": [{"name": "out", "value": "greeting"}]}},
            {"id": "no_end", "ntype": "end", "data": {"outputs": [{"name": "out", "value": "greeting"}]}},
        ],
        edges=[{"source": "n1", "target": "v1"}, {"source": "v1", "target": "c1"},
               {"source": "c1", "target": "yes_end", "source_port": "yes"},
               {"source": "c1", "target": "no_end", "source_port": "no"}],
    ))
    engine = build_default_engine()
    events = list(engine.run(wf, {"topic": "世界"}))
    visited = [e.node_id for e in events if e.type == EV_NODE_FINISH]
    assert "yes_end" in visited and "no_end" not in visited  # 只沿命中分支


def test_answer_node_emits_answer_event():
    wf = workflow_from_dict(_simple_wf(
        nodes=[
            {"id": "n1", "ntype": "start", "data": {"inputs": [{"name": "topic"}]}},
            {"id": "a1", "ntype": "answer", "data": {"content": "{{topic}}，你好！"}},
            {"id": "n2", "ntype": "end", "data": {"outputs": [{"name": "out", "value": "a1.answer"}]}},
        ],
        edges=[{"source": "n1", "target": "a1"}, {"source": "a1", "target": "n2"}],
    ))
    engine = build_default_engine()
    events = list(engine.run(wf, {"topic": "编程"}))
    answers = [ev for ev in events if ev.type == EV_ANSWER]
    assert answers and answers[0].data["text"] == "编程，你好！"


def test_question_node_uses_user_input_fn():
    wf = workflow_from_dict(_simple_wf(
        nodes=[
            {"id": "n1", "ntype": "start", "data": {"inputs": []}},
            {"id": "q1", "ntype": "question", "data": {"prompt": "确认？", "options": ["是", "否"], "var": "choice"}},
            {"id": "n2", "ntype": "end", "data": {"outputs": [{"name": "out", "value": "choice"}]}},
        ],
        edges=[{"source": "n1", "target": "q1"}, {"source": "q1", "target": "n2"}],
    ))
    engine = build_default_engine()
    seen = []
    for ev in engine.run(wf, {}, user_input_fn=lambda prompt, options: "是"):
        seen.append(ev)
    answers = [ev for ev in seen if ev.type == EV_ANSWER]
    assert answers and answers[0].data["text"] == "是"
    final = next(ev.data.get("outputs", {}) for ev in seen if ev.type == EV_END)
    assert final["out"] == "是"


# ---------------------------------------------------------------- 优雅降级

def test_missing_business_callback_degrades_gracefully():
    """未注入 plugin/knowledge 等回调时不再抛"未注册处理器"，而是返回可读降级结果。"""
    wf = workflow_from_dict(_simple_wf(
        nodes=[
            {"id": "n1", "ntype": "start", "data": {"inputs": []}},
            {"id": "p1", "ntype": "plugin", "data": {"plugin_id": "demo",
                                                    "tool_name": "demo", "output": "result"}},
            {"id": "n2", "ntype": "end", "data": {"outputs": [{"name": "out", "value": "p1.result"}]}},
        ],
        edges=[{"source": "n1", "target": "p1"}, {"source": "p1", "target": "n2"}],
    ))
    engine = build_default_engine()  # 不注入任何业务回调
    events = list(engine.run(wf, {}))
    assert not any(ev.type == EV_ERROR for ev in events), "不应出错"
    final = next(ev.data.get("outputs", {}) for ev in events if ev.type == EV_END)
    assert final["out"]["status"] == "not_configured"
    assert "plugin" in final["out"]["capability"]


def test_llm_missing_callback_returns_readable_error():
    wf = workflow_from_dict(_simple_wf(
        nodes=[
            {"id": "n1", "ntype": "start", "data": {"inputs": []}},
            {"id": "l1", "ntype": "llm", "data": {"model": "m", "prompt": "hi", "output": "content"}},
            {"id": "n2", "ntype": "end", "data": {"outputs": [{"name": "out", "value": "l1.content"}]}},
        ],
        edges=[{"source": "n1", "target": "l1"}, {"source": "l1", "target": "n2"}],
    ))
    engine = build_default_engine()
    events = list(engine.run(wf, {}))
    final = next(ev.data.get("outputs", {}) for ev in events if ev.type == EV_END)
    assert "未配置 LLM" in final["out"]


def test_engine_errors_on_unknown_type_without_default():
    """没有注册处理器且无 default_handler 时仍应报错而非静默。"""
    wf = workflow_from_dict(_simple_wf(
        nodes=[
            {"id": "n1", "ntype": "start", "data": {"inputs": []}},
            {"id": "x1", "ntype": "chatflow", "data": {"workflow_id": "x"}},
            {"id": "n2", "ntype": "end", "data": {"outputs": []}},
        ],
        edges=[{"source": "n1", "target": "x1"}, {"source": "x1", "target": "n2"}],
    ))
    from tuan_cli.workflow.engine import WorkflowEngine
    engine = WorkflowEngine()  # 无任何注册 + 无 default_handler
    events = list(engine.run(wf, {}))
    assert any(ev.type == EV_ERROR for ev in events)


# ---------------------------------------------------------------- 知识库 / RAG

def test_knowledge_base_index_and_retrieve():
    kb = KnowledgeBase(embedder=HashEmbedding(dim=64))
    ids = kb.add_document("readme.md",
                          "tuan 是融合 Trae CN、CodeArts Agent、Coze 能力的 Python 编码与工作流智能体。")
    assert ids, "文档未分块"
    kb.index()
    hits = kb.retrieve("工作流引擎", top_k=2)
    assert hits, "检索无结果"
    ctx = kb.format_context("工作流引擎", top_k=2)
    assert "tuan" in ctx


def test_knowledge_node_uses_kb_callback():
    from tuan_cli.workflow import build_default_engine
    captured = {}

    def kb_fn(query, datasets, top_k):
        captured["query"] = query
        return [{"text": "知识块", "score": 0.9}]

    wf = workflow_from_dict(_simple_wf(
        nodes=[
            {"id": "n1", "ntype": "start", "data": {"inputs": [{"name": "q"}]}},
            {"id": "k1", "ntype": "knowledge", "data": {"query": "{{q}}", "top_k": 3, "output": "chunks"}},
            {"id": "n2", "ntype": "end", "data": {"outputs": [{"name": "out", "value": "k1.chunks"}]}},
        ],
        edges=[{"source": "n1", "target": "k1"}, {"source": "k1", "target": "n2"}],
    ))
    engine = build_default_engine(knowledge_fn=kb_fn)
    events = list(engine.run(wf, {"q": "工作流"}))
    final = next(ev.data.get("outputs", {}) for ev in events if ev.type == EV_END)
    assert captured["query"] == "工作流"
    assert final["out"][0]["text"] == "知识块"
