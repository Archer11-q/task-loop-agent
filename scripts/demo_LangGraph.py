"""LangGraph 官方文档 QuickStart 最小例"""

# 步骤 1：定义工具与模型
import os
from langchain.tools import tool
from langchain_deepseek import ChatDeepSeek

# 初始化聊天模型
model = ChatDeepSeek(
    model="deepseek-flash",
    temperature=0,
    api_key=os.environ.get("LLM_API_KEY"),
    base_url=os.environ.get("LLM_BASE_URL"),
)


# 定义工具：@tool 装饰器把普通函数转成模型可调用的工具，函数签名自动生成入参 schema
@tool
def multiply(a: int, b: int) -> int:
    """计算 a 与 b 的乘积。"""
    return a * b


@tool
def add(a: int, b: int) -> int:
    """计算 a 与 b 的和。"""
    return a + b


@tool
def divide(a: int, b: int) -> float:
    """计算 a 除以 b。"""
    return a / b


# 把工具绑定到模型上，同时建一张“工具名->工具对象”的映射表，供后面的工具节点按名查找
tools = [add, multiply, divide]
tools_by_name = {tool.name: tool for tool in tools}
model_with_tools = model.bind_tools(tools)

# 步骤 2：定义状态
from langchain.messages import AnyMessage
from typing_extensions import TypedDict, Annotated
import operator


# 图的状态：messages 是消息列表，llm_calls 记录模型被调了几次
# Annotated + operator.add 表示“追加”而非“覆盖”：每次节点返回新消息，都会被拼接到列表尾部
class MessagesState(TypedDict):
    messages: Annotated[list[AnyMessage], operator.add]
    llm_calls: int


# 步骤 3：定义模型节点
from langchain.messages import SystemMessage, AIMessage

# 本轮刹车：模型最多被调用几次（含最后一次收尾）。想手动触发刹车就把它改成 2
max_turns = 6


# 模型节点：把 system prompt 拼在历史消息前面递给模型，模型决定“调工具”还是“直接回答”
def llm_call(state: dict):
    """由 LLM 判断是否要调用工具"""
    # 进节点先看轮次：超限就不再调模型，落一条可读的收尾消息后由条件边走到 END
    # 刹车放在节点入口而不是 should_continue 里，是为了不丢弃上一轮已发出的 tool_calls
    if state.get("llm_calls", 0) >= max_turns:
        return {
            "messages": [
                AIMessage(
                    content=f"已达轮数上限（{max_turns} 轮），任务未完成。请把问题拆小后重试。"
                )
            ]
        }

    return {
        "messages": [
            model_with_tools.invoke(
                [
                    SystemMessage(
                        content="你是一个擅长对一组输入做某些算数运算的助手。"
                    )
                ]
                + state["messages"]
            )
        ],
        "llm_calls": state.get('llm_calls', 0) + 1
    }


# 步骤 4：定义工具节点
from langchain.messages import ToolMessage


# 工具节点：读上一条 AIMessage 里的 tool_calls，逐个执行工具，把结果包成 ToolMessage 回填
def tool_node(state: dict):
    """执行工具调用"""
    result = []
    for tool_call in state['messages'][-1].tool_calls:
        tool = tools_by_name[tool_call["name"]]
        observation = tool.invoke(tool_call["args"])  # 执行，得到返回值
        result.append(ToolMessage(content=observation, tool_call_id=tool_call["id"]))
    return {"messages": result}


# 步骤 5：定义结束判断
from typing import Literal
from langgraph.graph import StateGraph, START, END


# 条件边函数：模型若发了 tool_calls 就返回工具节点，否则走到 END 结束
def should_continue(state: MessagesState) -> Literal["tool_node", END]:
    """根据 LLM 是否发起了工具调用，决定继续循环还是结束"""
    messages = state['messages']
    last_message = messages[-1]

    # 如果模型发起了工具调用，就去执行动作
    if last_message.tool_calls:
        return "tool_node"

    # 否则结束
    return END


# 步骤 6：构建并编辑图
# 建工作流：状态类型用上面定义的 MessagesState
agent_builder = StateGraph(MessagesState)

# 加两个节点
agent_builder.add_node("llm_call", llm_call)
agent_builder.add_node("tool_node", tool_node)

# 连边：入口+模型节点；模型节点按条件分流，工具节点完成后回到模型节点形成循环
agent_builder.add_edge(START, "llm_call")
agent_builder.add_conditional_edges(
    "llm_call",
    should_continue,
    ["tool_node", END],
)
agent_builder.add_edge("tool_node", "llm_call")

# 编译成可执行图
agent = agent_builder.compile()

# 步骤 8：运行
from langchain.messages import HumanMessage

messages = [HumanMessage(content="先算 3 + 4，结果再乘以 5.")]
messages = agent.invoke({"messages": messages, "llm_calls": 0})
for m in messages["messages"]:
    m.pretty_print()

print(f"\n模型调用轮数：{messages['llm_calls']} / 上限 {max_turns}")
