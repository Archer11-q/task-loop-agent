"""RAG 检索演示：不经过 agent，直接看 top-k 命中与引用标签

知识库 = 仓库根 NOTES.md + notes/（见 app/config.py 的 RAG_DOCS）
用法：
    python -m scripts.demo_rag 我记过哪些 embedding 的坑
"""

import sys

from app.config import RAG_DOCS, RAG_MIN_SCORE, RAG_TOP_K
from app.rag.index import get_index


def main() -> None:
    if len(sys.argv) < 2:
        print("用法：python -m scripts.demo_rag <检索语句>")
        print("知识库：")
        for path in RAG_DOCS:
            print(f"  {path}")
        return

    query = " ".join(sys.argv[1:]).strip()
    index = get_index()
    total = index.build()  # 文件没变时走缓存，不会重复调用 embedding

    print("知识库：")
    for path in RAG_DOCS:
        print(f"  {path}")
    print(f"块数：{total}  top_k={RAG_TOP_K}   阈值={RAG_MIN_SCORE}")
    if total == 0:
        print("知识库为空：先写 NOTES.md（或往 notes/ 放 *.md），再跑一次")
        return

    hits = index.search(query)
    print(f"问题：{query}\n")
    if not hits:
        print("资料里没有（所有片段都低于相似度阈值）")
        return

    for rank, hit in enumerate(hits, 1):
        preview = hit.text[:90].replace("\n", " ")
        print(f"{rank}. {hit.cite}  score={hit.score:.4f}")
        print(f"   {preview}...")


if __name__ == "__main__":
    main()
