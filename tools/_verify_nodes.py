import sys
sys.path.insert(0, "F:\\Tuan-CLI")
from tuan_cli.workflow import workflow_from_dict, EV_ERROR
from tuan_cli.workflow.backends import build_runtime_engine, LoopExecutor, ChatflowRegistry

calls = []
def llm_fn(model, messages, stream, temperature, on_token=None):
    calls.append(messages[-1]["content"])
    return "agent回应"

eng = build_runtime_engine(llm_fn=llm_fn)

# --- loop 节点: 执行 body 子图 3 次 ---
wf = workflow_from_dict({"id": "s", "graph": {"nodes": [
    {"id": "start", "ntype": "start", "data": {"inputs": [{"name": "x"}]}},
    {"id": "loop", "ntype": "loop", "data": {"loop_count": 3, "output": "results",
        "body": {"nodes": [
            {"id": "code", "ntype": "code", "data": {"code": "result = {'v': inputs['x'] + inputs['i']}", "input_variables": [{"name": "x", "value": "x"}, {"name": "i", "value": "i"}], "output": "out"}},
            {"id": "end", "ntype": "end", "data": {"outputs": [{"name": "out", "value": "code.v"}]}}],
            "edges": [{"source": "code", "target": "end"}]}}},
    {"id": "end", "ntype": "end", "data": {"outputs": [{"name": "results", "value": "loop.results"}]}}],
    "edges": [{"source": "start", "target": "loop"}, {"source": "loop", "target": "end"}]}})
final = {}
err = None
for ev in eng.run(wf, {"x": 100}):
    if ev.type == EV_ERROR: err = ev.data.get("error")
    if ev.type == "end": final = ev.data.get("outputs", {})
assert err is None, err
assert final.get("results") == [{"out": 100}, {"out": 101}, {"out": 102}], final
print("[PASS] loop 节点 x3:", final["results"])

# --- agent 节点: LLM 驱动 ---
wf2 = workflow_from_dict({"id": "s", "graph": {"nodes": [
    {"id": "start", "ntype": "start", "data": {}},
    {"id": "agent", "ntype": "agent", "data": {"agent_id": "reviewer", "input_variables": [], "output": "r"}},
    {"id": "end", "ntype": "end", "data": {"outputs": [{"name": "r", "value": "agent.result"}]}}],
    "edges": [{"source": "start", "target": "agent"}, {"source": "agent", "target": "end"}]}})
final2 = {}
for ev in eng.run(wf2):
    if ev.type == "end": final2 = ev.data.get("outputs", {})
assert final2.get("r") == "agent回应", final2
assert any("子智能体" in c for c in calls), calls
print("[PASS] agent 节点 LLM 驱动:", final2["r"])

# --- chatflow 节点: 注册表 ---
reg = eng._chatflow_registry
reg.register("cf1", {"id": "c", "graph": {"nodes": [
    {"id": "start", "ntype": "start", "data": {}},
    {"id": "answer", "ntype": "answer", "data": {"text": "chatflow回复: {{query}}", "output": "a"}},
    {"id": "end", "ntype": "end", "data": {"outputs": [{"name": "a", "value": "answer.a"}]}}],
    "edges": [{"source": "start", "target": "answer"}, {"source": "answer", "target": "end"}]}})
r = reg.call("cf1", {"query": "你好"})
assert "chatflow回复: 你好" in r["result"], r
print("[PASS] chatflow 节点注册表:", r["result"])

# --- 子图变量继承 (loop 内引用外层 x) ---
print("ALL PASS")
