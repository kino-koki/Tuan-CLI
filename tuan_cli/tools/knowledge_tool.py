"""深度融入 - Coze 式知识库 / RAG 工具 (Python 重写)。

能力参考: H:\\Coze\\versions\\1.1.46\\resources\\app.asar -> renderer 中 Coze
知识库 (knowledge) 模型：文档分块、嵌入、向量检索、RAG 增强。将 Coze 知识库能力
以 Python 真实实现接入 tuan Agent 工具面。

工具:
  kb_add       —— 添加文档/文本到知识库（自动分块 + 嵌入）
  kb_retrieve  —— 语义检索，返回 top_k 命中块（含分数/元数据）
  kb_context   —— 检索并拼成 RAG 上下文（供 LLM 引用）
  kb_index     —— 手动索引待嵌入分块
  kb_persist   —— 持久化/加载知识库（sqlite 或 json）
  kb_stats     —— 知识库统计（块数/维度/数据集）
"""
from __future__ import annotations

import json
import logging
from typing import Any, Dict, Optional

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

log = logging.getLogger(__name__)


class KnowledgePlugin(Plugin):
    """Coze 式知识库插件（进程内单例 KnowledgeBase）。"""

    name = "deep_integration.knowledge"
    requires = ["tool_registry"]
    provides = []  # 无对外服务; 修复 __init__ 覆盖基类后 provides 缺失导致拓扑排序失败

    def __init__(self) -> None:
        # v72: 延迟注入的 KnowledgeBase 实例 (Any: 避免导入期依赖), 不是恒为 None。
        self._kb: Any = None  # 延迟创建，避免导入依赖

    def _get_kb(self):
        if self._kb is None:
            from ..knowledge import KnowledgeBase
            self._kb = KnowledgeBase()
        return self._kb

    def activate(self, kernel: Kernel) -> None:
        registry = kernel.require("tool_registry")
        registry.register(Tool(
            name="kb_add",
            description=("把文档/文本加入知识库（按大小+重叠自动分块并嵌入）。"
                         "参数 filename/content 或 text，dataset 可选。"),
            parameters={
                "type": "object",
                "properties": {
                    "text": string_prop("文本内容"),
                    "filename": string_prop("可选文件名（进入元数据）"),
                    "dataset": string_prop("数据集名（默认 default）"),
                },
                "required": ["text"],
            },
            handler=self._kb_add, group="knowledge", read_only=False,
        ))
        registry.register(Tool(
            name="kb_retrieve",
            description=("语义检索知识库，返回 top_k 命中块（id/text/score/metadata）。"),
            parameters={
                "type": "object",
                "properties": {
                    "query": string_prop("检索问题/文本"),
                    "top_k": string_prop("返回条数（默认 5）"),
                    "dataset": string_prop("可选数据集过滤"),
                },
                "required": ["query"],
            },
            handler=self._kb_retrieve, group="knowledge", read_only=True,
        ))
        registry.register(Tool(
            name="kb_context",
            description=("检索并把命中块拼成 RAG 上下文，供 LLM 引用（返回可直接拼入提示的文本）。"),
            parameters={
                "type": "object",
                "properties": {
                    "query": string_prop("检索问题/文本"),
                    "top_k": string_prop("返回条数（默认 5）"),
                },
                "required": ["query"],
            },
            handler=self._kb_context, group="knowledge", read_only=True,
        ))
        registry.register(Tool(
            name="kb_index",
            description="手动索引待嵌入分块（kb_add 默认已索引；此工具用于批量确认）。",
            parameters={"type": "object", "properties": {}},
            handler=self._kb_index, group="knowledge", read_only=False,
        ))
        registry.register(Tool(
            name="kb_persist",
            description="保存/加载知识库到 sqlite 或 json 文件（action=save/load）。",
            parameters={
                "type": "object",
                "properties": {
                    "action": string_prop("save 或 load"),
                    "path": string_prop("文件路径"),
                    "fmt": string_prop("sqlite 或 json（默认 sqlite）"),
                },
                "required": ["action", "path"],
            },
            handler=self._kb_persist, group="knowledge", read_only=False,
        ))
        registry.register(Tool(
            name="kb_stats",
            description="返回知识库统计（块数/数据集/嵌入维度）。",
            parameters={"type": "object", "properties": {}},
            handler=self._kb_stats, group="knowledge", read_only=True,
        ))

    # ---------------- handlers ----------------

    def _kb_add(self, ctx: ToolContext, text: str = "", filename: str = "",
                dataset: str = "", **kw) -> str:
        kb = self._get_kb()
        try:
            if filename:
                ids = kb.add_document(filename, text, dataset=dataset or None)
            else:
                ids = kb.add_text(text, dataset=dataset or None)
            n = kb.index()
            return json.dumps({"status": "ok", "chunks": ids, "indexed": n},
                              ensure_ascii=False)
        except Exception as e:  # noqa: BLE001
            return json.dumps({"status": "error", "error": f"{type(e).__name__}: {e}"},
                              ensure_ascii=False)

    def _kb_retrieve(self, ctx: ToolContext, query: str = "", top_k: Any = "5",
                     dataset: str = "", **kw) -> str:
        try:
            hits = self._get_kb().retrieve(query, top_k=int(top_k or 5),
                                           dataset=dataset or None)
            return json.dumps({"status": "ok", "hits": hits}, ensure_ascii=False, indent=2)
        except Exception as e:  # noqa: BLE001
            return json.dumps({"status": "error", "error": f"{type(e).__name__}: {e}"},
                              ensure_ascii=False)

    def _kb_context(self, ctx: ToolContext, query: str = "", top_k: Any = "5", **kw) -> str:
        try:
            out: str = self._get_kb().augment(query, top_k=int(top_k or 5))
            return out
        except Exception as e:  # noqa: BLE001
            return f"错误：{type(e).__name__}: {e}"

    def _kb_index(self, ctx: ToolContext, **kw) -> str:
        n = self._get_kb().index()
        return json.dumps({"status": "ok", "indexed": n}, ensure_ascii=False)

    def _kb_persist(self, ctx: ToolContext, action: str = "", path: str = "",
                    fmt: str = "sqlite", **kw) -> str:
        try:
            kb = self._get_kb()
            if action == "save":
                kb.save(path, fmt=fmt)
            elif action == "load":
                kb.load(path, fmt=fmt)
            else:
                return json.dumps({"status": "error", "error": "action 须为 save/load"},
                                  ensure_ascii=False)
            return json.dumps({"status": "ok", "action": action, "path": path},
                              ensure_ascii=False)
        except Exception as e:  # noqa: BLE001
            return json.dumps({"status": "error", "error": f"{type(e).__name__}: {e}"},
                              ensure_ascii=False)

    def _kb_stats(self, ctx: ToolContext, **kw) -> str:
        kb = self._get_kb()
        datasets: dict[str, int] = {}
        for c in kb.store.chunks:
            ds = c.metadata.get("dataset", "default")
            datasets[ds] = datasets.get(ds, 0) + 1
        return json.dumps({"status": "ok", "chunks": len(kb.store.chunks),
                           "datasets": datasets, "dim": kb.embedder.dim},
                          ensure_ascii=False)


__all__ = ["KnowledgePlugin"]
