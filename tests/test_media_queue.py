# -*- coding: utf-8 -*-
"""媒体工作流 (Comfy-UI 式队列) 测试: 前端标记 + HTTP 队列生命周期。

覆盖:
  * 前端标记齐全 (nav 按钮 / 队列容器 / 提交按钮 / 工作流切换), 无重复 id, JS 语法有效。
  * HTTP 层: /api/media/submit → 轮询 job → done (用 stub _build_media_fn,
    不依赖远端 API key / 网络)。
  * 非法 kind → 400; 取消 → 状态 cancelled; 清理已完成 → cleared>0。
"""

from __future__ import annotations

import json
import shutil
import threading
import time
import urllib.request
from pathlib import Path


def _start(tmp_path):
    from tuan_cli.web import server as ws_mod
    from tuan_cli.web.server import WebServer

    ws_mod._SESSIONS.clear()
    srv = WebServer(kernel=None, workspace=str(tmp_path), port=0)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    for _ in range(50):
        if srv._httpd is not None:
            break
        time.sleep(0.05)
    if srv._httpd is None:
        raise RuntimeError("HTTP 服务器未在 2.5s 内就绪")
    return srv, f"http://127.0.0.1:{srv._httpd.server_port}"


def _post(base, path, body=None):
    req = urllib.request.Request(
        base + path,
        data=json.dumps(body or {}).encode("utf-8"),
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:  # noqa: F821
        return e.code, json.loads(e.read().decode("utf-8"))


def _get(base, path):
    with urllib.request.urlopen(base + path, timeout=10) as r:
        return json.loads(r.read().decode("utf-8"))


def _wait_job(base, job_id, timeout=30.0):
    """轮询直到任务进入终态, 返回 job dict (超时放宽以容忍并发机器负载)。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        data = _get(base, f"/api/media/job?id={job_id}")
        job = data.get("job") or {}
        if job.get("status") in ("done", "error", "cancelled"):
            return job
        time.sleep(0.1)
    raise AssertionError(f"任务 {job_id} 未在 {timeout}s 内进入终态")


class TestMediaFrontend:
    """前端媒体工作台与后端契约一致: 标记齐全, 无重复 id, JS 语法有效。"""

    def _html(self):
        from tuan_cli.web.frontend import FRONTEND_HTML
        return FRONTEND_HTML

    def test_media_markers_present(self):
        html = self._html()
        for marker in ("view-media", "md-queue", "md-btn-submit", "md-btn-clear",
                       "md-kinds", "md-stats", "data-view-target=\"media\""):
            assert marker in html, f"缺前端媒体标记: {marker}"

    def test_media_ids_unique(self):
        import re
        ids = re.findall(r'\bid="([^"]+)"', self._html())
        for key in ("md-queue", "md-btn-submit", "md-btn-clear", "md-kinds",
                    "md-stats", "md-banner", "md-prompt", "md-provider", "md-model"):
            assert ids.count(key) == 1, f"#{key} 出现 {ids.count(key)} 次"

    def test_media_js_present(self):
        js = self._html().split("<script>")[-1].split("</script>")[0]
        for fn in ("mdSubmit", "mqLoad", "mqRender", "mdBind", "mdSetKind",
                   "mqStartPoll", "mdPreview"):
            assert fn in js, f"缺媒体 JS 函数: {fn}"
        assert "/api/media/submit" in js
        assert "/api/media/jobs" in js
        assert "/api/media/cancel" in js

    def test_media_js_syntax_ok(self):
        import subprocess
        if not shutil.which("node"):
            return
        html = self._html()
        start = html.rindex("<script>")
        end = html.index("</script>", start)
        js = html[start + 8:end]
        p = subprocess.run(["node", "--check", "-"],
                           input=js, capture_output=True, text=True)
        assert p.returncode == 0, f"JS 语法错误: {p.stderr[:500]}"


class TestMediaQueueHttp:
    """HTTP 层: /api/media/* 队列生命周期 (stub _build_media_fn, 无网络)。"""

    def _start_stubbed(self, tmp_path, stub):
        """启动 WebServer, 用 stub 替换 _build_media_fn (构造队列执行函数)。"""
        srv, base = _start(tmp_path)

        def _build_media_fn(kind, params):
            if kind not in ("t2i", "t2v", "i2v", "tts", "music"):
                raise ValueError(f"未知任务类型: {kind}")
            return lambda p: stub(kind, p)

        srv._build_media_fn = _build_media_fn  # 实例属性遮蔽 mixin 方法
        return srv, base

    def test_submit_poll_done(self, tmp_path):
        def stub(kind, p):
            return {"ok": True, "kind": kind, "out_path": p.get("out_path") or ""}
        srv, base = self._start_stubbed(tmp_path, stub)
        try:
            status, res = _post(base, "/api/media/submit",
                                {"kind": "t2i", "params": {"prompt": "cat", "out_path": "media/x.png"}})
            assert status == 200 and res["ok"]
            job = _wait_job(base, res["job_id"])
            assert job["status"] == "done"
            assert job["result"]["ok"] is True
        finally:
            if srv._httpd is not None:
                srv._httpd.shutdown()
                srv._httpd.server_close()

    def test_submit_unknown_kind_400(self, tmp_path):
        def stub(kind, p):
            return {"ok": True}
        srv, base = self._start_stubbed(tmp_path, stub)
        try:
            status, res = _post(base, "/api/media/submit",
                                {"kind": "bogus", "params": {}})
            assert status == 400 and not res["ok"]
        finally:
            if srv._httpd is not None:
                srv._httpd.shutdown()
                srv._httpd.server_close()

    def test_cancel_and_clear(self, tmp_path):
        import threading as _t

        def stub(kind, p):
            _t.Event().wait(2.0)  # 模拟长任务, 不立即完成
            return {"ok": True}

        srv, base = self._start_stubbed(tmp_path, stub)
        try:
            status, res = _post(base, "/api/media/submit",
                                {"kind": "tts", "params": {"text": "hi"}})
            assert status == 200 and res["ok"]
            jid = res["job_id"]
            # 取消
            status, res = _post(base, "/api/media/cancel", {"job_id": jid})
            assert status == 200 and res["ok"]
            job = _wait_job(base, jid)
            assert job["status"] in ("cancelled", "done")
            # 清理已完成 (cancelled 属终态, 应被清掉)
            status, res = _post(base, "/api/media/clear", {})
            assert status == 200 and res["ok"]
            assert res["cleared"] >= 1, "cancelled 任务应被清理"
        finally:
            if srv._httpd is not None:
                srv._httpd.shutdown()
                srv._httpd.server_close()

    def test_jobs_list_and_stats(self, tmp_path):
        srv, base = _start(tmp_path)
        try:
            data = _get(base, "/api/media/jobs")
            assert data["ok"] and "stats" in data
        finally:
            if srv._httpd is not None:
                srv._httpd.shutdown()
                srv._httpd.server_close()


class TestMediaQueueKindsReal:
    """真实 _build_media_fn: encode(图→mp4) 与 codeanim(project→mp4) 两类此前
    仅在错误信息里被广播、实际未实现的 kind。"""

    def test_media_fn_out_path_cannot_escape_workspace(self, tmp_path):
        """实证缺陷: 客户端可直接让后台渲染写到工作区之外 (写越界)。

        旧 ``_abs`` 只做 ``workspace / p`` 拼接, 无包含性检查 —— 传
        ``out_path: "../outside.mp4"`` 解析到 ``<ws的父>/outside.mp4``,
        ``tts`` 等 kind 在后台线程把文件**写到工作区之外**。与
        ``_resolve_in_workspace`` (handler.py) 同口径 fail-closed: 越界抛
        ValueError (由 MediaQueue 记为该 job 的 error)。
        """
        import pytest
        from tuan_cli.web import server_media

        srv = server_media._MediaMixin()
        srv.workspace = str(tmp_path)
        fn = srv._build_media_fn("tts", {})
        # tts fn 首步即 _abs(out_path) + mkdir(parents=True) —— 无护栏时会在
        # tmp_path 之外造目录, 然后才合成。这里断言护栏在写盘前就拦下。
        with pytest.raises(ValueError, match="越界"):
            fn({"text": "hi", "out_path": "../escape_tts.wav"})
        assert not (tmp_path.parent / "escape_tts.wav").exists()
        assert not (tmp_path.parent / "media").is_dir()

    def test_media_fn_read_path_cannot_escape_workspace(self, tmp_path):
        """读越界同样 fail-closed: i2v 的 image_path 不得指向工作区之外。"""
        import pytest
        from tuan_cli.web import server_media

        srv = server_media._MediaMixin()
        srv.workspace = str(tmp_path)
        fn = srv._build_media_fn("i2v", {})
        with pytest.raises(ValueError, match="越界"):
            fn({"prompt": "x", "image_path": "../../escape.png",
                "out_path": "media/out.mp4"})

    def test_media_fn_in_workspace_absolute_allowed(self, tmp_path, monkeypatch):
        """工作区内的绝对路径必须放行 (上传接口回传的就是绝对路径)。

        不跑真实 ffmpeg: 只 stub render_video, 验证 _abs 对工作区内绝对路径
        不做拦截 (护栏只对越界路径生效)。
        """
        from tuan_cli.web import server_media

        srv = server_media._MediaMixin()
        srv.workspace = str(tmp_path)
        calls: list[str] = []

        monkeypatch.setattr(
            server_media._codeanim, "render_video",
            lambda proj, out, on_progress=None: calls.append(str(out)))

        fn = srv._build_media_fn("codeanim", {})
        out_abs = str(tmp_path / "sub" / "o.mp4")
        fn({"project_json": {"width": 16, "height": 16, "fps": 1,
                              "duration": 1, "nodes": []},
           "out_path": out_abs})
        # 绝对路径被原样保留在工作区内, 未被改写/拒绝
        assert calls == [str((tmp_path / "sub" / "o.mp4").resolve())]

    def test_codeanim_kind(self, tmp_path):
        from tuan_cli.web.code_anim_render import find_ffmpeg
        if not find_ffmpeg():
            import pytest
            pytest.skip("ffmpeg 不可用")
        srv, base = _start(tmp_path)
        try:
            proj = {"width": 320, "height": 180, "fps": 6, "duration": 0.5,
                    "nodes": [{"type": "bg", "start": 0, "end": 0.5,
                               "props": {"type": "solid", "color": "#000000"}}]}
            status, res = _post(base, "/api/media/submit",
                                {"kind": "codeanim",
                                 "params": {"project_json": proj,
                                            "out_path": "media/ca.mp4"}})
            assert status == 200 and res["ok"], res
            job = _wait_job(base, res["job_id"])
            assert job["status"] == "done", job
            assert (tmp_path / "media" / "ca.mp4").exists()
        finally:
            if srv._httpd is not None:
                srv._httpd.shutdown()
                srv._httpd.server_close()

    def test_encode_kind(self, tmp_path):
        from tuan_cli.web.code_anim_render import find_ffmpeg
        if not find_ffmpeg():
            import pytest
            pytest.skip("ffmpeg 不可用")
        from PIL import Image
        imgs = []
        for i, c in enumerate([(255, 0, 0), (0, 255, 0), (0, 0, 255)]):
            p = tmp_path / f"f{i}.png"
            Image.new("RGB", (64, 48), c).save(p)
            imgs.append(str(p))
        srv, base = _start(tmp_path)
        try:
            status, res = _post(base, "/api/media/submit",
                                {"kind": "encode",
                                 "params": {"images": imgs, "fps": 10,
                                            "duration": 0.3,
                                            "out_path": "media/seq.mp4"}})
            assert status == 200 and res["ok"], res
            job = _wait_job(base, res["job_id"])
            assert job["status"] == "done", job
            out = tmp_path / "media" / "seq.mp4"
            assert out.exists() and out.stat().st_size > 100
        finally:
            if srv._httpd is not None:
                srv._httpd.shutdown()
                srv._httpd.server_close()

    def test_encode_empty_images_fail_closed(self, tmp_path):
        srv, base = _start(tmp_path)
        try:
            status, res = _post(base, "/api/media/submit",
                                {"kind": "encode", "params": {"images": []}})
            assert status == 200 and res["ok"]
            # 校验在执行期发生 (与 t2i 一致): 任务必须落到 error, 不静默产出空 mp4
            job = _wait_job(base, res["job_id"])
            assert job["status"] == "error", job
            assert "images" in (job.get("error") or "")
        finally:
            if srv._httpd is not None:
                srv._httpd.shutdown()
                srv._httpd.server_close()


class TestGraphInterop:
    """媒体工作台 ↔ 节点图编辑器互通: 双向链接 + 调色板覆盖全部 Comfy 节点类型。"""

    def test_media_panel_has_graph_button(self):
        from tuan_cli.web.frontend import FRONTEND_HTML
        html = FRONTEND_HTML
        assert 'id="md-btn-graph"' in html, "媒体面板缺 '打开节点图编辑器' 按钮"
        assert "/web/graph" in html, "媒体面板按钮未指向 /web/graph"

    def test_graph_has_back_to_media_link(self):
        from tuan_cli.web.graph_frontend import GRAPH_HTML
        html = GRAPH_HTML
        assert 'id="mediaLink"' in html, "节点图编辑器缺返回媒体工作台链接"
        assert 'href="/"' in html, "返回链接未指向媒体工作台 (/)"

    def test_graph_palette_covers_all_comfy_types(self):
        import re
        from tuan_cli.web.comfy_nodes import COMFY_NODE_TYPES
        from tuan_cli.web.graph_frontend import GRAPH_HTML
        html = GRAPH_HTML
        palette = set(re.findall(
            r'class="palette-item" draggable="true" data-type="([a-z0-9_]+)"', html))
        missing = set(COMFY_NODE_TYPES) - palette
        assert not missing, f"调色板缺 Comfy 节点类型: {sorted(missing)}"

    def test_graph_meta_covers_all_comfy_types(self):
        import re
        from tuan_cli.web.comfy_nodes import COMFY_NODE_TYPES
        from tuan_cli.web.graph_frontend import GRAPH_HTML
        html = GRAPH_HTML
        block = html.split("const COMFY_META")[1].split("};")[0]
        meta = set(re.findall(r"^\s{2}([a-z0-9_]+):\{", block, re.M))
        missing = set(COMFY_NODE_TYPES) - meta
        assert not missing, f"NODE_META 缺 Comfy 节点类型: {sorted(missing)}"

    def test_graph_js_syntax_ok(self):
        import subprocess
        if not shutil.which("node"):
            return
        from tuan_cli.web.graph_frontend import GRAPH_HTML
        html = GRAPH_HTML
        start = html.rindex("<script>")
        end = html.index("</script>", start)
        js = html[start + 8:end]
        p = subprocess.run(["node", "--check", "-"],
                           input=js, capture_output=True, text=True)
        assert p.returncode == 0, f"图编辑器 JS 语法错误: {p.stderr[:500]}"


class TestMediaJobProgress:
    """MediaJob 实时进度: progress/stage + report_progress 上下文 + 前端进度条。"""

    def test_clamps_and_monotonic(self):
        from tuan_cli.web.media_queue import MediaJob
        j = MediaJob("t2i", {})
        assert j.progress == 0.0 and j.stage == ""
        j.set_progress(0.3, "a")
        j.set_progress(0.2, "b")   # 不回退, 但阶段文案更新
        j.set_progress(1.7, "c")   # 夹到 1.0
        assert j.progress == 1.0 and j.stage == "c"
        j.set_progress("bad")      # 非法输入忽略
        assert j.progress == 1.0

    def test_to_dict_fields(self):
        from tuan_cli.web.media_queue import MediaJob
        d = MediaJob("tts", {}).to_dict()
        assert d["progress"] == 0.0 and d["stage"] == ""

    def test_report_progress_outside_job_is_silent(self):
        from tuan_cli.web.media_queue import report_progress
        report_progress(0.5, "noop")   # 无任务上下文: 不抛

    def test_queue_reports_during_run(self):
        from tuan_cli.web.media_queue import MediaQueue, report_progress

        q = MediaQueue(max_workers=1)

        def fn(p):
            report_progress(0.4, "step")
            time.sleep(0.25)
            return {"ok": True}

        job = q.submit("t2i", {}, fn)
        try:
            seen = None
            for _ in range(60):
                d = q.get(job.id).to_dict()
                if d["progress"] >= 0.4:
                    seen = d
                    break
                time.sleep(0.01)
            assert seen is not None and seen["stage"] == "step"
            for _ in range(60):
                d = q.get(job.id).to_dict()
                if d["status"] == "done":
                    break
                time.sleep(0.02)
            assert d["status"] == "done" and d["progress"] == 1.0
        finally:
            q.shutdown()

    def test_codeanim_progress_callback(self, tmp_path, monkeypatch):
        from tuan_cli.web import server_media
        calls: list = []
        monkeypatch.setattr(server_media, "report_progress",
                            lambda f, s=None: calls.append((round(f, 3), s)))

        def fake_render(proj, out, on_progress=None, **kw):
            for i in range(1, 5):
                if on_progress:
                    on_progress(i, 4)
            Path(out).write_bytes(b"x")

        monkeypatch.setattr(server_media._codeanim, "render_video", fake_render)
        srv = server_media._MediaMixin()
        srv.workspace = str(tmp_path)
        fn = srv._build_media_fn("codeanim", {})
        fn({"project_json": {"width": 16, "height": 16, "fps": 1,
                             "duration": 1, "nodes": []},
            "out_path": str(tmp_path / "o.mp4")})
        fracs = [c[0] for c in calls]
        assert 0.05 in fracs and 0.95 in fracs and 0.97 in fracs
        assert any(s and str(s).startswith("渲染 ") for _, s in calls)

    def test_frontend_progress_bar_markers(self):
        from tuan_cli.web.frontend import FRONTEND_HTML
        html = FRONTEND_HTML
        for m in ("md-job-prog", "md-job-bar", "md-job-stage"):
            assert m in html, f"缺进度条标记: {m}"
        assert "job.progress" in html
        assert "aria-valuenow" in html


class TestCancelRace:
    """取消竞态: cancel() 与 _run 的状态转换必须互斥 (同一 job._lock)。

    回归: 此前 cancel() 用队列锁 self._lock 写 job.status, _run 用 job._lock,
    两把不同锁互斥不生效 —— 已取消任务可能被 _run 改回 running/done,
    状态机被破坏 (前端显示 running 但用户已按取消)。
    """

    def test_cancel_before_run_stays_cancelled(self):
        """cancel 在 _run 置 running 前命中: 任务不得进入 running。"""
        from tuan_cli.web.media_queue import MediaQueue

        q = MediaQueue(max_workers=1)
        started = threading.Event()
        release = threading.Event()

        def fn(p):
            started.set()
            release.wait(5.0)
            return {"ok": True}

        job = q.submit("t2i", {}, fn)
        # 立即取消 (线程可能还没进 _run; 即便进了, _run 首行持锁检查 cancelled)
        assert q.cancel(job.id) is True
        try:
            # 确保 _run 至少跑过状态检查 (若已置 cancelled, _run 直接返回)
            time.sleep(0.2)
            d = q.get(job.id).to_dict()
            assert d["status"] == "cancelled", f"取消被覆盖: {d}"
            assert d["finished_at"] is not None
            # fn 不应实际运行 (release 永不置位也不应卡住)
            if started.is_set():
                release.set()
        finally:
            release.set()
            q.shutdown()

    def test_cancel_when_running_keeps_result_out(self):
        """fn 完成后但未写 done 前被 cancel: 结果不写入, 状态保持 cancelled。"""
        from tuan_cli.web.media_queue import MediaQueue

        q = MediaQueue(max_workers=1)
        release = threading.Event()
        entered = threading.Event()

        def fn(p):
            entered.set()
            release.wait(5.0)
            return {"ok": True}

        job = q.submit("t2i", {}, fn)
        entered.wait(3.0)          # fn 已开始 (running)
        assert q.cancel(job.id) is True
        release.set()              # fn 返回, _run 检查 cancelled
        try:
            for _ in range(50):
                d = q.get(job.id).to_dict()
                if d["finished_at"] is not None:
                    break
                time.sleep(0.02)
            d = q.get(job.id).to_dict()
            assert d["status"] == "cancelled", f"完成后被覆盖: {d}"
            assert d["result"] is None, "取消后不应写入 result"
        finally:
            release.set()
            q.shutdown()

    def test_error_path_preserves_cancelled(self):
        """fn 抛错但已被 cancel: 状态保持 cancelled, 不覆盖成 error。"""
        from tuan_cli.web.media_queue import MediaQueue

        q = MediaQueue(max_workers=1)
        entered = threading.Event()
        release = threading.Event()

        def fn(p):
            entered.set()
            release.wait(5.0)   # 阻塞在 running 期, 确保 cancel 先命中
            raise RuntimeError("boom")

        job = q.submit("t2i", {}, fn)
        entered.wait(3.0)
        assert q.cancel(job.id) is True
        release.set()
        try:
            for _ in range(50):
                d = q.get(job.id).to_dict()
                if d["finished_at"] is not None:
                    break
                time.sleep(0.02)
            d = q.get(job.id).to_dict()
            assert d["status"] == "cancelled", f"错误覆盖取消: {d}"
            assert d["error"] is None, "取消后不应写入 error"
        finally:
            release.set()
            q.shutdown()
