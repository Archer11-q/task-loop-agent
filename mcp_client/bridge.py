"""把 MCP 的 Tool 翻译成 OpenAI function calling 的 schema，并包成可注册的handler"""

from __future__ import annotations

from pathlib import Path
from .config import load_specs
from .policy import (
    RISK_HIGH,
    confirm,
    load_risk_table,
    log_call,
    risk_of,
    wrap_untrusted,
)
from .session import McpSession, McpCallError, McpTimeoutError

import json
import time

# 加前缀：本地已有 list_todos/add_todo/delete_todo，不加会互相覆盖
NAME_PREFIX = "mcp"

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_LOG = REPO_ROOT / "data" / "mcp_calls.jsonl"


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


def _error_text(code: str, message: str) -> str:
    """失败也返回结构化 JSON：带上错误类型，模型据此决定重试、换工具还是放弃"""
    return json.dumps(
        {"ok": False, "error_type": code, "message": message}, ensure_ascii=False
    )


def _make_handler(session: McpSession, server: str, tool: str, risk_table, log_path: Path):
    """闭包绑定 server/tool，签名与本地工具一致：只吃 kwargs，永远返回字符串"""

    def handler(**kwargs) -> str:
        started = time.perf_counter()
        risk = risk_of(tool, risk_table)

        # 高危工具先确认；拒绝时把原因交回模型，绝不静默执行
        if risk == RISK_HIGH and not confirm(server, tool, kwargs):
            log_call(log_path, server=server, tool=tool, risk=risk, ok=False,
                     error="denied", args=kwargs)
            return wrap_untrusted(
                tool,
                _error_text("needs_confirmation", "该操作未获得用户确认，已取消；需要说明原因或改用其他工具"),
            )

        try:
            result = session.call_tool(server, tool, kwargs)
        except McpTimeoutError as e:
            log_call(log_path, server=server, tool=tool, risk=risk, ok=False,
                     error="timeout", args=kwargs)
            return wrap_untrusted(
                tool,
                _error_text("timeout", f"工具 {tool} 超时（{e}），可能已经不可用；可以改用本地工具或稍后重试"),
            )
        except McpCallError as e:
            log_call(log_path, server=server, tool=tool, risk=risk, ok=False,
                     error="unavailable", args=kwargs)
            return wrap_untrusted(
                tool,
                _error_text("unavailable", f"工具 {tool} 暂时不可用（{e}）；可以改用本地工具完成同一件事"),
            )

        elapsed_ms = int((time.perf_counter() - started) * 1000)
        log_call(log_path, server=server, tool=tool, risk=risk, ok=True,
                 ms=elapsed_ms, args=kwargs)
        return wrap_untrusted(tool, result_text(result))

    return handler


def build_registry(config_path: Path, *, call_timeout: float = 15.0,
                   risk_file: Path | None = None, log_path: Path | None = None):
    """连接所有 server、拉一次工具列表，返回 (会话, schema 列表, 名字->handler)。

        任何一个 server 起不来都不影响 agent 启动：记日志、返回空列表，模型继续用本地工具
    """
    log_path = log_path or DEFAULT_LOG
    risk_table = load_risk_table(risk_file or config_path.parent / "mcp_risk.json")

    try:
        session = McpSession(load_specs(config_path), call_timeout=call_timeout).start()
    except Exception as e:  # noqa: BLE001
        log_call(log_path, server="*", tool="*", ok=False, error=f"connect: {e}")
        return None, [], {}

    schemas: list[dict] = []
    handlers: dict = {}
    for server, tool in session.list_all_tools():
        schema = to_openai_schema(server, tool)
        schemas.append(schema)
        handlers[schema["function"]["name"]] = _make_handler(
            session, server, tool.name, risk_table, log_path
        )
    return session, schemas, handlers
