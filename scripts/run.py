"""一条命令启动整个系统：配置自检 + 自动发现 MCP + 进入交互会话。

用法：
    python -m scripts.run            # 启动
    python -m scripts.run --check    # 只打印生效配置，不进入会话
    python -m scripts.run --no-mcp   # 临时关掉 MCP 工具层

MCP 配置默认取仓库根的 .mcp.json，可用 MCP_CONFIG 覆盖。
必须在 import app.tools 之前设好这个环境变量：工具注册表是 import 时装配的。
"""

import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def discover_mcp() -> str | None:
    """显式 MCP_CONFIG 优先，否则用仓库根的 .mcp.json（不存在就关闭 MCP）"""
    explicit = os.getenv("MCP_CONFIG")
    if explicit:
        return explicit
    default = REPO_ROOT / ".mcp.json"
    return str(default) if default.exists() else None


def _mask(key: str | None) -> str:
    """检查密钥是否配置"""
    return f"{key[:6]}…" if key else "（未设置）"


def print_summary(mcp_path: str | None) -> None:
    """打印生效配置：合并 .env 与环境变量后的最终值，排障先看这里"""
    from app.config import (
        EMBEDDING_MODEL,
        LLM_API_KEY,
        LLM_BASE_URL,
        LLM_MODEL,
        MCP_CALL_TIMEOUT,
        RAG_DOCS,
        RAG_MODE,
        RAG_MIN_SCORE,
        STORAGE_BACKEND,
    )

    print("=" * 56)
    print(f"模型      {LLM_MODEL} @ {LLM_BASE_URL}")
    print(f"密钥      {_mask(LLM_API_KEY)}")
    print(f"存储      {STORAGE_BACKEND}")
    print(f"检索      {RAG_MODE}  阈值 {RAG_MIN_SCORE}  embedding {EMBEDDING_MODEL}")
    print(f"语料      {', '.join(str(p) for p in RAG_DOCS) or '（空）'}")
    print(f"MCP       {mcp_path or '关闭'}  单次超时 {MCP_CALL_TIMEOUT:g}s")
    print("=" * 56)


def main() -> None:
    args = sys.argv[1:]

    if "--no-mcp" in args:
        os.environ.pop("MCP_CONFIG", None)  # 从当前进程的环境变量中删除改配置
    else:
        mcp_path = discover_mcp()
        if mcp_path:
            # 必须在导入 app.tools 之前设置，否则工具表已经装配完，再改无效
            os.environ["MCP_CONFIG"] = mcp_path

    print_summary(os.getenv("MCP_CONFIG"))

    if "--check" in args:
        return

    from scripts.chat import main as chat_main  # 延迟导入：这时配置已经就绪

    chat_main()


if __name__ == "__main__":
    main()
