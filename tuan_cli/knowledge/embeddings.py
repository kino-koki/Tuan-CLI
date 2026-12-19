"""嵌入向量提供方（Python 重写）。

能力参考: H:\\Coze\\versions\\1.1.46\\resources\\app.asar -> renderer 中
Coze 知识库 (knowledge) 的文档嵌入/向量检索模型；字符串 "knowledge"、
"top_k"、"datasets" 可在压缩 bundle 中检索到。本模块提供：
  - EmbeddingProvider 接口；
  - HashEmbedding —— 确定性哈希嵌入（零依赖回退，保证可运行）；
  - ApiEmbedding —— 通过任意 OpenAI 兼容 /embeddings 端点（真实 HTTP）；
  - CosineSimilarity 向量相似度。
"""
from __future__ import annotations

import hashlib
import json
import math
import urllib.request
from typing import Any, Dict, List, Optional, Sequence


class EmbeddingProvider:
    """嵌入向量接口。"""

    def embed(self, text: str) -> List[float]:
        raise NotImplementedError

    def embed_batch(self, texts: Sequence[str]) -> List[List[float]]:
        return [self.embed(t) for t in texts]

    @property
    def dim(self) -> int:
        raise NotImplementedError


class HashEmbedding(EmbeddingProvider):
    """确定性哈希嵌入（无外部依赖回退）。

    用多个独立哈希桶把文本映射到 dim 维向量，词袋聚合。适合离线自检 /
    无需真实嵌入服务的场景；语义相似度弱于真实模型，但可用于功能验证。
    """

    def __init__(self, dim: int = 128) -> None:
        self._dim = dim

    @property
    def dim(self) -> int:
        return self._dim

    def embed(self, text: str) -> List[float]:
        vec = [0.0] * self._dim
        for tok in _tokenize(text):
            for i in range(2):  # 两个独立哈希改善分布
                h = int(hashlib.sha256(f"{i}:{tok}".encode("utf-8")).hexdigest(), 16)
                idx = h % self._dim
                sign = 1.0 if (h >> 8) & 1 else -1.0
                vec[idx] += sign
        # L2 归一化
        norm = math.sqrt(sum(v * v for v in vec))
        if norm > 0:
            vec = [v / norm for v in vec]
        return vec


class ApiEmbedding(EmbeddingProvider):
    """OpenAI 兼容 /embeddings 端点嵌入（真实 HTTP）。

    base_url 例如 https://api.deepseek.com；默认使用环境变量
    TUAN_EMBEDDING_BASE / TUAN_EMBEDDING_KEY。
    """

    def __init__(self, base_url: Optional[str] = None, api_key: Optional[str] = None,
                 model: str = "text-embedding-3-small", timeout: float = 60.0) -> None:
        import os
        self.base_url = (base_url or os.environ.get("TUAN_EMBEDDING_BASE", "")).rstrip("/")
        self.api_key = api_key or os.environ.get("TUAN_EMBEDDING_KEY", "")
        self.model = model
        self.timeout = timeout
        if not self.base_url:
            raise ValueError("ApiEmbedding 需要 base_url（或 TUAN_EMBEDDING_BASE）")
        self._dim: Optional[int] = None

    def embed(self, text: str) -> List[float]:
        return self.embed_batch([text])[0]

    def embed_batch(self, texts: Sequence[str]) -> List[List[float]]:
        payload = json.dumps({"model": self.model, "input": list(texts)}).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/embeddings",
            data=payload,
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {self.api_key}"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        out = []
        for item in data.get("data", []):
            vec = item.get("embedding", [])
            out.append(vec)
            if self._dim is None:
                self._dim = len(vec)
        return out

    @property
    def dim(self) -> int:
        if self._dim is None:
            self._dim = len(self.embed("_probe_"))
        return self._dim


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    """余弦相似度（0..1 语义）。"""
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def _tokenize(text: str) -> List[str]:
    """中英混合分词（字符 + 英文词元），供哈希嵌入使用。"""
    toks: List[str] = []
    cur: List[str] = []
    for ch in text.lower():
        if ch.isalnum():
            cur.append(ch)
        else:
            if cur:
                toks.append("".join(cur))
                cur = []
    if cur:
        toks.append("".join(cur))
    # 中文按字拆散以增强区分度
    chars = [c for c in text if "\u4e00" <= c <= "\u9fff"]
    return toks + chars
