"""CronRunner: 任务执行 + 异常隔离 + 结果落会话流 (离线, 不跑真实模型)。"""
import json
import time
from pathlib import Path

from tuan_cli.cron.runner import CronRunner, _write_output, run_due_jobs
from tuan_cli.cron.store import CronStore
from tuan_cli.memory.sessions import SessionStore


class _FakeAgent:
    def __init__(self, out="cron 产出"):
        self.out = out

    def run(self, prompt, stream=False):
        return self.out


class _FakeKernel:
    def __init__(self, store, agent_out):
        self._store = store
        self._agent_out = agent_out
        self._agent = None

    def get(self, name):
        if name == "cron_store":
            return self._store
        if name == "model_adapter":
            return object()
        return None

    def require(self, name):
        return self.get(name)

    def register(self, *a, **k):
        pass

    def activate_all(self):
        pass


def _make(tmp_path, agent_out="周期性报告"):
    store = CronStore(tmp_path)
    job = store.add("日报", "写今日日报", interval_minutes=60)
    job["last_run"] = 0  # 确保到期
    # 重写 last_run 到磁盘
    jobs = store._read()
    for j in jobs:
        if j["id"] == job["id"]:
            j["last_run"] = 0
    store._write(jobs)

    kernel = _FakeKernel(store, agent_out)

    # 用 monkeypatch 替换 Agent 构造
    import tuan_cli.cron.runner as runner_mod
    runner_mod.Agent = lambda *a, **k: _FakeAgent(agent_out)
    return store, job, kernel


def test_run_job_writes_session_and_marks_run(tmp_path):
    import tuan_cli.cron.runner as runner_mod
    store, job, kernel = _make(tmp_path, "今日完成 A/B/C")
    runner = CronRunner(kernel, config=None, workspace=str(tmp_path), home=tmp_path)
    res = runner.run_job(job, stream=False)
    assert res["ok"] is True
    assert "今日完成" in res["output"]
    # 结果落进会话流
    sess = SessionStore(tmp_path)
    files = sess.list_sessions()
    assert files, "应生成 cron 会话流"
    content = files[0].read_text(encoding="utf-8")
    assert "今日完成" in content
    assert job["id"] in content
    # mark_run 已写回
    assert store.due() == [] or all(j["id"] != job["id"] or j["last_run"] for j in store.list())


def test_run_job_isolates_exception(tmp_path):
    import tuan_cli.cron.runner as runner_mod

    class _Boom:
        def run(self, prompt, stream=False):
            raise RuntimeError("agent exploded")

    runner_mod.Agent = lambda *a, **k: _Boom()
    store = CronStore(tmp_path)
    job = store.add("坏任务", "会崩", interval_minutes=60)
    jobs = store._read()
    for j in jobs:
        if j["id"] == job["id"]:
            j["last_run"] = 0
    store._write(jobs)
    kernel = _FakeKernel(store, "")
    runner = CronRunner(kernel, config=None, workspace=str(tmp_path), home=tmp_path)
    res = runner.run_job(job, stream=False)
    assert res["ok"] is False
    assert "agent exploded" in res["error"]
    # 失败也写了 job.error 事件, 不向上抛
    sess = SessionStore(tmp_path)
    assert any("job.error" in f.read_text(encoding="utf-8") for f in sess.list_sessions())


def test_run_due_jobs_counts(tmp_path):
    import tuan_cli.cron.runner as runner_mod
    runner_mod.Agent = lambda *a, **k: _FakeAgent("ok")
    store = CronStore(tmp_path)
    for i in range(2):
        j = store.add(f"任务{i}", f"prompt{i}", interval_minutes=60)
        jobs = store._read()
        for x in jobs:
            if x["id"] == j["id"]:
                x["last_run"] = 0
        store._write(jobs)
    kernel = _FakeKernel(store, "ok")
    n = run_due_jobs(kernel, config=None, workspace=str(tmp_path), home=tmp_path)
    assert n == 2


# ------------------------------------------------------------------ 结果落盘 (_write_output)

def test_write_output_success(tmp_path):
    out_file = tmp_path / "sub" / "result.md"
    job = {"id": "abc123", "name": "日报", "output": str(out_file)}
    _write_output(job, "这是任务产出内容", None)
    assert out_file.exists()
    content = out_file.read_text(encoding="utf-8")
    assert "这是任务产出内容" in content
    assert "日报" in content  # 头部含任务名


def test_write_output_failure(tmp_path):
    out_file = tmp_path / "result.md"
    job = {"id": "abc123", "name": "日报", "output": str(out_file)}
    _write_output(job, "", "模型超时")
    content = out_file.read_text(encoding="utf-8")
    assert "[失败] 模型超时" in content


def test_write_output_no_target_is_noop(tmp_path):
    _write_output({"id": "x", "name": "y"}, "内容", None)  # 无 output, 不应抛异常


def test_write_output_bad_path_silent(tmp_path):
    # 写不进去的目标必须静默失败、不抛异常。用"目标是个目录"来构造 ——
    # 旧写法用的是 Windows 盘符路径, 在 POSIX 上它只是一个**合法的相对文件名**,
    # 结果测试真的在仓库根目录里造出一个 "Z:\no\such\dir\out.md" 文件。
    _write_output({"id": "x", "output": str(tmp_path)}, "内容", None)


def test_run_job_writes_output_file(tmp_path):
    import tuan_cli.cron.runner as runner_mod
    out_file = tmp_path / "report.md"
    store, job, kernel = _make(tmp_path, "今日完成 A/B/C")
    store.update(job["id"], output=str(out_file))
    job = store.get(job["id"])
    runner = CronRunner(kernel, config=None, workspace=str(tmp_path), home=tmp_path)
    res = runner.run_job(job, stream=False)
    assert res["ok"] is True
    assert out_file.exists()
    assert "今日完成" in out_file.read_text(encoding="utf-8")


# ------------------------------------------------------------------ 墙钟超时 + 调度互斥


class _Cfg:
    """极简 config 桩: 只支持 .get(key, default)。"""

    def __init__(self, d):
        self.d = dict(d)

    def get(self, key, default=None):
        return self.d.get(key, default)


def test_run_job_timeout_abandons_and_marks_run(tmp_path, monkeypatch):
    """卡死的任务到墙钟上限应强判失败返回, 不拖垮调度; 且 mark_run 防热循环重触发。"""
    import tuan_cli.cron.runner as runner_mod

    class _Slow:
        def run(self, prompt, stream=False):
            time.sleep(4)
            return "迟到的结果"

    monkeypatch.setattr(runner_mod, "Agent", lambda *a, **k: _Slow())
    store = CronStore(tmp_path)
    job = store.add("慢任务", "会卡住", interval_minutes=60)
    jobs = store._read()
    for x in jobs:
        if x["id"] == job["id"]:
            x["last_run"] = 0
    store._write(jobs)
    kernel = _FakeKernel(store, "")
    runner = CronRunner(kernel, _Cfg({"cron.job_timeout": 1, "cron.notify": False}),
                        workspace=str(tmp_path), home=tmp_path)
    t0 = time.time()
    res = runner.run_job(job, stream=False)
    elapsed = time.time() - t0
    assert res["ok"] is False
    assert "超时" in (res["error"] or "")
    assert elapsed < 3.5  # 未等满 4 秒即返回
    # 超时也算执行过: last_run 已推进, 下个周期才重试 (不会每 tick 热循环重 firing)
    assert all(j["last_run"] > 0 for j in store.list())
    # 失败写进会话流 job.error
    sess = SessionStore(tmp_path)
    assert any("job.error" in f.read_text(encoding="utf-8") for f in sess.list_sessions())


def test_run_due_jobs_skips_while_another_sweep_holds_lock(tmp_path, monkeypatch):
    """已有调度进程持锁时, 第二个调度方应整体跳过, 而不是重复执行同一批任务。"""
    import tuan_cli.cron.runner as runner_mod
    monkeypatch.setattr(runner_mod, "Agent", lambda *a, **k: _FakeAgent("x"))
    store = CronStore(tmp_path)
    j = store.add("任务A", "p", interval_minutes=60)
    jobs = store._read()
    for x in jobs:
        if x["id"] == j["id"]:
            x["last_run"] = 0
    store._write(jobs)
    kernel = _FakeKernel(store, "x")

    with runner_mod._sweep_lock(tmp_path) as got:
        assert got is True  # 第一把锁应成功获取
        n = run_due_jobs(kernel, config=None, workspace=str(tmp_path), home=tmp_path)
        assert n == 0  # 锁被占用: 本轮整体跳过
        assert all(x["last_run"] == 0 for x in store.list())  # 一个都没被执行

    # 锁释放后恢复正常执行
    n = run_due_jobs(kernel, config=None, workspace=str(tmp_path), home=tmp_path)
    assert n == 1


def test_run_due_jobs_rereads_due_inside_lock(tmp_path, monkeypatch):
    """回归: due 列表必须在拿到调度锁之后再读, 不能在锁外快照。

    此前 run_due_jobs 在锁外先调 store.due() 拿到一份到期列表, 拿锁后直接遍历这份
    陈旧列表。当另一调度进程已经执行并 mark_run 了这批任务后, 本进程拿锁时仍会
    重跑同一批任务 (重复执行)。修复后: 进入锁内重新 due(), 已被别人跑过的任务
    自然不再到期。
    """
    import tuan_cli.cron.runner as runner_mod

    executed = []

    class _CountingAgent:
        def run(self, prompt, stream=False):
            executed.append(prompt)
            return "done"

    monkeypatch.setattr(runner_mod, "Agent", lambda *a, **k: _CountingAgent())
    store = CronStore(tmp_path)
    j = store.add("任务A", "pA", interval_minutes=60)
    jobs = store._read()
    for x in jobs:
        if x["id"] == j["id"]:
            x["last_run"] = 0
    store._write(jobs)
    kernel = _FakeKernel(store, "done")

    # 模拟竞态: 第一次调 due() (锁外, 陈旧快照) 仍看到任务到期;
    # 但在拿锁前后, 任务已被"另一进程" mark_run (now), 锁内重新 due() 应为空。
    real_due = store.due
    state = {"calls": 0}

    def fake_due():
        state["calls"] += 1
        if state["calls"] == 1:
            return real_due()          # 陈旧快照: [任务A]
        return []                      # 锁内重读: 已被别人跑完
    monkeypatch.setattr(store, "due", fake_due)

    n = run_due_jobs(kernel, config=None, workspace=str(tmp_path), home=tmp_path)
    # 修复后 due() 至少被调用两次 (锁外预检 + 锁内重读), 且任务不会被陈旧列表重跑
    assert state["calls"] >= 2, "修复后应在锁内重新 due(), 实际 due() 调用次数过少"
    assert n == 0, f"任务已被其他进程执行, 不应再跑, 实际跑了 {n} 次"
    assert executed == [], "陈旧 due 列表不应导致任务重复执行"


def test_store_due_skips_malformed_job(tmp_path):
    """回归: jobs.json 里缺 interval_minutes 的畸形条目不应让整个调度崩掉。

    此前 due() 直接下标 j["interval_minutes"], 手工编辑/旧版本残留的缺字段条目
    会抛 KeyError, 让 tuan cron tick / daemon 整轮失败。
    """
    store = CronStore(tmp_path)
    good = store.add("正常任务", "p", interval_minutes=60)
    # 手写一份含畸形条目的 jobs.json (缺 interval_minutes / enabled)
    malformed = [
        {"id": good["id"], "name": "正常任务", "prompt": "p",
         "interval_minutes": 60, "last_run": 0, "enabled": True},
        {"id": "broken1", "name": "缺字段任务", "prompt": "x", "last_run": 0, "enabled": True},
        {"id": "broken2", "name": "非数字间隔", "prompt": "x",
         "interval_minutes": "not-a-number", "last_run": 0, "enabled": True},
    ]
    store._write(malformed)

    due = store.due()  # 不应抛 KeyError / TypeError
    ids = [j["id"] for j in due]
    assert good["id"] in ids
    assert "broken1" not in ids
    assert "broken2" not in ids
