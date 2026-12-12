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

    批量语义: ``embed_batch`` 按 ``batch_size`` 分片请求并拼接结果。
    OpenAI 兼容端点对单次请求的 input 数量有上限 (如 2048 条), 旧实现把
    整批文档一次性塞进一个请求, 知识库稍大就整批失败; 现在分片后单次失败
    只影响该片 (由调用方决定重试), 且响应条数不匹配会显式报错, 而不是
    静默返回少于输入数量的向量。
    """

    def __init__(self, base_url: Optional[str] = None, api_key: Optional[str] = None,
                 model: str = "text-embedding-3-small", timeout: float = 60.0,
                 batch_size: int = 64) -> None:
        import os
        self.base_url = (base_url or os.environ.get("TUAN_EMBEDDING_BASE", "")).rstrip("/")
        self.api_key = api_key or os.environ.get("TUAN_EMBEDDING_KEY", "")
        self.model = model
        self.timeout = timeout
        if isinstance(batch_size, bool) or not isinstance(batch_size, int) or batch_size < 1:
            raise ValueError(f"batch_size 必须是 >= 1 的整数, 收到: {batch_size!r}")
        self.batch_size = batch_size
        if not self.base_url:
            raise ValueError("ApiEmbedding 需要 base_url（或 TUAN_EMBEDDING_BASE）")
        self._dim: Optional[int] = None

    def embed(self, text: str) -> List[float]:
        return self.embed_batch([text])[0]

    def embed_batch(self, texts: Sequence[str]) -> List[List[float]]:
        items = list(texts)
        if not items:
            return []
        out: List[List[float]] = []
        for start in range(0, len(items), self.batch_size):
            out.extend(self._request(items[start:start + self.batch_size]))
        return out

    def _request(self, texts: Sequence[str]) -> List[List[float]]:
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
        rows = data.get("data") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            raise ValueError(f"嵌入端点响应缺少 data 数组: {str(data)[:200]}")
        # OpenAI 协议带 index; 按 index 排序保证与输入顺序一致 (缺 index 时保持原序)。
        if rows and all(isinstance(r, dict) and isinstance(r.get("index"), int) for r in rows):
            rows = sorted(rows, key=lambda r: r["index"])
        vecs: List[List[float]] = []
        for item in rows:
            if not isinstance(item, dict):
                raise ValueError(f"嵌入端点返回了非对象条目: {str(item)[:120]}")
            vec = item.get("embedding", [])
            if not isinstance(vec, list) or not vec:
                raise ValueError("嵌入端点返回了空向量 (embedding 缺失)")
            vecs.append([float(x) for x in vec])
        if len(vecs) != len(texts):
            raise ValueError(
                f"嵌入端点返回 {len(vecs)} 条向量, 但请求了 {len(texts)} 条文本")
        if self._dim is None and vecs:
            self._dim = len(vecs[0])
        return vecs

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
