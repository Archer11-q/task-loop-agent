"""知识库索引：文档 -> 切块 -> 向量 -> 落盘缓存，查询时按余弦取 top-k

缓存的作用：按token计费。重启会话、每问一句都要重算一遍，
既慢又花钱，所以索引落盘到 data/rag_index.json，用指纹判断要不要重建。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from app.config import (BASE, EMBEDDING_DIM, EMBEDDING_MODEL,
                        RAG_DOCS, RAG_INDEX_FILE, RAG_MIN_SCORE, RAG_TOP_K)
from app.rag.chunker import SUPPORTED_SUFFIXES, chunk_file
from app.rag.embedder import cosine, embed_texts

# 分块策略或索引结构变了就 +1，老缓存自动失效
INDEX_VERSION = 1


def _iter_files(paths: tuple[Path, ...]) -> list[Path]:
    """展开语料路径：目录递归收 txt/md，文件直接收。

    不存在的路径直接跳过，上层走【资料里没有】而不是抛异常。
    """
    files: list[Path] = []
    for path in paths:
        if path.is_file():
            if path.suffix.lower() in SUPPORTED_SUFFIXES:
                files.append(path)
        elif path.is_dir():
            files.extend(
                p for p in sorted(path.rglob("*"))
                if p.is_file() and p.suffix.lower() in SUPPORTED_SUFFIXES
            )

    return files


def _source_name(path: Path) -> str:
    """引用里显示名字：优先相对仓库根的路径（NOTES.md / notes/a.md）；
    指向仓库外时退化成文件名，保证 cite 不为空"""
    try:
        return path.relative_to(BASE).as_posix()
    except ValueError:
        return path.name


@dataclass
class Hit:
    """一条检索结果：原文 + 可回溯的来源标注"""
    source: str
    chunk_index: int
    score: float
    text: str

    @property
    def cite(self) -> str:
        """给模型的引用标签：文件名 + 块号，能据此翻回原文"""
        return f"[来源: {self.source}#{self.chunk_index}]"


def _fingerprint(files: list[Path]) -> str:
    """索引指纹：分块版本 + embedding 模型/维度 + 每个文件的名字/大小/mtime。

    任何一项变了，缓存里的向量就不能再用，必须重算
    """
    # 拼接指纹，转字节序，生成唯一哈希
    h = hashlib.sha1(f"{INDEX_VERSION}|{EMBEDDING_MODEL}|{EMBEDDING_DIM}".encode())
    # 遍历源文件，顺序一致确保哈希结果一致
    for f in sorted(files):
        stat = f.stat()  # 获取文件元数据
        # 追加 文件名 | 文件大小 | 文件最后修改时间 进哈希
        h.update(f"{_source_name(f)}|{stat.st_size}|{stat.st_mtime_ns}".encode())

    return h.hexdigest()


class RagIndex:
    """进程内复用的索引对象：第一次用到时创建，之后只读内存。"""

    def __init__(
            self,
            docs: tuple[Path, ...] = RAG_DOCS,
            index_file: str | Path = RAG_INDEX_FILE,
    ) -> None:
        self.docs = tuple(Path(p) for p in docs)
        self.index_file = Path(index_file)
        self.records: list[dict] = []  # 每块一条：元数据 + 单位向量
        self._loaded = False

    # 建索引
    def build(self) -> int:
        """重建索引并落盘，返回块数；指纹没变就直接读缓存。"""

        # 递归拿到支持格式的文档Path列表，计算这批文档 + 配置的指纹
        files = _iter_files(self.docs)
        fingerprint = _fingerprint(files)

        # 读取本地缓存
        cached = self._read_cache()

        # 缓存存在且指纹一致，直接加载索引记录，并标记已加载，返回块数量，跳过切分 + embedding
        if cached and cached.get("fingerprint") == fingerprint:
            self.records = cached["records"]
            self._loaded = True
            return len(self.records)

        # 缓存未命中：遍历每个文件，切块 -> 归一化
        chunks = []
        for path in files:
            # source 用相对路径：子目录里的同名文件也能区分
            source = _source_name(path)
            for chunk in chunk_file(path):
                chunk.source = source
                chunks.append(chunk)

        vectors = embed_texts([c.text for c in chunks]) if chunks else []
        self.records = [
            {
                "source": c.source,  # 来源
                "index": c.index,  # 块序号
                "text": c.text,  # 原文
                "vector": v,  # 向量
            }
            for c, v in zip(chunks, vectors)
        ]

        # record + 指纹 写入缓存
        self._write_cache(fingerprint)
        self._loaded = True

        return len(self.records)

    def _read_cache(self) -> dict | None:
        """缓存缺失、损坏、版本不对都当【没有缓存】：重建比报错有用。"""
        try:
            # 读取索引文件，读取文件全部内容，转为列表
            data = json.loads(self.index_file.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return None
        if data.get("version") != INDEX_VERSION:
            return None
        return data

    def _write_cache(self, fingerprint: str) -> None:
        """写缓存：将 缓存记录 + 指纹 存入缓存"""
        self.index_file.parent.mkdir(parents=True, exist_ok=True)
        self.index_file.write_text(
            json.dumps(
                {
                    "version": INDEX_VERSION,
                    "fingerprint": fingerprint,
                    "records": self.records,
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

    # ---------- 检索 ----------
    def ensure(self) -> None:
        """懒加载：工具被调到的那一刻才付建索引的成本"""
        if not self._loaded:
            self.build()

    def search(self, query: str, top_k: int | None = None) -> list[Hit]:
        """返回相似度降序的 top-k；低于 RAG_MIN_SCORE 的一律丢弃

        阈值的作用：给弱相关片段时，避免模型编；一条不给时，才说资料里没有
        """
        self.ensure()
        if not self.records:
            return []

        limit = top_k or RAG_TOP_K
        query_vector = embed_texts([query])[0]
        hits = [
            Hit(
                source=r["source"],
                chunk_index=r["index"],
                score=cosine(r["vector"], query_vector),
                text=r["text"],
            )
            for r in self.records
        ]
        hits = [h for h in hits if h.score >= RAG_MIN_SCORE]
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:limit]


_index: RagIndex | None = None


def get_index() -> RagIndex:
    """工具层只从这里拿索引：全进程一份，跨轮复用"""
    global _index
    if _index is None:
        _index = RagIndex()
    return _index
