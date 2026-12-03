"""引用解析与判定的单侧：不联网，直接喂造好的 hits / answer"""

from app.rag.index import Hit
from scripts.eval_rag import judge_abstain, judge_citation, judge_retrieval, parse_cites

HITS = [
    Hit("notes/01-tool-calling-and-react.md", 2, 0.8, "退出条件写在 01 的 #2，关键句在这里"),
    Hit("notes/01-tool-calling-and-react.md", 3, 0.6, "同一篇笔记的另一块，不含关键句"),
]

CASE = {
    "id": "T1",
    "match": "single",
    "expect": [{"source": "notes/01-tool-calling-and-react.md", "quote": "退出条件写在 01 的 #2"}],
}


def test_parse_cites_both_colons():
    """拆分来源的 【文件，块号】"""
    answer = "结论 [来源: notes/01-a.md#2]，补充 [来源：notes/02-b.md#0]"

    assert parse_cites(answer) == [("notes/01-a.md", 2), ("notes/02-b.md", 0)]


def test_citation_ok_same_source_extra_chunk_allowed():
    """同 source 的其他块放行（A5 那种一份笔记多块都能答题的情况）"""
    answer = "答案 [来源: notes/01-tool-calling-and-react.md#2]，另见 [来源: notes/01-tool-calling-and-react.md#3]"
    ok, note = judge_citation(CASE, answer, HITS)

    assert ok, note


def test_citation_fails_on_cross_source():
    """引用到别的笔记，即使存在块也判失败"""
    hits = HITS + [Hit("notes/09-project-rag-implementation.md", 1, 0.5, "别的笔记")]
    answer = "答案 [来源: notes/01-tool-calling-and-react.md#2] [来源: notes/09-project-rag-implementation.md#1]"

    ok, note = judge_citation(CASE, answer, hits)

    assert not ok
    assert "别的笔记" in note


def test_citation_fails_when_not_grounded():
    """引用只落在同 source 但不含关键句上；没有证据引用，判失败"""
    answer = "答案 [来源: notes/01-tool-calling-and-react.md#3]"

    ok, note = judge_citation(CASE, answer, HITS)

    assert not ok
    assert "关键句" in note


def test_citation_fails_without_any_cite():
    ok, note = judge_citation(CASE, "直接给结论，没有标来源", HITS)

    assert not ok
    assert "没有标注" in note


def test_abstain_ok():
    """解析不出任何东西，直接弃权"""
    ok, _ = judge_abstain(CASE, "资料里没有", [])

    assert ok


def test_abstain_rejects_cite():
    """弃权却还标来源，等于自相矛盾"""
    ok, note = judge_abstain(CASE, "资料里没有 [来源: notes/01-tool-calling-and-react.md#2]", HITS)

    assert not ok
    assert "引用" in note


ACCEPT_CASE = {
    "id": "T2",
    "match": "single",
    "expect": [{"source": "notes/02-context-engineering.md", "quote": "裁剪单位是**轮**不是条"}],
    # 同一事实在 08 里也写过：引用 08 不算错
    "accept": [{"source": "notes/08-project-agent-package.md", "quote": "裁剪单位是轮不是条"}],
}

ACCEPT_HITS = [
    Hit("notes/08-project-agent-package.md", 3, 0.7, "2. **裁剪单位是轮不是条**：assistant 与 tool 同进同出"),
]


def test_retrieval_accepts_alternative_source():
    ok, note = judge_retrieval(ACCEPT_CASE, ACCEPT_HITS)

    assert ok, note


def test_citation_accepts_alternative_source():
    answer = "答案 [来源: notes/08-project-agent-package.md#3]"

    ok, note = judge_citation(ACCEPT_CASE, answer, ACCEPT_HITS)

    assert ok, note
