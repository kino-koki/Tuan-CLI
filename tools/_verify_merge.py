"""验证 Coze 工作流引擎 + 知识库模块真实运行。"""
import json
import sys

sys.path.insert(0, "F:\\Tuan-CLI")

from tuan_cli.workflow import (
    workflow_from_dict, build_default_engine, workflow_to_dict,
    NT_LLM, NT_CONDITION, NT_PLUGIN, NT_VARIABLE,
)

# ---- 1. 工作流模型往返 ----
wf_json = {
    "id": "demo",
    "name": "demo",
    "graph": {
        "nodes": [
            {"id": "start", "ntype": "start", "data": {"inputs": [{"name": "topic"}]}},
            {"id": "v1", "ntype": "variable", "data": {"variables": [
                {"name": "greeting", "value": "你好，{{topic}}！"}]}},
            {"id": "llm", "ntype": "llm", "data": {"model": "deepseek-chat",
                                                   "prompt": "用一句话介绍{{topic}}", "output": "content"}},
            {"id": "cond", "ntype": "condition", "data": {"variable": "greeting",
                "cases": [{"port": "yes", "operator": "contains", "value": "你好"}]}},
            {"id": "end", "ntype": "end", "data": {"outputs": [{"name": "out", "value": "llm.content"}]}},
        ],
        "edges": [
            {"source": "start", "target": "v1"},
            {"source": "v1", "target": "llm"},
            {"source": "llm", "target": "cond"},
            {"source": "cond", "target": "end", "source_port": "yes"},
        ],
    },
}
wf = workflow_from_dict(wf_json)
assert wf.node("llm").ntype == NT_LLM, "llm 节点类型错误"
assert wf.node("cond").ntype == NT_CONDITION, "condition 节点类型错误"
back = workflow_to_dict(wf)
assert back["graph"]["nodes"][0]["ntype"] == "start", "序列化往返失败"
print("[PASS] workflow 模型往返")

# ---- 2. 引擎执行（含模板插值 + 条件分支 + llm 回调） ----
calls = []
def llm_fn(model, messages, stream, temperature):
    calls.append(model)
    return "DeepSeek 助力 tuan"

engine = build_default_engine(llm_fn=llm_fn)
events = []
final = {}
for ev in engine.run(wf, {"topic": "编程"}):
    events.append((ev.type, ev.node_id))
    if ev.type == "end":
        final = ev.data.get("outputs", {})
assert any(t == "node_start" for t, _ in events), "无 node_start 事件"
assert final.get("out") == "DeepSeek 助力 tuan", f"llm 输出未贯通: {final}"
assert calls == ["deepseek-chat"], f"llm 模型参数错误: {calls}"
print(f"[PASS] 引擎执行 -> 输出 {final.get('out')!r}")

# ---- 3. 知识库 / RAG ----
from tuan_cli.knowledge import KnowledgeBase, HashEmbedding

kb = KnowledgeBase(embedder=HashEmbedding(dim=64))
ids = kb.add_document("readme.md", "tuan 是融合 Trae CN、CodeArts Agent、Coze 能力的 Python 编码与工作流智能体。")
assert ids, "文档未分块"
kb.index()
hits = kb.retrieve("工作流引擎", top_k=2)
assert hits, "知识库检索无结果"
ctx = kb.format_context("工作流引擎", top_k=2)
assert "tuan" in ctx, f"RAG 上下文缺失: {ctx[:80]}"
print(f"[PASS] 知识库/RAG -> 命中 {len(hits)} 块, top_score={hits[0]['score']:.3f}")

print("ALL PASS")
