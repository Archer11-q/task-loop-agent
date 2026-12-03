"""查询改写拆分的单侧：不联网，只测解析与去重规则"""

from app.rag.rewrite import parse_rewrites

QUESTION = "为什么有的文档一句话就能搜到，换一句话就搜不到了？"


def test_parse_rewrites_strips_numbering():
    """剔除模型输出自带的序号标记，拿到干净的改写检索句"""

    reply = "1. 文本分块 召回率 影响\n2) 命中率 下降 原因"
    assert parse_rewrites(reply, QUESTION) == ["文本分块 召回率 影响", "命中率 下降 原因"]


def test_parse_rewrites_dedupes_and_drops_original():
    """过滤原问题、去重、跳过空行，只保留一条有效改写"""

    reply = f"{QUESTION}\n1. 上下文 裁剪 单位\n1. 上下文 裁剪 单位\n\n"
    assert parse_rewrites(reply, QUESTION) == ["上下文 裁剪 单位"]


def test_parse_rewrites_caps_at_two():
    """改写结果最多保留两条，超出的直接截断"""

    reply = "a b c\nd e f\ng h i"
    assert len(parse_rewrites(reply, QUESTION)) == 2


def test_parse_rewrites_empty_reply():
    """空内容、全是空白换行的模型输出，返回空列表"""

    assert parse_rewrites("", QUESTION) == []
    assert parse_rewrites("   \n\n", QUESTION) == []
