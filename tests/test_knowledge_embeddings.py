"""知识库嵌入层回归: 分片批量、响应校验、KB 检索与失败重试。

旧实现把整批文本一次性发给 /embeddings, 超过端点 input 上限即整批失败;
且响应条数少于请求时静默返回短列表。本文件锁定分片与显式校验行为,
并覆盖 KnowledgeBase 的「嵌入失败不丢块」契约。
"""
from __future__ import annotations

import json

import pytest

from tuan_cli.knowledge.embeddings import (
    ApiEmbedding,
    HashEmbedding,
    cosine,
)
from tuan_cli.knowledge.kb import KnowledgeBase


class _Resp:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    def read(self) -> bytes:
        return self._payload

    def __enter__(self) -> "_Resp":
        return self

    def __exit__(self, *exc) -> bool:
        return False


def _fake_urlopen(calls: list[list[str]], *, reverse_index: bool = False,
                  drop: int = 0):
    def _open(req, timeout=None):
        body = json.loads(req.data.decode("utf-8"))
        items = body["input"]
        calls.append(list(items))
        rows = [{"index": i, "embedding": [float(len(t)), 1.0]}
                for i, t in enumerate(items)]
        if reverse_index:
            rows.reverse()
        if drop:
            rows = rows[:-drop]
        return _Resp(json.dumps({"data": rows}).encode("utf-8"))
    return _open


class TestApiEmbedding:
    def test_empty_batch_makes_no_request(self, monkeypatch):
        calls: list[list[str]] = []
        monkeypatch.setattr(
            "tuan_cli.knowledge.embeddings.urllib.request.urlopen",
            _fake_urlopen(calls))
        emb = ApiEmbedding(base_url="https://example.test/v1", api_key="k")
        assert emb.embed_batch([]) == []
        assert calls == []

    def test_batches_are_chunked(self, monkeypatch):
        calls: list[list[str]] = []
        monkeypatch.setattr(
            "tuan_cli.knowledge.embeddings.urllib.request.urlopen",
            _fake_urlopen(calls))
        emb = ApiEmbedding(base_url="https://example.test/v1", api_key="k",
                           batch_size=2)
        texts = ["a", "bb", "ccc", "dddd", "eeeee"]
        vecs = emb.embed_batch(texts)
        assert len(vecs) == 5
        assert [len(c) for c in calls] == [2, 2, 1]
        assert emb.dim == 2

    def test_response_order_follows_index(self, monkeypatch):
        calls: list[list[str]] = []
        monkeypatch.setattr(
            "tuan_cli.knowledge.embeddings.urllib.request.urlopen",
            _fake_urlopen(calls, reverse_index=True))
        emb = ApiEmbedding(base_url="https://example.test/v1", api_key="k")
        vecs = emb.embed_batch(["a", "bb"])
        # 服务端倒序返回 index=1,0; 客户端必须按 index 还原输入顺序
        assert vecs[0][0] == 1.0   # len("a")
        assert vecs[1][0] == 2.0   # len("bb")

    def test_short_response_raises(self, monkeypatch):
        calls: list[list[str]] = []
        monkeypatch.setattr(
            "tuan_cli.knowledge.embeddings.urllib.request.urlopen",
            _fake_urlopen(calls, drop=1))
        emb = ApiEmbedding(base_url="https://example.test/v1", api_key="k")
        with pytest.raises(ValueError) as ei:
            emb.embed_batch(["a", "b"])
        assert "返回 1 条向量" in str(ei.value)

    def test_invalid_batch_size_rejected(self):
        with pytest.raises(ValueError):
            ApiEmbedding(base_url="https://example.test/v1", batch_size=0)

    def test_missing_data_raises(self, monkeypatch):
        def _open(req, timeout=None):
            return _Resp(json.dumps({"error": "boom"}).encode("utf-8"))

        monkeypatch.setattr(
            "tuan_cli.knowledge.embeddings.urllib.request.urlopen", _open)
        emb = ApiEmbedding(base_url="https://example.test/v1", api_key="k")
        with pytest.raises(ValueError):
            emb.embed_batch(["a"])


class TestHashEmbedding:
    def test_deterministic_and_normalized(self):
        emb = HashEmbedding(dim=32)
        v1 = emb.embed("青小团 knowledge base")
        v2 = emb.embed("青小团 knowledge base")
        assert v1 == v2
        norm = sum(x * x for x in v1) ** 0.5
        assert abs(norm - 1.0) < 1e-9
        assert emb.dim == 32

    def test_similar_text_scores_higher(self):
        emb = HashEmbedding(dim=256)
        base = emb.embed("python unit test coverage")
        near = emb.embed("python unit test coverage report")
        far = emb.embed("completely unrelated chinese 天气")
        assert cosine(base, near) > cosine(base, far)


class _FailingEmbedder(HashEmbedding):
    def embed_batch(self, texts):
        raise RuntimeError("endpoint down")

    def embed(self, text):
        raise RuntimeError("endpoint down")


class TestKnowledgeBase:
    def test_add_and_retrieve(self):
        kb = KnowledgeBase(embedder=HashEmbedding(dim=256), chunk_size=40,
                           chunk_overlap=5)
        kb.add_text("python 单元测试覆盖率的提升方法。写更多测试。", dataset="d1")
        kb.add_text("完全无关的内容：今天的天气很好。", dataset="d1")
        hits = kb.retrieve("python 单元测试覆盖率", top_k=2, dataset="d1")
        assert hits
        assert "python" in hits[0]["text"] or "单元测试" in hits[0]["text"]

    def test_index_failure_keeps_pending(self):
        kb = KnowledgeBase(embedder=_FailingEmbedder())
        kb.add_text("保留待嵌入的块", index_now=False)
        assert kb.index() == 0
        # 失败后块仍在 pending, 下次可重试
        assert len(kb._pending) == 1
        hits = kb.retrieve("保留", top_k=1)  # embed 也失败 -> 空结果但不抛
        assert hits == []

    def test_format_context_includes_source(self):
        kb = KnowledgeBase(embedder=HashEmbedding(dim=128), chunk_size=80)
        kb.add_document("notes.md", "alpha beta gamma delta epsilon", dataset="d")
        ctx = kb.format_context("alpha", top_k=1, dataset="d")
        assert "notes.md" in ctx
