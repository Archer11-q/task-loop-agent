"""LangGraph 检查点：SqliteSaver 落盘、线程配置、历史读取、时间旅行回放。"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from langgraph.checkpoint.sqlite import SqliteSaver

DEFAULT_DB = Path("data/checkpoints.db")


@contextmanager
def sqlite_saver(db_path: str | Path = DEFAULT_DB) -> Iterator[SqliteSaver]:
    """打开一个落盘的 SqliteSaver，退出 with 时关连接。

    两个必须注意的点：
    1. 连接必须 check_same_thread=False —— LangGraph 在子线程里写 checkpoint，
       用默认连接会抛 "SQLite objects created in a thread can only be used in that same thread"；
    2. 首次使用要 setup() 建表，否则 put 时报 no such table。
    """
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(db_path, check_same_thread=False)
    saver = SqliteSaver(conn)  # 把已有 sqlite 连接包装为 LangGraph 的检查点存储对象
    saver.setup()  # 建表，避免首次运行数据库里没有表而报错
    try:
        yield saver
    finally:
        conn.close()


def thread_config(thread_id: str, checkpoint_id: str | None = None) -> dict:
    """checkpoint 按 thread_id 分组；带上 checkpoint_id 表示「回到某一步」。"""
    cfg: dict = {"configurable": {"thread_id": thread_id}}
    if checkpoint_id:
        cfg["configurable"]["checkpoint_id"] = checkpoint_id
    return cfg


def history(graph, thread_id: str) -> list:
    """整条线程的历史快照，最新的一条排在最前。"""
    return list(graph.get_state_history(thread_config(thread_id)))


def describe(snapshot) -> str:
    """某一步结束是的完整状态记录

    一行摘要：步号 / 下一个要跑的节点 / 消息数 / 工具调用数 / 轮数。
    """
    values = snapshot.values or {}  # 当前快照的状态内容
    messages = len(values.get("messages", []) or [])
    tools = len(values.get("tool_trace", []) or [])
    meta = snapshot.metadata or {}  # metadata：记录快照的产生
    step = meta.get("step", "?")
    nxt = ",".join(snapshot.next) or "END"
    return (
        f"step={step:<2} next={nxt:<6} messages={messages:<2} "
        f"tool_calls={tools:<2} turns={values.get('turns', 0)}"
    )


def replay(graph, snapshot) -> dict:
    """时间旅行：拿旧快照的 config 再 invoke(None)，该点之后的节点会重跑。"""
    return graph.invoke(None, snapshot.config)
