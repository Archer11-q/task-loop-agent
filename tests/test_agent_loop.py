"""循环层：只测控制流，LLM 被 mock 掉，不发真实请求、不花钱、结果确定"""
import json

import pytest

from app.agent.loop import run
from app.exceptions import AgentMaxTurnsError
from app.llm.client import LLMReply


def reply(content="", tool_calls=None, prompt=100):
    message = {"role": "assistant", "content": content}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return LLMReply(
        message=message,
        usage={"prompt_tokens": prompt, "completion_tokens": 5}
    )


def tool_call(call_id, name, arguments="{}"):
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": arguments}
    }


class _Sent(list):
    """sent 的 list 子类：额外挂一份每轮的 tool_choice。

    不给函数对象动态塞属性——IDE 会报「在 function 中找不到引用 choices」。
    """

    def __init__(self) -> None:
        super().__init__()
        self.choices: list = []


@pytest.fixture
def fake_chat(monkeypatch):
    """按脚本依次返回 reply：记录每轮的 messages 快照与这一轮带没带 tool_choice"""

    def install(replies):
        sent = _Sent()

        def _chat(messages, tools=None, tool_choice=None):
            sent.append(list(messages))
            sent.choices.append(tool_choice)  # None = 这一轮没有强制工具
            return replies.pop(0)

        monkeypatch.setattr("app.agent.loop.chat", _chat)
        return sent

    return install


def test_run_returns_direct_answer(fake_chat):
    sent = fake_chat([reply("你好")])

    answer, messages = run("在吗", trace=False)

    assert answer == "你好"
    assert [m["role"] for m in messages] == ["system", "user", "assistant"]


def test_run_executes_tool_then_answers(todo_store, fake_chat):
    sent = fake_chat([
        reply(tool_calls=[tool_call("c1", "add_todo", '{"content":"写周报"}')]),
        reply("已添加")
    ])

    answer, messages = run("加一条写周报", trace=False)

    assert answer == "已添加"
    assert [m["role"] for m in messages] == ["system", "user", "assistant", "tool", "assistant"]

    tool_msg = messages[3]
    assert tool_msg["tool_call_id"] == "c1"
    assert json.loads(tool_msg["content"])["ok"] is True
    assert len(sent) == 2


def test_run_supports_multiple_tool_round(todo_store, fake_chat):
    fake_chat([
        reply(tool_calls=[tool_call("c1", "add_todo", '{"content":"A"}')]),
        reply(tool_calls=[tool_call("c2", "list_todos", "{}")]),
        reply("共 1 条"),
    ])

    answer, messages = run("加一条再查", trace=False)

    assert answer == "共 1 条"
    assert sum(1 for m in messages if m["role"] == "tool") == 2


def test_max_turns_raises(todo_store, fake_chat):
    """模型一直要调工具时，轮数保护必须抛异常而不是死循环"""
    fake_chat([reply(tool_calls=[tool_call("c1", "list_todos", "{}")])] * 3)

    with pytest.raises(AgentMaxTurnsError):
        run("查一下", max_turns=1, trace=False)


def test_bad_json_arguments_fed_back(todo_store, fake_chat):
    """模型给的参数不是合法json时，错误要回到模型而不是炸掉循环"""
    fake_chat([
        reply(tool_calls=[tool_call("c1", "list_todo", "not json")]),
        reply("收到错误")
    ])


def test_resume_appends_to_history(fake_chat):
    history = [
        {"role": "system", "content": "s"},
        {"role": "user", "content": "u1"},
        {"role": "assistant", "content": "a1"}
    ]
    sent = fake_chat([reply("a2")])

    answer, messages = run("u2", messages=history, trace=False)

    assert [m["role"] for m in messages] == ["system", "user", "assistant", "user", "assistant"]
    assert sent[0][-1]["content"] == "u2"
    assert len(history) == 3  # 调用方传进来的列表没被就地修改


# ---------- 事后自检 ----------
def test_selfcheck_retries_when_notes_question_not_searched(fake_chat, monkeypatch):
    """问笔记类问题却没检索：补一轮强制检索，共三次模型调用"""
    monkeypatch.setattr("app.agent.loop.execute_tool", lambda name, args: '{"found": true}')

    sent = fake_chat([
        reply("我记得是 500 字一块。"),  # 没检索就直接答
        reply(tool_calls=[tool_call("c1", "search_notes", '{"query":"切块 大小"}')]),
        reply("500 字一块 [来源: notes/06-text-chunking.md#0]"),
    ])

    answer, messages = run("我笔记里说切块多大一块？", trace=False)

    assert sent.choices[0] is None           # 正常轮不传 tool_choice
    assert sent.choices[1] is not None       # 自检重试这一轮强制检索
    assert sent.choices[2] is None           # 重试完恢复为不强制
    assert "500 字" in answer
    # 补进去的那条系统提示要留在历史里，方便下次接龙时看到
    assert any(m["role"] == "system" and "没有检索笔记" in m["content"] for m in messages)


def test_selfcheck_skips_non_notes_question(fake_chat):
    """和笔记无关的问题不额外逼一次检索（不浪费调用）"""
    sent = fake_chat([reply("现在是十点。")])

    run("现在几点了？", trace=False)

    assert sent.choices == [None]


def test_selfcheck_skips_when_search_already_used(fake_chat, monkeypatch):
    """已经检索过就直接收尾，不重复检索"""
    monkeypatch.setattr("app.agent.loop.execute_tool", lambda name, args: '{"found": true}')

    sent = fake_chat([
        reply(tool_calls=[tool_call("c1", "search_notes", '{"query":"切块"}')]),
        reply("500 字一块。"),
    ])

    run("笔记里说切块多大？", trace=False)

    assert sent.choices == [None, None]
