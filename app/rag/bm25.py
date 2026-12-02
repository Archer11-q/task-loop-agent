"""BM25：稀疏（词法）检索通道，补向量检索对型号、术语、专有名词不敏感的短板

中文不引 jieba：按字符 bigram 切（"上下文工程" → 上下文/下文工/文工程），无依赖且对中文稳定；英文与数字按词切。
代价：词表比分词大，个人笔记这个两级完全够用。
"""

from __future__ import annotations

import math
import re
from collections import Counter

_WORD = re.compile(r"[a-zA-Z0-9_]+")  # 英文、数字、下划线
_CJK = re.compile(r"[\u4e00-\u9fff]")  # 中文 Unicode


def tokenize(text: str) -> list[str]:
    """切成检索词项：英文/数字小写词 + 中文 bigram（单字时保留单字）。"""
    tokens = [w.lower() for w in _WORD.findall(text)]
    chars = _CJK.findall(text)
    if len(chars) == 1:
        tokens.append(chars[0])
    else:
        tokens.extend(chars[i] + chars[i + 1] for i in range(len(chars) - 1))
    return tokens


class BM25:
    """标准 BM25：

    score(D) = Σ IDF(q) · f(q,D)·(k1+1) / (f(q,D) + k1·(1-b+b·|D|/avgdl))

    k1 控制词频饱和，b 控制文档归一化（0 不做归一化，1 完全按长度惩罚）
    """

    def __init__(self, k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self._tf: list[Counter] = []  # 词频：每篇文档的词频
        self._lengths: list[int] = []  # 文档词数：每篇文档的词数
        self._df: Counter = Counter()  # 文档频率：每个词出现在几篇文档里
        self._avgdl = 0.0

    def fit(self, texts: list[str]) -> None:
        """对整批文档建词法索引（个人语料规模，重建成本可忽略）"""
        self._tf = []
        self._lengths = []
        self._df = Counter()

        for text in texts:
            tokens = tokenize(text)  # [词1，词2，...]
            tf = Counter(tokens)  # 词:频次
            self._tf.append(tf)
            self._lengths.append(len(tokens))
            self._df.update(tf.keys())  # 统计 某个词 出现在多少篇文章，如：“我”：篇数

        total = sum(self._lengths)
        self._avgdl = total / len(texts) if texts else 0.0  # 平均每篇文档的 token 数量

    def _idf(self, term: str) -> float:
        """IDF 平滑：没出现过的词给 0 分，不惩罚未登录词"""
        n = len(self._tf)  # 文档总数量
        df = self._df.get(term, 0)  # 某个词出现在多少篇文档里面
        return math.log(1 + (n - df + 0.5) / (df + 0.5))

    def scores(self, query: str) -> list[float]:
        """返回与 fit 时间序的分数；全 0 表示一个词都没命中。"""
        if not self._tf:
            return []

        terms = tokenize(query)
        k1, b = self.k1, self.b
        avgdl = self._avgdl or 1.0
        out: list[float] = []

        # 逐篇文档计算 query 的 BM25 分数
        for tf, length in zip(self._tf, self._lengths):
            score = 0.0
            for term in terms:
                f = tf.get(term)
                if not f:
                    continue
                score += self._idf(term) * f * (k1 + 1) / (
                        f + k1 * (1 - b + b * length / avgdl)
                )
            out.append(score)

        return out
