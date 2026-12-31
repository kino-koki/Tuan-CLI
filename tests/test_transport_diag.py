"""零模型诊断 / NO_PROXY / timeout / /mouse 落盘的回归测试。

本轮把这些"只能用眼看"的修复固化成断言, 避免以后又被日志重定向或
配置层改写悄悄吞掉。
"""
from __future__ import annotations

import logging

import pytest

from tuan_cli import _http, _openai_sdk
from tuan_cli.cli import cmd_slash


@pytest.fixture
def restore_trace_logger():
    """保存并还原诊断专用 logger 的全局状态 (trace handler 会改 level/propagate)。"""
    lg = logging.getLogger(_http._TRACE_LOGGER_NAME)
    saved = (lg.level, lg.propagate, list(lg.handlers),
             getattr(lg, "_tuan_trace_ready", False))
    yield lg
    for h in list(lg.handlers):
        if h not in saved[2]:
            lg.removeHandler(h)
            try:
                h.close()
            except Exception:
                pass
    lg.setLevel(saved[0])
    lg.propagate = saved[1]
    if saved[3]:
        lg._tuan_trace_ready = True
    elif hasattr(lg, "_tuan_trace_ready"):
        del lg._tuan_trace_ready


def test_http_trace_writes_file(monkeypatch, tmp_path, restore_trace_logger):
    """诊断必须落文件, 且**不能**把 _http 模块自身的 WARNING 报错挡在 TUI 之外。"""
    lg = restore_trace_logger
    trace_file = tmp_path / "diag" / "http-trace.log"
    monkeypatch.setenv("TUAN_HTTP_TRACE", "1")
    monkeypatch.setenv("TUAN_HTTP_TRACE_FILE", str(trace_file))
    if hasattr(lg, "_tuan_trace_ready"):
        del lg._tuan_trace_ready
    lg.setLevel(logging.WARNING)
    lg.propagate = True

    http_log = _http.log
    saved = (http_log.level, http_log.propagate, list(http_log.handlers))
    try:
        t = _http._trace_logger()
        assert t is lg
        assert lg.level == logging.INFO
        assert lg.propagate is False, "诊断不应进 TUI 渲染层"
        # 关键: 诊断走独立 logger, _http.log 的 level/propagate/handlers 一个都不动
        assert http_log.level == saved[0]
        assert http_log.propagate == saved[1]
        assert list(http_log.handlers) == saved[2]

        t.info("HTTP POST https://example.com/v1 | proxy=direct | connect=10s read=60s")
        content = trace_file.read_text(encoding="utf-8")
        assert "https://example.com/v1" in content
        assert "proxy=direct" in content
        assert "connect=10s" in content

        # 模拟 TUI attach_ui 把桥接挂在 tuan_cli logger 上: WARNING 仍要能到达
        parent = logging.getLogger("tuan_cli")
        captured: list[logging.LogRecord] = []

        class _Cap(logging.Handler):
            def emit(self, record):
                captured.append(record)

        cap = _Cap()
        parent.addHandler(cap)
        try:
            http_log.warning("TLS 证书校验失败 (fake)")
        finally:
            parent.removeHandler(cap)
        assert any("TLS" in r.getMessage() for r in captured), \
            "开 trace 后仍必须能在 TUI 里看到 _http 的 WARNING 报错"

        # 幂等: 二次调用不重复挂 handler
        n = len(lg.handlers)
        _http._trace_logger()
        assert len(lg.handlers) == n
    finally:
        http_log.setLevel(saved[0])
        http_log.propagate = saved[1]


def test_trace_off_keeps_logger_quiet(monkeypatch, restore_trace_logger):
    lg = restore_trace_logger
    monkeypatch.delenv("TUAN_HTTP_TRACE", raising=False)
    if hasattr(lg, "_tuan_trace_ready"):
        del lg._tuan_trace_ready
    assert all(not isinstance(h, logging.FileHandler) for h in lg.handlers)


def test_no_proxy_leading_dot_and_lowercase(monkeypatch):
    monkeypatch.setenv("NO_PROXY", ".openai.com,localhost")
    monkeypatch.setenv("https_proxy", "http://127.0.0.1:7890")
    assert _http._proxy_for("https://api.openai.com/v1", None) is None
    assert _http._proxy_for("https://api.deepseek.com/v1", None) == ("127.0.0.1", 7890, None)
    monkeypatch.setenv("NO_PROXY", "*")
    assert _http._proxy_for("https://api.deepseek.com/v1", None) is None
    monkeypatch.delenv("NO_PROXY")
    monkeypatch.delenv("https_proxy")


def test_timeout_reaches_open(monkeypatch):
    """单次请求 timeout 不再被 **_ 吞掉, 且能改变实际生效的三段超时。"""
    seen = {}

    def fake_open(method, url, **kw):
        seen["timeout"] = kw["timeout"]
        return (url, _FakeResp())

    class _FakeResp:
        status = 200
        stream = None

        def getheaders(self):
            return []

        def read(self):
            return b"{}"

        def close(self):
            pass

    monkeypatch.setattr(_http, "_open", fake_open)
    client = _http.Client(timeout=_http.Timeout(60.0, connect=10.0))
    client.request("POST", "https://example.com/v1", json={"x": 1}, timeout=3.5)
    assert seen["timeout"].read == 3.5 and seen["timeout"].connect == 3.5
    client.stream("POST", "https://example.com/v1", json={"x": 1}, timeout=2.0).__enter__()
    assert seen["timeout"].read == 2.0


def test_accept_split_by_stream():
    cli = _openai_sdk.OpenAI(base_url="https://example.com/v1", api_key="sk-x")
    assert cli._headers(False)["Accept"] == "application/json"
    assert cli._headers(True)["Accept"] == "text/event-stream"


def test_mouse_slash_persists_real_config(monkeypatch, tmp_path):
    """/mouse 不只是切运行时, 还要真的写进 ~/.tuan/config.yaml。"""
    from tuan_cli.config.loader import Config
    from tuan_cli.ui.tui_bridge import TuiUI

    home = tmp_path / "tuanhome"
    monkeypatch.setenv("TUAN_HOME", str(home))
    cfg = Config(bare=True)
    assert cfg.home == home
    assert cfg.user_config_path == home / "config.yaml"

    class _FakeTui:
        def __init__(self): self.mode = "all"; self.logs = []
        def append_log(self, text, cls=None): self.logs.append(text)
        def set_mouse_tracking(self, m): self.mode = m; return m
        def current_mouse_tracking(self): return self.mode

    tui = _FakeTui()
    orig_ui = cmd_slash.ui
    cmd_slash.ui = TuiUI(tui)
    try:
        assert cmd_slash._handle_slash("/mouse wheel", object(), cfg, str(tmp_path)) is True
        assert tui.mode == "wheel"
        text = cfg.user_config_path.read_text(encoding="utf-8")
        assert "mouse_tracking" in text and "wheel" in text
        assert cfg.get("ui.mouse_tracking") == "wheel"
        assert cfg.last_write_persisted is True
    finally:
        cmd_slash.ui = orig_ui
