"""文档解析与分块演示：打印每个块的位置、长度和开头预览

跑法：
    python -m scripts.demo_chunking docs/design.md
"""

import os
import sys
from pathlib import Path

from app.rag.chunker import CHUNK_SIZE,CHUNK_OVERLAP,chunk_file,load_document

def main()->None:
    if len(sys.argv)<2:
        print("用法：python -m scripts.demo_chunking <file.txt|file.md>")
        return

    path=Path(sys.argv[1])
    text=load_document(path)
    chunks=chunk_file(path)

    print(f"文件：{path} ({len(text)} 字符，size={CHUNK_SIZE},overlap={CHUNK_OVERLAP})")
    print(f"块数：{len(chunks)}\n")

    for chunk in chunks:
        preview=chunk.text.replace("\n"," ")
        print(f"[{chunk.index:02d}] {chunk.start:>5}-{chunk.end:<5} {chunk.char_count:>3}字 | {preview}...")

    covered=sum(c.char_count for c in chunks)
    print(f"\n合计覆盖 {covered} 字符 / 原文 {len(text)} 字符（差值来自块间重叠）")

if __name__ == "__main__":
    main()