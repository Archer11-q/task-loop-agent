"""LangGraph 层回归测试：全部用假模型与假工具，不联网、不启动子进程。"""

import json

from langchain.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END

from agent_graph import nodes
from agent_graph.budget import ContextBudget
from agent_graph.orchestrator import build_orchestrator, make_supervisor_node
from agent_graph.routing import ModelRouter


class FakeModel:
    """最简假模型：invoke 固定返回一段文本，记录调用次数"""

    def __init__(self, text: str = "ok"):
        self.text = text
        self.calls = 0

    def bind_tools(self, tools):
        return self

    def invoke(self, messages):
        self.calls += 1
        return AIMessage(content=self.text)


# ---------------- 上下文预算 ----------------
def test_budget_counts_tool_once():
    """保留下来的工具结果只能计一次：不能再算进 history"""
    messages = [
        SystemMessage(content="sys"),
        ToolMessage(content="a" * 400, tool_call_id="1"),
        HumanMessage(content="b" * 400),
    ]
    packed, stats = ContextBudget(total_tokens=1000).pack(messages)

    assert stats.tool == 100
    assert stats.history == 100       # 只算人类消息那份
    assert stats.used == 201          # 1 + 100 + 100
    assert len(packed) == 3


def test_budget_respects_total_and_drops_old_tools():
    """旧工具结果超过 tool 配额先被丢，总占用不超预算"""
    messages = [SystemMessage(content="s")]
    messages += [ToolMessage(content="a" * 400, tool_call_id=str(i)) for i in range(3)]
    messages.append(HumanMessage(content="b" * 400))

    packed, stats = ContextBudget(total_tokens=300).pack(messages)

    assert stats.tool == 100          # tool 配额 105，只装得下一条
    assert stats.used <= 300
    assert len(packed) < len(messages)


# ---------------- 节点与条件边 ----------------
def test_should_continue_goes_to_tools_or_end():
    call = {"name": "list_todos", "args": {}, "id": "c1", "type": "tool_call"}

    assert nodes.should_continue({"messages": [AIMessage(content="", tool_calls=[call])]}) == "tools"
    assert nodes.should_continue({"messages": [AIMessage(content="done")]}) == END


def test_tool_node_records_trace(monkeypatch):
    call = {"name": "list_todos", "args": {}, "id": "c1", "type": "tool_call"}
    state = {"messages": [AIMessage(content="", tool_calls=[call])]}
    monkeypatch.setattr(nodes, "execute_tool", lambda name, args: json.dumps({"count": 0}))

    out = nodes.tool_node(state)

    assert out["tool_trace"][0]["name"] == "list_todos"
    assert out["messages"][0].tool_call_id == "c1"


# ---------------- 两层路由 ----------------
def test_router_simple_goes_cheap():
    router = ModelRouter(FakeModel("simple"), "cheap", FakeModel("FLAG"), "flag")

    _, entry = router.route("摘要", [HumanMessage(content="hi")])

    assert entry.decision == "simple"
    assert entry.model == "cheap"


def test_router_complex_goes_flagship():
    router = ModelRouter(FakeModel("complex"), "cheap", FakeModel("FLAG"), "flag")

    reply, entry = router.route("写周报", [HumanMessage(content="hi")])

    assert entry.decision == "complex"
    assert entry.model == "flag"
    assert reply.content == "FLAG"


# ---------------- supervisor 分流 ----------------
def test_supervisor_keyword_route_skips_model():
    cheap = FakeModel("agent")
    out = make_supervisor_node(cheap)({"task": "整理本周学习笔记并生成周报"})

    assert out["route"] == "team"
    assert cheap.calls == 0  # 命中关键词就不问模型


def test_supervisor_model_route_for_agent():
    cheap = FakeModel("agent")
    out = make_supervisor_node(cheap)({"task": "我有几条待办"})

    assert out["route"] == "agent"
    assert cheap.calls == 1


# ---------------- 总装图能编译 ----------------
def test_orchestrator_compiles():
    fake = FakeModel("ok")
    graph = build_orchestrator(model=fake, cheap_model=fake)

    assert graph is not None
