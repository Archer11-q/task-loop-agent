"""组装 ReAct 图：llm →（条件边）→ tools → llm …… 直到模型不再调工具。

D26 的 checkpointer 从这里接（compile 时传进去），D28 的分层路由替换 build_model。
"""

from langchain.messages import HumanMessage
from langchain_deepseek import ChatDeepSeek
from langgraph.graph import END, START, StateGraph

from app.config import AGENT_MAX_TURNS, LLM_API_KEY, LLM_BASE_URL, LLM_MODEL

from .nodes import TOOLS, make_llm_node, should_continue, tool_node
from .state import AgentState


def build_model(model_name: str = LLM_MODEL) -> ChatDeepSeek:
    """默认走 DeepSeek；D28 做分层路由时从这里换便宜/旗舰模型"""
    return ChatDeepSeek(
        model=model_name,
        temperature=0,
        api_key=LLM_API_KEY,
        base_url=LLM_BASE_URL,
    )


def build_graph(
        model=None, max_turns: int = AGENT_MAX_TURNS,
        checkpointer=None, interrupt_before: list[str] | None = None):
    """编译一张 ReAct 图；checkpointer + interrupt_before 用于断点恢复"""

    model = model or build_model()
    builder = StateGraph(AgentState)
    builder.add_node("llm", make_llm_node(model.bind_tools(TOOLS), max_turns))
    builder.add_node("tools", tool_node)
    builder.add_edge(START, "llm")
    builder.add_conditional_edges("llm", should_continue, ["tools", END])
    builder.add_edge("tools", "llm")  # 工具执行完回到模型，形成循环
    return builder.compile(checkpointer=checkpointer, interrupt_before=interrupt_before or [])


def run_graph(task: str, graph=None, thread_id: str | None = None):
    """跑一次完整任务，返回最终 state"""
    graph = graph or build_graph()
    config = {"configurable": {"thread_id": thread_id}} if thread_id else None
    return graph.invoke(
        {"messages": [HumanMessage(content=task)], "tool_trace": [], "turns": 0},
        config=config,
    )
