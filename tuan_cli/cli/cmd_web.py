# -*- coding: utf-8 -*-
"""tuan web / tuan webphone — 横屏与竖屏两个本地 Web 工作台。

PowerShell / CMD / 终端空窗口里直接敲 ``tuan web`` 即可**一步呼出**工作台:
认出已在跑的实例 -> (没有才) 构建运行时、挑空闲端口、起服务 -> 自动打开
默认浏览器 -> 打印横幅。不需要先进 TUI 输 ``/web``, 也不用手动复制 URL。

    tuan web                       # 横屏/桌面版, 8090, 自动开浏览器
    tuan webphone                  # 竖屏手机版, 8091, 自动开浏览器
    tuan web --port 0              # 让系统随机分配端口
    tuan web --no-open             # 只起服务, 不弹浏览器 (远程/CI)
    tuan web --no-reuse            # 已有实例也强制另起一个
    tuan web --host 0.0.0.0        # 非回环会打显著安全告警, 横幅地址自动换回环

模型无关, 复用 create_agent 运行时; 服务纯标准库, 断网可用。
两个入口各起一份独立页面与端口, 互不复用; 本模块只处理 CLI 启动体验,
**不改动任何前端页面与 API 契约**。
"""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path
from typing import Any

from .. import __version__
from ..config import Config
from ..paths import default_workspace

log = logging.getLogger(__name__)


def build_kernel(*a: Any, **k: Any) -> Any:
    from ..app import build_kernel as _f

    return _f(*a, **k)


def cmd_web(args: Any) -> int:
    """tuan web — 横屏/桌面工作台 (frontend=desktop)。"""
    return _launch(args, variant="desktop")


def cmd_webphone(args: Any) -> int:
    """tuan webphone — 竖屏手机工作台 (frontend=phone)。"""
    return _launch(args, variant="phone")


def _launch(args: Any, variant: str) -> int:
    """启动一份独立工作台, 并自动在浏览器呼出。"""
    from ..web.launcher import (
        DEFAULT_PORT,
        auto_open_disabled,
        build_banner,
        build_reuse_banner,
        display_url,
        is_wildcard_host,
        launch_browser_async,
        normalize_server_url,
        open_in_browser,
        pick_port,
        probe_tuan_web,
    )

    profile = getattr(args, "profile", "default") or "default"
    workspace = (getattr(args, "workspace", None)
                 or os.environ.get("TUAN_WORKSPACE")
                 or default_workspace())
    explicit_workspace = getattr(args, "workspace", None) is not None
    host = getattr(args, "host", None) or "127.0.0.1"
    requested = int(getattr(args, "port", DEFAULT_PORT) or 0)
    no_reuse = bool(getattr(args, "no_reuse", False))

    # 自动开浏览器是「一步呼出」的关键; 远程/CI 用 --no-open 或环境变量关掉。
    auto_open = (not bool(getattr(args, "no_open", False))
                 and not auto_open_disabled())

    # ---- 1. 复用已运行的工作台 (先于 build_kernel, 省掉不必要的插件加载) ----
    # 两个进程同时写同一份 web_sessions.json 会互相覆盖会话; 与其顺延端口再
    # 起一个「看着像新的、其实会抢同一份数据」的服务, 不如直接呼出已有那个。
    # 用户显式指定了 --workspace / --port 0 / --no-reuse 时尊重其意图, 不复用。
    if requested != 0 and not no_reuse and not explicit_workspace:
        existing_url = display_url(host, requested)
        if probe_tuan_web(existing_url):
            sys.stdout.write(build_reuse_banner(
                existing_url, auto_open=auto_open, version=f"v{__version__}"))
            sys.stdout.flush()
            if auto_open and not open_in_browser(existing_url):
                # 同步打开: 本命令马上返回, 不能交给 daemon 线程。
                sys.stdout.write("  提示: 系统没有可用的默认浏览器; "
                                 "请复制上面的地址到浏览器\n")
                sys.stdout.flush()
            return 0

    # ---- 2. 构建运行时 ----
    try:
        kernel = build_kernel(profile)
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"Web 工作台启动失败 (运行时构建): {exc}\n")
        sys.stderr.write("  可先跑 `tuan doctor` 检查配置, 或用 `tuan setup` 重新初始化。\n")
        return 1

    config: Config = kernel.require("config")

    # ---- 3. 端口: 0 = 交给内核; 指定端口被占用则顺延, 不再直接崩 ----
    try:
        port = pick_port(host, requested)
    except OSError as exc:
        sys.stderr.write(f"Web 工作台启动失败 (端口): {exc}\n")
        return 1

    provider = config.get("model.provider", "unknown")
    model = config.get("model.model", "unknown")
    model_label = f"{provider}/{model}"

    # ---- 4. 横幅备注: 把「为什么不是我以为的那个端口」讲清楚 ----
    notes: list[str] = [
        "入口    " + ("横屏/桌面工作台 · tuan web (/web)" if variant == "desktop"
                    else "竖屏手机工作台 · tuan webphone (/webphone)"),
    ]
    if requested and port != requested:
        notes.append(f"端口    请求 {requested} 已占用, 自动顺延到 {port}")
    if is_wildcard_host(host):
        notes.append("监听    所有网卡; 横幅地址已换为 127.0.0.1 供本机浏览器打开")
    if not Path(workspace).is_dir():
        notes.append(f"注意    工作区目录不存在: {workspace} (文件树可能为空)")

    from ..web import WebServer

    server = WebServer(
        kernel, workspace,
        host=host, port=port,
        model_label=model_label,
        engine_label=f"tuan_cli v{__version__}",
        frontend=variant,
    )

    def _report_browser(ok: bool, reason: str) -> None:
        """自动呼出失败时补一行可操作提示, 不假装成功也不刷屏。"""
        if ok:
            return
        if reason == "not_ready":
            msg = "服务未能就绪, 已跳过自动呼出; 请确认上面的地址后手动打开"
        else:
            msg = "系统没有可用的默认浏览器, 已跳过自动呼出; 请复制上面的地址到浏览器"
        sys.stdout.write("  提示: " + msg + "\n")
        sys.stdout.flush()

    def _on_start(url: str, ws: str, mdl: str) -> None:
        # serve_forever 用「监听地址」拼 URL (如 http://0.0.0.0:8090),
        # 浏览器和就绪探测在 Windows 上都打不通 -> 换成回环, 只改展示/探测。
        shown = normalize_server_url(url)
        sys.stdout.write(build_banner(shown, ws, mdl,
                                      auto_open=auto_open,
                                      version=f"v{__version__}",
                                      notes=notes))
        sys.stdout.flush()
        # 关闭时连异步线程都不起, 不留任何"可能会弹窗"的路径。
        if auto_open:
            launch_browser_async(shown, enabled=True, on_result=_report_browser)

    try:
        server.serve_forever(banner=_on_start)
    except OSError as exc:
        sys.stderr.write(f"Web 工作台启动失败 (绑定 {host}:{port}): {exc}\n")
        sys.stderr.write("  换一个端口试试: tuan web --port 0\n")
        return 1
    # serve_forever 内部已捕获 KeyboardInterrupt 并冲刷防抖定时器落盘会话。
    sys.stdout.write("  服务已停止, 会话已保存。\n")
    sys.stdout.flush()
    return 0
