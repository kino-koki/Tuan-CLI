"""深度融入 - Coze 浏览器自动化 (CDP) 工具 (Python 重写)。

能力参考: H:\\Coze\\versions\\1.1.46\\resources\\app.asar ->
  main/browser-runtime/coze-browser-cli.js (命令: click/type/fill/hover/select/
  press/keypress/scroll/wait/back/forward/eval/screenshot/viewport/connect/
  download/title/text) 与 coze-browser-injected.js。

本模块实现真实 Chrome DevTools Protocol (CDP) 客户端：
  - stdlib 最小 WebSocket (RFC 6455) 客户端, 零第三方依赖；
  - CDP JSON-RPC (Page/Runtime/Input/Emulation/Target)；
  - 细粒度浏览器控制 (导航/点击/填充/输入/求值/截图/后退/前进/新标签页)。
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import struct
import threading
import time
import urllib.request
from typing import Any, Callable, Dict, List, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

import logging
log = logging.getLogger(__name__)


# ---------------------------------------------------------------- WebSocket (RFC 6455)

class WSClient:
    """最小 WebSocket 客户端 (文本帧, 客户端掩码, 无分片聚合)。"""

    def __init__(self, url: str, timeout: float = 30.0) -> None:
        from urllib.parse import urlparse
        u = urlparse(url)
        host = u.hostname or "127.0.0.1"
        port = u.port or 80
        path = u.path or "/"
        self._sock = socket.create_connection((host, port), timeout=timeout)
        self._sock.settimeout(timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\n"
               f"Upgrade: websocket\r\nConnection: Upgrade\r\n"
               f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
        self._sock.sendall(req.encode())
        resp = self._recv_until(b"\r\n\r\n")
        if b"101" not in resp.split(b"\r\n", 1)[0]:
            raise ConnectionError(f"WebSocket 握手失败: {resp[:200]!r}")
        self._buf = b""

    def _recv_until(self, marker: bytes) -> bytes:
        data = b""
        while marker not in data:
            chunk = self._sock.recv(4096)
            if not chunk:
                break
            data += chunk
        return data

    def send_text(self, payload: str) -> None:
        data = payload.encode("utf-8")
        header = b"\x81"
        n = len(data)
        if n < 126:
            header += struct.pack("B", 0x80 | n)
        elif n < 65536:
            header += struct.pack("B", 0x80 | 126) + struct.pack(">H", n)
        else:
            header += struct.pack("B", 0x80 | 127) + struct.pack(">Q", n)
        mask = os.urandom(4)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        self._sock.sendall(header + mask + masked)

    def recv_text(self) -> str:
        while True:
            while len(self._buf) < 2:
                chunk = self._sock.recv(4096)
                if not chunk:
                    raise ConnectionError("WebSocket 已关闭")
                self._buf += chunk
            b0, b1 = self._buf[0], self._buf[1]
            opcode = b0 & 0x0F
            masked = b1 & 0x80
            ln = b1 & 0x7F
            idx = 2
            if ln == 126:
                while len(self._buf) < idx + 2:
                    self._buf += self._sock.recv(4096)
                ln = struct.unpack(">H", self._buf[idx:idx + 2])[0]
                idx += 2
            elif ln == 127:
                while len(self._buf) < idx + 8:
                    self._buf += self._sock.recv(4096)
                ln = struct.unpack(">Q", self._buf[idx:idx + 8])[0]
                idx += 8
            if masked:
                mask = self._buf[idx:idx + 4]
                idx += 4
            while len(self._buf) < idx + ln:
                chunk = self._sock.recv(4096)
                if not chunk:
                    raise ConnectionError("WebSocket 已关闭")
                self._buf += chunk
            payload = self._buf[idx:idx + ln]
            self._buf = self._buf[idx + ln:]
            if masked:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
            if opcode == 0x8:  # close
                raise ConnectionError("WebSocket 关闭帧")
            if opcode == 0x9:  # ping -> pong
                self._sock.sendall(b"\x8a\x80" + os.urandom(4))
                continue
            if opcode in (0x1, 0x0):
                return payload.decode("utf-8", errors="replace")

    def close(self) -> None:
        try:
            self._sock.sendall(b"\x88\x80" + os.urandom(4))
        except OSError:
            pass
        try:
            self._sock.close()
        except OSError:
            pass


# ---------------------------------------------------------------- CDP 客户端

class CdpClient:
    """Chrome DevTools Protocol 客户端 (JSON-RPC over WS)。"""

    def __init__(self, ws_url: str, timeout: float = 30.0) -> None:
        self._ws = WSClient(ws_url, timeout=timeout)
        self._id = 0
        self._lock = threading.Lock()
        self._pending: Dict[int, Dict[str, Any]] = {}
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()

    def _read_loop(self) -> None:
        try:
            while True:
                msg = json.loads(self._ws.recv_text())
                mid = msg.get("id")
                if mid is not None and mid in self._pending:
                    self._pending[mid]["result"] = msg
                # 事件忽略 (网络/控制台)
        except Exception as e:  # noqa: BLE001
            log.debug("CDP reader stop: %s", e)

    def call(self, method: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        with self._lock:
            self._id += 1
            mid = self._id
        self._pending[mid] = {}
        self._ws.send_text(json.dumps({"id": mid, "method": method,
                                       "params": params or {}}))
        deadline = time.time() + 30
        while time.time() < deadline:
            if mid in self._pending and "result" in self._pending[mid]:
                r = self._pending.pop(mid)["result"]
                if "error" in r:
                    raise RuntimeError(f"CDP {method} 错误: {r['error']}")
                # v65: CDP 的 result 字段是动态 JSON, 显式校验形状再返回,
                # 既不把 Any 冒充 Dict, 也防止畸形响应进入调用方。
                result = r.get("result", {})
                return result if isinstance(result, dict) else {}
            time.sleep(0.01)
        raise TimeoutError(f"CDP {method} 超时")

    def close(self) -> None:
        try:
            self._ws.close()
        except Exception:  # noqa: BLE001
            pass


class BrowserController:
    """高层浏览器控制 (CDP)。"""

    def __init__(self, ws_url: str) -> None:
        self.cdp = CdpClient(ws_url)

    def enable_page(self) -> None:
        try:
            self.cdp.call("Page.enable")
        except Exception:  # noqa: BLE001
            pass
        try:
            self.cdp.call("Runtime.enable")
        except Exception:  # noqa: BLE001
            pass

    def navigate(self, url: str) -> Dict[str, Any]:
        self.enable_page()
        return self.cdp.call("Page.navigate", {"url": url})

    def url(self) -> str:
        try:
            r = self.cdp.call("Runtime.evaluate",
                              {"expression": "location.href", "returnByValue": True})
            return str(r.get("result", {}).get("value", ""))
        except Exception:  # noqa: BLE001
            return ""

    def title(self) -> str:
        try:
            r = self.cdp.call("Runtime.evaluate",
                              {"expression": "document.title", "returnByValue": True})
            return str(r.get("result", {}).get("value", ""))
        except Exception:  # noqa: BLE001
            return ""

    def eval(self, expr: str, return_by_value: bool = True) -> Any:
        r = self.cdp.call("Runtime.evaluate",
                          {"expression": expr, "returnByValue": return_by_value})
        res = r.get("result", {})
        if res.get("subtype") == "error":
            raise RuntimeError(f"JS 求值错误: {res.get('description')}")
        return res.get("value")

    def text(self) -> str:
        return str(self.eval("document.body.innerText", True) or "")

    def click(self, selector: str) -> str:
        return self._query_click(selector, 0, 0)

    def _query_click(self, selector: str, idx: int, jitter: int) -> str:
        expr = (f"(()=>{{const els=document.querySelectorAll({json.dumps(selector)});"
                f"const el=els[{idx}]||els[0];if(!el)return false;"
                f"const r=el.getBoundingClientRect();"
                f"return {{x:r.left+r.width/2, y:r.top+r.height/2}};}})()")
        pos = self.eval(expr, True)
        if not pos:
            return f"[错误] 未找到元素: {selector}"
        x = int(pos.get("x", 0)) + (jitter or 0)
        y = int(pos.get("y", 0)) + (jitter or 0)
        self.cdp.call("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y,
                                                   "button": "left", "clickCount": 1})
        self.cdp.call("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y,
                                                   "button": "left", "clickCount": 1})
        return f"已点击 {selector} ({x},{y})"

    def fill(self, selector: str, value: str) -> str:
        expr = (f"(()=>{{const el=document.querySelector({json.dumps(selector)});"
                f"if(!el)return false;"
                f"el.focus();el.value={json.dumps(value)};"
                f"el.dispatchEvent(new Event('input',{{bubbles:true}}));"
                f"el.dispatchEvent(new Event('change',{{bubbles:true}}));return true;}})()")
        ok = self.eval(expr, True)
        return f"已填充 {selector}" if ok else f"[错误] 未找到元素: {selector}"

    def type_text(self, text: str) -> str:
        for ch in text:
            self.cdp.call("Input.dispatchKeyEvent", {"type": "keyDown", "text": ch,
                                                     "key": ch})
            self.cdp.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": ch})
        return f"已输入 {len(text)} 字符"

    def press(self, key: str) -> str:
        self.cdp.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": key})
        self.cdp.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": key})
        return f"已按键 {key}"

    # ---------------------------------------------------------- 导航历史
    def _navigation_history(self) -> tuple[int, list[Dict[str, Any]]]:
        """读取 CDP 真实导航历史, 返回 (currentIndex, entries)。

        旧实现用 ``Page.navigate`` 到 ``location.href`` 冒充后退 (其实是刷新),
        forward 更是直接返回成功字符串。这里改用 CDP 标准协议:
        ``Page.getNavigationHistory`` + ``Page.navigateToHistoryEntry``,
        并对响应做形状校验, 拿不到证据就明确报错而非虚报成功。
        """
        r = self.cdp.call("Page.getNavigationHistory")
        if not isinstance(r, dict):
            raise RuntimeError("CDP getNavigationHistory 未返回对象")
        idx = r.get("currentIndex")
        entries = r.get("entries")
        if (not isinstance(idx, int) or isinstance(idx, bool)
                or not isinstance(entries, list) or not entries
                or idx < 0 or idx >= len(entries)):
            raise RuntimeError("CDP 导航历史不可用或 currentIndex 越界")
        if not all(isinstance(e, dict) and "id" in e for e in entries):
            raise RuntimeError("CDP 导航历史条目缺 id")
        return idx, entries

    def _history_move(self, delta: int) -> str:
        label = "后退" if delta < 0 else "前进"
        idx, entries = self._navigation_history()
        target = idx + delta
        if target < 0 or target >= len(entries):
            return f"[错误] 已到导航历史边界, 无法{label}"
        entry = entries[target]
        self.cdp.call("Page.navigateToHistoryEntry", {"entryId": entry["id"]})
        return f"已{label}到 {entry.get('url', '') or '(无 URL)'}"

    def back(self) -> str:
        try:
            return self._history_move(-1)
        except Exception as exc:  # noqa: BLE001
            return f"[错误] 后退失败: {exc}"

    def forward(self) -> str:
        try:
            return self._history_move(1)
        except Exception as exc:  # noqa: BLE001
            return f"[错误] 前进失败: {exc}"

    def _eval_history(self, delta: int) -> str:
        """兼容旧入口: 返回目标历史项 URL (不再退化成当前 URL)。"""
        try:
            idx, entries = self._navigation_history()
            target = idx + delta
            return str(entries[target].get("url", "")) \
                if 0 <= target < len(entries) else ""
        except Exception:  # noqa: BLE001
            return ""

    def screenshot(self, output: Optional[str] = None) -> str:
        import base64 as b64
        r = self.cdp.call("Page.captureScreenshot", {"format": "png"})
        data = r.get("data", "")
        if not output:
            return f"data:image/png;base64,{data}"
        raw = b64.b64decode(data)
        with open(output, "wb") as f:
            f.write(raw)
        return f"已保存截图: {output} ({len(raw)} 字节)"

    def new_tab(self, url: str) -> Dict[str, Any]:
        r = self.cdp.call("Target.createTarget", {"url": url})
        return r

    def list_tabs(self) -> List[Dict[str, Any]]:
        r = self.cdp.call("Target.getTargets", {})
        infos = r.get("targetInfos", [])
        return infos if isinstance(infos, list) else []

    def close(self) -> None:
        self.cdp.close()


# ---------------------------------------------------------------- 插件

_controllers: Dict[str, BrowserController] = {}
_controllers_lock = threading.Lock()


def _get_controller(ws_url: str) -> BrowserController:
    with _controllers_lock:
        if ws_url not in _controllers:
            _controllers[ws_url] = BrowserController(ws_url)
        return _controllers[ws_url]


def _discover_ws_url(port: int = 9222) -> Optional[str]:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version",
                                    timeout=2) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            ws = data.get("webSocketDebuggerUrl")
            return ws if isinstance(ws, str) else None
    except Exception:  # noqa: BLE001
        return None


class BrowserCdpPlugin(Plugin):
    """Coze 式浏览器自动化 (CDP) 插件。"""

    name = "deep_integration.browser_cdp"
    requires = ["tool_registry"]

    def activate(self, kernel: Kernel) -> None:
        registry = kernel.require("tool_registry")
        # v65: 各 handler 签名不同 (部分带 **kw), 不注解时 mypy 把 join 退化成
        # "function" 而报 arg-type; 显式 Callable[..., str] 如实描述工具契约。
        specs: List[tuple[str, Callable[..., str], str, Dict[str, str]]] = [
            ("browser_cdp_connect", self._connect, "连接 Chrome/Chromium CDP 端点。",
             {"ws_url": "CDP WebSocket URL (可选, 默认自动发现 9222 端口)", "port": "调试端口"}),
            ("browser_cdp_navigate", self._navigate, "导航到 URL。", {"url": "目标 URL"}),
            ("browser_cdp_url", self._url, "获取当前 URL。", {}),
            ("browser_cdp_title", self._title, "获取页面标题。", {}),
            ("browser_cdp_text", self._text, "获取页面正文文本。", {}),
            ("browser_cdp_click", self._click, "点击选择器元素。", {"selector": "CSS 选择器"}),
            ("browser_cdp_fill", self._fill, "填充表单输入框。",
             {"selector": "CSS 选择器", "value": "填入值"}),
            ("browser_cdp_type", self._type, "输入文本到当前焦点。", {"text": "文本"}),
            ("browser_cdp_press", self._press, "按键 (如 Enter/Tab)。", {"key": "键名"}),
            ("browser_cdp_eval", self._eval, "执行 JS 并返回结果。", {"expression": "JS 表达式"}),
            ("browser_cdp_screenshot", self._screenshot, "截取页面截图。",
             {"output": "输出路径 (可选, 否则返回 data URL)"}),
            ("browser_cdp_back", self._back, "后退。", {}),
            ("browser_cdp_forward", self._forward, "前进。", {}),
            ("browser_cdp_tabs", self._tabs, "列出目标标签页。", {}),
            ("browser_cdp_new_tab", self._new_tab, "新建标签页。", {"url": "URL"}),
            ("browser_cdp_close", self._close, "关闭浏览器连接。", {}),
        ]
        for name, handler, desc, props in specs:
            registry.register(Tool(
                name=name, description=desc,
                parameters={"type": "object",
                            "properties": {k: string_prop(v) for k, v in props.items()},
                            "required": list(props.keys())[:1]},
                handler=handler, group="browser_cdp",
                read_only=name in ("browser_cdp_url", "browser_cdp_title",
                                   "browser_cdp_text", "browser_cdp_tabs"),
            ))

    def _controller(self, ctx: ToolContext, ws_url: str = "",
                    port: str = "9222") -> BrowserController:
        import os
        url = ws_url or os.environ.get("TUAN_CDP_WS", "")
        if not url:
            url = _discover_ws_url(int(port)) or ""
        if not url:
            raise ValueError("无法发现 CDP 端点 (请以 --remote-debugging-port=9222 启动 Chrome)")
        return _get_controller(url)

    def _connect(self, ctx: ToolContext, ws_url: str = "", port: str = "9222", **kw) -> str:
        try:
            c = self._controller(ctx, ws_url, port)
            c.enable_page()
            return f"已连接: {c.title() or c.url() or 'CDP'}"
        except Exception as e:  # noqa: BLE001
            return json.dumps({"error": f"{type(e).__name__}: {e}"}, ensure_ascii=False)

    def _navigate(self, ctx: ToolContext, url: str = "", **kw) -> str:
        try:
            c = self._controller(ctx)
            c.navigate(url)
            return f"已导航: {url}"
        except Exception as e:  # noqa: BLE001
            return f"[错误] {type(e).__name__}: {e}"

    def _url(self, ctx: ToolContext, **kw) -> str:
        try:
            return self._controller(ctx).url()
        except Exception as e:  # noqa: BLE001
            return f"[错误] {type(e).__name__}: {e}"

    def _title(self, ctx: ToolContext, **kw) -> str:
        try:
            return self._controller(ctx).title()
        except Exception as e:  # noqa: BLE001
            return f"[错误] {type(e).__name__}: {e}"

    def _text(self, ctx: ToolContext, **kw) -> str:
        try:
            return self._controller(ctx).text()
        except Exception as e:  # noqa: BLE001
            return f"[错误] {type(e).__name__}: {e}"

    def _click(self, ctx: ToolContext, selector: str = "", **kw) -> str:
        try:
            return self._controller(ctx).click(selector)
        except Exception as e:  # noqa: BLE001
            return f"[错误] {type(e).__name__}: {e}"

    def _fill(self, ctx: ToolContext, selector: str = "", value: str = "", **kw) -> str:
        try:
            return self._controller(ctx).fill(selector, value)
        except Exception as e:  # noqa: BLE001
            return f"[错误] {type(e).__name__}: {e}"

    def _type(self, ctx: ToolContext, text: str = "", **kw) -> str:
        try:
            return self._controller(ctx).type_text(text)
        except Exception as e:  # noqa: BLE001
            return f"[错误] {type(e).__name__}: {e}"

    def _press(self, ctx: ToolContext, key: str = "", **kw) -> str:
        try:
            return self._controller(ctx).press(key)
        except Exception as e:  # noqa: BLE001
            return f"[错误] {type(e).__name__}: {e}"

    def _eval(self, ctx: ToolContext, expression: str = "", **kw) -> str:
        try:
            v = self._controller(ctx).eval(expression)
            return json.dumps(v, ensure_ascii=False, default=str)
        except Exception as e:  # noqa: BLE001
            return f"[错误] {type(e).__name__}: {e}"

    def _screenshot(self, ctx: ToolContext, output: str = "", **kw) -> str:
        try:
            return self._controller(ctx).screenshot(output or None)
        except Exception as e:  # noqa: BLE001
            return f"[错误] {type(e).__name__}: {e}"

    def _back(self, ctx: ToolContext, **kw) -> str:
        try:
            return self._controller(ctx).back()
        except Exception as e:  # noqa: BLE001
            return f"[错误] {type(e).__name__}: {e}"

    def _forward(self, ctx: ToolContext, **kw) -> str:
        try:
            return self._controller(ctx).forward()
        except Exception as e:  # noqa: BLE001
            return f"[错误] {type(e).__name__}: {e}"

    def _tabs(self, ctx: ToolContext, **kw) -> str:
        try:
            tabs = self._controller(ctx).list_tabs()
            return json.dumps(tabs, ensure_ascii=False, indent=2)
        except Exception as e:  # noqa: BLE001
            return f"[错误] {type(e).__name__}: {e}"

    def _new_tab(self, ctx: ToolContext, url: str = "", **kw) -> str:
        try:
            return json.dumps(self._controller(ctx).new_tab(url), ensure_ascii=False)
        except Exception as e:  # noqa: BLE001
            return f"[错误] {type(e).__name__}: {e}"

    def _close(self, ctx: ToolContext, **kw) -> str:
        try:
            for c in list(_controllers.values()):
                c.close()
            _controllers.clear()
            return "已关闭浏览器连接"
        except Exception as e:  # noqa: BLE001
            return f"[错误] {type(e).__name__}: {e}"


__all__ = ["BrowserCdpPlugin", "BrowserController", "CdpClient", "WSClient"]
