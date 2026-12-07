# task-loop-agent

命令行 + HTTP 双入口的待办(Todo)服务，外加一个不依赖任何框架的手写 mini-agent。

存储后端可在 JSON 与 SQLite 之间切换；agent 侧手写 ReAct 循环、工具注册表、上下文裁剪与会话持久化。
分层原则：入口层不接触存储细节，统一通过 `storage` 接口读写。

## 功能

- 待办服务：CLI 与 REST 双入口，同一套存储抽象
- 手写 agent 循环：模型决定调工具 → 本地执行 → 结果回传 → 直到模型给出最终答案
- 6 个本地工具（待办增删查、计算、时间、笔记检索），可按需并入 MCP 工具
- 上下文管理：按对话轮裁剪；每轮落库，退出后可按会话恢复
- RAG：分块 → 向量 + BM25 混合检索（RRF）→ 带 `[来源: 文件#块号]` 作答，检索不到就弃权
- 一条命令启动；七层测试，模型 / embedding / MCP / 存储全部替身化

## 快速开始

要求 Python 3.12+（开发与验证环境：Ubuntu WSL / Python 3.14）。

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # 填入模型密钥
pytest
```

### 入口

```bash
python -m scripts.run              # 整合入口：自动发现 .mcp.json，打印生效配置
python -m scripts.run --check      # 只看配置，不进入会话
python -m scripts.run --no-mcp     # 临时关掉 MCP 工具层
python -m scripts.chat --trace     # 只跑对话入口，同时打印上下文预算面板

python -m app.main add 买牛奶      # CLI
uvicorn app.api:app --reload       # HTTP，浏览器打开 /docs 调试
```

`scripts.run` 与 `scripts.chat` 都会把每轮落库；`/exit` 或 `Ctrl+C` 退出后按会话编号恢复。

### 笔记检索（RAG）

知识库 = `notes/`（改过文件后索引按指纹自动重建；`NOTES.md` 是索引页，不进检索）。

```bash
python -m scripts.demo_rag 我记过哪些 embedding 的坑   # 只验检索，不经模型
python -m scripts.eval_rag --rewrite                   # 检索 + 改写，和不开时对比
python -m scripts.eval_rag --answer --out docs/eval/rag-report.md
```

`notes/` 为空时知识库为空，工具返回 `found=false`，agent 如实回答「资料里没有」。

### MCP（学习线）

`mcp_server/` 用 FastMCP 经 stdio 暴露 4 个待办工具（增删查 + 统计）；`mcp_client/` 让 agent 启动时
发现这些工具并注册进工具表，名字带 `mcp__{server}__` 前缀，和本地工具区分。

```bash
pip install -r requirements-mcp.txt
python -m mcp_server.server                    # 手动起 server：静默等 stdin
MCP_CONFIG=.mcp.json python -m scripts.chat    # agent 侧接入，run.py 会自动发现
```

Claude Code、Inspector 的接入与环境排障见 [docs/mcp-usage.md](docs/mcp-usage.md)。

## 测试

```bash
pytest                               # 全量 69 条，秒级
pytest tests/test_agent_loop.py -v   # 只看循环
pytest tests/test_mcp_client.py -v   # 只看 MCP 客户端层
```

模型调用、MCP 子进程、embedding 与存储全部替身化，不发真实请求。

## 架构

```
scripts/run.py  ──► 配置自检 + 自动发现 .mcp.json ──► scripts/chat.py
scripts/chat.py ──► storage_session.py ──► data/agent.db        （会话 / 消息）
      │
      └──► agent/loop.py                                        （ReAct 循环）
                │
                ├── llm/client.py ──────────► DeepSeek / 百炼 API
                ├── agent/context.py                            （上下文裁剪 / 预算）
                └── tools/__init__.py                           （注册表 + 分发）
                       │
                       ├── todo_tools.py ──► storage/ ──► data/todo.db（或 todo.json）
                       ├── builtin_tools.py                     （计算器 / 当前时间）
                       ├── rag_tool.py ──► rag/index ──► rag/embedder ──► llm/client.embed
                       └── mcp_client/ ──► .mcp.json ──► MCP server（stdio 子进程）
```

分层约束：`loop` 不认识数据库，`tools` 不认识模型，`llm` 不认识对话历史，`mcp_client` 不认识对话，
只认 server 名与工具名。

## 一次调用中的消息流转

一个提问通常产生两次模型调用——模型本身不能执行工具。

1. 带上 `system + user + 工具定义` 调用模型，返回 `assistant` 消息（`content` 为空，`tool_calls` 指明工具与参数）。
2. 本地执行工具，结果作为 `role=tool` 消息追加，`tool_call_id` 与上一步对应。
3. 再次调用模型，基于工具结果给出自然语言答案。

退出条件是「这一轮没有 `tool_calls`」，不是「`content` 非空」，所以调用次数 = 1 + 工具调用次数。

## API一览

| 方法     | 路径                 | 说明                             |
|--------|--------------------|--------------------------------|
| GET    | `/todos`           | 列出全部待办                         |
| POST   | `/todos`           | 新增（body: `{"content": "..."}`） |
| PUT    | `/todos/{id}/done` | 标记完成                           |
| DELETE | `/todos/{id}`      | 删除                             |

> 实现细节与取舍见 [docs/design.md](docs/design.md)；MCP 接入与排障见 [docs/mcp-usage.md](docs/mcp-usage.md)。
