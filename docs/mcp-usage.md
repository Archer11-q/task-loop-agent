# MCP 接入与排障

README 只保留主线；这里放环境相关的细节。MCP 是学习线，不进产品功能。

## server 侧

必须用 `-m` 启动：按文件执行（`python mcp_server/server.py`）时 `sys.path[0]` 变成 `mcp_server/`，
`import app` 会直接失败。

```bash
fastmcp list .mcp.json          # 列出 4 个工具
fastmcp call .mcp.json list_todos
```

## Inspector（网页调试）

```bash
export npm_config_registry=https://registry.npmmirror.com   # 国内网络，否则卡在 npmjs
npx -y @modelcontextprotocol/inspector@2.17.0 .venv/bin/python -m mcp_server.server
```

Token 打印在终端里，复制整条 URL 到浏览器打开。WSL 没有 GUI 浏览器，`Opening browser...` 失败属正常。

## Claude Code

项目根的 `.mcp.json` 已配好（venv 绝对路径 + `STORAGE_BACKEND=sqlite`）：

```bash
claude mcp list        # 应显示 todo: connected
```

模型走 DeepSeek 的 Anthropic 兼容端点，配置在 `~/.claude/settings.json` 的 `env` 里。

## agent 侧

```bash
MCP_CONFIG=.mcp.json python -m scripts.chat   # 手动指定
python -m scripts.run                        # 自动发现 .mcp.json
```

- 工具名 `mcp__{server}__{tool}`
- 单次调用默认 15 秒超时（`MCP_CALL_TIMEOUT`）
- 高危工具（默认删除类）执行前要人工确认，非交互环境直接拒绝
- 每次调用写审计日志：`data/mcp_calls.jsonl`

## 常见错误

- `401 invalid_api_key`：Key 与 base_url 不配套（百炼与 DeepSeek 各有一套）
- `MCP Inspector PORT IS IN USE`：上次进程没退干净，`pkill -f inspector` 后重开
- 工具表里看不到 `mcp__` 前缀：`MCP_CONFIG` 没设，或 server 启动失败——查 `data/mcp_calls.jsonl`
  里的 `connect` 记录
