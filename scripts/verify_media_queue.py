"""Phase 3 验收: 媒体任务队列 submit/状态/取消/清理。"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tuan_cli.web.media_queue import MediaQueue

q = MediaQueue(max_workers=2)

# 1. 成功任务
done = []
job1 = q.submit("music", {"duration": 0.2}, lambda p: (time.sleep(0.2), done.append(1), "ok")[2])
# 2. 失败任务
job2 = q.submit("t2i", {}, lambda p: (_ for _ in ()).throw(ValueError("no api key")))
# 3. 立即取消 pending 任务
job3 = q.submit("tts", {}, lambda p: time.sleep(5))

time.sleep(0.05)
assert job3.status in ("pending", "running"), job3.status
assert q.cancel(job3.id), "取消失败"

job1.future.result()
job2.future.result()
time.sleep(0.1)

assert job1.status == "done" and job1.result == "ok", (job1.status, job1.result)
assert job2.status == "error" and "no api key" in job2.error, (job2.status, job2.error)
assert job3.status == "cancelled", job3.status

jobs = q.list_jobs()
assert len(jobs) == 3, len(jobs)
stats = q.stats()
assert stats["done"] == 1 and stats["error"] == 1 and stats["cancelled"] == 1, stats

# 清理已完成
cleared = q.clear_finished()
assert cleared == 3, cleared
assert q.stats()["total"] == 0, q.stats()

q.shutdown()
print("[ok] MediaQueue submit/done/error/cancel/list/stats/clear 全部通过")
