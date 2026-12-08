"""节点实现：llm 决定下一步，tools 执行上一条消息里的工具调用。

工具和提示词都直接取 app 的：保证和手写循环是同一套能力、同一套规则。
"""

from langchain.messages import AIMessage, SystemMessage, ToolMessage
from langchain_core.tools import StructuredTool
from langgraph.graph import END

from app.agent.loop import SYSTEM_PROMPT
from app.config import AGENT_MAX_TURNS
from app.tools import TOOL_SCHEMA, execute_tool


def build_tools() -> list[StructuredTool]:
    """把 app.tools 的 JSON Schema 转成 LangChain 工具，不另写一份定义"""
    tools = []
    for schema in TOOL_SCHEMA:
        fn = schema["function"]  # 获取具体某个工具
        name = fn["name"]

        # 默认参数把工具名固定住，避免循环变量晚绑定导致所有工具都调最后一个
        def _run(_tool_name=name, **kwargs) -> str:
            return execute_tool(_tool_name, kwargs)

        tools.append(
            StructuredTool.from_function(
                func=_run,
                name=name,
                description=fn["description"],
                args_schema=fn["parameters"],  # 直接吃项目的 JSON Schema
            )
        )
    return tools


TOOLS = build_tools()
TOOLS_BY_NAME = {tool.name: tool for tool in TOOLS}


def make_llm_node(model_with_tools, max_turns: int = AGENT_MAX_TURNS):
    """造一个 llm 节点，判断是否需要调用工具

    做成工厂是为了 D28 的路由能按分支换模型
    """

    def llm_node(state):
        # 刹车放在节点入口：上一轮已发出的 tool_calls 不会被丢掉
        if state.get("turns", 0) >= max_turns:
            return {
                "messages": [
                    AIMessage(content=f"已达轮数上限（{max_turns} 轮），任务未完成。")
                ]
            }

        reply = model_with_tools.invoke(
            [SystemMessage(content=SYSTEM_PROMPT)] + state["messages"]
        )
        return {"messages": [reply], "turns": state.get("turns", 0) + 1}

    return llm_node


def tool_node(state):
    """执行上一条 AIMessage 的 tool_calls，回填 ToolMessage 并记录轨迹"""
    results, trace = [], []
    for call in state["messages"][-1].tool_calls:
        # 走项目自己的分发函数，和手写版共用同一份实现与错误处理
        result = execute_tool(call["name"], call["args"])
        trace.append({"name": call["name"], "args": call["args"], "result": result[:60]})
        results.append(ToolMessage(content=result, tool_call_id=call["id"]))
    return {"messages": results, "tool_trace": trace}


def should_continue(state) -> str:
    """模型还发了 tool_calls 就继续执行，否则收尾"""
    return "tools" if state["messages"][-1].tool_calls else END
