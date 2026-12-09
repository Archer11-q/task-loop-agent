"""上下文预算 + 前缀缓存命中统计 + 两层模型路由。

路法：
    python -m scripts.demo_langgraph_routing
判断：
1. 前缀缓存命中率（目标 >= 50%）；
2. 路由日志里至少 2 次便宜模型接管简单步骤，并给出成本对比。
"""

import json

from langchain.messages import HumanMessage, SystemMessage, ToolMessage
from langchain_deepseek import ChatDeepSeek

from agent_graph.budget import ContextBudget
from agent_graph.routing import BASE_SYSTEM, ModelRouter
from app.config import LLM_API_KEY, LLM_BASE_URL, LLM_MODEL
from app.tools import execute_tool

FLAGSHIP = "deepseek-v4-pro"
FLASH_PRICE = (2.0, 8.0)  # 元/百万 token，DeepSeek 高峰价
PRO_PRICE = (9.0, 27.0)


def build(model_name: str, thinking: bool = False):
    """建模型；默认关思考，避免简单步骤也花推理 token"""
    extra = {} if thinking else {"extra_body": {"thinking": {"type": "disabled"}}}
    return ChatDeepSeek(
        model=model_name,
        temperature=0,
        api_key=LLM_API_KEY,
        base_url=LLM_BASE_URL,
        **extra,
    )


def demo_budget() -> None:
    """构造一段长对话，看三份配额怎么裁"""
    messages = [SystemMessage(content="你是学习助理。")]
    for i in range(6):
        messages.append(HumanMessage(content=f"第 {i} 轮：" + "检索和上下文的问题" * 10))
        messages.append(
            ToolMessage(content="笔记片段：" + "检索结果" * 40, tool_call_id=f"c{i}")
        )

    budget = ContextBudget(total_tokens=1200)
    packed, stats = budget.pack(messages)

    print("===== 上下文预算 =====")
    print(
        f"配额 {stats.total} → system {stats.system} / tool {stats.tool} / "
        f"history {stats.history}，丢弃 {stats.dropped} 条"
    )
    print(f"保留 {len(packed)}/{len(messages)} 条，估算占用 {stats.used}\n")


def main() -> None:
    demo_budget()

    # 用真实笔记当材料；材料放进 system 前缀，五步共用同一段前缀
    raw = execute_tool("search_notes", {"query": "本周学习笔记 要点", "top_k": 3})
    hits = json.loads(raw).get("hits", [])
    notes = "\n\n".join(hit["text"] for hit in hits)
    material = SystemMessage(content=BASE_SYSTEM + "\n\n材料：\n" + notes[:4000])

    router = ModelRouter(build(LLM_MODEL), LLM_MODEL, build(FLAGSHIP), FLAGSHIP)
    steps = [
        ("摘要笔记", "把材料压成三句话。"),
        ("提取要点", "从材料里挑三条要点，每条一行。"),
        ("改写成列表", "把材料里的坑改写成 3 条列表。"),
        ("拟标题", "给材料拟一个 10 字以内的标题。"),
        ("写周报", "根据材料写一份 200 字以内的学习周报。"),
    ]

    print("===== 路由日志 =====")
    for step, instruction in steps:
        reply, entry = router.route(step, [material, HumanMessage(content=instruction)])
        preview = reply.content[:60].replace("\n", " ")
        print(
            f"{entry.step:<6} {entry.decision:<8} → {entry.model:<16} "
            f"in={entry.input_tokens:<5} out={entry.output_tokens:<4} {entry.seconds:.1f}s"
        )
        print(f"        {preview}…")

    cheap = router.cheap_steps()
    print(f"\n便宜模型接管：{len(cheap)} 次（判据要求 ≥2）")
    print(f"前缀缓存命中率：{router.cache.rate:.1%}（hit={router.cache.hit} miss={router.cache.miss}）")

    flash = router.meter.cost(LLM_MODEL, *FLASH_PRICE)
    pro = router.meter.cost(FLAGSHIP, *PRO_PRICE)
    total_in = sum(row["in"] for row in router.meter.by_model.values())
    total_out = sum(row["out"] for row in router.meter.by_model.values())
    all_pro = total_in / 1e6 * PRO_PRICE[0] + total_out / 1e6 * PRO_PRICE[1]

    print(f"\n成本：flash {flash:.4f} 元 + pro {pro:.4f} 元 = {flash + pro:.4f} 元")
    print(
        f"全部走旗舰约 {all_pro:.4f} 元，节省 {all_pro - (flash + pro):.4f} 元"
        "（按官网高峰价估算，以账单为准）"
    )


if __name__ == "__main__":
    main()
