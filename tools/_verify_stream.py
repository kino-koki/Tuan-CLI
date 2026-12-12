import sys
sys.path.insert(0, "F:\\Tuan-CLI")
from tuan_cli.workflow import workflow_from_dict, build_default_engine, EV_TEXT_DELTA

wf = workflow_from_dict({"id": "s", "graph": {"nodes": [
    {"id": "start", "ntype": "start", "data": {"inputs": []}},
    {"id": "llm", "ntype": "llm", "data": {"model": "m", "prompt": "hi", "output": "out"}},
    {"id": "end", "ntype": "end", "data": {"outputs": [{"name": "o", "value": "llm.out"}]}}],
    "edges": [{"source": "start", "target": "llm"}, {"source": "llm", "target": "end"}]}})

received_tokens = []
def llm_fn(model, messages, stream, temperature, on_token=None):
    for tok in ["Deep", "Seek", " 流式"]:
        if on_token:
            on_token(tok)
        received_tokens.append(tok)
    return "".join(received_tokens)

eng = build_default_engine(llm_fn=llm_fn)
deltas = []
final = {}
for ev in eng.run(wf, stream_cb=lambda t: None):
    if ev.type == EV_TEXT_DELTA:
        deltas.append(ev.data["text"])
    if ev.type == "end":
        final = ev.data.get("outputs", {})
assert deltas and deltas[-1] == "DeepSeek 流式", f"流式 text_delta 异常: {deltas}"
assert final.get("o") == "DeepSeek 流式", f"输出未贯通: {final}"
assert received_tokens == ["Deep", "Seek", " 流式"], received_tokens
print(f"[PASS] 流式输出 text_delta={deltas[-1]!r}, final={final.get('o')!r}")
print("ALL PASS")
