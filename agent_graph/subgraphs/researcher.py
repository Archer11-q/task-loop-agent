"""检索员子 agent：只拿检索词，产出笔记要点。

上下文隔离靠“输入只给 query”：它看不到主任务之外的字段，也拿不到执行员的待办数据。
"""

import json
import time

from langchain.messages import HumanMessage, SystemMessage

from app.tools import execute_tool

from ..state import TeamState

RESEARCHER_PROMPT = (
    "你是检索员。只依据给出的笔记片段总结要点，不补充任何外部知识；"
    "片段里没有的内容直接说没有。"
)


def make_researcher_node(model):
    """工厂：把模型绑进来，方便测试时换成假模型"""

    def researcher_node(state: TeamState):
        started = time.time()
        query = state["query"]

        # 检索走项目自己的工具，和主 agent 用的是同一套检索链路；多取几条让周报有料
        raw = execute_tool("search_notes", {"query": query, "top_k": 5})
        fragments = _found_text(raw)

        reply = model.invoke(
            [
                SystemMessage(content=RESEARCHER_PROMPT),
                HumanMessage(
                    content=(
                        f"检索词：{query}\n\n笔记片段：\n{fragments}\n\n"
                        "请输出 3-5 条要点，每条一句话；有来源就带上 [来源] 标记。"
                    )
                ),
            ]
        )

        return {
            "research": reply.content,
            "logs": [
                {
                    "agent": "检索员",
                    "sees": ["query"],  # 只拿到检索词，看不到其他分支的产出
                    "input": f"检索词：{query}",
                    "output": reply.content[:120],
                    "start": started,
                    "end": time.time(),
                }
            ],
        }

    return researcher_node


def _found_text(raw: str) -> str:
    """把 search_notes 的 JSON 拍平成可读文本；检索为空时明确写出来"""
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return raw

    hits = payload.get("hits") or []
    if not hits:
        return "（检索结果为空）"

    return "\n\n".join(f"[{h['cite']}] {h['text']}" for h in hits)
