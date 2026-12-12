import sys
sys.path.insert(0, "F:\\Tuan-CLI")
from tuan_cli.workflow import workflow_from_dict
from tuan_cli.workflow.backends import build_runtime_engine

calls = []
def llm_fn(model, messages, stream, temperature, on_token=None):
    calls.append(messages[-1]["content"])
    return "agent回应"

eng = build_runtime_engine(llm_fn=llm_fn)
wf2 = workflow_from_dict({"id": "s", "graph": {"nodes": [
    {"id": "start", "ntype": "start", "data": {}},
    {"id": "agent", "ntype": "agent", "data": {"agent_id": "reviewer", "input_variables": [], "output": "r"}},
    {"id": "end", "ntype": "end", "data": {"outputs": [{"name": "r", "value": "agent.result"}]}}],
    "edges": [{"source": "start", "target": "agent"}, {"source": "agent", "target": "end"}]}})
for ev in eng.run(wf2):
    print("EV", ev.type, ev.node_id, ev.data)
