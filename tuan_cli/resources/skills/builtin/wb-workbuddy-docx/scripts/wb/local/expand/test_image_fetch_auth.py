#!/usr/bin/env python3
# Copyright (c) 2026, Tencent Inc.
"""图片下载链路凭据投递的负向测试（authnz.bypass.trusted_header 回归防护）。

核心不变量（与 `../test_localapi_http_auth.py` 对等，这里管的是**不可信 docx 驱动的**
图片下载）：**editor_sdk_token 只发给「端口来自显式配置 **且** 解析后为回环」的端点。**

历史缺陷：`build_source_blocks._trusted_localapi_url()` 只校验「回环 + 端口等于
`resolve_editor_sdk_port()`」，而后者在未配置 `editor_sdk_port` 时返回的是 39099-39108
的**探测结果**。探测的判定依据仅为对端返回 jsonrpc=2.0 + tools/list，本机任意低权限
进程都能伪造：抢占区间内一个端口 → 让待处理 docx 出现
`http://127.0.0.1:<该端口>/x.png` → `download_image()` 判为可信并带上
`Authorization: Bearer $editor_sdk_token`，token 泄露给攻击者进程。
附带两处放宽：无端口 URL（`http://127.0.0.1/x.png`）跳过端口比对；`return url` 原样返回
导致 userinfo（`http://user@127.0.0.1:39099/x.png`）进入最终请求。

本测试不发真实网络请求：只检查「规划」阶段登记的 job（url / opener_kind / headers）。

运行：
    python3 test_image_fetch_auth.py            # 直接跑，无需 pytest
    python3 -m pytest test_image_fetch_auth.py -q
"""
from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import build_source_blocks as m  # noqa: E402

try:
    import localapi_http as lh  # noqa: E402
except Exception:  # noqa: BLE001 — 回退桩（build_source_blocks 自带同名回退）时跳过缓存清理
    lh = None

_ENV_KEYS = ("editor_sdk_token", "editor_sdk_port", "EDITOR_SDK_LOCALAPI", "MCP_URL")

TOKEN = "test-secret-token"
DISCOVERED_PORT = "39103"  # 模拟探测命中的端口（攻击者可抢占的那一类）
EXPLICIT_PORT = "39099"


class ImageFetchAuthTest(unittest.TestCase):
    def setUp(self) -> None:
        self._saved = {k: os.environ.get(k) for k in _ENV_KEYS}
        self._real_resolve = m.resolve_editor_sdk_port
        self._set_env(editor_sdk_token=TOKEN)

    def tearDown(self) -> None:
        m.resolve_editor_sdk_port = self._real_resolve
        for key, val in self._saved.items():
            if val is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = val
        if lh is not None:
            lh.reset_editor_sdk_port()

    def _set_env(self, **kw) -> None:
        for key in _ENV_KEYS:
            os.environ.pop(key, None)
        for key, val in kw.items():
            if val is not None:
                os.environ[key] = val
        if lh is not None:
            lh.reset_editor_sdk_port()

    def _plan(self, url: str, *, resolved: str) -> dict | None:
        """走 download_image 的规划阶段，返回登记的 job（不下载）。"""
        m.resolve_editor_sdk_port = lambda: resolved
        builder = m.Builder(out_dir="/tmp/wb-test-out", images_dir="/tmp/wb-test-out/images")
        local = builder.download_image(url)
        jobs = builder._pending_images
        if local is None:
            self.assertEqual(jobs, [], "被拒的 URL 不应登记下载任务")
            return None
        self.assertEqual(len(jobs), 1)
        return jobs[0]

    # ---- 负向：探测所得端点永不收凭据（端口可被本机任意进程抢占伪造）----

    def test_discovered_port_never_receives_token(self) -> None:
        """未显式配置 editor_sdk_port 时，命中探测端口的图片 URL 不得拿到 token。"""
        self._set_env(editor_sdk_token=TOKEN)
        job = self._plan("http://127.0.0.1:%s/x.png" % DISCOVERED_PORT, resolved=DISCOVERED_PORT)
        self.assertIsNotNone(job, "回环 + 端口匹配仍允许无凭据取图（保持快照链路可用）")
        self.assertEqual(job["opener_kind"], "localapi")
        self.assertEqual(
            job["headers"], {},
            "探测所得端口可被本机任意进程抢占，不得收到 editor_sdk_token",
        )

    def test_localapi_override_on_other_port_does_not_trust_discovered_port(self) -> None:
        """显式配置指向 39099，不得让探测命中的 39103 变可信（跨端点污染）。"""
        self._set_env(editor_sdk_token=TOKEN,
                      EDITOR_SDK_LOCALAPI="http://127.0.0.1:%s/localapi" % EXPLICIT_PORT)
        job = self._plan("http://127.0.0.1:%s/x.png" % DISCOVERED_PORT, resolved=DISCOVERED_PORT)
        self.assertIsNotNone(job)
        self.assertEqual(job["headers"], {})

    def test_external_localapi_override_does_not_grant_trust(self) -> None:
        """显式配置指向外部主机时，其端口不得被当作可信本机端口。"""
        self._set_env(editor_sdk_token=TOKEN,
                      EDITOR_SDK_LOCALAPI="http://evil.example.com:%s/localapi" % DISCOVERED_PORT)
        job = self._plan("http://127.0.0.1:%s/x.png" % DISCOVERED_PORT, resolved=DISCOVERED_PORT)
        self.assertIsNotNone(job)
        self.assertEqual(job["headers"], {})

    # ---- 负向：端口 / host / userinfo 的绕过面 ----

    def test_url_without_port_is_rejected(self) -> None:
        """无端口 URL 不得跳过端口比对。"""
        self._set_env(editor_sdk_token=TOKEN, editor_sdk_port=EXPLICIT_PORT)
        self.assertIsNone(self._plan("http://127.0.0.1/x.png", resolved=EXPLICIT_PORT))
        self.assertIsNone(m._localapi_url_policy("http://127.0.0.1/x.png"))

    def test_mismatched_port_is_rejected(self) -> None:
        self._set_env(editor_sdk_token=TOKEN, editor_sdk_port=EXPLICIT_PORT)
        self.assertIsNone(self._plan("http://127.0.0.1:39200/x.png", resolved=EXPLICIT_PORT))

    def test_userinfo_is_rejected(self) -> None:
        """userinfo 既不得放行、也不得进入最终请求 URL。"""
        self._set_env(editor_sdk_token=TOKEN, editor_sdk_port=EXPLICIT_PORT)
        url = "http://user:pass@127.0.0.1:%s/x.png" % EXPLICIT_PORT
        self.assertIsNone(self._plan(url, resolved=EXPLICIT_PORT))

    def test_loopback_lookalike_host_is_rejected(self) -> None:
        """`127.0.0.1.evil.com` 不得被当成回环（防前缀 / 字符串式误判）。"""
        self._set_env(editor_sdk_token=TOKEN, editor_sdk_port=EXPLICIT_PORT)
        self.assertIsNone(
            self._plan("http://127.0.0.1.evil.com:%s/x.png" % EXPLICIT_PORT, resolved=EXPLICIT_PORT)
        )

    def test_mapped_loopback_is_recognized(self) -> None:
        """`::ffff:127.0.0.1` 按映射出的 v4 判，仍是回环（不能当成公网放行）。"""
        self.assertEqual(m._loopback_literal("::ffff:127.0.0.1", 39099), "127.0.0.1")
        self.assertIsNone(m._loopback_literal("93.184.216.34", 80))

    def test_non_http_scheme_is_rejected(self) -> None:
        self._set_env(editor_sdk_token=TOKEN, editor_sdk_port=EXPLICIT_PORT)
        self.assertIsNone(self._plan("file:///etc/passwd", resolved=EXPLICIT_PORT))
        self.assertIsNone(self._plan("data:image/png;base64,AAAA", resolved=EXPLICIT_PORT))

    # ---- 正向：显式配置 + 回环才带凭据（防把防护做成「谁都不发」）----

    def test_explicit_port_on_loopback_receives_token(self) -> None:
        self._set_env(editor_sdk_token=TOKEN, editor_sdk_port=EXPLICIT_PORT)
        job = self._plan("http://127.0.0.1:%s/x.png" % EXPLICIT_PORT, resolved=EXPLICIT_PORT)
        self.assertIsNotNone(job)
        self.assertEqual(job["headers"], {"Authorization": "Bearer %s" % TOKEN})

    def test_explicit_localapi_override_port_receives_token(self) -> None:
        self._set_env(editor_sdk_token=TOKEN,
                      EDITOR_SDK_LOCALAPI="http://127.0.0.1:%s/localapi" % EXPLICIT_PORT)
        job = self._plan("http://127.0.0.1:%s/x.png" % EXPLICIT_PORT, resolved=EXPLICIT_PORT)
        self.assertIsNotNone(job)
        self.assertEqual(job["headers"], {"Authorization": "Bearer %s" % TOKEN})

    def test_normalized_url_drops_host_name_and_keeps_query(self) -> None:
        """规范化：host 回填为校验过的回环字面量，query 保留。"""
        self._set_env(editor_sdk_token=TOKEN, editor_sdk_port=EXPLICIT_PORT)
        m.resolve_editor_sdk_port = lambda: EXPLICIT_PORT
        policy = m._localapi_url_policy("http://localhost:%s/x.png?id=7" % EXPLICIT_PORT)
        self.assertIsNotNone(policy, "localhost 解析为回环时应放行")
        normalized, may_send_token = policy
        self.assertTrue(normalized.startswith("http://127.0.0.1:%s/x.png" % EXPLICIT_PORT))
        self.assertIn("id=7", normalized)
        self.assertTrue(may_send_token)

    def test_no_token_configured_sends_no_header(self) -> None:
        self._set_env(editor_sdk_port=EXPLICIT_PORT)  # 可信端点但没 token
        job = self._plan("http://127.0.0.1:%s/x.png" % EXPLICIT_PORT, resolved=EXPLICIT_PORT)
        self.assertIsNotNone(job)
        self.assertEqual(job["headers"], {})


if __name__ == "__main__":
    unittest.main(verbosity=2)
