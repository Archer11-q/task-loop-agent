"""Day25：手写 ReAct 与 LangGraph 版跑同一任务，比对执行轨迹。

跑法：
    python -m scripts.demo_langgraph_react
    python -m scripts.demo_langgraph_react --trace   # 额外打印图里的逐条消息

比对口径：只看工具名序列。模型选工具有随机性，答案措辞不必一致。

两边对照：
- 图版：控制流画在节点与条件边上，加分支、加人工确认节点容易；代价是样板多、框架内部是黑盒
- 手写版：一个 while 加两个分支，断点好打；代价是拓扑一复杂就得自己管状态
"""

import sys

from agent_graph import run_graph
from agent_graph.nodes import TOOLS
from app.agent.loop import run as run_handwritten


def handwritten_trace(history: list[dict]) -> list[str]:
    """从手写版的历史里抠出工具调用顺序"""
    return [
        tc["function"]["name"]
        for message in history
        for tc in (message.get("tool_calls") or [])
    ]


def graph_trace(state: dict) -> list[str]:
    """graph 版自己记的 tool_trace"""
    return [item["name"] for item in state.get("tool_trace", [])]


def main() -> None:
    trace = "--trace" in sys.argv
    task = "先看看我有几条待办，再算一下 18 乘以 3"

    print(f"工具数：{len(TOOLS)}")

    answer_hw, history = run_handwritten(task, trace=trace)
    calls_hw = handwritten_trace(history)

    state = run_graph(task)
    calls_lg = graph_trace(state)

    if trace:
        print("\n===== LangGraph 消息 =====")
        for message in state["messages"]:
            message.pretty_print()

    print(f"\n任务：{task}")
    print(f"手写版轨迹     ：{calls_hw}")
    print(f"LangGraph 轨迹：{calls_lg}")
    print("轨迹：" + ("一致" if calls_hw == calls_lg else "不一致（模型选工具本身有随机性）"))
    print(f"\n手写版答案：{answer_hw}")
    print(f"Graph 答案：{state['messages'][-1].content}")


if __name__ == "__main__":
    main()
