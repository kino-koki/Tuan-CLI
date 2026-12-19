"""Coze 式知识库 / RAG（Python 重写）。

能力参考: H:\\Coze\\versions\\1.1.46\\resources\\app.asar (Coze web 应用
knowledge 模型)。将 Coze 知识库（文档分块、嵌入、向量检索、RAG 增强）能力
以 Python 真实实现融入 tuan。

用法::

    from tuan_cli.knowledge import KnowledgeBase, ApiEmbedding, HashEmbedding

    kb = KnowledgeBase(embedder=HashEmbedding())
    kb.add_document("readme.md", "tuan 是一个……", index_now=True)
    hits = kb.retrieve("工作流是什么", top_k=3)
    print(kb.format_context("工作流是什么"))
"""
from .embeddings import EmbeddingProvider, HashEmbedding, ApiEmbedding, cosine
from .store import VectorStore, Chunk
from .kb import KnowledgeBase

__all__ = [
    "EmbeddingProvider", "HashEmbedding", "ApiEmbedding", "cosine",
    "VectorStore", "Chunk", "KnowledgeBase",
]
