"""主题词判定：不联网；本地没有 notes/ 时自动跳过（语料是 gitignore 的）"""

import pytest

from app.rag.topics import mentions_note_topic, note_topics

pytestmark = pytest.mark.skipif(not note_topics(), reason="本地没有 notes/ 语料，跳过")


def test_topics_not_empty():
    assert len(note_topics()) > 20


def test_mentions_note_topic():
    assert mentions_note_topic("上下文裁剪是按轮还是按条")
    assert mentions_note_topic("向量库什么时候该换")


def test_ignores_unrelated_question():
    assert not mentions_note_topic("今天天气怎么样")
