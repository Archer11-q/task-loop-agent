"""检索对比实验：top-k取1/3/5/8 × 纯向量 / 混合检索

跑法：
    python -m scripts.eval_retrieval                 # 4 个 top-k × 2 种模式
    python -m scripts.eval_retrieval --rewrite       # 再加一列"混合 + 改写"
    python -m scripts.eval_retrieval --rewrite --out docs/eval/day16-retrieval.md

判分口径：期望来源文件是否出现在返回的 tok-k 里面（命中=1，未命中=0）。
这是”检索命中率“，不是答案相关性；后者需要 LLM 判定，留到 Day17 的可选深化。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from app.config import EMBEDDING_MODEL, RAG_MIN_SCORE, RAG_MODE, RAG_RRF_K
from app.rag.index import RagIndex, get_index
from app.rag.rewrite import rewrite_query

# 5 条真实问题 + 期望命中的笔记文件
CASES: list[tuple[str, str]] = [
    ("砍掉中间几轮对话，模型会丢掉什么", "notes/02-context-engineering.md"),
    ("两条检索通道的结果怎么合并排序", "notes/07-hybrid-search-and-query-rewriting.md"),
    ("一块切得太大会不会影响召回", "notes/06-text-chunking.md"),
    ("为什么最后没有引入专用向量数据库", "notes/05-embedding-and-vector-db.md"),
    ("循环靠什么判断可以收尾了", "notes/01-tool-calling-and-react.md"),
]

TOP_KS = (1, 3, 5, 8)
COLUMNS = ("vector", "hybrid")  # 基础两列，改写是额外一列


def hit_rank(hits, expected: str) -> int | None:
    """期望文件在结果里的名次：没进前 k 的返回 None"""
    for rank, hit in enumerate(hits, 1):
        if hit.source == expected:
            return rank
    return None


def evaluate(index: RagIndex, mode: str, k: int, rewrites: dict[str, str],
             use_rewrite: bool) -> tuple[int, list[int | None]]:
    """跑完一个（mode,k）组合，返回（命中数，每题的名次）"""
    ranks: list[int | None] = []
    for question, expected in CASES:
        # 改写只在 use_rewrite 时作为额外一路拼进去，原问题永远保留
        extra = (rewrites[question],) if use_rewrite and rewrites.get(question) else ()
        hits = index.search(question, top_k=k, mode=mode, extra_queries=extra)
        ranks.append(hit_rank(hits, expected))

    return sum(r is not None for r in ranks), ranks


def run_matrix(index: RagIndex, rewrites: dict[str, str], with_rewrite: bool):
    """基准两组永远跑；改写只多一列，不改变基准数字"""
    results = {
        (mode, k): evaluate(index, mode, k, rewrites, False)
        for mode in COLUMNS for k in TOP_KS
    }
    if with_rewrite:
        for k in TOP_KS:
            results[("hybrid+rw", k)] = evaluate(index, "hybrid", k, rewrites, True)

    return results


def render(index: RagIndex, results, with_rewrite: bool) -> str:
    """生成 markdown：汇总表 + 逐问明细 + 自动结论"""
    total = len(CASES)
    header = "| top_k | 纯向量 | 混合（BM25+向量） |" + (" 混合+改写 |" if with_rewrite else "")
    lines = [
        "# Day16 检索调优对比",
        "",
        f"- 语料：`NOTES.md` + `notes/`，{len(index.records)} 个块",
        f"- embedding：`{EMBEDDING_MODEL}`；准入阈值 `RAG_MIN_SCORE={RAG_MIN_SCORE}`",
        f"- 默认模式：`{RAG_MODE}`；RRF 常数 `k={RAG_RRF_K}`",
        f"- 用例：{total} 条真实问题，判分=期望文件是否进入 top-k",
        "- 局限：只判文件级命中，不看块内位置；语料只有几十块，存在上限效应",
        "",
        header,
        "|---:|---|---|" + ("---|" if with_rewrite else ""),
    ]
    # 汇总表：每个 top_k 一行，每格是“5 条里命中几条”
    for k in TOP_KS:
        row = (f"| {k} | {results[('vector', k)][0]}/{total} "f"| {results[('hybrid', k)][0]}/{total} |")

        if with_rewrite:
            row += f" {results[('hybrid+rw', k)][0]}/{total} |"
        lines.append(row)

    lines += ["", "## 逐问明细（top_k=3，数字是期望文件的名次，— 表示没进前 3）", "",
              "| 问题 | 期望文件 | 纯向量 | 混合 |" + (" 混合+改写 |" if with_rewrite else ""),
              "|---|---|---|---|" + ("---|" if with_rewrite else "")]

    for pos, (question, expected) in enumerate(CASES):
        # 取出当前组合下全部题目的名次列表
        cells = [results[(mode, 3)][1][pos] for mode in COLUMNS]
        if with_rewrite:
            cells.append(results[("hybrid+rw", 3)][1][pos])

        line = f"| {question} | `{expected}` |"
        line += "".join(f" {c if c else '—'} |" for c in cells)
        lines.append(line)

    lines += ["", "## 汇总（自动生成）", ""]
    for k in (1, 3, 8):
        parts = [f"纯向量 {results[('vector', k)][0]}/{total}", f"混合 {results[('hybrid', k)][0]}/{total}"]
        if with_rewrite:
            parts.append(f"混合+改写 {results[('hybrid+rw', k)][0]}/{total}")
        lines.append(f"- top_k={k}：" + "，".join(parts))
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="DAY16 检索对比实验")
    parser.add_argument("--rewrite", action="store_true", help="额外评估查询改写")
    parser.add_argument("--out", default="", help="把报告写到这个路径（markdown）")
    args = parser.parse_args()

    index = get_index()
    total = index.build()  # 走指纹缓存，语料没变就不重新 embedding
    if total == 0:
        print("知识库为空：先写 NOTES.md 或往 notes/ 放笔记", file=sys.stderr)
        raise SystemExit(1)

    # 改写只算一次，后面所有 top_k 复用同一份改写结果
    rewrites: dict[str, str] = {}
    if args.rewrite:
        for question, _ in CASES:
            rewrites[question] = rewrite_query(question)
            print(f"改写：{question} -> {rewrites[question]}")

    results = run_matrix(index, rewrites, args.rewrite)
    report = render(index, results, args.rewrite)
    print(report)

    if args.out:
        path = Path(args.out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(report, encoding="utf-8")
        print(f"报告已写入 {path}")


if __name__ == "__main__":
    main()
