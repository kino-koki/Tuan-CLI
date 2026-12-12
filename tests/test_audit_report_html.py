"""审计 HTML 报告的转义回归 (存储型 XSS)。

审计载荷来自工具输出/模型文本 (不可信); 旧实现把标题、事件类型、payload
原样拼进 HTML, 报告一打开就会执行载荷里的 `<script>`。
"""
from __future__ import annotations

import time
from pathlib import Path

from tuan_cli.audit.report import AuditReportGenerator
from tuan_cli.audit.store import AuditEvent


def test_html_report_escapes_title_type_and_payload(tmp_path):
    ev = AuditEvent(
        seq=1,
        ts=time.time(),
        type="tool<script>alert(1)</script>",
        payload={"cmd": "<img src=x onerror=alert(2)>", "note": "a & b"},
    )
    out = AuditReportGenerator(store=None)._generate_html(  # type: ignore[arg-type]
        [ev], str(tmp_path / "report.html"), "<b>标题</b>")
    text = Path(out["path"]).read_text(encoding="utf-8")
    assert "<script>" not in text
    assert "<img" not in text
    assert "&lt;script&gt;" in text
    assert "&lt;img" in text
    assert "&lt;b&gt;标题&lt;/b&gt;" in text
    assert "a &amp; b" in text
