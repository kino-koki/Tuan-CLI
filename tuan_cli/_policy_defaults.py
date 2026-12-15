"""出厂安全默认值的单一真源 —— 包外零依赖, 不破坏冷启动轻路径。

背景 (P0-3): ``sandbox.resource.deny_network_by_default`` 曾经在至少
四个地方各写一份字面量 ``False`` —— ``config/defaults.py`` 的配置字典、
``sandbox/filters.py`` 的 ``ResourceFilter`` 默认参数与 ``build_chain``
的 ``dict.get`` 兜底、``core/runtime_posture.py`` 的兜底、以及若干
docstring/提示文案。翻默认值时只要漏一处, 就会出现「配置说禁网、
无参实例化却放行」的第二真源漂移。

本模块只放常量, 由上述模块共同引用; 保持包外且零依赖, 避免把
``config`` 包或 ``core`` 包拉进 CLI 启动链 (见 docs/perf-cold-start.md)。
"""
from __future__ import annotations

#: 出厂默认: 默认拒绝出网 (deny-by-default)。
#: 需要旧行为的用户显式设置 ``sandbox.resource.legacy_network_allow=true``
#: 走一次性迁移开关 (Config 构造时处理并打弃用警告), 或直接把
#: ``sandbox.resource.deny_network_by_default`` 设为 false。
DEFAULT_DENY_NETWORK_BY_DEFAULT: bool = True

#: 迁移开关键名 (一次性、带弃用警告、到期版本由 VERSION_POLICY 决定)。
LEGACY_NETWORK_ALLOW_KEY: str = "legacy_network_allow"

__all__ = ["DEFAULT_DENY_NETWORK_BY_DEFAULT", "LEGACY_NETWORK_ALLOW_KEY"]
