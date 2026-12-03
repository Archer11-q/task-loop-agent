"""查询改写：把口语问题拆成 1–2 条检索语句

为什么从「改写一句」改成「拆多句」：
- 单句改写会把原问题压成一个更泛的句子，它和原查询等权投票，容易把原本第 2 名的真答案挤出 top-k；
- 拆成子问题后，每一路各管一个子主题，融合是互补而不是互相稀释；
- 多源题（两个来源）也能覆盖：不同子查询命中不同笔记。

原问题始终保留，改写只做加法；额外查询的投票权重在 RagIndex.search 里打折。
"""

from __future__ import annotations

from app.llm import chat

# 只要求输出一行关键词改写、一行另一种角度/子问题。多说一句都会带进噪声，会让检索偏题
REWRITE_PROMPT = (
    "把用户的问题拆成两条检索语句，每行一条，不要编号，不要解释：\n"
    "1) 第一条：用关键词改写原问题，保留原问题里的实体与专有名词（如 embedding、BM25、RAG、ReAct）；\n"
    "2) 第二条：如果问题涉及两个对象或两份资料，写出回答第二部分所需的检索语句；"
    "否则写一个不同角度的同义改写。\n"
    "只输出两行文本。"
)

MAX_QUERIES = 2  # 最多两条额外查询：多一条就多一次检索与 embedding 成本


def _clean(line: str) -> str:
    """去掉模型爱家的编号、列表符号和引号"""
    text = line.strip().strip("\"'“”‘’ ")  # 去掉收尾空白和引号
    for prefix in ("1.", "2.", "1)", "2)", "-", "*", "•"):
        if text.startswith(prefix):
            text = text[len(prefix):].strip()
    return text


def parse_rewrites(reply: str, question: str, max_queries: int = MAX_QUERIES) -> list[str]:
    """把模型输出拆成检索语句：去空、去重、去掉和原问题完全一样的那条"""
    queries: list[str] = []
    for line in reply.splitlines():
        text = _clean(line)
        if not text or text == question or text in queries:
            continue
        queries.append(text)
    return queries[:max_queries]


def rewrite_queries(question: str) -> list[str]:
    """返回 0–2 条额外检索语句；模型没给出有效内容时返回空列表（只用原问题）。

    失败（网络/密钥）按设计说明向上抛：检索链路的异常不能伪装成「没有资料」
    """
    reply = chat([
        {"role": "system", "content": REWRITE_PROMPT},
        {"role": "user", "content": question},
    ])
    return parse_rewrites(reply.message.get("content") or "", question)
