import sys, os, tempfile, json
sys.path.insert(0, "F:\\Tuan-CLI")
from tuan_cli.workflow import workflow_from_dict, build_default_engine
from tuan_cli.workflow.chatflow import Chatflow
from tuan_cli.workflow.backends import PyCodeExecutor

wf = workflow_from_dict({"id": "s", "graph": {"nodes": [
    {"id": "start", "ntype": "start", "data": {"inputs": [{"name": "query"}]}},
    {"id": "llm", "ntype": "llm", "data": {"model": "m", "prompt": "用户问: {{query}}", "output": "reply"}},
    {"id": "answer", "ntype": "answer", "data": {"text": "{{llm.reply}}", "output": "answer"}},
    {"id": "end", "ntype": "end", "data": {"outputs": [{"name": "reply", "value": "llm.reply"}]}}],
    "edges": [{"source": "start", "target": "llm"}, {"source": "llm", "target": "answer"}, {"source": "answer", "target": "end"}]}})

def llm_fn(model, messages, stream, temperature, on_token=None):
    # 提取用户消息
    q = messages[-1]["content"]
    return f"回复: {q}"

eng = build_default_engine(llm_fn=llm_fn, code_fn=PyCodeExecutor().call)
pf = os.path.join(tempfile.gettempdir(), "tuan_cf_test.json")
if os.path.exists(pf): os.remove(pf)
cf = Chatflow(wf, eng, conversation_id="cf_test", persist_path=pf)

r1 = cf.send("你好")
assert "你好" in r1, r1
r2 = cf.send("再见")
assert "再见" in r2, r2
assert len(cf.history()) == 4, cf.history()
# 持久化
assert os.path.exists(pf)
data = json.loads(open(pf, encoding="utf-8").read())
assert len(data["messages"]) == 4, data
print("[PASS] chatflow 多轮:", r1, "|", r2)
print("[PASS] chatflow 持久化:", data["conversation_id"], len(data["messages"]), "条消息")
os.remove(pf)
print("ALL PASS")
