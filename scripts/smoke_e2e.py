"""端到端烟测: 起真实 WebServer, 打 MH 模板/数据流图/媒体队列端点。"""
import json
import sys
import threading
import time
import urllib.request
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import tempfile
from tuan_cli.web.server import WebServer

ws = tempfile.mkdtemp(prefix="tuan_smoke_")
srv = WebServer(None, ws, host="127.0.0.1", port=0)
# 直接构造 HTTP 服务 (绕过阻塞的 serve_forever)
from tuan_cli.web.server import _WebHTTPServer
httpd = _WebHTTPServer(("127.0.0.1", 0), srv)
srv._httpd = httpd
srv.port = httpd.server_address[1]
port = srv.port
base = f"http://127.0.0.1:{port}"
t = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
t.start()
time.sleep(0.3)


def get(path):
    req = urllib.request.Request(base + path,
                                 headers={"X-Tuan-Token": srv.api_token})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


def post(path, body):
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(base + path, data=data,
                                 headers={"Content-Type": "application/json",
                                          "X-Tuan-Token": srv.api_token})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


ok = True

# 1. graph models 分组端点
st, j = get("/api/graph/models")
print(("ok " if st == 200 and j.get("ok") else "FAIL ") + f"/api/graph/models -> {st}, "
      f"providers={len(j.get('providers', []))}, img={len(j.get('image_models', []))}, "
      f"vid={len(j.get('video_models', []))}")
ok &= (st == 200 and "image_models" in j and "video_models" in j)

# 2. MH 模板列表
st, j = get("/api/mh/templates")
tpls = j.get("templates", [])
print(("ok " if st == 200 and len(tpls) == 5 else "FAIL ") + f"/api/mh/templates -> {st}, {len(tpls)} 模板")
ok &= (st == 200 and len(tpls) == 5)

# 3. MH 用模板创建项目
st, j = post("/api/mh/project", {"name": "烟测项目", "template": "product_intro"})
pid = j.get("project_id", "")
mhj = j.get("mh_json", {})
nodes = mhj.get("nodes", []) if isinstance(mhj, dict) else []
print(("ok " if st == 200 and j.get("ok") and mhj.get("duration") == 8.0 else "FAIL ") +
      f"/api/mh/project(template=product_intro) -> {st}, pid={pid}, dur={mhj.get('duration')}, "
      f"nodes={len(nodes)}")
ok &= (st == 200 and j.get("ok") and mhj.get("duration") == 8.0)

# 4. 图保存 + 运行 (music 节点, 不依赖外部 API)
graph = {"name": "烟测图", "data": {
    "nodes": [{"id": "n1", "type": "audio_music",
               "params": {"duration": 0.3, "freq": 440, "waveform": "sine"}}],
    "edges": []}}
st, j = post("/api/graph/save", {"id": "smoke", "name": "烟测图", "data": graph["data"]})
print(("ok " if st == 200 and j.get("ok") else "FAIL ") + f"/api/graph/save -> {st}")
ok &= (st == 200)

st, j = post("/api/graph/run", {"id": "smoke", "data": graph["data"], "name": "烟测图"})
results = j.get("results", {})
n1_out = (results.get("n1") or {}).get("out_path", "")
media_ok = bool(n1_out) and Path(n1_out).exists()
print(("ok " if st == 200 and j.get("ok") and media_ok else "FAIL ") +
      f"/api/graph/run(music) -> {st}, ok={j.get('ok')}, n1.out_path={n1_out!r}, "
      f"存在={media_ok}, error={j.get('error','')}")
ok &= (st == 200 and j.get("ok") and media_ok)

# 5. 媒体队列 submit (music, 不依赖外部)
st, j = post("/api/media/submit", {"kind": "music",
                                   "params": {"duration": 0.3, "freq": 523.25}})
jid = j.get("job_id", "")
print(("ok " if st == 200 and jid else "FAIL ") + f"/api/media/submit(music) -> {st}, job_id={jid}")
ok &= (st == 200 and bool(jid))

# 轮询直到 done
final = None
for _ in range(30):
    st, j = get(f"/api/media/job?id={jid}")
    final = j.get("job", {})
    if final.get("status") in ("done", "error"):
        break
    time.sleep(0.2)
done_ok = final.get("status") == "done"
print(("ok " if done_ok else "FAIL ") + f"媒体任务完成 -> status={final.get('status')}, "
      f"result={final.get('result')}")

# 6. 媒体队列 stats
st, j = get("/api/media/stats")
print(("ok " if st == 200 and j.get("ok") else "FAIL ") + f"/api/media/stats -> {j.get('stats')}")
ok &= (st == 200)

httpd.shutdown()
print("\n" + ("[ok] 全部端到端烟测通过" if ok else "[fail] 存在失败项"))
sys.exit(0 if ok else 1)
