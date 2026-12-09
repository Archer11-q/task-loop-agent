"""编排 agent 拆任务 → 检索员 / 执行员并行 → 汇总写周报。

跑法：
    python -m scripts.demo_langgraph_subagent

判据看三件事：
1. 任务被拆成「检索 + 进度统计」两路，两路子 agent 并行跑；
2. 两份日志各自只看到自己的输入字段（sees），互不串上下文；
3. 最终周报同时用到了笔记要点和待办进度。
"""

from agent_graph.dispatch import run_team

TASK = "整理我本周的学习笔记并生成周报"


def overlapped(a: dict, b: dict) -> bool:
    """两个时间区间是否相交；相交说明是同一超步并行跑的"""
    return a["start"] < b["end"] and b["start"] < a["end"]


def main() -> None:
    state = run_team(TASK)

    print(f"任务：{TASK}\n")
    print("===== 周报 =====")
    print(state["report"])

    print("\n===== 角色上下文 =====")
    by_agent = {entry["agent"]: entry for entry in state["logs"]}
    for name in ("编排", "检索员", "执行员", "写作"):
        entry = by_agent[name]
        print(f"[{name}] 可见字段={entry['sees']}")
        print(f"        输入={entry['input']}")
        print(f"        产出={entry['output']}")

    research = by_agent["检索员"]
    executor = by_agent["执行员"]
    print("\n并行：" + ("是，两个子 agent 时间区间重叠" if overlapped(research, executor) else "否"))
    print(f"隔离：检索员可见 {research['sees']}，执行员可见 {executor['sees']}")


if __name__ == "__main__":
    main()
