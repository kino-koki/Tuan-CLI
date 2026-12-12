"""知识库 / RAG（Python 重写）。

能力参考: H:\\Coze\\versions\\1.1.46\\resources\\app.asar -> renderer 中
Coze 知识库 (knowledge) 模型：文档 -> 分块 -> 嵌入 -> 检索 (top_k)。

真实实现：
  - add_document / add_text：文档入库并按 Coze 风格分块（按大小/重叠/分隔符）；
  - index：对未嵌入分块批量嵌入；
  - retrieve：查询向量化后余弦检索，返回带分数和元数据的块；
  - format_context / augment：把检索结果拼成 LLM 上下文（RAG）。
"""
from __future__ import annotations

import hashlib
import uuid
from typing import Any, Dict, List, Optional, Sequence

from .embeddings import EmbeddingProvider, HashEmbedding
from .store import Chunk, VectorStore


class KnowledgeBase:
    """Coze 式知识库：文档分块 + 嵌入 + 检索。"""

    def __init__(self, embedder: Optional[EmbeddingProvider] = None,
                 chunk_size: int = 500, chunk_overlap: int = 50,
                 store: Optional[VectorStore] = None,
                 dataset: str = "default") -> None:
        self.embedder = embedder or HashEmbedding()
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self.store = store or VectorStore()
        self.dataset = dataset
        self._pending: List[Chunk] = []

    # ---------- 写入 ----------

    def add_text(self, text: str, metadata: Optional[Dict[str, Any]] = None,
                 dataset: Optional[str] = None, index_now: bool = False) -> List[str]:
        """把文本分块后加入知识库，返回块 id 列表。"""
        ds = dataset or self.dataset
        meta = dict(metadata or {})
        meta.setdefault("dataset", ds)
        ids = []
        for i, piece in enumerate(self._chunk(text)):
            cid = self._chunk_id(piece, ds, meta, i)
            chunk = Chunk(id=cid, text=piece, metadata=dict(meta, **{"chunk_index": i}))
            self.store.add(chunk)
            self._pending.append(chunk)
            ids.append(cid)
        if index_now:
            self.index()
        return ids

    def add_document(self, name: str, content: str, mime: str = "text/plain",
                     dataset: Optional[str] = None, index_now: bool = True) -> List[str]:
        """把一份文档（文件名+内容）加入知识库。"""
        meta = {"filename": name, "mime": mime}
        return self.add_text(content, meta, dataset=dataset, index_now=index_now)

    def index(self) -> int:
        """嵌入所有待处理分块。返回本次成功嵌入的块数。

        健壮性: 嵌入服务抛异常或返回向量少于文本数 (API 部分失败) 时, **不崩、
        不丢块** —— 未嵌入的块保留在 _pending 待下次重试 (retrieve 会再次触发 index)。
        """
        if not self._pending:
            return 0
        texts = [c.text for c in self._pending]
        try:
            vecs = self.embedder.embed_batch(texts)
        except Exception:
            return 0  # 嵌入失败: 保留全部 pending, 下次重试
        embedded = 0
        for chunk, vec in zip(self._pending, vecs):
            if vec:
                chunk.embedding = vec
                embedded += 1
        # 只移除已嵌入的块; 未嵌入的 (向量缺失) 留待下次重试
        self._pending = [c for c in self._pending if not c.embedding]
        return embedded

    # ---------- 检索 ----------

    def retrieve(self, query: str, top_k: int = 5,
                 dataset: Optional[str] = None) -> List[Dict[str, Any]]:
        self.index()  # 确保检索前完成索引
        try:
            qvec = self.embedder.embed(query)
        except Exception:
            # 嵌入服务不可用时检索返回空, 而不是把异常抛给对话主流程:
            # 知识库是增强能力, 失败应降级为「无相关资料」。
            return []
        if not qvec:
            return []
        hits = self.store.search(qvec, top_k=top_k, dataset=dataset or self.dataset)
        return [{"id": c.id, "text": c.text, "metadata": c.metadata, "score": s}
                for c, s in hits]

    def format_context(self, query: str, top_k: int = 5,
                       dataset: Optional[str] = None) -> str:
        """把检索结果拼成 RAG 上下文块。"""
        hits = self.retrieve(query, top_k=top_k, dataset=dataset)
        if not hits:
            return ""
        parts = []
        for h in hits:
            src = h["metadata"].get("filename", "")
            tag = f" [{src}]" if src else ""
            parts.append(f"[{h['score']:.3f}{tag}] {h['text']}")
        return "\n\n".join(parts)

    def augment(self, query: str, top_k: int = 5,
                dataset: Optional[str] = None) -> str:
        """检索并把上下文注入模板（供 LLM 使用）。"""
        ctx = self.format_context(query, top_k=top_k, dataset=dataset)
        if not ctx:
            return ""
        return (f"以下是检索到的相关资料，请基于这些资料回答：\n{ctx}\n\n问题：{query}")

    # ---------- 持久化 ----------

    def save(self, path: str, fmt: str = "sqlite") -> None:
        self.index()
        if fmt == "sqlite":
            self.store.save_sqlite(path)
        else:
            self.store.save_json(path)

    def load(self, path: str, fmt: str = "sqlite") -> None:
        if fmt == "sqlite":
            self.store.load_sqlite(path)
        else:
            self.store.load_json(path)

    # ---------- 内部 ----------

    def _chunk(self, text: str) -> List[str]:
        """按大小 + 重叠 + 换行/标点边界分块（Coze 风格）。"""
        size, overlap = self.chunk_size, self.chunk_overlap
        if len(text) <= size:
            return [text] if text else []
        pieces: List[str] = []
        start = 0
        n = len(text)
        while start < n:
            end = min(start + size, n)
            # 尽量在换行/句号处断开，避免切词
            if end < n:
                for sep in ("\n", "。", ". ", "；", "; "):
                    idx = text.rfind(sep, start + size // 2, end)
                    if idx > start:
                        end = idx + len(sep)
                        break
            piece = text[start:end].strip()
            if piece:
                pieces.append(piece)
            if end >= n:
                break
            start = end - overlap if overlap < size else end
        return pieces

    @staticmethod
    def _chunk_id(piece: str, dataset: str, meta: Dict[str, Any], i: int) -> str:
        seed = f"{dataset}:{meta.get('filename', '')}:{i}:{piece[:64]}"
        return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]
