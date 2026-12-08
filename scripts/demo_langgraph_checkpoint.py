"""checkpoint 落盘 -> 中断 -> 重启续跑 -> 时间旅行回放。

默认用离线替身模型；加 --live 才走真实 DeepSeek
    # 第一段：跑到「工具执行前」中断，打印状态后退出（模拟进程被杀）
    python -m scripts.demo_langgraph_checkpoint run --thread demo-1

    # 第二段：另起进程，从最近 checkpoint 续跑到底
    python -m scripts.demo_langgraph_checkpoint resume --thread demo-1

    # 看整条线程的轨迹（最新在最前）
    python -m scripts.demo_langgraph_checkpoint history --thread demo-1

    # 时间旅行：回到第 index 个历史快照重跑后续节点
    python -m scripts.demo_langgraph_checkpoint replay --thread demo-1 --index 1
"""

from __future__ import annotations

import argparse

from langchain.messages import AIMessage, HumanMessage, ToolMessage

from agent_graph.build import build_graph
from agent_graph.checkpoint import (
    describe,
    history,
    replay,
    sqlite_saver,
    thread_config,
)

TASK = "我现在有几条待办？"


class StubModel:
    """离线替身：没有工具结果时发一次工具调用，有了工具结果就给答案"""

    def bind_tools(self, tools):  # 和真实模型的接口对齐，节点里就是这么调的
        return self

    def invoke(self, messages):
        # 判据放在「对话里有没有工具结果」而不是计数器上：
        # 这样进程重启、换新实例后行为一致，不会重复调工具。
        if any(isinstance(m, ToolMessage) for m in messages):
            return AIMessage(content="任务完成：已读取待办列表。")
        return AIMessage(
            content="",
            tool_calls=[{"name": "list_todos", "args": {}, "id": "call-1"}],
        )


def make_graph(live: bool, saver, interrupt: bool = True):
    """离线默认 StubModel；中断点选在 tools 之前，模拟「已决定调工具、还没执行」时被杀。"""
    model = None if live else StubModel()
    return build_graph(
        model=model,
        checkpointer=saver,
        interrupt_before=["tools"] if interrupt else [],
    )


def fresh_input() -> dict:
    return {"messages": [HumanMessage(content=TASK)], "tool_trace": [], "turns": 0}


def print_state(graph, thread_id: str, title: str) -> None:
    state = graph.get_state(thread_config(thread_id))
    print(f"[{title}] {describe(state)}")


def cmd_run(args) -> int:
    with sqlite_saver(args.db) as saver:
        graph = make_graph(args.live, saver)

        # 新线程从空状态开始；若同 thread_id 已有状态，这里会接着它的历史
        state = graph.get_state(thread_config(args.thread))
        payload = fresh_input() if not state.values else None
        graph.invoke(payload, thread_config(args.thread))

        print_state(graph, args.thread, "run 结束")
        print("（进程在此退出，checkpoint 已落盘；下一步用 resume 续跑）")
    return 0


def cmd_resume(args) -> int:
    with sqlite_saver(args.db) as saver:
        graph = make_graph(args.live, saver, interrupt=False)

        state = graph.get_state(thread_config(args.thread))
        if not state.values:
            print(f"[resume] 线程 {args.thread} 没有历史状态，先跑 run")
            return 1

        print_state(graph, args.thread, "resume 前")
        out = graph.invoke(None, thread_config(args.thread))  # None = 从断点继续
        print_state(graph, args.thread, "resume 后")

        last = out["messages"][-1]
        print(f"最终回答：{last.content!r}")
        print(f"工具轨迹：{out.get('tool_trace')}")
    return 0


def cmd_history(args) -> int:
    with sqlite_saver(args.db) as saver:
        graph = make_graph(args.live, saver, interrupt=False)
        snapshots = history(graph, args.thread)
        if not snapshots:
            print(f"[history] 线程 {args.thread} 没有历史")
            return 1
        print(f"线程 {args.thread} 共 {len(snapshots)} 个快照（0 = 最新）：")
        for i, snap in enumerate(snapshots):
            print(f"  [{i}] {describe(snap)}")
    return 0


def cmd_replay(args) -> int:
    with sqlite_saver(args.db) as saver:
        graph = make_graph(args.live, saver, interrupt=False)
        snapshots = history(graph, args.thread)
        if not snapshots or args.index >= len(snapshots):
            print(f"[replay] 快照不存在：index={args.index}")
            return 1

        target = snapshots[args.index]
        print(f"回放到 [{args.index}] {describe(target)}")
        result = replay(graph, target)  # 用旧 config 重跑，该点之后的节点会再执行
        print(f"回放后消息数：{len(result['messages'])}")
        print(f"最后一条：{result['messages'][-1].content!r}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="LangGraph checkpoint 演示")
    parser.add_argument("command", choices=["run", "resume", "history", "replay"])
    parser.add_argument("--thread", default="demo-1")
    parser.add_argument("--db", default="data/checkpoints.db")
    parser.add_argument("--index", type=int, default=1, help="replay 用：历史快照下标，0 最新")
    parser.add_argument("--live", action="store_true", help="用真实 DeepSeek（默认离线替身）")
    args = parser.parse_args()

    handlers = {
        "run": cmd_run,
        "resume": cmd_resume,
        "history": cmd_history,
        "replay": cmd_replay,
    }
    return handlers[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
