# task-loop-agent

<p>
  <img alt="python" src="https://img.shields.io/badge/python-3.12%2B-blue">
  <img alt="tests" src="https://img.shields.io/badge/tests-81%20passed-brightgreen">
  <img alt="license" src="https://img.shields.io/badge/license-MIT-green">
</p>

先不依赖框架手写一套 ReAct Agent（工具注册表、上下文裁剪、会话恢复、RAG 检索、MCP 接入），
再用 LangGraph 复刻同一套循环，对照两种实现的控制流与代价。

## 亮点

- **手写循环**：`while` + 工具分发，按对话轮裁剪上下文，会话落 SQLite 可恢复
- **RAG**：分块 → 向量 + BM25 混合检索（RRF）→ 查询改写 → 带 `[来源: 路径#块号]` 作答，检索不到就弃权
- **MCP**：服务端暴露 4 个待办工具；客户端启动时自动发现并注册，带单次超时、高危确认与调用日志
- **LangGraph 版**：同一任务的工具轨迹与手写版一致；支持并行子 agent、SqliteSaver 断点、两层模型路由
- **测试**：81 条，模型、embedding、MCP 与存储全部替身化，秒级跑完

## 快速开始

```bash
git clone git@github.com:Archer11-q/task-loop-agent.git
cd task-loop-agent
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # 填模型 Key（DeepSeek 对话 + 百炼 embedding）
pytest                        # 81 passed
```

## 用法

### 对话（统一入口）

```bash
python -m scripts.run                 # 自动发现 .mcp.json，打印生效配置后进入会话
python -m scripts.run --check         # 只看配置，不进入会话
python -m scripts.run --no-mcp        # 临时关掉 MCP 工具层
```

### CLI / HTTP

```bash
python -m app.main add 买牛奶
python -m app.main list
uvicorn app.api:app --reload          # 浏览器打开 /docs 调试
```

HTTP 接口：`GET /todos`、`POST /todos`、`PUT /todos/{id}/done`、`DELETE /todos/{id}`。

### 笔记检索

```bash
python -m scripts.demo_rag 我记过哪些 embedding 的坑
python -m scripts.eval_rag --rewrite
python -m scripts.eval_rag --answer --out docs/eval/rag-report.md
```

### MCP 接入

```bash
pip install -r requirements-mcp.txt
python -m mcp_server.server                     # stdio 起服务端，静默等输入
MCP_CONFIG=.mcp.json python -m scripts.chat     # agent 侧接入
```

Claude Code 与 Inspector 的接入、排障见 [docs/mcp-usage.md](docs/mcp-usage.md)。

### LangGraph 版

```bash
python -m scripts.demo_langgraph_react          # 与手写版对照工具轨迹
python -m scripts.demo_langgraph_subagent       # 检索员 + 执行员并行，汇总写周报
python -m scripts.demo_langgraph_checkpoint     # 断点续跑与历史回放
python -m scripts.demo_langgraph_routing        # 上下文预算 / 缓存命中 / 两层路由
python -m scripts.run_graph "整理我本周的学习笔记并生成周报"   # 一条命令跑编排全流程
```

## 架构

```
scripts/run.py ──► 配置自检 + 自动发现 .mcp.json
      │
      └──► agent/loop.py ──► llm/client.py ──► DeepSeek / 百炼
                │
                ├── agent/context.py            上下文裁剪
                └── tools/ ──┬── storage/       待办（JSON / SQLite）
                             ├── rag/           检索链路
                             └── mcp_client/    MCP 工具

agent_graph/   LangGraph 版：ReAct、并行子 agent、checkpoint、分层路由
```

`loop` 不认识数据库，`tools` 不认识模型，`llm` 不认识对话历史。
一次提问大约等于 1 次模型调用 + 每次工具调用再各 1 次。

## 目录结构

```
app/           待办服务 + agent 循环 + 工具 + RAG
agent_graph/   LangGraph：ReAct、编排、子 agent、checkpoint、路由
mcp_server/    FastMCP 服务端
mcp_client/    MCP 客户端：发现、注册、超时、风险分级
scripts/       入口与演示脚本
tests/         81 条测试
docs/          设计说明、评测报告、MCP 使用说明
```

## 测试

```bash
pytest -q                              # 81 passed
pytest tests/test_agent_graph.py -v    # 只看 LangGraph 层
```

## 文档

- [docs/design.md](docs/design.md)：实现取舍
- [docs/eval/known-issues.md](docs/eval/known-issues.md)：已知瓶颈与待修项
- [docs/mcp-usage.md](docs/mcp-usage.md)：MCP 接入与环境排障
- [docs/eval/rag-report.md](docs/eval/rag-report.md)：RAG 评测报告

## License

MIT
