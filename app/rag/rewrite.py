"""查询改写：把口语问题改成检索友好的 query

为什么需要：用户问：⌈我上次那个坑⌋，向量检索抓不住「坑」指向什么；
改写成「百炼 embedding 批量请求 报错」这种带实体的短语，命中率更高

复用同一个模型（LLM_MODEL）；改写在检索之前，
所以它失败（网络/密钥）会直接向上抛——不能让“改写没做成”看起来像“笔记里没有”。
"""

from __future__ import annotations

from app.llm import chat

# 只要求输出一行关键词：多说一句都会带进噪声，会让检索偏题
REWRITE_PROMPT = (
    "把用户的口语问题改写成一句检索关键词，用于在个人笔记里做语义检索。"
    "要求：保留原有问题里的实体和专有名词（如：embedding、BM25、RAG、ReAct），"
    "删掉口语、语气词和疑问句结构；不要回答问题，不要解释，不要加标点包裹，"
    "只输出改写后的一行文本。"
)


def rewrite_query(question: str) -> str:
    """返回改写后的 query；模型输出为空时退回原问题"""
    reply = chat([
        {"role": "system", "content": REWRITE_PROMPT},
        {"role": "user", "content": question},
    ])
    text = (reply.message.get("content") or "").strip()
    text = text.strip("\"'“”‘’ \n")  # 模型偶尔会加引号或换行
    return text or question
