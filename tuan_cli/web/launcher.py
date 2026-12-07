# -*- coding: utf-8 -*-
"""Web 工作台启动器 —— 端口避让 / 实例复用 / 浏览器呼出 / 纯文本横幅。

让「在 PowerShell 空窗口敲 ``tuan web``」一步到位: 服务起来后自动打开默认
浏览器, 打印一块好看又好复制的横幅。此前 ``cmd_web`` 只把 URL 打到 stdout,
用户得自己复制到浏览器, 端口 8090 被占用还会直接崩。

设计约束 (都是踩过的坑):
- **PowerShell 5.1 / CMD 兼容**: 横幅只用 ASCII 边框 + 中文, 不输出 ANSI
  转义序列 (老控制台会显示成 ``ESC[32m`` 乱码), 不用 box-drawing 字符。
- **无头环境静默降级**: CI / SSH / WSL 无 DISPLAY 时 ``webbrowser`` 可能
  抛异常或返回 False, 一律吞掉并保留可复制的 URL, 不让服务启动失败。
- **先就绪再开浏览器**: 轮询公开的 ``/api/meta``, 避免浏览器抢在服务
  绑定前弹出来显示连接被拒。
- **不重复起服务**: 两个进程同时写同一份 ``web_sessions.json`` 会互相覆盖
  会话; 因此先认出「已经跑着的那个」, 直接呼出它, 而不是顺延端口再起一个。
- 纯标准库, 不引入第三方依赖; 不改动任何前端页面与 API 契约。
"""
from __future__ import annotations

import json
import os
import socket
import sys
import threading
import time
import webbrowser
from typing import Any, Callable, Optional, Sequence
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, build_opener

DEFAULT_PORT = 8090
PORT_SCAN_SPAN = 20          # 从起始端口最多往后试 20 个
_READY_TIMEOUT = 4.0         # 等服务就绪的最长时间 (秒)
_PROBE_TIMEOUT = 0.35        # 探测「已有实例」的单次超时 (短, 别拖慢启动)
_OPEN_DELAY = 0.15           # 给 serve_forever 一点进入循环的时间

# 通配监听地址: 浏览器与就绪探测都打不通 0.0.0.0 / [::] (尤其 Windows),
# 必须换成本机回环地址。具体的内网 IP 保持原样, 本机访问是可达的。
_WILDCARD_HOSTS = frozenset({"0.0.0.0", "::", "0:0:0:0:0:0:0:0", ""})


def is_wildcard_host(host: str) -> bool:
    """是否是「监听所有网卡」的通配地址。"""
    return (host or "").strip().strip("[]") in _WILDCARD_HOSTS


def display_host(host: str) -> str:
    """返回浏览器/探测用的主机名: 通配地址 -> 127.0.0.1, 其余原样。"""
    return "127.0.0.1" if is_wildcard_host(host) else host


def display_url(host: str, port: int) -> str:
    """按监听地址拼出**浏览器可打开**的 URL。"""
    return f"http://{display_host(host)}:{port}"


def normalize_server_url(url: str) -> str:
    """把 ``serve_forever`` 用监听地址拼出的 URL 规范化成浏览器可用的地址。

    ``WebServer.serve_forever(banner=...)`` 传回的是 ``http://{self.host}:{port}``;
    当 ``--host 0.0.0.0`` 时就是 ``http://0.0.0.0:8090``, Chrome/Edge 在
    Windows 上会直接拒绝, 就绪探测也连不通。这里只改展示与探测用的地址,
    **不动服务真正绑定的地址**, 也不改 server.py。
    """
    parts = urlsplit(url)
    host = parts.hostname or ""
    if not is_wildcard_host(host):
        return url
    port = parts.port
    return f"http://127.0.0.1:{port}" if port else "http://127.0.0.1"


def is_port_free(host: str, port: int) -> bool:
    """探测 TCP 端口是否可绑定 (不真正启动服务, 只做一次 bind/release)。"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((host, port))
            return True
        except OSError:
            return False


def pick_port(host: str = "127.0.0.1", start: int = DEFAULT_PORT,
              span: int = PORT_SCAN_SPAN) -> int:
    """返回从 ``start`` 起第一个空闲端口; 全占用则抛 ``OSError``。

    ``start=0`` 表示交给内核自动分配 (直接返回 0)。
    """
    if start == 0:
        return 0
    for port in range(start, start + span):
        if is_port_free(host, port):
            return port
    raise OSError(
        f"{start}~{start + span - 1} 端口都被占用; "
        f"用 --port 指定别的端口, 或 --port 0 让系统自动分配")


def _no_proxy_opener() -> Any:
    """禁用系统代理的 opener —— 本地回环请求不该被 HTTP_PROXY 劫持。"""
    return build_opener(ProxyHandler({}))


def probe_tuan_web(url: str, timeout: float = _PROBE_TIMEOUT) -> bool:
    """判断目标地址是否是一个**正在运行的 tuan Web 工作台**。

    只读公开的 ``/api/meta`` (无需 token), 用 4 个独有字段组合识别,
    避免把别的服务的同名端点误认成 tuan。任何异常都当作「没有实例」,
    绝不因为探测失败而阻断正常启动。
    """
    opener = _no_proxy_opener()
    try:
        with opener.open(url.rstrip("/") + "/api/meta", timeout=timeout) as resp:
            if resp.status != 200:
                return False
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except (URLError, OSError, ValueError, TypeError):
        return False
    return (isinstance(data, dict)
            and data.get("ok") is True
            and data.get("baseline") == "bench/api-contract.json"
            and data.get("request_id_header") == "X-Tuan-Request-Id"
            and isinstance(data.get("error_codes"), list))


def wait_until_ready(url: str, timeout: float = _READY_TIMEOUT) -> bool:
    """轮询公开的 ``/api/meta`` 直到服务真正能响应, 或超时。"""
    probe = url.rstrip("/") + "/api/meta"
    # 显式禁用代理: 有些环境设了 HTTP_PROXY 但没有 no_proxy=127.0.0.1,
    # urllib 会把本地回环请求发给代理, 导致明明服务已起来却探测不到。
    opener = _no_proxy_opener()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with opener.open(probe, timeout=0.4) as resp:
                if resp.status == 200:
                    return True
        except (URLError, OSError, ValueError):
            pass
        time.sleep(0.12)
    return False


def open_in_browser(url: str, *, enabled: bool = True,
                    opener: Optional[Callable[[str], bool]] = None) -> bool:
    """跨平台打开默认浏览器; 失败/无图形环境返回 False, 绝不抛异常。

    Windows (PowerShell / CMD): ``webbrowser`` 内部走 ``os.startfile``;
    某些精简环境注册表没关联浏览器时再显式用一次 ``os.startfile`` 兜底。
    ``opener`` 供测试注入, 避免真的弹浏览器。
    """
    if not enabled:
        return False
    try:
        if opener is not None:
            return bool(opener(url))
        if webbrowser.open(url):
            return True
        # os.startfile 只在 Windows 存在; 用 getattr 拿, 免得静态检查在
        # Linux 上报 "module has no attribute"。
        starter = getattr(os, "startfile", None)
        if os.name == "nt" and starter is not None:
            starter(url)
            return True
    except Exception:  # noqa: BLE001 - 无头/无关联浏览器时静默降级
        pass
    return False


def auto_open_disabled() -> bool:
    """环境变量 ``TUAN_WEB_NO_OPEN`` 可全局关掉自动开浏览器 (CI / 远程会话)。"""
    return os.environ.get("TUAN_WEB_NO_OPEN", "").strip().lower() in (
        "1", "true", "yes", "on")


def build_banner(url: str, workspace: str, model: str, *,
                 auto_open: bool = True, version: str = "",
                 notes: Sequence[str] = ()) -> str:
    """纯文本启动横幅 —— ASCII 边框, Windows 老控制台也不会乱码。

    ``notes`` 是若干行补充提示 (如端口顺延、通配地址已规范化), 插在地址
    之后; 不传时与旧版逐字一致, 不影响既有调用方。
    """
    line = "+" + "-" * 66 + "+"
    rows = [
        line,
        "|  TUAN  Web Workbench" + " " * 30 + (version or "").rjust(12) + "  |",
        line,
        "",
        "  打开    " + url + "/",
    ]
    for note in notes:
        rows.append("  " + note)
    rows += [
        "  工作区  " + workspace,
        "  模型    " + model,
        "",
        "  " + "-" * 62,
        ("  正在呼出浏览器; 若没弹出, 复制上面的地址到浏览器"
         if auto_open else "  自动打开浏览器已关闭; 复制上面的地址到浏览器"),
        "  停止服务  Ctrl+C        新建会话  左侧栏按钮",
        "  快捷开始  @ 引用文件  /  ! 执行命令  /  拖拽上传附件",
        "",
        line,
    ]
    return "\n".join(rows) + "\n"


def build_reuse_banner(url: str, *, auto_open: bool = True,
                       version: str = "") -> str:
    """「已有实例, 不重复启动」专用横幅 —— 不谎称本进程持有服务。"""
    line = "+" + "-" * 66 + "+"
    rows = [
        line,
        "|  TUAN  Web Workbench" + " " * 30 + (version or "").rjust(12) + "  |",
        line,
        "",
        "  已有一个 Web 工作台在运行, 本命令没有启动第二个服务",
        "  打开    " + url + "/",
        "",
        "  " + "-" * 62,
        ("  已呼出该工作台; 若没弹出, 复制上面的地址到浏览器"
         if auto_open else "  自动打开浏览器已关闭; 复制上面的地址到浏览器"),
        "  关闭服务请到**原终端**按 Ctrl+C (本命令不持有服务)",
        "  若工作区不符或确实想另起一个: tuan web --no-reuse --port 0",
        "",
        line,
    ]
    return "\n".join(rows) + "\n"


def print_banner(*args: object, **kwargs: object) -> None:
    """把横幅写到 stdout (TUI 场景请用 banner 回调自行渲染, 别调这个)。"""
    sys.stdout.write(build_banner(*args, **kwargs))  # type: ignore[arg-type]
    sys.stdout.flush()


def launch_browser_async(url: str, *, enabled: bool = True,
                         opener: Optional[Callable[[str], bool]] = None,
                         delay: float = _OPEN_DELAY,
                         ready_check: Optional[Callable[[str], bool]] = None,
                         on_result: Optional[Callable[[bool, str], None]] = None
                         ) -> Optional[threading.Thread]:
    """后台线程: 等服务就绪 -> 开浏览器 -> 回报结果。

    返回线程对象 (测试可 join); 返回 None 表示压根不需要开浏览器。

    ``on_result(ok, reason)`` 的 reason 取 ``opened`` / ``open_failed`` /
    ``not_ready``。回调里抛异常一律吞掉 —— 一行提示不该影响服务运行。

    修复: 旧实现忽略了 ``check(url)`` 的返回值, **服务没就绪也照样弹浏览器**,
    用户只会看到「连接被拒」。现在就绪失败就干脆不弹, 让横幅里那个可复制
    的 URL 成为唯一出口, 并由回调给出明确提示。
    """
    if not enabled:
        return None
    check = ready_check or wait_until_ready

    def _report(ok: bool, reason: str) -> None:
        if on_result is None:
            return
        try:
            on_result(ok, reason)
        except Exception:  # noqa: BLE001 - 提示性回调, 失败绝不影响服务
            pass

    def _run() -> None:
        if delay:
            time.sleep(delay)
        if not check(url):
            _report(False, "not_ready")
            return
        ok = open_in_browser(url, enabled=True, opener=opener)
        _report(ok, "opened" if ok else "open_failed")

    t = threading.Thread(target=_run, name="tuan-web-browser", daemon=True)
    t.start()
    return t


__all__ = [
    "DEFAULT_PORT", "PORT_SCAN_SPAN", "is_wildcard_host", "display_host",
    "display_url", "normalize_server_url", "is_port_free", "pick_port",
    "probe_tuan_web", "wait_until_ready", "open_in_browser",
    "auto_open_disabled", "build_banner", "build_reuse_banner",
    "print_banner", "launch_browser_async",
]
