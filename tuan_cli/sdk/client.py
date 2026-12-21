"""Tuan 可嵌入 Python SDK · B9 ``agent_sdk`` 客户端实现。

v56: 本实现原在 ``tuan_cli/sdk.py``, 但仓库同时存在 ``tuan_cli/sdk/`` 包
(``SdkAgent`` 门面)。Python 包优先于同名模块, ``import tuan_cli.sdk`` 永远
解析到包, ``sdk.py`` 被静默遮蔽 —— B9 的 ``TuanClient`` / ``PERMISSION_MODES``
/ ``SDK_VERSION`` / ``create_client`` 完全不可达, ``test_b9_agent_sdk.py`` 采集即
ImportError。现迁入包内并由 ``sdk/__init__.py`` 重导出, 唯一实现在此; 根目录
``sdk.py`` 保留为兼容 shim (源码级回归锁仍读它)。

CC 的 Agent SDK 提供「进程内 agent + hooks + permissions」三件套; 此前 Tuan
只有 ``acp/`` 的**进程外** ACP server 与 ``stream_json/headless.py`` 的 NDJSON
驱动, 没有能 ``import tuan_cli.sdk`` 直接嵌入的 Python 门面。本模块补这层。

设计原则 (严格, 不新增绕过面):
1. **薄门面, 不自建执行链**: 复用 ``app.build_kernel`` + ``app.create_agent`` +
   ``Agent.run``; SDK 自己不拼 subprocess、不碰沙箱裁决、不碰网络总闸。
   安全判据仍由既有 safety_engine / command_guard / Internet 总闸执行。
2. **权限只收窄不放宽**: ``permission_mode`` 只影响 SDK 自己的 confirm 回调,
   不写用户配置、不改出厂默认值、不提供 ``bypassPermissions``; ``deny_tools``
   通过 create_agent 的 ``exclude_tools`` 硬排除工具 (只能减少可见工具面)。
   缺省 ``confirm`` 且权限模式为 default 时**拒绝** (SDK 无交互终端, fail-closed)。
3. **hooks 接既有总线**: ``on(event, handler)`` 直连 ``SecurityEventBus`` 单例,
   不另起一套事件系统; ``agent.ctx.hooks`` 由 create_agent 按 bare/safe_mode
   规则注入, SDK 不私自挂载用户级 hooks。
4. **可核验**: ``status()`` 返回 workspace / 权限模式 / 拒绝工具 / 已注册处理器 /
   内核服务状态, 便于嵌入方自检, 不宣称任何"已绕过"的能力。

用法::

    from tuan_cli.sdk import TuanClient
    with TuanClient(workspace=".") as c:
        c.on("security.command.blocked", lambda e: print("blocked"))
        answer = c.chat("列出当前目录")
        print(c.status())
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

log = logging.getLogger(__name__)

PERMISSION_MODES = ("default", "acceptEdits")
SDK_VERSION = "tuan-sdk/1.0"


class TuanClient:
    """进程内 agent 客户端 (零额外服务、零外发、复用既有安全裁决)。"""

    def __init__(
        self,
        workspace: str = ".",
        *,
        permission_mode: str = "default",
        deny_tools: Iterable[str] = (),
        allow_tools: Optional[Iterable[str]] = None,
        confirm: Optional[Callable[[str], bool]] = None,
        bare: bool = False,
        safe_mode: bool = False,
        model: Optional[str] = None,
        session_id: Optional[str] = None,
        system_extra: str = "",
    ) -> None:
        if permission_mode not in PERMISSION_MODES:
            raise ValueError(
                f"permission_mode 必须是 {PERMISSION_MODES} 之一 (SDK 不提供 "
                "bypassPermissions: 不允许通过 SDK 放宽安全裁决)")
        self.workspace = str(Path(workspace).resolve())
        self.permission_mode = permission_mode
        self.deny_tools = tuple(str(t) for t in deny_tools if t)
        self.allow_tools = tuple(str(t) for t in (allow_tools or ()))
        self._user_confirm = confirm
        self._bare = bool(bare)
        self._safe_mode = bool(safe_mode)
        self._session_id = session_id
        self._handlers: list[tuple[str, Callable[[Any], None]]] = []
        self._closed = False

        from ..app import build_kernel, create_agent
        self.kernel = build_kernel(bare=self._bare, safe_mode=self._safe_mode)
        if model:
            # 只切模型适配器名, 不动权限/沙箱/网络开关
            try:
                cfg = self.kernel.require("config")
                cfg.set_user("model.default", str(model))
            except (AttributeError, TypeError, ValueError, KeyError) as exc:
                log.debug("TuanClient: 模型设置不可用, 已忽略: %s",
                          type(exc).__name__)
        exclude = self.deny_tools
        if self.allow_tools:
            # allow_tools 是"只暴露这些"的白名单: 从注册表可见工具里排除其余,
            # 与 deny 合并 (交集语义, 只能收窄)。
            try:
                reg = self.kernel.require("tool_registry")
                if hasattr(reg, "names"):
                    visible = set(reg.names() or [])
                else:
                    # tools/base.py::ToolRegistry 的 ``tools`` 是**属性** (list[Tool]);
                    # 别的注册表可能暴露成方法, 两种都兼容, 不能猜错后静默失效。
                    raw_tools = getattr(reg, "tools")
                    items = raw_tools() if callable(raw_tools) else (raw_tools or [])
                    visible = {str(getattr(t, "name", "")) for t in items}
                    visible.discard("")
                if not visible:
                    raise ValueError("工具注册表未暴露可见工具, 白名单不可静默失效")
                exclude = tuple(sorted(set(exclude) | (visible - set(self.allow_tools))))
            except (AttributeError, TypeError, ValueError, KeyError, OSError) as exc:
                # 白名单拿不到可见集时**不能静默当成"只暴露白名单"**: 显式记日志,
                # 并退化为只保留 deny_tools (收窄方向不变, 但不冒充白名单生效)。
                log.warning("TuanClient: 工具白名单未生效, 已退化为 deny 收窄: %s",
                            type(exc).__name__)
        self.agent = create_agent(
            self.kernel, self.workspace,
            confirm=self._confirm,
            exclude_tools=exclude,
            system_extra=system_extra,
        )
        self.bus = self._get_bus()

    @staticmethod
    def _get_bus() -> Any:
        from ..core.security_bus import get_security_bus
        return get_security_bus()

    def _confirm(self, question: str) -> bool:
        """SDK 自己的确认回调: 只决定"是否代用户点头", 不碰安全裁决本身。

        红线/沙箱/Internet 总闸在工具执行链里独立生效, 这里返回 True 也
        不可能把它们放开 (与 CLI 的 YOLO 同口径, 但 SDK 默认更严)。
        """
        q = str(question or "")
        if self.permission_mode == "default":
            if self._user_confirm is None:
                log.debug("TuanClient: 无 confirm 回调, 按 fail-closed 拒绝: %.80s", q)
                return False
            try:
                return bool(self._user_confirm(q))
            except (TypeError, ValueError, AttributeError, OSError) as exc:
                log.debug("TuanClient: confirm 回调异常, 按拒绝处理: %s",
                          type(exc).__name__)
                return False
        # acceptEdits: 自动代点头, 但绝不改任何配置/默认值/开关
        return True

    def on(self, event: str, handler: Callable[[Any], None]) -> "TuanClient":
        """订阅结构化安全事件 (直连 SecurityEventBus, 可链式调用)。"""
        self.bus.on(str(event), handler)
        self._handlers.append((str(event), handler))
        return self

    def chat(self, prompt: str, *, stream: bool = False,
             on_token: Optional[Callable[[str], None]] = None,
             on_tool: Optional[Callable[[str, str], None]] = None) -> str:
        """跑一轮对话, 走既有 Agent.run 与安全裁决链。"""
        if self._closed:
            raise RuntimeError("TuanClient 已关闭")
        return self.agent.run(
            str(prompt), stream=stream, on_token=on_token, on_tool=on_tool,
            session_id=self._session_id)

    def status(self) -> dict[str, Any]:
        try:
            hooks = getattr(getattr(self.agent, "ctx", None), "hooks", None)
        except AttributeError:
            hooks = None
        return {
            "sdk": SDK_VERSION,
            "workspace": self.workspace,
            "permission_mode": self.permission_mode,
            "deny_tools": list(self.deny_tools),
            "allow_tools": list(self.allow_tools),
            "handlers": len(self._handlers),
            "hooks": bool(hooks),
            "bare": self._bare,
            "safe_mode": self._safe_mode,
            "closed": self._closed,
            "confirm_external": self._user_confirm is not None,
            "network": "由 Internet 总闸独立管辖, SDK 不提供放宽接口",
        }

    def close(self) -> None:
        for event, handler in self._handlers:
            try:
                self.bus.off(event, handler)
            except (AttributeError, TypeError, ValueError, KeyError):
                pass
        self._handlers.clear()
        self._closed = True

    def __enter__(self) -> "TuanClient":
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.close()


def create_client(**kwargs: Any) -> TuanClient:
    """便捷工厂 (等价 ``TuanClient(**kwargs)``)。"""
    return TuanClient(**kwargs)


__all__ = ["TuanClient", "create_client", "PERMISSION_MODES", "SDK_VERSION"]
