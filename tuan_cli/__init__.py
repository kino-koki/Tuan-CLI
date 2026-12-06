"""青小团 CLI (Tuan-CLI)

融合两大开源 Agent 项目的理念:
- DeepSeek Harness: Cordis 插件容器, 一切皆插件, Profile 组合式配置, 模型中立
- Hermes Agent: 三层记忆, 技能自进化闭环, SOUL 身份, 自注册工具

包级导出是 **docs/API_FREEZE.md 第 1 节声明的冻结面**, 只增不改:
删除或改签名必须走 deprecation window (>= 1 个小版本)。
``scripts/api_contract.py --check`` 会把 ``__all__`` 与冻结声明逐项比对,
纸面声明与实现不一致会让 CI 变红。
"""

# 单一版本号源: 升级 tuan 时只改 tuan_cli/version.py。
# 此处 re-export 保持 `from tuan_cli import __version__` 的既有 API。
from .version import __version__  # noqa: F401 (re-export 供外部/CLI 命令消费)

APP_NAME = "tuan_cli"
CLI_NAME = "tuan"

#: 冻结声明里的内核符号用 PEP 562 **惰性导出**: `import tuan_cli` 保持极轻
#: (不拉起 core.kernel 及其依赖), 只有真正 `from tuan_cli import Kernel` 时
#: 才解析。历史上文档写了这 5 个符号、代码却没导出 —— 冻结前必须补齐,
#: 否则「冻结包级导出」只是一句空话。
_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "Kernel": (".core.kernel", "Kernel"),
    "Plugin": (".core.kernel", "Plugin"),
    "plugin": (".core.kernel", "plugin"),
    "ServiceContainer": (".core.kernel", "ServiceContainer"),
    "MiddlewareEventBus": (".core.kernel", "MiddlewareEventBus"),
}

__all__ = [
    "__version__", "APP_NAME", "CLI_NAME",
    "Kernel", "Plugin", "plugin", "ServiceContainer", "MiddlewareEventBus",
]


def __getattr__(name: str):  # noqa: ANN201 - PEP 562 惰性导出
    target = _LAZY_EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from importlib import import_module
    module_path, attr = target
    value = getattr(import_module(module_path, __name__), attr)
    globals()[name] = value  # 缓存到模块字典, 之后不再触发 __getattr__
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(_LAZY_EXPORTS))
