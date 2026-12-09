"""编排图：拆任务 → 并行派发 → 汇总写周报。

并行靠“同一超步同时进入 researcher 与 executor，两者都连到 compose”实现；
compose 会等两条边都到齐才跑。子 agent 之间不传中间结果，只通过最终状态汇总。
"""

import time

from langchain.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph

from app.config import LLM_MODEL

from .build import build_model
from .state import TeamState
from .subgraphs.executor import executor_node
from .subgraphs.researcher import make_researcher_node

COMPOSER_PROMPT = (
    "你是写作员。根据检索员的笔记要点和执行员给出的待办进度，写一份简洁的周报。"
    "只使用给出的信息，不编造；没有记录的内容写「未记录」。"
)


def dispatch_node(state: TeamState):
    """编排节点：把主任务拆成两个子任务。

        这里用确定性规则（主题检索 + 原任务统计），任务固定、省一次模型调用；
        D29 要接真实路由时，换成一个输出 JSON 的规划节点即可。
    """
    started = time.time()
    task = state["task"]
    # 拆解规则：检索员直接拿主任务去检索（周报本来就是“检索+聚合”），执行员去统计待办进度
    query = task

    return {
        "query": query,
        "logs": [
            {
                "agent": "编排",
                "sees": ["task"],
                "input": task,
                "output": f"拆成：检索「{query}」 + 统计待办进度",
                "start": started,
                "end": time.time(),
            }
        ],
    }


def make_compose_node(model):
    """汇总节点：读取两条并行分支的产出，写成周报"""

    def compose_node(state: TeamState):
        started = time.time()

        reply = model.invoke(
            [
                SystemMessage(content=COMPOSER_PROMPT),
                HumanMessage(
                    content=(
                        f"任务：{state['task']}\n\n"
                        f"笔记要点：\n{state.get('research', '（无）')}\n\n"
                        f"待办进度：\n{state.get('progress', '（无）')}"
                    )
                ),
            ]
        )

        return {
            "report": reply.content,
            "logs": [
                {
                    "agent": "写作",
                    "sees": ["task", "research", "progress"],  # 只有汇总节点能看到两边产出
                    "input": "笔记要点 + 待办进度",
                    "output": reply.content[:120],
                    "start": started,
                    "end": time.time(),
                }
            ],
        }

    return compose_node


def build_team_graph(model=None):
    """编译编排图：dispatch 之后两条边并行，compose 等两边都完成"""
    model = model or build_model(LLM_MODEL)

    builder = StateGraph(TeamState)
    builder.add_node("dispatch", dispatch_node)
    builder.add_node("researcher", make_researcher_node(model))
    builder.add_node("executor", executor_node)
    builder.add_node("compose", make_compose_node(model))

    builder.add_edge(START, "dispatch")
    # 同一个超步里分给两个子 agent，它们各跑各的上下文
    builder.add_edge("dispatch", "researcher")
    builder.add_edge("dispatch", "executor")
    # 两条边都到齐才进 compose：这就是“并行推进、汇总结果”
    builder.add_edge(["researcher", "executor"], "compose")
    builder.add_edge("compose", END)

    return builder.compile()


def run_team(task: str, graph=None) -> dict:
    """跑一次编排任务，返回最终状态（含两份隔离日志）"""
    graph = graph or build_team_graph()
    return graph.invoke({"task": task, "logs": []})
