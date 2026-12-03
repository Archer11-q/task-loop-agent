"""RAG 层：embedding 换成词频替身，不联网也能验证检索、引用格式与【没检索到】"""

import json
import pytest

from app.rag import index as index_module
from app.rag.embedder import normalize
from app.rag.index import RagIndex
from app.tools import rag_tool

# 替身词表：向量各份量=该词在文本中出现的次数
VOCAB = ["embedding", "批量", "牛肉面", "检索"]


def fake_embed(texts):
    """替掉 embed_texts：词频向量，不调接口、结果确定"""
    return [normalize([float(t.count(word)) for word in VOCAB]) for t in texts]


@pytest.fixture
def docs(tmp_path, monkeypatch):
    """仓库根 NOTES.md单文件 + notes/ 目录各一份笔记"""
    (tmp_path / "NOTES.md").write_text(
        "# 学习笔记\n"
        "DAY13 的坑：百炼 embedding 要按 10 条批量请求，超了整批失败。\n"
        "DAY15：检索不到时要如实说资料里没有",
        encoding="utf-8",
    )
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "food.md").write_text("牛肉面：牛腱子炖两小时。", encoding="utf-8")

    monkeypatch.setattr(index_module, "BASE", tmp_path)  # 让 cite 显示相对仓库的根路径
    monkeypatch.setattr(index_module, "embed_texts", fake_embed)

    return RagIndex(
        docs=(tmp_path / "NOTES.md", notes),
        index_file=tmp_path / "index.json",
    )


def test_search_hits_and_cite(docs):
    hits = docs.search("embedding 要怎么批量请求", top_k=2)

    assert hits
    assert "批量" in hits[0].text
    assert hits[0].cite.startswith("[来源: NOTES.md#")


def test_file_and_dir_both_indexed(docs):
    """NOTES.md 是单文件、notes/ 是目录，两条语料路劲都要进索引"""
    hits = docs.search("牛肉面怎么做？", top_k=1)

    assert hits[0].source == "notes/food.md"


def test_search_returns_empty_when_nothing_similar(docs):
    """低于阈值一律丢掉，留给工具层去说【资料里没有】"""
    assert docs.search("量子力学的薛定谔方程") == []


def test_tool_reports_not_found(docs, monkeypatch):
    monkeypatch.setattr(rag_tool, "get_index", lambda: docs)
    monkeypatch.setattr(rag_tool, "RAG_QUERY_REWRITE", False)

    payload = json.loads(rag_tool.search_notes("量子力学的薛定谔方程"))
    assert payload["found"] is False
    assert "资料里没有" in payload["hint"]


def test_tool_payload_carries_cite(docs, monkeypatch):
    monkeypatch.setattr(rag_tool, "get_index", lambda: docs)
    monkeypatch.setattr(rag_tool, "RAG_QUERY_REWRITE", False)

    payload = json.loads(rag_tool.search_notes("embedding 批量请求", top_k=1))

    assert payload["found"] is True
    assert payload["hits"][0]["cite"].startswith("[来源: NOTES.md#")


def test_tool_rewrites_query_when_enabled(docs, monkeypatch):
    """改写开着时，工具把改写结果一起带回来"""
    monkeypatch.setattr(rag_tool, "get_index", lambda: docs)
    monkeypatch.setattr(rag_tool, "RAG_QUERY_REWRITE", True)
    monkeypatch.setattr(rag_tool, "rewrite_queries", lambda question: ["embedding 批量请求"])

    payload = json.loads(rag_tool.search_notes("上次那个 embedding 的坑"))

    assert payload["rewritten"] == ["embedding 批量请求"]
    assert payload["found"] is True


def test_cache_skips_reembedding(docs, monkeypatch):
    """文件没变时第二次 build 必须走缓存；重算 embedding 是按 token 计费的"""
    total = docs.build()
    assert total > 0

    def boom(texts):
        raise AssertionError("文件没变却重新算了一遍 embedding")

    monkeypatch.setattr(index_module, "embed_texts", boom)

    again = RagIndex(docs=docs.docs, index_file=docs.index_file)

    assert again.build() == total


def test_missing_corpus_is_not_error(tmp_path, monkeypatch):
    """NOTES.md 还没写，nodes/ 还没创建：0块、检索为空，不抛异常"""
    monkeypatch.setattr(index_module, "embed_texts", fake_embed)
    index = RagIndex(
        docs=(tmp_path / "NOTES.md", tmp_path / "notes"),
        index_file=tmp_path / "i.json"
    )

    assert index.build() == 0
    assert index.search("embedding") == []
