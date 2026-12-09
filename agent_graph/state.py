"""主图状态。

messages 用 operator.add 追加；tool_trace 记录每次工具调用，便于和手写循环比对；
turns 是模型调用计数，用来刹车。
"""

import operator

from typing_extensions import Annotated, TypedDict


class AgentState(TypedDict, total=False):
    messages: Annotated[list, operator.add]
    tool_trace: Annotated[list[dict], operator.add]
    turns: int


class TeamState(TypedDict, total=False):
    """编排图的状态：主任务 + 两个子 agent 各自的产出 + 隔离日志"""

    task: str
    query: str                       # 拆给检索员的东西
    research: str                    # 检索员产出
    progress: str                    # 执行员产出
    report: str                      # 汇总后的周报
    logs: Annotated[list[dict], operator.add]  # 每个角色看到什么、产出什么
