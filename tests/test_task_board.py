# -*- coding: utf-8 -*-
"""共享任务板 (kanban) 测试: 角色化权限 + 审计 + 持久化。

覆盖:
  * 创建/列表/状态机/改派/删除 全链路。
  * 权限矩阵 fail-closed: 非成员不能建; 非创建者/非被指派者/非管理员不能改;
    仅 admin/owner 能改派; 删除仅创建者或管理员。
  * 持久化 round-trip (重载保留任务与审计)。
  * 损坏文件 fail-safe 回退空板。
"""

from __future__ import annotations

import shutil

import pytest

from tuan_cli.core.task_board import (
    TASK_PRIORITIES,
    TASK_STATUSES,
    TaskBoard,
    TaskBoardError,
    load_task_board,
)


def _role_of(role_map):
    def role(member_id):
        return role_map.get(member_id, "")
    return role


@pytest.fixture
def board(tmp_path):
    roles = {"alice": "owner", "bob": "admin", "carol": "member", "dave": "member"}
    b = TaskBoard(tmp_path / ".tuan" / "task_board.json", role_of=_role_of(roles))
    return b, roles


class TestCreateAndList:
    def test_create_by_owner(self, board):
        b, _ = board
        t = b.create_task("修复登录 bug", assignee="carol", created_by="alice")
        assert t["status"] == "todo"
        assert t["assignee"] == "carol"
        assert b.stats()["total"] == 1

    def test_list_filter(self, board):
        b, _ = board
        b.create_task("A", assignee="carol", created_by="alice")
        b.create_task("B", assignee="dave", created_by="alice")
        assert len(b.list_tasks(assignee="carol")) == 1
        assert len(b.list_tasks(status="todo")) == 2
        assert len(b.list_tasks(status="done")) == 0

    def test_create_requires_member(self, board):
        b, _ = board
        with pytest.raises(TaskBoardError, match="不是有效成员"):
            b.create_task("X", assignee="carol", created_by="mallory")

    def test_create_requires_valid_assignee(self, board):
        b, _ = board
        with pytest.raises(TaskBoardError, match="被指派者不是有效成员"):
            b.create_task("X", assignee="mallory", created_by="alice")

    def test_empty_title_rejected(self, board):
        b, _ = board
        with pytest.raises(TaskBoardError, match="标题"):
            b.create_task("  ", assignee="", created_by="alice")

    def test_bad_priority_rejected(self, board):
        b, _ = board
        with pytest.raises(TaskBoardError, match="优先级"):
            b.create_task("X", assignee="", created_by="alice", priority="bogus")


class TestPermissions:
    def test_creator_can_transition(self, board):
        b, _ = board
        t = b.create_task("X", assignee="carol", created_by="carol")
        b.transition(t["task_id"], "in_progress", "carol")

    def test_assignee_can_transition(self, board):
        b, _ = board
        t = b.create_task("X", assignee="carol", created_by="alice")
        b.transition(t["task_id"], "done", "carol")

    def test_admin_can_transition_any(self, board):
        b, _ = board
        t = b.create_task("X", assignee="carol", created_by="alice")
        b.transition(t["task_id"], "review", "bob")

    def test_outsider_cannot_transition(self, board):
        b, _ = board
        t = b.create_task("X", assignee="carol", created_by="alice")
        with pytest.raises(TaskBoardError, match="权限不足"):
            b.transition(t["task_id"], "done", "dave")

    def test_assign_only_manager(self, board):
        b, _ = board
        t = b.create_task("X", assignee="carol", created_by="alice")
        b.assign(t["task_id"], "dave", "bob")  # admin ok
        with pytest.raises(TaskBoardError, match="权限不足"):
            b.assign(t["task_id"], "carol", "carol")  # member no

    def test_assign_requires_valid_target(self, board):
        b, _ = board
        t = b.create_task("X", assignee="carol", created_by="alice")
        with pytest.raises(TaskBoardError, match="被指派者"):
            b.assign(t["task_id"], "mallory", "alice")

    def test_delete_by_creator(self, board):
        b, _ = board
        t = b.create_task("X", assignee="carol", created_by="carol")
        assert b.delete_task(t["task_id"], "carol") is True
        assert b.get_task(t["task_id"]) is None

    def test_delete_by_admin(self, board):
        b, _ = board
        t = b.create_task("X", assignee="carol", created_by="alice")
        assert b.delete_task(t["task_id"], "bob") is True

    def test_delete_by_outsider_denied(self, board):
        b, _ = board
        t = b.create_task("X", assignee="carol", created_by="alice")
        with pytest.raises(TaskBoardError, match="权限不足"):
            b.delete_task(t["task_id"], "dave")


class TestStateMachine:
    def test_illegal_status_rejected(self, board):
        b, _ = board
        t = b.create_task("X", assignee="", created_by="alice")
        with pytest.raises(TaskBoardError, match="无效状态"):
            b.transition(t["task_id"], "bogus", "alice")

    def test_full_cycle(self, board):
        b, _ = board
        t = b.create_task("X", assignee="carol", created_by="alice")
        for s in ("in_progress", "review", "done"):
            b.transition(t["task_id"], s, "alice")
        assert b.get_task(t["task_id"])["status"] == "done"

    def test_update_content(self, board):
        b, _ = board
        t = b.create_task("X", assignee="carol", created_by="alice")
        u = b.update_task(t["task_id"], "alice", title="改题", priority="high")
        assert u["title"] == "改题" and u["priority"] == "high"


class TestPersistence:
    def test_roundtrip(self, board):
        b, _ = board
        b.create_task("A", assignee="carol", created_by="alice")
        b.create_task("B", assignee="dave", created_by="alice")
        b2 = TaskBoard(b._path, role_of=b._role_of)
        assert len(b2.list_tasks()) == 2
        assert len(b2.read_audit()) == 2

    def test_load_task_board_helper(self, tmp_path):
        load_task_board(str(tmp_path)).create_task("X", assignee="", created_by="me")
        b2 = load_task_board(str(tmp_path))
        assert len(b2.list_tasks()) == 1

    def test_corrupt_file_failsafe(self, tmp_path):
        p = tmp_path / ".tuan" / "task_board.json"
        p.parent.mkdir(parents=True)
        p.write_text("{not json", encoding="utf-8")
        b = TaskBoard(p, role_of=_role_of({"me": "owner"}))
        assert b.list_tasks() == []  # fail-safe 空板

    def test_audit_trails_actions(self, board):
        b, _ = board
        t = b.create_task("A", assignee="carol", created_by="alice")
        b.transition(t["task_id"], "done", "alice")
        actions = [a["action"] for a in b.read_audit()]
        assert actions == ["transition", "create"]  # 新→旧


class TestConstants:
    def test_statuses_ordered(self):
        assert TASK_STATUSES == ("todo", "in_progress", "review", "done")

    def test_priorities(self):
        assert set(TASK_PRIORITIES) >= {"low", "normal", "high", "urgent"}


class TestTaskBoardFrontend:
    """前端看板 (kanban) 与后端契约一致: 标记齐全, 无重复 id, JS 语法有效。"""

    def _html(self):
        from tuan_cli.web.frontend import FRONTEND_HTML
        return FRONTEND_HTML

    def test_kanban_markers_present(self):
        html = self._html()
        for marker in ("tm-tab-tasks", "tb-cols", "tb-btn-create",
                       "tb-pane", "tb-stats", "tb-priority", "tb-due"):
            assert marker in html, f"缺前端看板标记: {marker}"

    def test_kanban_ids_unique(self):
        import re
        ids = re.findall(r'\bid="([^"]+)"', self._html())
        for key in ("tb-cols", "tb-btn-create", "tb-title", "tb-assignee",
                    "tb-priority", "tb-due", "tb-banner", "tb-stats",
                    "tm-tab-board", "tm-tab-tasks", "tm-pane", "tb-pane"):
            assert ids.count(key) == 1, f"#{key} 出现 {ids.count(key)} 次"

    def test_kanban_js_present(self):
        js = self._html().split("<script>")[-1].split("</script>")[0]
        for fn in ("tbLoad", "tbRender", "tbCard", "tbCreate",
                   "tbShowPane", "tbBind", "tbDo", "tbDueToTs"):
            assert fn in js, f"缺看板 JS 函数: {fn}"
        assert "/api/team/tasks/list" in js
        assert "/api/team/tasks/transition" in js
        assert "/api/team/tasks/create" in js

    def test_kanban_drag_and_edit_markers(self):
        """协作增强: 拖拽换列 + 任务编辑(update) + 审计面板 前端标记齐全。"""
        html = self._html()
        assert 'draggable="true"' in html
        assert "data-tb-status" in html
        assert "data-tb-edit" in html
        assert "/api/team/tasks/update" in html
        assert "/api/team/tasks/audit" in html
        assert "tb-btn-audit" in html
        assert "tb-audit-pane" in html
        assert "function tbAudit(" in html
        for ev in ("dragstart", "dragover", "dragleave", "drop"):
            assert ev in html, f"缺拖拽事件: {ev}"

    def test_kanban_js_syntax_ok(self):
        """node --check 语法检查: 整个主脚本必须可被解析 (JS 语法错误直接失败)。"""
        import subprocess
        html = self._html()
        start = html.rindex("<script>")
        end = html.index("</script>", start)
        js = html[start + 8:end]
        if not shutil.which("node"):
            return  # 无 node 环境则跳过 (语法已由手工验证)
        p = subprocess.run(["node", "--check", "-"],
                           input=js, capture_output=True, text=True)
        assert p.returncode == 0, f"JS 语法错误: {p.stderr[:500]}"


class TestTaskBoardHttp:
    """HTTP 层: /api/team/tasks/* 端到端 (纯本地 WebServer, 无 kernel)。"""

    def _start(self, tmp_path):
        import threading
        import time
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

    def _post(self, base, path, body):
        import json
        import urllib.request
        req = urllib.request.Request(
            base + path,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8"))

    def _get(self, base, path):
        import json
        import urllib.request
        with urllib.request.urlopen(base + path, timeout=10) as r:
            return json.loads(r.read().decode("utf-8"))

    def _setup_group(self, base):
        self._post(base, "/api/teamgroup/create",
                   {"name": "研发", "owner_member_id": "alice"})
        self._post(base, "/api/teamgroup/member/add",
                   {"member_id": "bob", "role": "admin", "actor": "alice"})
        self._post(base, "/api/teamgroup/member/add",
                   {"member_id": "carol", "role": "member", "actor": "alice"})

    def test_task_lifecycle_http(self, tmp_path):
        srv, base = self._start(tmp_path)
        try:
            self._setup_group(base)
            # 创建 (成员 carol)
            status, res = self._post(base, "/api/team/tasks/create",
                                     {"title": "修登录", "assignee": "carol",
                                      "actor": "carol"})
            assert status == 200 and res["ok"]
            tid = res["task"]["task_id"]
            # 转状态 (被指派者)
            status, res = self._post(base, "/api/team/tasks/transition",
                                     {"task_id": tid, "status": "in_progress",
                                      "actor": "carol"})
            assert status == 200 and res["ok"]
            # 改派 (成员被拒)
            status, res = self._post(base, "/api/team/tasks/assign",
                                     {"task_id": tid, "assignee": "bob",
                                      "actor": "carol"})
            assert status == 400 and not res["ok"]
            # 改派 (admin 成功)
            status, res = self._post(base, "/api/team/tasks/assign",
                                     {"task_id": tid, "assignee": "bob",
                                      "actor": "bob"})
            assert status == 200 and res["ok"]
            # 列表
            data = self._get(base, "/api/team/tasks/list")
            assert data["ok"] and len(data["tasks"]) == 1
            assert data["stats"]["total"] == 1
            # 审计
            audit = self._get(base, "/api/team/tasks/audit")
            assert audit["ok"] and len(audit["audit"]) >= 3
        finally:
            if srv._httpd is not None:
                srv._httpd.shutdown()
                srv._httpd.server_close()

    def test_update_content_http(self, tmp_path):
        """看板「编辑」链路: /api/team/tasks/update 改标题后列表反映新值。"""
        srv, base = self._start(tmp_path)
        try:
            self._setup_group(base)
            status, res = self._post(base, "/api/team/tasks/create",
                                     {"title": "旧标题", "assignee": "carol",
                                      "actor": "alice"})
            assert status == 200 and res["ok"]
            tid = res["task"]["task_id"]
            status, res = self._post(base, "/api/team/tasks/update",
                                     {"task_id": tid, "title": "新标题",
                                      "actor": "alice"})
            assert status == 200 and res["ok"]
            data = self._get(base, "/api/team/tasks/list")
            t = [x for x in data["tasks"] if x["task_id"] == tid][0]
            assert t["title"] == "新标题"
        finally:
            if srv._httpd is not None:
                srv._httpd.shutdown()
                srv._httpd.server_close()

    def test_audit_reflects_update_http(self, tmp_path):
        """审计面板链路: update 动作落进 /api/team/tasks/audit。"""
        srv, base = self._start(tmp_path)
        try:
            self._setup_group(base)
            status, res = self._post(base, "/api/team/tasks/create",
                                     {"title": "T", "actor": "alice"})
            tid = res["task"]["task_id"]
            self._post(base, "/api/team/tasks/update",
                       {"task_id": tid, "title": "T2", "actor": "alice"})
            audit = self._get(base, "/api/team/tasks/audit")
            assert audit["ok"]
            assert any(a["task_id"] == tid and a["action"] == "update"
                       for a in audit["audit"]), "审计应记录 update"
        finally:
            if srv._httpd is not None:
                srv._httpd.shutdown()
                srv._httpd.server_close()

    def test_create_requires_member_http(self, tmp_path):
        srv, base = self._start(tmp_path)
        try:
            self._setup_group(base)
            status, res = self._post(base, "/api/team/tasks/create",
                                     {"title": "X", "actor": "mallory"})
            assert status == 400 and not res["ok"]
        finally:
            if srv._httpd is not None:
                srv._httpd.shutdown()
                srv._httpd.server_close()


class TestTaskBoardSse:
    """共享任务板 SSE 实时推送 (/api/team/tasks/events) + 前端 EventSource 契约。"""

    def _start(self, tmp_path):
        import threading
        import time
        from tuan_cli.web import server as ws_mod
        from tuan_cli.web.server import WebServer

        ws_mod._SESSIONS.clear()
        srv = WebServer(kernel=None, workspace=str(tmp_path), port=0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        for _ in range(50):
            if srv._httpd is not None:
                break
            time.sleep(0.05)
        if srv._httpd is None:
            raise RuntimeError("HTTP 服务器未在 2.5s 内就绪")
        return srv, f"http://127.0.0.1:{srv._httpd.server_port}"

    def _post(self, base, path, body):
        import json
        import urllib.request
        req = urllib.request.Request(
            base + path, data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:  # noqa: F821
            return e.code, json.loads(e.read().decode("utf-8"))

    def test_sse_first_event(self, tmp_path):
        import json
        import urllib.request
        srv, base = self._start(tmp_path)
        try:
            url = base + "/api/team/tasks/events?interval=0.2&max=2"
            with urllib.request.urlopen(url, timeout=10) as r:
                assert r.status == 200
                assert "text/event-stream" in r.headers.get("Content-Type", "")
                line = r.readline().decode("utf-8")
            assert line.startswith("data: "), line
            payload = json.loads(line[6:])
            assert payload["ok"] is True
            assert "tasks" in payload and "stats" in payload
        finally:
            if srv._httpd is not None:
                srv._httpd.shutdown()
                srv._httpd.server_close()

    def test_sse_pushes_change(self, tmp_path):
        import json
        import time
        import urllib.request
        srv, base = self._start(tmp_path)
        try:
            self._post(base, "/api/teamgroup/create",
                       {"name": "研发", "owner_member_id": "alice"})
            url = base + "/api/team/tasks/events?interval=0.2&max=8"
            with urllib.request.urlopen(url, timeout=15) as r:
                first = json.loads(r.readline().decode("utf-8")[6:])
                assert first["tasks"] == []
                status, res = self._post(base, "/api/team/tasks/create",
                                         {"title": "SSE", "actor": "alice"})
                assert status == 200 and res["ok"]
                got = None
                deadline = time.time() + 6
                while time.time() < deadline:
                    line = r.readline().decode("utf-8")
                    if not line.startswith("data: "):
                        continue
                    d = json.loads(line[6:])
                    if d.get("tasks"):
                        got = d
                        break
                assert got is not None, "SSE 未推送变更"
                assert any(t["title"] == "SSE" for t in got["tasks"])
        finally:
            if srv._httpd is not None:
                srv._httpd.shutdown()
                srv._httpd.server_close()

    def test_frontend_eventsource_contract(self):
        from tuan_cli.web.frontend import FRONTEND_HTML
        html = FRONTEND_HTML
        assert "/api/team/tasks/events" in html
        for fn in ("tbStartSse", "tbStopSse"):
            assert "function " + fn + "(" in html, f"缺 SSE JS: {fn}"
        assert "new EventSource(" in html
        assert "d.type === 'ping'" in html
        assert "tbStopSse()" in html  # 离开 team 视图时关闭
