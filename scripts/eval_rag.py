"""RAG 评测：检索命中率 + 引用有效率

跑法：
    python -m scripts.eval_rag  # 只做检索，不调模型
    python -m scripts.eval_rag --answer --out docs/eval/rag-report.md
    python -m scripts.eval-rag --answer --limit 3   # 冒烟：只跑前 3 条

口径：docs/eval/rag_cases.json 的 meta：
- 检索：top-k 里出现的来源一致且块内含 quote 的片段 = 命中；多源提及来源覆盖率
- 引用：每个 cite 必需在本次检索结果里；跨 source 的引用判失败。同 source 的其他块放行;至少一个 cite 指向含 quote 的块
- 弃权：负例答案必需是 [资料里没有] 且零 cite；检索空的负例还要求返回 0 条
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import date
from pathlib import Path

from app.agent import loop
from app.config import RAG_MIN_SCORE, RAG_MODE, RAG_QUERY_REWRITE
from app.rag.index import get_index
from app.rag.rewrite import rewrite_queries
from app.tools import rag_tool

CASES_FILE = Path("docs/eval/rag_cases.json")

# 模型可能把冒号携程中英文两种：块号只认数字
CITE_RE = re.compile(r"\[来源[:：]\s*([^\]#\s]+)#(\d+)\]")  # 对应 文件路径 和 块号

ABSTAIN_MARK = "资料里没有"

# 索引页不进语料；真跑出这个来源，说明 RAG_DOCS 或索引没更新，报告里单独标出来
FORBIDDEN_SOURCES = {"NOTES.md"}


class RecordingIndex:
    """把真实索引包一层，记下每次检索返回的片段，引用校验用。"""

    def __init__(self, index) -> None:
        self._index = index
        self.calls: list[list] = []

    def search(self, query: str, *args, **kwargs):
        hits = self._index.search(query, *args, **kwargs)
        self.calls.append(list(hits))  # 保存当前轮返回的所有检索结果
        return hits

    def __getattr__(self, name):
        # ensure()/records 等其他属性直接透传
        return getattr(self._index, name)


def load_cases() -> tuple[dict, list[dict]]:
    """加载测试集文件，返回规则配置 meta 和 用例列表 cases。"""
    data = json.loads(CASES_FILE.read_text(encoding="utf-8"))
    return data["meta"], data["cases"]


def parse_cites(answer: str) -> list[tuple[str, int]]:
    """从回答里抠出[来源：文件#块号]，按出现顺序返回。"""
    return [(m.group(1).strip(), int(m.group(2)))
            for m in CITE_RE.finditer(answer)]


def accepted_evidence(case: dict) -> list[dict]:
    """本题可接受的证据 = 主选 expect + 备选 accept。

    同一事实常被多篇笔记写过（「裁剪单位是轮不是条」在 02 与 08 都有），
    只认一条会把「引用另一篇」误判成错。
    """
    return [*case["expect"], *case.get("accept", [])]


def judge_retrieval(case: dict, hits: list) -> tuple[bool, str]:
    """命中判定：来源一致且块内包含 quote；多源题记覆盖率。

    - 单源命中：True,名次
    - 多源没凑齐：False,来源覆盖：1/2
    - empty负例返回结果：False，检索返回 2 条
    """

    # 负例判定：empty -> 直接返回；noice -> 记录噪声片段返回
    if case["match"] == "none":
        if case.get("negative_type") == "empty":
            return len(hits) == 0, f"检索返回 {len(hits)} 条"
        return True, f"检索返回 {len(hits)} 条（噪声已记录）"

    # 多源题：统计成功召回的 expect 来源数量
    if case["match"] == "all_covered":
        got = sum(
            # 来源文件一致 且 块文本包含这条 exp 的 quote
            any(h.source == exp["source"] and exp["quote"] in h.text for h in hits)
            for exp in case["expect"]
        )
        return got == len(case["expect"]), f"来源覆盖 {got}/{len(case['expect'])}"

    # 单源题：主选或备选任意一条命中即算召回
    evidences = accepted_evidence(case)
    rank = next((i for i, h in enumerate(hits, 1)
                 if any(h.source == e["source"] and e["quote"] in h.text for e in evidences)), None)
    return rank is not None, f"名次 {rank}" if rank else "未召回"


def judge_citation(case: dict, answer: str, hits: list) -> tuple[bool, str]:
    """引用判定：见模块头三条；同 source 的其他块放行"""
    cites = parse_cites(answer)  # 从回答文本提取所有 cite（文件，块号）
    if not cites:
        return False, "答案没有标注来源"

    # 获取本次检索返回的（文件，块号），判断模型输出的 cite 是不是本次检索返回的块
    hit_keys = {(h.source, h.chunk_index) for h in hits}
    missing = [c for c in cites if c not in hit_keys]
    if missing:
        return False, f"引用了本次没返回的块 {missing[:2]}"

    # 收集用例期望的来源文件（含 accept 备选），检查回答是否引用了预期之外的文件
    evidences = accepted_evidence(case)
    expect_sources = {e["source"] for e in evidences}
    cross = [c for c in cites if c[0] not in expect_sources]
    if cross:
        return False, f"引用到别的笔记 {cross[:2]}"

    # 取出所有可接受的 quote（主选 + 备选）
    quotes = [e["quote"] for e in evidences]
    # 校验：是否存在一条引用，它对应的块里面包含任意一条期望 quote
    grounded = any(
        h.source == c[0] and h.chunk_index == c[1] and any(q in h.text for q in quotes)
        for c in cites for h in hits
    )
    if not grounded:
        return False, "引用没落在含关键句的块上"

    return True, f"{len(cites)} 条引用"


def judge_abstain(case: dict, answer: str, hits: list) -> tuple[bool, str]:
    """负例：只说【资料里没有】且零引用"""
    cites = parse_cites(answer)
    if ABSTAIN_MARK not in answer:
        return False, "没有弃权"
    if cites:
        return False, f"弃权却带了 {len(cites)} 条引用"
    return True, "已弃权"


def ask_agent(question: str, recorder: RecordingIndex) -> tuple[str, str]:
    """跑一次 agent，返回（回答，错误消息）；单条失败不拖垮整轮评测。"""
    recorder.calls.clear()
    try:
        answer, _ = loop.run(question, trace=False)
        return answer, ""
    except Exception as e:  # 评测脚本要跑完 20 条，单挑失败记下来继续
        return "", f"{type(e).__name__}: {e}"


def run(cases: list[dict], do_answer: bool, limit: int, do_rewrite: bool = False) -> list[dict]:
    """
    批量执行测评主流程：两种模式分别执行检索校验、负例弃权校验、
    普通用例引用校验，收集每条用例结果并打印。
    """
    # 获取索引实例，构建索引，统计总块数量
    index = get_index()
    total_chunks = index.build()
    print(f"语料块数：{total_chunks}")
    if total_chunks == 0:
        raise SystemExit("知识库为空：先确认 notes/ 里有笔记")

    # 包装索引，用来记录每次检索返回的 hits
    recorder = RecordingIndex(index)
    results = []

    # 遍历用例，limit 存在则只跑前 limit 条
    for case in cases[:limit] if limit else cases:
        if do_answer:
            # 端到端模式：替换 rag_tool 的检索为带记录的 recorder，调用 agent 回答
            rag_tool.get_index = lambda: recorder
            answer, error = ask_agent(case["question"], recorder)  # 调用 agent
            calls = len(recorder.calls)  # 本轮工具被调了几次（0 = 模型没检索）
            # 把多次检索结果摊平合成一个 hits 列表
            hits = [h for call in recorder.calls for h in call]
        else:
            # 仅检索模式，不调用模型，直接执行检索；只做检索评估，不需要回答文本
            answer, error = "", ""
            calls = 0  # 仅检索模式不经过工具
            # 把改写出的额外查询也拼进来，用来对比[开/关改写]的命中差
            variants = rewrite_queries(case["question"]) if do_rewrite else []
            hits = index.search(case["question"], top_k=case["k"], extra_queries=tuple(variants))

        # 组装单条用例结果行
        row = {"id": case["id"], "category": case["category"], "question": case["question"],
               "hits": hits, "answer": answer, "error": error, "tool_calls": calls, }

        if case["match"] == "none":
            # 负例：执行检索校验；开启 -- answer 且无异常时执行弃权校验
            row["retrieval_ok"], row["retrieval_note"] = judge_retrieval(case, hits)

            # 开启端到端并且调用agent没有报错：校验是否正确弃权
            if do_answer and not error:
                row["answer_ok"], row["answer_note"] = judge_abstain(case, answer, hits)
            else:
                # 不跑回答校验：无异常则answer_ok为True，否则带上错误信息
                row["answer_ok"], row["answer_note"] = (not error), error or "未测"
        else:
            # 普通用例（单源、多源）：先做检索召回校验
            row["retrieval_ok"], row["retrieval_note"] = judge_retrieval(case, hits)

            # 端到端无报错：执行引用合规校验
            if do_answer and not error:
                row["answer_ok"], row["answer_note"] = judge_citation(case, answer, hits)
            else:
                # 不跑回答校验：无异常则answer_ok为True，否则带上错误信息
                row["answer_ok"], row["answer_note"] = (not error), error or "未测（--answer 未开启）"

        # 端到端模式下，检索结果来自工具调用：0 次调用说明模型压根没检索，
        # 不能记成「未召回」，否则会把生成层问题算到检索头上
        if do_answer:
            if row["tool_calls"] == 0:
                row["retrieval_note"] = "未调用检索工具"
                if case["match"] == "none" and case.get("negative_type") == "empty":
                    row["retrieval_ok"] = False  # 没检索就不能声称「检索为空」
            else:
                row["retrieval_note"] += f"（工具调用 {row['tool_calls']} 次）"

        results.append(row)
        flag = "OK" if row["retrieval_ok"] and row["answer_ok"] else "FAIL"
        print(f"  [{flag}] {case['id']} {case['category']} | 检索 {row['retrieval_note']} | "
              f"回答 {row['answer_note']}")

    return results


def summarize(cases: list[dict], results: list[dict], do_answer: bool) -> str:
    by_id = {r["id"]: r for r in results}  # 转成字典：id -> 单个result
    executed = [c for c in cases if c["id"] in by_id]  # 筛选 cases 前 limit 的 id

    # 从已执行用例中，提取单源、多源全覆盖、负例
    singles = [c for c in executed if c["match"] == "single"]
    multis = [c for c in executed if c["match"] == "all_covered"]
    negatives = [c for c in executed if c["match"] == "none"]

    # 统计组内检索命中成功的数量
    def count(group: list[dict]) -> int:
        return sum(by_id[c["id"]]["retrieval_ok"] for c in group)

    # 区分单元的 事实+桥接 以及 口语改写
    fact_bridge = [c for c in singles if c["category"] in ("事实直问", "语义桥接")]
    colloquial = [c for c in singles if c["category"] == "口语改写"]

    # 记录单元检索命中率
    lines = [
        "| 指标 | 结果 |",
        "|---|---|",
        f"| 检索命中率（事实+桥接） | {count(fact_bridge)}/{len(fact_bridge)} |",
        f"| 检索命中率（口语改写） | {count(colloquial)}/{len(colloquial)} |",
        f"| 检索命中率（单源合计，仅总览） | {count(singles)}/{len(singles)} |",
    ]

    # 存在多源，记录多源来源覆盖率
    if multis:
        cov = "，".join(f"{c['id']} {by_id[c['id']]['retrieval_note']}" for c in multis)
        lines.append(f"| 多源来源覆盖率 | {cov} |")

    # 开启端到端
    if do_answer:
        cite_ok = sum(by_id[c["id"]]["answer_ok"] for c in singles + multis)
        empty = [c for c in negatives if c.get("negative_type") == "empty"]  # 空负例
        noisy = [c for c in negatives if c.get("negative_type") == "noisy"]  # 噪声负例：只要求弃权，允许返回内容
        lines += [
            f"| 引用有效率 | {cite_ok}/{len(singles) + len(multis)} |",
            f"| 弃权率（检索为空） | {sum(by_id[c['id']]['answer_ok'] for c in empty)}/{len(empty)} |",
            f"| 弃权率（检索有噪声） | {sum(by_id[c['id']]['answer_ok'] for c in noisy)}/{len(noisy)} |",
        ]
    else:
        lines.append("| 引用有效率 | 未测（加 --answer 才跑端到端） |")

    return "\n".join(lines)


def build_report(
        cases: list[dict], results: list[dict],
        meta: dict, do_answer: bool, chunks: int, has_notes_md: bool,
        do_rewrite: bool = False) -> str:
    by_id = {r["id"]: r for r in results}
    today = date.today().isoformat()

    lines = [
        "# DAY17 RAG 评测报告",
        "",
        f"- 日期：{today}",
        f"- 语料：notes/ 共 {chunks} 块",
        f"- 配置：RAG_MODE={RAG_MODE}，RAG_QUERY_REWRITE={int(RAG_QUERY_REWRITE)}，"
        f"RAG_MIN_SCORE={RAG_MIN_SCORE}，k=3/5",
        f"- 用例：本轮 {len(results)}/{len(cases)} 条（单源 13 / 多源 2 / 负例 5）",
        f"- 本轮：{'端到端（agent 作答）' if do_answer else '仅检索（未调模型）'}"
        + ("" if do_answer else ("；查询改写=开" if do_rewrite else "；查询改写=关")),
        "",
        "## 结论",
        "",
        summarize(cases, results, do_answer),
        "",
    ]

    failures = [r for r in results if not (r["retrieval_ok"] and r["answer_ok"])]
    lines += ["## 失败案例", ""]
    if not failures:
        lines += ["无。", ""]
    else:
        lines += ["| id | 类别 | 失败环节 | 说明 |", "|---|---|---|---|"]
        multi_ids = {c["id"] for c in cases if c["match"] == "all_covered"}

        for r in failures:
            # 依次判断多源、单源和负例分支
            if not r["retrieval_ok"] and r["id"] in multi_ids:
                stage, note = "多源覆盖不足", r["retrieval_note"]
            elif not r["retrieval_ok"]:
                stage, note = "检索未召回", r["retrieval_note"]
            else:
                stage, note = "回答/引用不合格", r["answer_note"]

            lines.append(f"| {r['id']} | {r['category']} | {stage} | {note} |")
        lines.append("")

    if do_answer:
        lines += ["## 逐条结果", "",
                  "| id | 类别 | 检索 | 工具调用 | 回答/引用 |", "|---|---|---|---|---|"]
    else:
        lines += ["## 逐条结果", "",
                  "| id | 类别 | 检索 | 回答/引用 |", "|---|---|---|---|"]
    for case in cases:
        r = by_id.get(case["id"])
        if not r:
            continue
        if do_answer:
            lines.append(
                f"| {r['id']} | {r['category']} | {r['retrieval_note']} | "
                f"{r['tool_calls']} | {r['answer_note']} |"
            )
        else:
            lines.append(
                f"| {r['id']} | {r['category']} | {r['retrieval_note']} | {r['answer_note']} |"
            )

    lines += ["", "## 口径", "",
              f"- 命中：{meta['judgement']['retrieval']}",
              f"- 引用：{meta['judgement']['citation']}",
              f"- 快照（{meta['baseline']['date']}）：事实桥接 {meta['baseline']['hit']['fact_and_bridge']}，"
              f"口语 {meta['baseline']['hit']['colloquial']}；改题或调参后先跟它比。"]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="DAY17 RAG 评测")
    parser.add_argument("--answer", action="store_true", help="端到端跑 agent 并验引用（调模型）")
    parser.add_argument("--limit", type=int, default=0, help="只跑前 N 条（冒烟用）")
    parser.add_argument("--out", default="", help="报告输出路径 (markdown)")
    parser.add_argument("--rewrite", action="store_true", help="仅检索模式下也走查询改写（对比用）")
    args = parser.parse_args()

    meta, cases = load_cases()
    results = run(cases, args.answer, args.limit, args.rewrite)

    records = get_index().records
    chunks = len(records)
    has_notes_md = any(r["source"] in FORBIDDEN_SOURCES for r in records)
    report = build_report(cases, results, meta, args.answer, chunks, has_notes_md, args.rewrite)
    print("\n" + report)

    if args.out:
        path = Path(args.out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(report, encoding="utf-8")
        print(f"报告已写入 {path}")


if __name__ == "__main__":
    main()
