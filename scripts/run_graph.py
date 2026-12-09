"""一条命令跑通「提交任务 → 编排分流 → 子 agent 执行 → 产出」。

跑法：
    python -m scripts.run_graph "整理我本周的学习笔记并生成周报"
    python -m scripts.run_graph "我有几条待办" --no-mcp

输出：分流结果、产出（周报 / 对话回答）、各环节日志、checkpoint 线程号。
"""

import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    task = args[0] if args else "整理我本周的学习笔记并生成周报"

    # MCP 必须在导入 app.tools 之前决定，工具表是 import 时装配的
    if "--no-mcp" in sys.argv:
        os.environ.pop("MCP_CONFIG", None)
    else:
        default = REPO_ROOT / ".mcp.json"
        if default.exists():
            os.environ.setdefault("MCP_CONFIG", str(default))

    from scripts.run import print_summary

    print_summary(os.getenv("MCP_CONFIG"))

    from agent_graph.checkpoint import sqlite_saver, thread_config
    from agent_graph.orchestrator import build_orchestrator

    thread_id = f"d29-{abs(hash(task)) % 10000:04d}"

    # saver 的生命周期要盖住整次运行，退出 with 才关连接
    with sqlite_saver() as saver:
        graph = build_orchestrator(checkpointer=saver)
        state = graph.invoke({"task": task, "logs": []}, config=thread_config(thread_id))
        snapshot = graph.get_state(thread_config(thread_id))

    print(f"\n任务：{task}")
    print(f"分流：{state.get('route')}    线程：{thread_id}    checkpoint 下一节点：{snapshot.next}")

    report = state.get("report")
    if report:
        print("\n===== 产出的周报 =====")
        print(report)
    else:
        messages = state.get("messages") or []
        answer = messages[-1].content if messages else "（无输出）"
        print("\n===== 产出 =====")
        print(answer)

    print("\n===== 编排日志 =====")
    for entry in state.get("logs", []):
        print(f"[{entry['agent']}] {entry['output']}")

    tools = state.get("tool_trace") or []
    if tools:
        print("\n工具轨迹：" + " → ".join(item["name"] for item in tools))


if __name__ == "__main__":
    main()
