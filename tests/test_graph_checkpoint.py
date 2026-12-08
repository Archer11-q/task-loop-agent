"""checkpointe 三条测试（全部离线）。

覆盖：终端后重启续跑、历史快照可读、任意历史快照可回放。
"""

from __future__ import annotations

from agent_graph.build import build_graph
from agent_graph.checkpoint import describe, history, replay, sqlite_saver, thread_config
from scripts.demo_langgraph_checkpoint import StubModel, fresh_input


def graph_with(saver, interrupt: bool):
    """用同一套图，只是中断点开关不同 —— 模拟「重启后重新编译图」。"""
    return build_graph(
        model=StubModel(),
        checkpointer=saver,
        interrupt_before=["tools"] if interrupt else [],
    )


def test_interrupt_then_resume_after_reopen(tmp_path) -> None:
    """第一段停在 tools 之前；关掉连接重开后，从断点续跑到底。"""
    db = tmp_path / "cp.db"

    with sqlite_saver(db) as saver:
        graph = graph_with(saver, interrupt=True)
        graph.invoke(fresh_input(), thread_config("t1"))

        state = graph.get_state(thread_config("t1"))
        assert state.next == ("tools",)  # 停在工具执行前
        assert len(state.values["messages"]) == 2  # user + ai
        assert state.values["turns"] == 1

    # 模拟进程重启：同一个 db，新连接、新图、新模型实例
    with sqlite_saver(db) as saver:
        graph = graph_with(saver, interrupt=False)
        out = graph.invoke(None, thread_config("t1"))  # None = 从断点继续

        assert graph.get_state(thread_config("t1")).next == ()
        assert len(out["messages"]) == 4  # 多了 ToolMessage + 最终回答
        assert len(out["tool_trace"]) == 1  # 工具只执行一次，没有重复


def test_history_readable(tmp_path) -> None:
    """历史快照按时间倒序，最早一条的 next 是 __start__。"""
    with sqlite_saver(tmp_path / "cp.db") as saver:
        graph = graph_with(saver, interrupt=False)
        graph.invoke(fresh_input(), thread_config("t1"))

        snapshots = history(graph, "t1")
        assert len(snapshots) >= 4
        assert snapshots[-1].next == ("__start__",)
        assert snapshots[0].next == ()
        assert all(describe(s).startswith("step=") for s in snapshots)


def test_replay_from_middle_snapshot(tmp_path) -> None:
    """回到中间某个快照重跑，该点之后的节点会再执行一遍。"""
    with sqlite_saver(tmp_path / "cp.db") as saver:
        graph = graph_with(saver, interrupt=False)
        graph.invoke(fresh_input(), thread_config("t1"))

        snapshots = history(graph, "t1")
        mid = snapshots[2]  # 工具执行前的那个点
        out = replay(graph, mid)

        assert len(out["messages"]) == 4  # 重跑后仍收敛到最终回答
        assert out["messages"][-1].content == "任务完成：已读取待办列表。"
