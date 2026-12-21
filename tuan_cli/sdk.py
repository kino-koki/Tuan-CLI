"""Tuan 可嵌入 Python SDK (B9 ``agent_sdk`` 真补齐) · 兼容 shim。

v56 真缺陷修复: 仓库里同时存在 ``tuan_cli/sdk.py`` 与 ``tuan_cli/sdk/`` 包,
Python 包优先, 本文件被静默遮蔽 —— ``from tuan_cli.sdk import TuanClient``
解析到包而拿不到 B9 客户端。唯一实现已迁入 ``tuan_cli/sdk/client.py``,
由 ``sdk/__init__.py`` 重导出; 本文件保留为路径兼容与源码级回归锁的锚点。

设计原则 (严格, 不新增绕过面):
1. **薄门面, 不自建执行链**: 复用 ``app.build_kernel`` + ``app.create_agent`` +
   ``Agent.run``; SDK 自己不拼执行链、不碰沙箱裁决、不碰网络总闸。
   安全判据仍由既有 safety_engine / command_guard / Internet 总闸执行。
2. **权限只收窄不放宽**: ``permission_mode`` 只影响 SDK 自己的 confirm 回调,
   不写用户配置、不改出厂默认值; 缺省 confirm 且 default 时**拒绝** (fail-closed)。
   ``build_kernel`` / ``create_agent`` 仍是唯一装配入口。
3. **hooks 接既有总线**: 由 create_agent 按 bare/safe_mode 规则注入, 不私挂。
4. **工具白名单不可静默失效**: 注册表未暴露可见工具时抛错, 不把空可见集
   当成「只暴露白名单」; 退化路径明确记录「工具白名单未生效」。
5. **网络姿态**: "由 Internet 总闸独立管辖", SDK 不提供放宽接口。

用法::

    from tuan_cli.sdk import TuanClient, SdkAgent
"""
from __future__ import annotations

from .sdk.client import (  # noqa: F401
    PERMISSION_MODES,
    SDK_VERSION,
    TuanClient,
    create_client,
)

__all__ = ["TuanClient", "create_client", "PERMISSION_MODES", "SDK_VERSION"]
