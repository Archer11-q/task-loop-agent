"""MCP 工具层回归测试：全部用假对象，不启动子进程、不联网，毫秒级跑完。"""

import json

from mcp_client import bridge
from mcp_client.session import McpCallError, McpTimeoutError


class FakeTool:
    """替代 SDK 的 Tool 对象（注意字段名是 input_schema）"""

    def __init__(self, name, description="desc", schema=None):
        self.name = name
        self.description = description
        self.input_schema = schema or {"type": "object", "properties": {}}


class FakeText:
    def __init__(self, text):
        self.text = text


class FakeResult:
    """替代 CallToolResult：content 是内容块列表"""

    def __init__(self, *texts, is_error=False):
        self.content = [FakeText(t) for t in texts]
        self.is_error = is_error


class FakeSession:
    """替代 McpSession：记录调用次数，可配置成返回结果或直接抛错"""

    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.calls = []

    def call_tool(self, server, tool, args):
        self.calls.append((server, tool, args))
        if self.error is not None:
            raise self.error
        return self.result


def make_handler(session, tool, risk, log_path):
    return bridge._make_handler(session, "todo", tool, {tool: risk}, log_path)


def read_log(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


# ---------------- schema 与结果转换 ----------------
def test_schema_renames_and_strips():
    tool = FakeTool(
        "list_todos",
        schema={"$schema": "x", "type": "object", "properties": {"a": {"type": "string"}}},
    )
    schema = bridge.to_openai_schema("todo", tool)

    assert schema["function"]["name"] == "mcp__todo__list_todos"
    assert "$schema" not in schema["function"]["parameters"]
    assert schema["function"]["parameters"]["properties"]["a"]["type"] == "string"


def test_result_text_joins_blocks():
    assert bridge.result_text(FakeResult("a", "b")) == "a\nb"


def test_result_text_empty():
    assert bridge.result_text(FakeResult()) == "（无文本结果）"


# ---------------- handler：成功 / 超时 / 不可用 ----------------
def test_success_is_wrapped_and_logged(tmp_path):
    session = FakeSession(FakeResult('{"total": 3}'))
    handler = make_handler(session, "todo_stats", "medium", tmp_path / "log.jsonl")

    out = handler()

    assert 'trust="untrusted"' in out and "todo_stats" in out
    assert session.calls == [("todo", "todo_stats", {})]
    assert read_log(tmp_path / "log.jsonl")[0]["ok"] is True


def test_timeout_becomes_structured_error(tmp_path):
    handler = make_handler(
        FakeSession(error=McpTimeoutError("5s")), "todo_stats", "medium", tmp_path / "log.jsonl"
    )

    out = handler()

    assert "timeout" in out and "不可用" in out
    assert read_log(tmp_path / "log.jsonl")[0]["error"] == "timeout"


def test_call_error_becomes_unavailable(tmp_path):
    handler = make_handler(
        FakeSession(error=McpCallError("进程没了")), "todo_stats", "medium", tmp_path / "log.jsonl"
    )

    out = handler()

    assert "unavailable" in out
    assert read_log(tmp_path / "log.jsonl")[0]["error"] == "unavailable"


# ---------------- 风险分级 ----------------
def test_high_risk_denied_without_confirmation(tmp_path, monkeypatch):
    session = FakeSession(FakeResult("ok"))
    handler = make_handler(session, "delete_todo", "high", tmp_path / "log.jsonl")
    monkeypatch.setattr(bridge, "confirm", lambda *a, **k: False)

    out = handler(todo_id=0)

    assert "needs_confirmation" in out
    assert session.calls == []  # 拒绝时根本不向下发调用
    assert read_log(tmp_path / "log.jsonl")[0]["error"] == "denied"


def test_risk_defaults_for_unknown_tool():
    table = {"list_todos": "low"}

    assert bridge.risk_of("list_todos", table) == "low"
    assert bridge.risk_of("whatever", table) == "medium"


# ---------------- 启动失败降级 ----------------
def test_build_registry_survives_start_failure(tmp_path, monkeypatch):
    cfg = tmp_path / "mcp.json"
    cfg.write_text('{"mcpServers": {}}', encoding="utf-8")
    log = tmp_path / "log.jsonl"

    class Boom:
        def __init__(self, *args, **kwargs):
            pass

        def start(self):
            raise RuntimeError("server 起不来")

    monkeypatch.setattr(bridge, "McpSession", Boom)

    session, schemas, handlers = bridge.build_registry(cfg, log_path=log)

    assert session is None and schemas == [] and handlers == {}
    assert "connect" in read_log(log)[0]["error"]
