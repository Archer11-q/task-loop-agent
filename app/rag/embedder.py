"""向量化与相似度：把「归一化 + 余弦」从检索代码里拆出来

暂时不用 numpy：个人知识库百来块 × 1024 维，纯 Python 点积毫秒级，
多一个依赖不如少一个；上万块再换 numpy / FAISS 也不迟。
"""

from __future__ import annotations

import math
from functools import lru_cache

from app.llm import embed


def normalize(vector: list[float]) -> list[float]:
    """归一化：单个文本转单位向量之后，余弦相似度就等于点积、检索时省两次模长计算"""
    norm = math.sqrt(sum(v * v for v in vector))
    if norm == 0:  # 全零向量，原样返回，避免除零
        return list(vector)
    return [v / norm for v in vector]


def embed_texts(texts: list[str]) -> list[list[float]]:
    """文本 -> 单位向量

    索引与查询必须走同一个 函数 / 模型 / 维度，
    否则两组向量不在同一个空间里，相似度排序没有意义。
    单条查询走进程内缓存：同一句话在一轮会话里会被重复检索，没必要每次重新编码。
    """
    if len(texts) == 1:
        return [list(_embed_one(texts[0]))]
    return [normalize(v) for v in embed(texts)]


@lru_cache(maxsize=256)
def _embed_one(text: str) -> tuple[float, ...]:
    """单条文本编码缓存：key=原文，容量 256 条"""
    return tuple(normalize(embed([text])[0]))


def cosine(a: list[float], b: list[float]) -> float:
    """a,b都已归一化，所以点积就是余弦相似度"""
    return sum(x * y for x, y in zip(a, b))
