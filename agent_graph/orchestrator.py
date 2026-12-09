"""总装图：supervisor 分流 → agent 子图（ReAct + RAG + MCP）或 team 子图（并行子 agent）→ 产出。

- agent 子图复用 D25 的 build_graph，工具表来自 app.tools；MCP 开关打开时自动含 mcp__* 工具
- team 子图复用 D27：检索员走 RAG、执行员走待办、汇总写报告
- checkpoint 由调用方传入（SqliteSaver），整张编排图按 thread_id 落盘
- 分流：明确的报告类任务走规则，其余交便宜模型二分类（D28 的廉价层）

子图用「函数里嵌套 invoke」而不是直接当节点：
父子状态共享 reducer 字段时（messages / logs 都是 operator.add），
子图会把父图传进去的旧值原样吐回来，再被父图 add 一次，日志和消息就会翻倍。
"""

import time

from langchain.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from typing_extensions import Annotated
import operator

from .build import build_graph, build_model
from .dispatch import build_team_graph
from .state import TeamState

SUPERVISOR_PROMPT = (
    "判断任务类型，只回一个词。"
    "team：需要检索汇总或写报告/周报；"
    "agent：查资料、增删待办这类具体动作。"
)

# 报告类关键词：命中就不问模型，直接走 team，省一次调用也更稳定
TEAM_SIGNALS = ("周报", "报告", "汇总", "总结")


class OrchestratorState(TeamState, total=False):
    """父图状态 = team 的字段 + agent 的对话字段 + 分流结果"""

    route: str
    messages: Annotated[list, operator.add]
    tool_trace: Annotated[list[dict], operator.add]
    turns: int


def make_supervisor_node(model):
    """分流节点：规则优先，规则不命中再让便宜模型判"""

    def supervisor_node(state: OrchestratorState):
        started = time.time()
        task = state["task"]

        if any(word in task for word in TEAM_SIGNALS):
            route, reason = "team", "命中报告类关键词"
        else:
            reply = model.invoke(
                [SystemMessage(content=SUPERVISOR_PROMPT), HumanMessage(content=task)]
            )
            text = (reply.content or "").lower()
            route = "team" if "team" in text else "agent"
            reason = "便宜模型分类"

        return {
            "route": route,
            "logs": [
                {
                    "agent": "supervisor",
                    "sees": ["task"],
                    "input": task,
                    "output": f"route={route}（{reason}）",
                    "start": started,
                    "end": time.time(),
                }
            ],
        }

    return supervisor_node


def make_agent_node(model):
    """agent 分支：内部跑一次完整的 ReAct 图，返回干净的结果"""
    agent_graph = build_graph(model)

    def agent_node(state: OrchestratorState):
        result = agent_graph.invoke(
            {
                "messages": [HumanMessage(content=state["task"])],
                "tool_trace": [],
                "turns": 0,
            }
        )
        return {
            "messages": result["messages"],
            "tool_trace": result["tool_trace"],
            "turns": result["turns"],
        }

    return agent_node


def make_team_node(model):
    """team 分支：内部跑 D27 的编排图，只把产出字段带回来"""
    team_graph = build_team_graph(model)

    def team_node(state: OrchestratorState):
        result = team_graph.invoke({"task": state["task"], "logs": []})
        return {
            key: result.get(key)
            for key in ("query", "research", "progress", "report", "logs")
        }

    return team_node


def build_orchestrator(model=None, cheap_model=None, checkpointer=None):
    """编译总装图；checkpointer 给 D26 的 SqliteSaver 用"""
    model = model or build_model()
    cheap_model = cheap_model or model

    builder = StateGraph(OrchestratorState)
    builder.add_node("supervisor", make_supervisor_node(cheap_model))
    builder.add_node("agent", make_agent_node(model))
    builder.add_node("team", make_team_node(model))

    builder.add_edge(START, "supervisor")
    # 条件边只读 route 字段，两个分支各跑各的子图
    builder.add_conditional_edges(
        "supervisor",
        lambda state: state["route"],
        {"agent": "agent", "team": "team"},
    )
    builder.add_edge("agent", END)
    builder.add_edge("team", END)

    return builder.compile(checkpointer=checkpointer)


def run_orchestrator(task: str, graph=None, thread_id: str | None = None) -> dict:
    """跑一次总装流程，返回最终状态"""
    graph = graph or build_orchestrator()
    config = {"configurable": {"thread_id": thread_id}} if thread_id else None
    return graph.invoke({"task": task, "logs": []}, config=config)
