"""MCP server：把待办的 4 个工具暴露给 Claude Code

复用：app.storage + app.models
传输：stdio 由宿主当子进程拉起；stdout 归协议，禁止print.
"""

import json

from fastmcp import FastMCP

from app.exceptions import TodoStorageCorruptError
from app.models import Todo
from app.storage import get_storage

mcp = FastMCP("todo")

# 模块顶层只取一次：StorageSqlite 每次实例化都会新开连接
STORE = get_storage()


def _fail(e: Exception) -> str:
    return json.dumps({"ok": False, "error": f"待办数据读写失败：{e}"}, ensure_ascii=False)


@mcp.tool()
def list_todos() -> str:
    """查询全部待办

    返回：总数与每条的 id、内容、完成状态。
    用户问“我有几条待办”“列一下待办”时调用。
    """
    try:
        todos = STORE.load_todos()
    except TodoStorageCorruptError as e:
        return _fail(e)
    return json.dumps(
        {
            "count": len(todos),
            "todos": [{"id": i, "content": t.content, "is_done": t.is_done}
                      for i, t in enumerate(todos)],
        },
        ensure_ascii=False,
    )


@mcp.tool()
def add_todo(content: str) -> str:
    """新增一条待办。

    用户说“加一条待办”“记一下”“提醒我”时调用。
    content 保留用户原话里的时间与事项。
    """
    try:
        todos = STORE.load_todos()
        todos.append(Todo(content=content, is_done=False))
        STORE.save_todos(todos)
    except TodoStorageCorruptError as e:
        return _fail(e)
    return json.dumps({"ok": True, "id": len(todos) - 1, "content": content}, ensure_ascii=False)


@mcp.tool()
def delete_todo(todo_id: int) -> str:
    """按 id 删除一条待办。

    id 取自 list_todos，不要猜 id。
    """
    try:
        todos = STORE.load_todos()
        if todo_id < 0 or todo_id >= len(todos):
            return json.dumps(
                {"ok": False, "error": f"id {todo_id} 不存在，当前共 {len(todos)} 条"},
                ensure_ascii=False,
            )
        removed = todos.pop(todo_id)
        STORE.save_todos(todos)
    except TodoStorageCorruptError as e:
        return _fail(e)
    return json.dumps({"ok": True, "deleted": removed.content, "count": len(todos)},
                      ensure_ascii=False)


@mcp.tool()
def todo_stats() -> str:
    """统计待办：总数、未完成数、已完成数。

    用户问“还剩几件事”时调用。
    """
    try:
        todos = STORE.load_todos()
    except TodoStorageCorruptError as e:
        return _fail(e)
    done = sum(1 for t in todos if t.is_done)
    return json.dumps({"total": len(todos), "done": done, "undone": len(todos) - done},
                      ensure_ascii=False)


if __name__ == "__main__":
    mcp.run(transport="stdio")
