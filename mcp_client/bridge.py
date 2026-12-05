"""把 MCP 的 Tool 翻译成 OpenAI function calling 的 schema，并包成可注册的handler"""

from __future__ import annotations

from pathlib import Path

from .config import load_specs
from .session import McpSession

# 加前缀：本地已有 list_todos/add_todo/delete_todo，不加会互相覆盖
NAME_PREFIX = "mcp"


def to_openai_schema(server: str, tool) -> dict:
    # 注意是 input_schema（pydantic 蛇形字段），不是 JSON 里的 inputSchema
    params = tool.input_schema or {"type": "object", "properties": {}}
    # OpenAI 的 parameters 不认 JSON Schema 的这几类元键
    params = {k: v for k, v in params.items() if k not in ("$schema", "$id", "title")}
    return {
        "type": "function",
        "function": {
            "name": f"{NAME_PREFIX}__{server}__{tool.name}",  # 拼接工具名字，避免覆盖
            "description": tool.description or "",
            "parameters": params,
        },
    }


def result_text(result) -> str:
    """CallToolResult -> 字符串：本项目工具约定永远返回文本"""
    chunks = [c.text for c in (result.content or []) if getattr(c, "text", None)]
    text = "\n".join(chunks)
    is_error = getattr(result, "isError", None) or getattr(result, "is_error", False)
    if is_error and not text:
        return "MCP 工具返回错误"
    return text or "（无文本结果）"


def _make_handler(session: McpSession, server: str, tool: str):
    """闭包绑定 server/tool，签名与本地工具一致：只吃 kwargs，永远返回字符串"""

    def handler(**kwargs) -> str:
        try:
            return result_text(session.call_tool(server, tool, kwargs))
        except Exception as e:  # noqa: BLE001
            # 参数校验 / 进程挂掉都转成文本交回模型，不让循环崩
            return f"错误：MCP 工具 {tool} 调用失败（{e}）"

    return handler


def build_registry(config_path: Path):
    """连接所有 server、拉一次工具列表，返回 (会话, schema 列表, 名字->handler)"""
    session = McpSession(load_specs(config_path)).start()
    schemas: list[dict] = []
    handlers: dict = {}
    for server, tool in session.list_all_tools():
        schema = to_openai_schema(server, tool)
        schemas.append(schema)
        handlers[schema["function"]["name"]] = _make_handler(session, server, tool.name)
    return session, schemas, handlers