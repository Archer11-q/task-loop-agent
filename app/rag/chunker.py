"""文档解析与分块：txt/md 读入，固定长度 + 重叠窗口，切点回退到段落边界"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

SUPPORTED_SUFFIXES = {".txt", ".md", ".markdown"}
CHUNK_SIZE = 500  # 单块文本上限
CHUNK_OVERLAP = 100  # 重叠文本大小
BOUNDARY_CHARS = "\n。！？；，："


@dataclass
class Chunk:
    """一个可溯源的块：来源文件 + 块序号 + 在原文中的位置"""
    source: str
    index: int
    start: int
    end: int
    text: str

    @property
    def char_count(self) -> int:
        return self.end - self.start


def load_document(path: str | Path) -> str:
    """读入 txt/md，统一换行符、去掉 BOM。"""
    path = Path(path)
    if path.suffix.lower() not in SUPPORTED_SUFFIXES:
        raise ValueError(f"不支持的文件类型：{path.suffix}("
                         f"只收{sorted(SUPPORTED_SUFFIXES)})")
    text = path.read_text(encoding="utf-8")
    return text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")


def _cur_point(text: str, start: int, size: int) -> int:
    """窗口【start,start+size】内，把切点回退到最近的段落/句子边界。

    只在窗口后40%里找边界：太靠前的边界会让块过短，反而切碎
    """
    end = min(start + size, len(text))
    if end == len(text):
        return end

    lower = start + int(size * 0.6)  # 至少保留60%文本，去剩余40%找分隔符
    window = text[lower:end]
    for seq in ("\n\n", "\n", "。", "，", "！", "？", "；"):
        idx = window.rfind(seq)
        if idx != -1:
            return lower + idx + len(seq)
    return end


def _next_boundary(text: str, start: int, limit: int) -> int:
    """把重叠起点往前挪到最近的换行/句读之后，避免块从词中间开始。

    limit 取 overlap 的长度：重叠区里找不到边界就放弃对齐，仍从原起点开始。
    """
    for i in range(start, min(start + limit, len(text))):
        if text[i] in BOUNDARY_CHARS:
            return i + 1
    return start


def split_chunks(
        text: str, *,
        size: int = CHUNK_SIZE,
        overlap: int = CHUNK_OVERLAP,
        source: str = "", ) -> list[Chunk]:
    """按 size 字符切块，块间重叠 overlap 字符，切点尽量落在段落边界。"""
    if size <= 0:
        raise ValueError("size 必须大于 0 ")
    if not 0 <= overlap < size:
        raise ValueError("overlap 必须满足 0 <= overlap < size")

    chunks: list[Chunk] = []
    start = 0
    index = 0

    while start < len(text):
        end = _cur_point(text, start, size)
        raw = text[start:end]
        # 计算开头末尾的空白字符数量
        head = len(raw) - len(raw.lstrip())
        tail = len(raw) - len(raw.rstrip())

        if raw.strip():
            chunks.append(
                Chunk(
                    source=source,
                    index=index,
                    start=start + head,
                    end=end - tail,
                    text=raw.strip(),
                )
            )
            index += 1

        if end >= len(text):
            break
        candidate = max(end - overlap, start + 1)  # 避免 size 和 overlap 设置不合理，导致卡死循环
        ntx = _next_boundary(text, candidate, limit=overlap)
        start = ntx if ntx < end else candidate

    return chunks


def chunk_file(
        path: str | Path, *,
        size: int = CHUNK_SIZE,
        overlap: int = CHUNK_OVERLAP) -> list[Chunk]:
    """读文件并切块，source 取文件名"""
    path = Path(path)
    return split_chunks(load_document(path), size=size, overlap=overlap, source=path.name)
