"""知识库检索工具：把 RAG 链路（分块 —> 向量化 -> top-k）包成模型能调用的一个工具

生成不放在工具里：回答仍由 agent 循环里那一次模型调用产出。
工具只负责取证，检索片段以 role=tool 计入 prompt，再由 system 规则强制标注来源。
这样一次提问最多花一次检索，不会出现【工具内部又调一次模型】的双份账单
"""

import json

from app.config import RAG_TOP_K, RAG_MODE, RAG_QUERY_REWRITE
from app.rag.index import get_index
from app.rag.rewrite import rewrite_queries
from app.rag.topics import mentions_note_topic  # 供 agent 层判断"这题在问笔记吗"

# 上限保护：模型偶尔会把 top-k 填很大，翻出几十条只会稀释上下文
MAX_TOP_K = 8

SEARCH_NOTES_SCHEMA = {
    "type": "function",
    "function": {
        "name": "search_notes",
        "description": (
            "在个人笔记里做语义检索（NOTES.md、notes/ 下的学习笔记），"
            "返回最相关的原文片段以及每条的来源标注。"
            "凡是问「我以前记过什么」「我上周怎么说的」「笔记里怎么写的」这类问题时必须调用，"
            "不要凭记忆或印象回答。检索不到时返回 found=false，此时只能如实说资料里没有。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "检索语句，用完整的问句或关键词，保留原话里的实体（如“embedding”“幂等键”）",
                },
                "top_k": {
                    "type": "integer",
                    "description": f"返回片段数，默认 {RAG_TOP_K}，取值 1-{MAX_TOP_K}",
                },
            },
            "required": ["query"],
        },
    },
}


def search_notes(query: str, top_k: int | None = None) -> str:
    """检索笔记，返回 JSON 字符串。

    失败策略沿用设计说明：工具自身的问题转成消息交回模型
    网络/密钥/embedding 接口的失败按原样往上抛，由调用方熔断——
    检索挂了和【资料有没有】是两件事，不能混成一句话。
    """
    query = (query or "").strip()
    if not query:
        return json.dumps(
            {"ok": False, "found": False, "error": "检索语句为空"},
            ensure_ascii=False
        )

    # 模型可能传字符串或 0，兜一层比抛 TypeError 温和
    limit = top_k if isinstance(top_k, int) and top_k > 0 else RAG_TOP_K

    # 口语问题先改写成检索友好的 query；原问题仍然参与检索，改写只是做加法
    rewritten: list[str] = []
    if RAG_QUERY_REWRITE:
        rewritten = rewrite_queries(query)

    hits = get_index().search(
        query, top_k=min(limit, MAX_TOP_K),
        extra_queries=tuple(rewritten)
    )

    if not hits:
        # 关键：把【没检索到】明确写进结果，否则模型回拿训练记忆编答案
        return json.dumps(
            {
                "ok": True,
                "found": False,
                "mode": RAG_MODE,
                "hint": "笔记里没有相关内容。回答时请直接说明「资料里没有」，不要推测，也不要用其他工具的返回内容代替。",
            },
            ensure_ascii=False,
        )
    return json.dumps(
        {
            "ok": True,
            "found": True,
            "mode": RAG_MODE,
            "rewritten": rewritten,  # 改写结果一并回传，方便核对校验
            "count": len(hits),
            "hits": [
                {
                    "cite": h.cite,  # 模型直接抄这个标签，来源就能回溯
                    "score": round(h.score, 4),
                    "text": h.text,
                }
                for h in hits
            ],
            "hint": "回答只依据这些片段；每个结论后面标注对应的 cite；片段没覆盖的部分不要补。",
        },
        ensure_ascii=False,
    )
