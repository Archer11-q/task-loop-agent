"""执行员子 agent：只拿主任务，统计待办进度。

它不碰笔记：检索员的产出不会流进它的输入，两个子 agent 各自只看自己那份。
"""

import json
import time

from app.tools import execute_tool

from ..state import TeamState


def executor_node(state: TeamState):
    started = time.time()

    # 走项目自己的工具；待办数据在 storage 里，不经过检索
    raw = execute_tool("list_todos", {})
    progress = _progress_text(raw)

    return {
        "progress": progress,
        "logs": [
            {
                "agent": "执行员",
                "sees": ["task"],  # 只拿到主任务，看不到检索结果
                "input": f"任务：{state['task']}",
                "output": progress[:120],
                "start": started,
                "end": time.time(),
            }
        ],
    }


def _progress_text(raw: str) -> str:
    """把 list_todos 的 JSON 转成一句进度描述；出错也照实写"""
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return f"待办数据解析失败：{raw[:80]}"

    if "error" in payload:
        return f"待办读取失败：{payload['error']}"

    todos = payload.get("todos", [])
    undone = [t["content"] for t in todos if not t["is_done"]]
    done = [t["content"] for t in todos if t["is_done"]]

    parts = [f"共 {len(todos)} 条待办：已完成 {len(done)} 条，未完成 {len(undone)} 条"]
    if undone:
        parts.append("未完成：" + "、".join(undone))
    return "；".join(parts)
