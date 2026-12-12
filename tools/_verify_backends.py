import sys, json, os, tempfile
sys.path.insert(0, "F:\\Tuan-CLI")
from tuan_cli.workflow.backends import SQLiteBackend, PyCodeExecutor, build_runtime_engine
from tuan_cli.workflow import workflow_from_dict, EV_ERROR

# --- 1. PyCodeExecutor: 沙箱 Python 执行 ---
code = PyCodeExecutor(timeout=10)
r = code.call("result = {'double': inputs['x'] * 2, 'name': inputs['name'].upper()}", "python", {"x": 21, "name": "tuan"})
assert r == {"double": 42, "name": "TUAN"}, r
print("[PASS] code 节点沙箱执行:", r)

# --- 2. SQLiteBackend: 真实 SQLite ---
dbp = os.path.join(tempfile.gettempdir(), "tuan_wf_test.db")
if os.path.exists(dbp): os.remove(dbp)
db = SQLiteBackend(dbp)
db.call("create", "t", "CREATE TABLE IF NOT EXISTS t (id INTEGER PRIMARY KEY, name TEXT, score REAL)")
db.call("insert", "t", "INSERT INTO t (name, score) VALUES (:name, :score)", {"name": "alice", "score": 95.5})
db.call("insert", "t", "INSERT INTO t (name, score) VALUES (:name, :score)", {"name": "bob", "score": 88.0})
rows = db.call("select", "t", "SELECT * FROM t WHERE score >= :m", {"m": 90})
assert rows and rows[0]["name"] == "alice", rows
print("[PASS] database 节点 SQLite:", rows)

# --- 3. 引擎贯通: code + database + 变量 + end ---
wf = workflow_from_dict({"id": "s", "graph": {"nodes": [
    {"id": "start", "ntype": "start", "data": {"inputs": [{"name": "x"}]}},
    {"id": "code", "ntype": "code", "data": {"code": "result = {'d': inputs['x'] * 3}", "input_variables": [{"name": "x", "value": "x"}], "output": "d"}},
    {"id": "db", "ntype": "database", "data": {"operation": "select", "table": "t", "query": "SELECT * FROM t LIMIT 1", "output": "rows"}},
    {"id": "end", "ntype": "end", "data": {"outputs": [{"name": "d", "value": "code.d"}, {"name": "first", "value": "db.rows[0].name"}]}}],
    "edges": [{"source": "start", "target": "code"}, {"source": "code", "target": "db"}, {"source": "db", "target": "end"}]}})

eng = build_runtime_engine(db_path=dbp)
final = {}
err = None
for ev in eng.run(wf, {"x": 5}):
    if ev.type == EV_ERROR: err = ev.data.get("error")
    if ev.type == "end": final = ev.data.get("outputs", {})
assert err is None, f"引擎错误: {err}"
assert final.get("d") == 15, final
assert final.get("first") == "alice", final
print("[PASS] 引擎 code+database 贯通:", final)
try:
    eng.db_backend.close()
except Exception:
    pass
try:
    os.remove(dbp)
except OSError:
    pass
print("ALL PASS")
