"""向量存储（Python 重写）。

能力参考: Coze 知识库的向量索引层（renderer bundle 中 "knowledge"/"top_k"
相关）。纯 Python 余弦检索 + 可选 numpy 加速；支持持久化到 JSON/SQLite。
"""
from __future__ import annotations

import json
import math
import os
import sqlite3
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .embeddings import cosine


@dataclass
class Chunk:
    """知识库分块。"""
    id: str
    text: str
    metadata: Dict[str, Any] = field(default_factory=dict)
    embedding: Optional[List[float]] = None


class VectorStore:
    """内存 + 可选持久化的向量检索。"""

    def __init__(self) -> None:
        self.chunks: List[Chunk] = []

    def add(self, chunk: Chunk) -> None:
        # 按 id 去重: 同一文档重复入库 (chunk_id 确定性) 或同一块更新时替换旧块,
        # 避免重复块污染检索结果 (同一内容被 top_k 重复返回)。
        for i, existing in enumerate(self.chunks):
            if existing.id == chunk.id:
                self.chunks[i] = chunk
                return
        self.chunks.append(chunk)

    def remove_dataset(self, dataset: str) -> int:
        """删除某 dataset 的全部块, 返回删除数 (供重建索引时清旧)。"""
        before = len(self.chunks)
        self.chunks = [c for c in self.chunks
                       if c.metadata.get("dataset") != dataset]
        return before - len(self.chunks)

    def search(self, query_vec: List[float], top_k: int = 5,
               dataset: Optional[str] = None) -> List[Tuple[Chunk, float]]:
        scored = []
        for c in self.chunks:
            if dataset and c.metadata.get("dataset") != dataset:
                continue
            if not c.embedding:
                continue
            scored.append((c, cosine(query_vec, c.embedding)))
        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[:top_k]

    def save_json(self, path: str) -> None:
        data = [{"id": c.id, "text": c.text, "metadata": c.metadata,
                 "embedding": c.embedding} for c in self.chunks]
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, path)

    def load_json(self, path: str) -> None:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.chunks = [Chunk(id=d["id"], text=d["text"], metadata=d.get("metadata", {}),
                             embedding=d.get("embedding")) for d in data]

    def save_sqlite(self, path: str) -> None:
        con = sqlite3.connect(path)
        con.execute("CREATE TABLE IF NOT EXISTS chunks(id TEXT PRIMARY KEY, "
                    "text TEXT, metadata TEXT, embedding TEXT)")
        # 全量替换 (与 save_json 一致): 先清表, 避免删除块后保存残留陈旧块。
        con.execute("DELETE FROM chunks")
        for c in self.chunks:
            con.execute("INSERT OR REPLACE INTO chunks VALUES (?,?,?,?)",
                        (c.id, c.text, json.dumps(c.metadata, ensure_ascii=False),
                         json.dumps(c.embedding)))
        con.commit()
        con.close()

    def load_sqlite(self, path: str) -> None:
        # 替换语义 (与 load_json 一致): 先清空, 避免重复 load 累积重复块。
        self.chunks = []
        con = sqlite3.connect(path)
        for rid, text, meta, emb in con.execute("SELECT id,text,metadata,embedding FROM chunks"):
            self.chunks.append(Chunk(id=rid, text=text,
                                     metadata=json.loads(meta or "{}"),
                                     embedding=json.loads(emb) if emb else None))
        con.close()
