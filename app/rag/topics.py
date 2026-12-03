"""语料主题词：判断一个问题是不是在问笔记里讲过的东西

不调模型、不建索引：只读笔记的标题行与文件名，切成 2 字以上的词。
换一份语料，主题词跟着语料变——比把某几道测试题里的词硬编码进代码更耐迁移。
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from app.config import RAG_DOCS
from app.rag.bm25 import tokenize
from app.rag.chunker import SUPPORTED_SUFFIXES, load_document

# 标题里的通用词：几乎每篇都有，拿它当触发条件等于"每句话都触发"
GENERIC = frozenset({
    "检索", "查询", "文档", "笔记", "实现", "项目", "测试", "方法", "数据", "模型",
    "什么", "怎么", "为什", "如何", "一个", "可以", "需要", "问题", "使用", "教程",
    "混合", "改写", "评测",
})


def _note_files() -> list[Path]:
    files: list[Path] = []
    for path in RAG_DOCS:
        if path.is_file() and path.suffix.lower() in SUPPORTED_SUFFIXES:
            files.append(path)
        elif path.is_dir():
            files.extend(
                p for p in sorted(path.rglob("*"))
                if p.is_file() and p.suffix.lower() in SUPPORTED_SUFFIXES
            )
    return files


@lru_cache(maxsize=1)
def note_topics() -> frozenset[str]:
    """语料里出现过的主题词（标题 + 文件名），已去掉通用词"""
    topics: set[str] = set()
    for path in _note_files():
        text = load_document(path)
        for line in text.splitlines():
            if line.startswith("#"):
                topics.update(tokenize(line.lstrip("# ")))
        topics.update(tokenize(path.stem))
    return frozenset(t for t in topics if len(t) >= 2 and t not in GENERIC)


def mentions_note_topic(text: str) -> bool:
    """这段文本里有没有出现笔记讲过的主题词"""
    if not text:
        return False
    lowered = text.lower()
    return any(term in lowered for term in note_topics())
