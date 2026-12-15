# -*- coding: utf-8 -*-
"""CDP 浏览器导航历史的真实协议回归。

旧实现: back() 用 Page.navigate 到 location.href (实为刷新),
forward() 无条件返回 "已前进"。本测试锁定二者必须走
Page.getNavigationHistory / Page.navigateToHistoryEntry, 且边界/异常
如实报错, 不虚报成功。
"""
from __future__ import annotations

import pytest

from tuan_cli.tools.browser_cdp import BrowserController


class _FakeCdp:
    def __init__(self, current=1, entries=None, history=None, fail=False):
        self.calls = []
        self._history = history if history is not None else {
            "currentIndex": current,
            "entries": entries or [
                {"id": 10, "url": "https://a.example"},
                {"id": 11, "url": "https://b.example"},
                {"id": 12, "url": "https://c.example"},
            ],
        }
        self._fail = fail

    def call(self, method, params=None):
        self.calls.append((method, params or {}))
        if self._fail:
            raise RuntimeError("CDP disconnected")
        if method == "Page.getNavigationHistory":
            return self._history
        return {}


def _controller(fake):
    c = BrowserController.__new__(BrowserController)
    c.cdp = fake
    return c


def test_back_uses_real_history_entry():
    fake = _FakeCdp(current=1)
    out = _controller(fake).back()
    assert ("Page.getNavigationHistory", {}) in fake.calls
    assert ("Page.navigateToHistoryEntry", {"entryId": 10}) in fake.calls
    assert "a.example" in out and "已后退" in out
    assert not any(m == "Page.navigate" for m, _ in fake.calls)  # 不再靠刷新冒充


def test_forward_uses_real_history_entry():
    fake = _FakeCdp(current=1)
    out = _controller(fake).forward()
    assert ("Page.navigateToHistoryEntry", {"entryId": 12}) in fake.calls
    assert "c.example" in out and "已前进" in out


def test_boundary_does_not_claim_success():
    fake = _FakeCdp(current=0)
    assert "错误" in _controller(fake).back()
    assert not any(m == "Page.navigateToHistoryEntry" for m, _ in fake.calls)
    fake2 = _FakeCdp(current=2)
    assert "错误" in _controller(fake2).forward()


def test_malformed_history_reports_error():
    for hist in ({}, {"currentIndex": "1", "entries": [{"id": 1}]},
                 {"currentIndex": 0, "entries": []},
                 {"currentIndex": 5, "entries": [{"id": 1}]},
                 {"currentIndex": 0, "entries": [{"url": "x"}]}):
        fake = _FakeCdp(history=hist)
        assert "错误" in _controller(fake).back()
        assert not any(m == "Page.navigateToHistoryEntry" for m, _ in fake.calls)


def test_cdp_failure_is_reported_not_swallowed():
    fake = _FakeCdp(fail=True)
    assert "后退失败" in _controller(fake).back()
    assert "前进失败" in _controller(fake).forward()


def test_eval_history_compat_returns_target_url():
    fake = _FakeCdp(current=1)
    c = _controller(fake)
    assert c._eval_history(-1) == "https://a.example"
    assert c._eval_history(1) == "https://c.example"
    assert c._eval_history(99) == ""


def test_navigation_history_shape_is_returned():
    fake = _FakeCdp(current=1)
    idx, entries = _controller(fake)._navigation_history()
    assert idx == 1 and len(entries) == 3
