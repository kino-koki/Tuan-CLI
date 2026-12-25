"""深度融入 - Web GUI 测试工具 (Python 重写 ZCode 的 web-gui-tester 能力)。

从 ZCode (G:\\ZCODE) 的 browser-use-plugin / web-gui-tester 参考提取,
用 Python 原生重写:
- Web 页面 GUI 测试 (表单/按钮/交互验证)
- HTML 元素检查 (CSS 选择器)
- 表单自动化 (填充/提交)
- 页面交互 (点击/滚动/等待)
- 截图验证
"""

from __future__ import annotations

import base64
import json
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

import logging
log = logging.getLogger(__name__)

# 依赖探测
def _has(pkg: str) -> bool:
    try:
        import importlib.util
        return importlib.util.find_spec(pkg) is not None
    except Exception:
        return False


def _playwright_hint() -> str:
    return ("[错误] 需要 Playwright (pip install playwright && "
            "playwright install chromium)")


def _resolve_output(ctx: ToolContext | None, output: str, default: str) -> Path:
    out = Path(output).expanduser()
    if not out.is_absolute():
        ws = getattr(ctx, "workspace", None) or Path.cwd()
        out = Path(ws) / out
    out.parent.mkdir(parents=True, exist_ok=True)
    return out


def web_gui_test(url: str, test_actions: str,
                 output: str = "gui_test_report.json") -> str:
    """执行 Web GUI 测试 (Playwright)。

    Args:
        url: 目标 URL
        test_actions: 测试动作 (JSON 数组, 如 [{"type":"click","selector":"#btn"}])
        output: 报告输出路径
    """
    if not _has("playwright"):
        return _playwright_hint()

    # 解析测试动作
    try:
        actions = json.loads(test_actions)
        if not isinstance(actions, list):
            return "[错误] test_actions 必须是 JSON 数组"
    except json.JSONDecodeError:
        return "[错误] test_actions 不是有效 JSON"

    try:
        import asyncio
        from playwright.async_api import async_playwright

        async def _run():
            results = []
            async with async_playwright() as p:
                browser = await p.chromium.launch(headless=True)
                page = await browser.new_page()
                try:
                    await page.goto(url, wait_until="domcontentloaded", timeout=15000)
                    results.append({"step": "goto", "status": "pass", "url": url})

                    for i, action in enumerate(actions):
                        step = action.get("type", "")
                        selector = action.get("selector", "")
                        try:
                            if step == "click":
                                await page.click(selector, timeout=5000)
                                results.append({"step": f"click#{i}", "selector": selector,
                                                "status": "pass"})
                            elif step == "fill":
                                value = action.get("value", "")
                                await page.fill(selector, value, timeout=5000)
                                results.append({"step": f"fill#{i}", "selector": selector,
                                                "status": "pass"})
                            elif step == "wait":
                                await page.wait_for_selector(selector, timeout=5000)
                                results.append({"step": f"wait#{i}", "selector": selector,
                                                "status": "pass"})
                            elif step == "assert":
                                text = action.get("text", "")
                                content = await page.text_content(selector)
                                if text and text in (content or ""):
                                    results.append({"step": f"assert#{i}", "selector": selector,
                                                    "status": "pass"})
                                else:
                                    results.append({"step": f"assert#{i}", "selector": selector,
                                                    "status": "fail",
                                                    "expected": text, "actual": content})
                            elif step == "screenshot":
                                shot = action.get("name", f"step_{i}.png")
                                shot_path = _resolve_output(None, shot, shot)
                                await page.screenshot(path=str(shot_path))
                                results.append({"step": f"screenshot#{i}",
                                                "status": "pass", "file": str(shot_path)})
                            elif step == "title":
                                title = await page.title()
                                results.append({"step": f"title#{i}", "status": "pass",
                                                "title": title})
                            else:
                                results.append({"step": f"unknown#{i}", "status": "skip",
                                                "type": step})
                        except Exception as exc:  # noqa: BLE001
                            results.append({"step": f"{step}#{i}", "selector": selector,
                                            "status": "fail", "error": str(exc)})
                finally:
                    await browser.close()

            # 汇总
            passed = sum(1 for r in results if r["status"] == "pass")
            failed = sum(1 for r in results if r["status"] == "fail")
            report = {
                "url": url,
                "total": len(results),
                "passed": passed,
                "failed": failed,
                "results": results,
            }
            return json.dumps(report, ensure_ascii=False, indent=2)

        report_str = asyncio.run(_run())
        # 保存报告
        out_path = _resolve_output(None, output, "gui_test_report.json")
        out_path.write_text(report_str, encoding="utf-8")
        return f"GUI 测试完成 (报告: {out_path})\n{report_str}"
    except Exception as exc:  # noqa: BLE001
        log.exception("web_gui_test()")
        return f"[错误] GUI 测试失败: {exc}"


def web_check_element(url: str, selector: str) -> str:
    """检查 HTML 元素是否存在/可见。"""
    if not _has("playwright"):
        return _playwright_hint()
    try:
        import asyncio
        from playwright.async_api import async_playwright

        async def _run():
            async with async_playwright() as p:
                browser = await p.chromium.launch(headless=True)
                page = await browser.new_page()
                await page.goto(url, wait_until="domcontentloaded", timeout=15000)
                try:
                    el = await page.query_selector(selector)
                    if el is None:
                        return {"found": False, "selector": selector}
                    visible = await el.is_visible()
                    text = await el.text_content()
                    return {"found": True, "visible": visible, "selector": selector,
                            "text": (text or "")[:200]}
                finally:
                    await browser.close()

        result = asyncio.run(_run())
        return json.dumps(result, ensure_ascii=False, indent=2)
    except Exception as exc:  # noqa: BLE001
        return f"[错误] 检查失败: {exc}"


def web_screenshot(url: str, output: str = "web_screenshot.png",
                   full_page: bool = True, wait_ms: int = 1000) -> str:
    """截取网页截图。"""
    if not _has("playwright"):
        return _playwright_hint()
    try:
        import asyncio
        from playwright.async_api import async_playwright

        out_path = _resolve_output(ctx=None, output=output, default="web_screenshot.png") if False else Path(output).expanduser()

        async def _run():
            async with async_playwright() as p:
                browser = await p.chromium.launch(headless=True)
                page = await browser.new_page(viewport={"width": 1280, "height": 800})
                await page.goto(url, wait_until="domcontentloaded", timeout=15000)
                await page.wait_for_timeout(wait_ms)
                await page.screenshot(path=str(out_path), full_page=full_page)
                await browser.close()

        asyncio.run(_run())
        return f"截图已保存: {out_path} ({out_path.stat().st_size} bytes)"
    except Exception as exc:  # noqa: BLE001
        return f"[错误] 截图失败: {exc}"


# ---------------------------------------------------------------- 工具注册

# v70: 显式写出工具规格元组的真实形状, 让 handler 保持 Callable[..., str]
# 契约 (mypy 否则把混合签名的函数 join 成 "function" 而误报 26 项 arg-type)。
_TOOL_SPECS: list[tuple[str, Callable[..., str], str, dict[str, str]]] = [
    ("web_gui_test", web_gui_test,
     "执行 Web GUI 测试 (Playwright, 点击/填充/断言/截图)。",
     {"url": "目标 URL", "test_actions": "测试动作 (JSON 数组)",
      "output": "报告输出路径"}),
    ("web_check_element", web_check_element,
     "检查 HTML 元素是否存在/可见。",
     {"url": "目标 URL", "selector": "CSS 选择器"}),
    ("web_screenshot", web_screenshot,
     "截取网页截图 (Playwright)。",
     {"url": "目标 URL", "output": "输出路径",
      "full_page": "是否全页 (true/false)", "wait_ms": "等待时间 (毫秒)"}),
]


class WebGuiPlugin(Plugin):
    """Web GUI 测试插件: 从 ZCode web-gui-tester 参考能力, Python 原生重写。"""

    name = "deep_integration.web_gui"
    requires = ["tool_registry"]

    def activate(self, kernel: Kernel) -> None:
        registry = kernel.require("tool_registry")
        for tool_name, handler, desc, props in _TOOL_SPECS:
            registry.register(Tool(
                name=tool_name,
                description=desc,
                parameters={
                    "type": "object",
                    "properties": {k: string_prop(v) for k, v in props.items()},
                    "required": list(props.keys())[:2],
                },
                handler=handler, group="web_gui",
            ))


__all__ = [
    "WebGuiPlugin",
    "web_gui_test", "web_check_element", "web_screenshot",
]
