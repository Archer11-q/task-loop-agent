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
