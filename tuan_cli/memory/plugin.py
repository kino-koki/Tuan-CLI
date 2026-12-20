"""记忆插件 —— 注册长期记忆与会话存储服务。"""

from __future__ import annotations

from ..core.kernel import Kernel, Plugin
from .store import MemoryStore
from .sessions import SessionStore
from .working_memory import WorkingMemory
from ..core.session_branch import ensure_history


class MemoryPlugin(Plugin):
    name = "memory"
    provides = ["memory_store", "working_memory", "conversation_history"]
    requires = ["config"]

    def activate(self, kernel: Kernel) -> None:
        config = kernel.require("config")
        store = MemoryStore(config.home, fts_enabled=config.get("memory.fts_enabled", True))
        kernel.provide("memory_store", store, owner=self.name)
        # v54 真接线: 短期工作记忆与对话边界裁决出口都作为 kernel 服务注册,
        # 不再是「只被探针调用的孤立模块」。
        kernel.provide("working_memory", WorkingMemory(), owner=self.name)
        ensure_history(kernel)


class SessionPlugin(Plugin):
    name = "session"
    provides = ["session_store"]
    requires = ["config"]

    def activate(self, kernel: Kernel) -> None:
        config = kernel.require("config")
        kernel.provide("session_store", SessionStore(config.home), owner=self.name)
