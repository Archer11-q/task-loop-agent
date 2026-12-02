"""BM25 与混合检索的单测：不联网，向量用替身，词法用真实实现"""

import pytest

from app.rag import index as index_module
from app.rag.bm25 import BM25, tokenize
from app.rag.embedder import normalize
from app.rag.index import RagIndex


def test_tokenize_mixed_text():
    """中文切 bigram，英文数字校写按词"""
    tokens = tokenize("BM25 的 k1 参数")

    assert "bm25" in tokens
    assert "k1" in tokens
    assert "参数" in tokens


def test_bm25_ranks_relevant_doc_first():
    index = BM25()
    index.fit([
        "BM25 的 k1 控制词频饱和",
        "上下文裁剪按对话轮分组",
        "向量库适合十亿级检索",
    ])

    scores = index.scores("BM25 参数")  # 获得每个 query 的BM25分数

    assert scores[0] > scores[1]  # 降序返回，命中BM25排名靠前
    assert scores[2] == 0.0  # 一个词都没有命中


def test_bm25_ignores_unrelated_query():
    index = BM25()
    index.fit(["BM25 的 k1 控制词频饱和", "上下文裁剪按对话轮分组"])

    assert index.scores("量子力学的薛定谔方程") == [0.0, 0.0]


@pytest.fixture
def fake_index(tmp_path, monkeypatch):
    """绕过切块与接口，直接摆好两条记录 + 固定向量：A 词法强，B 语义强"""
    vectors = {
        "BM25 的 k1 控制词频饱和": [0.8, 0.6],
        "上下文裁剪按对话轮": [1.0, 0.0],
        "BM25": [1.0, 0.0],
    }

    def fake_embed(texts):
        return [normalize(vectors.get(t, [0.0, 0.0])) for t in texts]

    monkeypatch.setattr(index_module, "embed_texts", fake_embed)
    index = RagIndex(docs=(), index_file=tmp_path / "i.json")
    index.records = [
        {"source": "a.md", "index": 0, "text": "BM25 的 k1 控制词频饱和",
         "vector": normalize([0.8, 0.6])},
        {"source": "b.md", "index": 0, "text": "上下文裁剪按对话轮",
         "vector": normalize([1.0, 0.0])},
    ]
    index._loaded = True  # 白盒，跳过建索引，直接测检索
    return index


def test_hybrid_promotes_exact_term_match(fake_index):
    """纯向量把 b.md 排第一；BM25 命中 a.md 后 RRF 让 a.md 反超"""
    vector_hits = fake_index.search("BM25", top_k=2, mode="vector")
    hybrid_hits = fake_index.search("BM25", top_k=2, mode="hybrid")

    assert vector_hits[0].source == "b.md"
    assert hybrid_hits[0].source == "a.md"


def test_hybrid_keeps_threshold_gate(tmp_path, monkeypatch):
    """混合检索也不能绕过余弦阈值：无关语料照样返回空"""
    monkeypatch.setattr(index_module, "embed_texts", lambda texts: [[1.0, 0.0]] * len(texts))
    index = RagIndex(docs=(), index_file=tmp_path / "i.json")
    index.records = [
        {"source": "a.md", "index": 0, "text": "BM25 的 k1 控制词频饱和",
         "vector": [0.0, 1.0]},
    ]
    index._loaded = True

    assert index.search("BM25", top_k=3, mode="hybrid") == []
