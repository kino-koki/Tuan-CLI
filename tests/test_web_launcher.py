"""``tuan web`` 一键呼出: 端口避让 / 自动开浏览器 / 纯文本横幅。

对应诉求: PowerShell 空窗口直接敲 ``tuan web`` 就能弹出工作台,
不必先开 TUI 输 ``/web``, 也不必手动复制 URL。
"""
from __future__ import annotations

import http.client
import socket
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tuan_cli.web import launcher  # noqa: E402
from tuan_cli.cli import cmd_web as cmd_web_mod  # noqa: E402


# ------------------------------------------------------------------ 端口
def test_pick_port_zero_means_kernel_assigned():
    assert launcher.pick_port("127.0.0.1", 0) == 0


def test_pick_port_skips_occupied_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen(1)
        taken = s.getsockname()[1]
        got = launcher.pick_port("127.0.0.1", taken, span=5)
        assert got != taken
        assert launcher.is_port_free("127.0.0.1", got)


def test_pick_port_raises_when_all_taken(monkeypatch):
    monkeypatch.setattr(launcher, "is_port_free", lambda host, port: False)
    with pytest.raises(OSError) as ei:
        launcher.pick_port("127.0.0.1", 9000, span=3)
    assert "9000" in str(ei.value) and "--port" in str(ei.value)


def test_is_port_free_reflects_real_socket():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen(1)
        port = s.getsockname()[1]
        assert launcher.is_port_free("127.0.0.1", port) is False


# ------------------------------------------------------------------ 就绪探测
def test_wait_until_ready_against_real_server(tmp_path):
    from tuan_cli.web.server import WebServer
    srv = WebServer(kernel=None, workspace=str(tmp_path), port=0)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    for _ in range(60):
        if srv._httpd is not None:
            break
        time.sleep(0.05)
    try:
        url = f"http://127.0.0.1:{srv.port}"
        assert launcher.wait_until_ready(url, timeout=3.0) is True
    finally:
        if srv._httpd is not None:
            try:
                srv._httpd.shutdown()
            except Exception:  # noqa: BLE001
                pass
            srv._httpd.server_close()


def test_wait_until_ready_returns_false_on_dead_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        dead = s.getsockname()[1]  # 未 listen, 一定连不上
    assert launcher.wait_until_ready(f"http://127.0.0.1:{dead}",
                                     timeout=0.25) is False


# ------------------------------------------------------------------ 浏览器
def test_open_in_browser_uses_injected_opener():
    seen = []
    assert launcher.open_in_browser("http://x/",
                                    opener=lambda u: seen.append(u) or True) is True
    assert seen == ["http://x/"]


def test_open_in_browser_disabled_is_noop():
    seen = []
    assert launcher.open_in_browser("http://x/", enabled=False,
                                    opener=lambda u: seen.append(u) or True) is False
    assert seen == []


def test_open_in_browser_swallows_opener_exception():
    def boom(_u):
        raise RuntimeError("no display")
    assert launcher.open_in_browser("http://x/", opener=boom) is False


def test_auto_open_disabled_env(monkeypatch):
    monkeypatch.delenv("TUAN_WEB_NO_OPEN", raising=False)
    assert launcher.auto_open_disabled() is False
    for val in ("1", "true", "YES", "on"):
        monkeypatch.setenv("TUAN_WEB_NO_OPEN", val)
        assert launcher.auto_open_disabled() is True
    monkeypatch.setenv("TUAN_WEB_NO_OPEN", "0")
    assert launcher.auto_open_disabled() is False


def test_launch_browser_async_calls_opener_after_ready():
    seen, checked = [], []
    t = launcher.launch_browser_async(
        "http://x/", enabled=True, delay=0,
        ready_check=lambda u: checked.append(u) or True,
        opener=lambda u: seen.append(u) or True)
    assert t is not None
    t.join(timeout=3)
    assert checked == ["http://x/"] and seen == ["http://x/"]


def test_launch_browser_async_disabled_returns_none():
    assert launcher.launch_browser_async("http://x/", enabled=False) is None


def test_not_ready_skips_browser_and_reports():
    """服务没就绪 -> 绝不弹浏览器 (旧实现会弹, 用户只看到连接被拒)。"""
    seen, results = [], []
    t = launcher.launch_browser_async(
        "http://x/", enabled=True, delay=0,
        ready_check=lambda u: False,
        opener=lambda u: seen.append(u) or True,
        on_result=lambda ok, why: results.append((ok, why)))
    assert t is not None
    t.join(timeout=3)
    assert seen == []
    assert results == [(False, "not_ready")]


def test_open_failure_is_reported():
    results = []
    t = launcher.launch_browser_async(
        "http://x/", enabled=True, delay=0,
        ready_check=lambda u: True,
        opener=lambda u: False,
        on_result=lambda ok, why: results.append((ok, why)))
    t.join(timeout=3)
    assert results == [(False, "open_failed")]


def test_open_success_is_reported():
    results = []
    t = launcher.launch_browser_async(
        "http://x/", enabled=True, delay=0,
        ready_check=lambda u: True,
        opener=lambda u: True,
        on_result=lambda ok, why: results.append((ok, why)))
    t.join(timeout=3)
    assert results == [(True, "opened")]


def test_on_result_exception_does_not_escape():
    def boom(_ok, _why):
        raise RuntimeError("console closed")
    t = launcher.launch_browser_async(
        "http://x/", enabled=True, delay=0,
        ready_check=lambda u: True, opener=lambda u: True,
        on_result=boom)
    t.join(timeout=3)
    assert not t.is_alive()


# ------------------------------------------------------------------ 横幅
def test_banner_is_plain_text_for_powershell():
    b = launcher.build_banner("http://127.0.0.1:8090", "D:/work",
                              "deepseek/chat", version="v0.5.5")
    assert "http://127.0.0.1:8090/" in b
    assert "D:/work" in b and "deepseek/chat" in b
    assert "Ctrl+C" in b and "v0.5.5" in b
    assert "\x1b" not in b            # 无 ANSI 转义 (PowerShell 5.1 会乱码)
    for ch in "─│╭╮╰╯═╔╗":
        assert ch not in b            # 无 box-drawing
    assert b.count("+" + "-" * 66 + "+") == 3


def test_banner_reflects_no_open():
    assert "已关闭" in launcher.build_banner("http://x", "w", "m",
                                             auto_open=False)
    assert "正在呼出浏览器" in launcher.build_banner("http://x", "w", "m",
                                                     auto_open=True)


# ------------------------------------------------------------------ parser
def test_parser_defaults_to_open_on_8090():
    from tuan_cli.cli.parser import build_parser
    a = build_parser().parse_args(["web"])
    assert a.port == 8090 and a.no_open is False and a.func == "cmd_web"


def test_parser_no_open_and_zero_port():
    from tuan_cli.cli.parser import build_parser
    a = build_parser().parse_args(["web", "--no-open", "--port", "0"])
    assert a.port == 0 and a.no_open is True


# ------------------------------------------------------------------ cmd_web
class _FakeServer:
    instances: list["_FakeServer"] = []

    def __init__(self, kernel, workspace, **kw):
        self.kernel, self.workspace, self.kw = kernel, workspace, kw
        self.banner = None
        _FakeServer.instances.append(self)

    def serve_forever(self, banner=None):
        self.banner = banner
        if banner:
            # 横幅 URL 必须与实际端口一致 (并行测试里 8090 可能被占而顺延)
            host = self.kw.get("host", "127.0.0.1")
            port = self.kw.get("port", 8090)
            banner(f"http://{host}:{port}", self.workspace,
                   self.kw.get("model_label", "p/m"))


class _FakeConfig:
    def get(self, key, default=None):
        return {"model.provider": "prov", "model.model": "mdl"}.get(key, default)


class _FakeKernel:
    def require(self, name):
        assert name == "config"
        return _FakeConfig()


@pytest.fixture()
def fake_cmd(monkeypatch, tmp_path):
    _FakeServer.instances.clear()
    opened, port_calls = [], []
    monkeypatch.setattr(cmd_web_mod, "build_kernel", lambda *a, **k: _FakeKernel())
    monkeypatch.setattr(cmd_web_mod, "default_workspace", lambda: str(tmp_path))
    monkeypatch.setattr("tuan_cli.web.WebServer", _FakeServer)
    monkeypatch.setattr(launcher, "auto_open_disabled", lambda: False)
    monkeypatch.setattr(launcher, "launch_browser_async",
                        lambda url, **kw: opened.append(url))
    # 并行测试里 8090 上可能正好有别人的 tuan 实例; 默认屏蔽真实探测,
    # 需要覆盖复用路径的测试自己再 setattr 一次。
    monkeypatch.setattr(launcher, "probe_tuan_web", lambda url: False)
    monkeypatch.setattr(launcher, "open_in_browser", lambda url, **kw: True)
    real_pick = launcher.pick_port
    monkeypatch.setattr(launcher, "pick_port",
                        lambda host, start: (port_calls.append(start)
                                             or real_pick(host, start)))
    return opened, port_calls, tmp_path


def _args(**kw):
    base = dict(profile="default", workspace=None, host=None,
                port=8090, no_open=False, no_reuse=False)
    base.update(kw)
    return SimpleNamespace(**base)


def test_cmd_web_opens_browser_by_default(fake_cmd, capsys):
    opened, _, ws = fake_cmd
    assert cmd_web_mod.cmd_web(_args()) == 0
    srv = _FakeServer.instances[-1]
    port = srv.kw["port"]
    # xdist 并行下 8090 可能被别的测试占用, 端口顺延是**预期行为**;
    # 断言范围而不是写死 8090, 同时验证横幅与浏览器用的是同一个端口。
    assert 8090 <= port < 8090 + launcher.PORT_SCAN_SPAN
    assert srv.kw["host"] == "127.0.0.1"
    assert srv.workspace == str(ws)
    assert opened == [f"http://127.0.0.1:{port}"]
    out = capsys.readouterr().out
    assert "TUAN  Web Workbench" in out
    assert f"http://127.0.0.1:{port}/" in out
    assert "正在呼出浏览器" in out


def test_cmd_web_no_open_skips_browser(fake_cmd, capsys):
    opened, _, _ = fake_cmd
    assert cmd_web_mod.cmd_web(_args(no_open=True)) == 0
    assert opened == []
    assert "已关闭" in capsys.readouterr().out


def test_cmd_web_env_no_open(monkeypatch, fake_cmd, capsys):
    opened, _, _ = fake_cmd
    monkeypatch.setattr(launcher, "auto_open_disabled", lambda: True)
    assert cmd_web_mod.cmd_web(_args()) == 0
    assert opened == []
    assert "已关闭" in capsys.readouterr().out


def test_cmd_web_port_zero_goes_to_kernel(fake_cmd):
    _, calls, _ = fake_cmd
    assert cmd_web_mod.cmd_web(_args(port=0)) == 0
    assert calls == [0]
    assert _FakeServer.instances[-1].kw["port"] == 0


def test_cmd_web_port_conflict_falls_forward(fake_cmd):
    opened, calls, _ = fake_cmd
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen(1)
        taken = s.getsockname()[1]
        assert cmd_web_mod.cmd_web(_args(port=taken)) == 0
        assert calls == [taken]
        assert _FakeServer.instances[-1].kw["port"] != taken
        assert opened  # 横幅/浏览器用的是回调给的真实 URL


def test_cmd_web_kernel_failure_is_actionable(monkeypatch, capsys, fake_cmd):
    def boom(*a, **k):
        raise RuntimeError("missing api key")
    monkeypatch.setattr(cmd_web_mod, "build_kernel", boom)
    assert cmd_web_mod.cmd_web(_args()) == 1
    err = capsys.readouterr().err
    assert "missing api key" in err and "tuan doctor" in err


def test_cmd_web_bind_failure_is_actionable(monkeypatch, fake_cmd, capsys):
    class _Boom(_FakeServer):
        def serve_forever(self, banner=None):
            raise OSError("address in use")
    monkeypatch.setattr("tuan_cli.web.WebServer", _Boom)
    assert cmd_web_mod.cmd_web(_args()) == 1
    assert "--port 0" in capsys.readouterr().err


# ------------------------------------------------------------------ /web 复用
def test_slash_web_reuses_shared_pick_port():
    from tuan_cli.cli import cmd_slash
    src = (ROOT / "tuan_cli" / "cli" / "cmd_slash.py").read_text(encoding="utf-8")
    assert "from ..web.launcher import pick_port" in src
    assert "def _pick_port" not in src
    assert "tuan web 一步呼出" in src
    assert callable(cmd_slash._launch_web_workbench)


# ------------------------------------------------------------------ 端到端
def test_end_to_end_real_server_opens_browser(monkeypatch, tmp_path):
    """真实服务链路: cmd_web -> 绑定 -> /api/meta 就绪探测 -> 呼出浏览器 -> 首页。

    只把「真弹浏览器」换成记录函数, 其余全是真实代码路径。
    """
    from tuan_cli.web.server import WebServer as RealWebServer

    created: list[RealWebServer] = []

    class _SpyServer(RealWebServer):
        def __init__(self, *a: object, **k: object) -> None:
            super().__init__(*a, **k)  # type: ignore[arg-type]
            created.append(self)

    monkeypatch.setattr(cmd_web_mod, "build_kernel", lambda *a, **k: _FakeKernel())
    monkeypatch.setattr(cmd_web_mod, "default_workspace", lambda: str(tmp_path))
    monkeypatch.setattr("tuan_cli.web.WebServer", _SpyServer)
    monkeypatch.setattr(launcher, "auto_open_disabled", lambda: False)
    # 本测试验证「自己起服务」这条链路, 不要被并行环境里别的工作台带偏
    monkeypatch.setattr(launcher, "probe_tuan_web", lambda url: False)
    opened: list[str] = []
    monkeypatch.setattr(launcher, "open_in_browser",
                        lambda url, **kw: opened.append(url) or True)

    port = launcher.pick_port("127.0.0.1", 19000, span=60)
    result: dict[str, int] = {}
    th = threading.Thread(
        target=lambda: result.setdefault("rc", cmd_web_mod.cmd_web(_args(port=port))),
        daemon=True)
    th.start()

    deadline = time.monotonic() + 10
    while not opened and time.monotonic() < deadline:
        time.sleep(0.05)
    assert opened, "浏览器未被呼出 (就绪探测可能失败)"

    srv = created[-1]
    url = f"http://127.0.0.1:{srv.port}"
    assert opened[-1] == url

    conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=10)
    try:
        conn.request("GET", "/")
        resp = conn.getresponse()
        body = resp.read().decode("utf-8", "replace")
        assert resp.status == 200
        # 当前实现: v18 的 TUAN 粒子字标 / 问候语 / 居中输入栏
        assert 'v14 · 减法' in body and 'id="tuan-canvas"' in body
        assert '<div class="flux"' not in body and 'window.__flux' not in body  # 背后光效仍下线
        assert 'id="welcome"' in body
        assert 'id="greet"' in body
        assert 'class="composer-wrap"' in body and 'id="inp"' in body
    finally:
        conn.close()

    if srv._httpd is not None:
        srv._httpd.shutdown()
    th.join(timeout=8)
    assert result.get("rc") == 0


def test_cmd_web_reports_browser_failure(fake_cmd, monkeypatch, capsys):
    """自动呼出失败时补一行可操作提示, 不假装成功。"""
    def _fake_launch(url, **kw):
        kw["on_result"](False, "open_failed")
        return None
    monkeypatch.setattr(launcher, "launch_browser_async", _fake_launch)
    assert cmd_web_mod.cmd_web(_args()) == 0
    out = capsys.readouterr().out
    assert "正在呼出浏览器" in out
    assert "提示:" in out and "复制上面的地址到浏览器" in out


def test_cmd_web_reports_not_ready(fake_cmd, monkeypatch, capsys):
    def _fake_launch(url, **kw):
        kw["on_result"](False, "not_ready")
        return None
    monkeypatch.setattr(launcher, "launch_browser_async", _fake_launch)
    assert cmd_web_mod.cmd_web(_args()) == 0
    out = capsys.readouterr().out
    assert "服务未能就绪" in out and "手动打开" in out


def test_cmd_web_success_stays_quiet(fake_cmd, monkeypatch, capsys):
    """成功时不再补打一行, 保持横幅干净。"""
    def _fake_launch(url, **kw):
        kw["on_result"](True, "opened")
        return None
    monkeypatch.setattr(launcher, "launch_browser_async", _fake_launch)
    assert cmd_web_mod.cmd_web(_args()) == 0
    out = capsys.readouterr().out
    assert "提示:" not in out


# ------------------------------------------------------------------ 地址规范化
def test_normalize_server_url_fixes_wildcard_binds():
    assert launcher.normalize_server_url("http://0.0.0.0:8090") == "http://127.0.0.1:8090"
    assert launcher.normalize_server_url("http://[::]:8090") == "http://127.0.0.1:8090"
    assert launcher.normalize_server_url("http://127.0.0.1:8090") == "http://127.0.0.1:8090"
    assert launcher.normalize_server_url("http://localhost:8090") == "http://localhost:8090"
    assert launcher.normalize_server_url("http://192.168.1.7:8090") == "http://192.168.1.7:8090"


def test_display_url_and_wildcard_detection():
    assert launcher.display_url("0.0.0.0", 8091) == "http://127.0.0.1:8091"
    assert launcher.display_url("127.0.0.1", 8091) == "http://127.0.0.1:8091"
    assert launcher.is_wildcard_host("0.0.0.0") and launcher.is_wildcard_host("::")
    assert not launcher.is_wildcard_host("127.0.0.1")


# ------------------------------------------------------------------ 实例识别
def test_probe_tuan_web_recognizes_real_server(tmp_path):
    from tuan_cli.web.server import WebServer
    srv = WebServer(kernel=None, workspace=str(tmp_path), port=0)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    for _ in range(60):
        if srv._httpd is not None:
            break
        time.sleep(0.05)
    try:
        assert launcher.probe_tuan_web(f"http://127.0.0.1:{srv.port}") is True
    finally:
        if srv._httpd is not None:
            try:
                srv._httpd.shutdown()
            except Exception:  # noqa: BLE001
                pass
            srv._httpd.server_close()


def test_probe_tuan_web_does_not_misidentify_other_services():
    """别的服务的同名 /api/meta 不能被误认成 tuan (4 字段组合识别)。"""
    import json as _json
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = _json.dumps({"ok": True, "api_version": "v1"}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    httpd = HTTPServer(("127.0.0.1", port), _Handler)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        assert launcher.probe_tuan_web(f"http://127.0.0.1:{port}") is False
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_probe_tuan_web_handles_dead_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        dead = s.getsockname()[1]
    assert launcher.probe_tuan_web(f"http://127.0.0.1:{dead}", timeout=0.2) is False


# ------------------------------------------------------------------ 横幅
def test_reuse_banner_does_not_claim_ownership():
    b = launcher.build_reuse_banner("http://127.0.0.1:8090", version="v0.5.5")
    assert "没有启动第二个服务" in b
    assert "原终端" in b and "--no-reuse" in b
    assert "停止服务  Ctrl+C" not in b      # 本进程不持有服务, 不能这么写
    assert "\x1b" not in b
    assert b.count("+" + "-" * 66 + "+") == 3
    assert "已关闭" in launcher.build_reuse_banner("http://x", auto_open=False)


def test_banner_notes_are_optional_and_printed():
    plain = launcher.build_banner("http://x", "w", "m")
    noted = launcher.build_banner("http://x", "w", "m",
                                  notes=["端口    8090 已占用, 自动顺延到 8091",
                                         "监听    所有网卡; 地址已换为 127.0.0.1"])
    assert "自动顺延到 8091" in noted and "换为 127.0.0.1" in noted
    assert "自动顺延" not in plain
    assert len(noted.splitlines()) == len(plain.splitlines()) + 2


# ------------------------------------------------------------------ parser
def test_parser_no_reuse_flag():
    from tuan_cli.cli.parser import build_parser
    a = build_parser().parse_args(["web", "--no-reuse"])
    assert a.no_reuse is True and a.no_open is False
    assert build_parser().parse_args(["web"]).no_reuse is False


# ------------------------------------------------------------------ 复用行为
def test_cmd_web_reuses_running_instance(fake_cmd, monkeypatch, capsys):
    """已有实例 -> 不构建 kernel、不起第二个服务、同步呼出、返回 0。"""
    def _boom(*a, **k):
        raise AssertionError("复用时不应构建 kernel")
    monkeypatch.setattr(cmd_web_mod, "build_kernel", _boom)
    monkeypatch.setattr(launcher, "probe_tuan_web", lambda url: True)
    opened = []
    monkeypatch.setattr(launcher, "open_in_browser",
                        lambda url, **kw: opened.append(url) or True)
    assert cmd_web_mod.cmd_web(_args()) == 0
    assert _FakeServer.instances == []          # 没有第二个服务
    assert opened == ["http://127.0.0.1:8090"]  # 同步呼出, 不靠 daemon 线程
    out = capsys.readouterr().out
    assert "没有启动第二个服务" in out
    assert "原终端" in out


def test_cmd_web_reuse_respects_no_open(fake_cmd, monkeypatch, capsys):
    monkeypatch.setattr(launcher, "probe_tuan_web", lambda url: True)
    opened = []
    monkeypatch.setattr(launcher, "open_in_browser",
                        lambda url, **kw: opened.append(url) or True)
    assert cmd_web_mod.cmd_web(_args(no_open=True)) == 0
    assert opened == []
    assert _FakeServer.instances == []
    assert "已关闭" in capsys.readouterr().out


def test_cmd_web_reuse_browser_failure_is_actionable(fake_cmd, monkeypatch, capsys):
    monkeypatch.setattr(launcher, "probe_tuan_web", lambda url: True)
    monkeypatch.setattr(launcher, "open_in_browser", lambda url, **kw: False)
    assert cmd_web_mod.cmd_web(_args()) == 0
    assert "提示:" in capsys.readouterr().out


def test_cmd_web_no_reuse_forces_new_server(fake_cmd, monkeypatch):
    monkeypatch.setattr(launcher, "probe_tuan_web", lambda url: True)
    assert cmd_web_mod.cmd_web(_args(no_reuse=True)) == 0
    assert len(_FakeServer.instances) == 1


def test_cmd_web_explicit_workspace_skips_reuse(fake_cmd, monkeypatch, tmp_path):
    monkeypatch.setattr(launcher, "probe_tuan_web", lambda url: True)
    assert cmd_web_mod.cmd_web(_args(workspace=str(tmp_path / "other"))) == 0
    assert len(_FakeServer.instances) == 1
    assert _FakeServer.instances[-1].workspace == str(tmp_path / "other")


def test_cmd_web_port_zero_skips_reuse(fake_cmd, monkeypatch):
    monkeypatch.setattr(launcher, "probe_tuan_web", lambda url: True)
    assert cmd_web_mod.cmd_web(_args(port=0)) == 0
    assert _FakeServer.instances[-1].kw["port"] == 0


# ------------------------------------------------------------------ 启动提示
def test_cmd_web_wildcard_host_uses_loopback_in_banner(fake_cmd, capsys):
    opened, _, _ = fake_cmd
    assert cmd_web_mod.cmd_web(_args(host="0.0.0.0")) == 0
    srv = _FakeServer.instances[-1]
    assert srv.kw["host"] == "0.0.0.0"          # 绑定地址不变
    port = srv.kw["port"]
    assert opened == [f"http://127.0.0.1:{port}"]  # 浏览器/探测走回环
    out = capsys.readouterr().out
    assert f"http://127.0.0.1:{port}/" in out
    assert "http://0.0.0.0" not in out
    assert "横幅地址已换为 127.0.0.1" in out


def test_cmd_web_port_fallback_is_explained(fake_cmd, capsys):
    _, _, _ = fake_cmd
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen(1)
        taken = s.getsockname()[1]
        assert cmd_web_mod.cmd_web(_args(port=taken)) == 0
        actual = _FakeServer.instances[-1].kw["port"]
        assert actual != taken
        assert f"请求 {taken} 已占用, 自动顺延到 {actual}" in capsys.readouterr().out


def test_cmd_web_missing_workspace_is_flagged(fake_cmd, capsys, tmp_path):
    missing = str(tmp_path / "nope")
    assert cmd_web_mod.cmd_web(_args(workspace=missing)) == 0
    assert "工作区目录不存在" in capsys.readouterr().out


def test_cmd_web_prints_stop_hint_after_serve(fake_cmd, capsys):
    assert cmd_web_mod.cmd_web(_args()) == 0
    assert "服务已停止, 会话已保存" in capsys.readouterr().out


def test_cmd_web_bind_failure_prints_no_stop_hint(monkeypatch, fake_cmd, capsys):
    class _Boom(_FakeServer):
        def serve_forever(self, banner=None):
            raise OSError("address in use")
    monkeypatch.setattr("tuan_cli.web.WebServer", _Boom)
    assert cmd_web_mod.cmd_web(_args()) == 1
    assert "服务已停止" not in capsys.readouterr().out


# ------------------------------------------------------------------ 契约不变
def test_contract_snapshot_unchanged():
    from tuan_cli.api_contract import compare_contract, collect_contract, load_baseline
    r = compare_contract(collect_contract(ROOT), load_baseline(ROOT))
    assert r["ok"] is True and r["breaking"] == []
    assert r["additions"] == []   # 没新增端点/子命令
