import os
from pathlib import Path

from dotenv import load_dotenv

# 仓库根
BASE = Path(__file__).resolve().parent.parent

# 本地开发：加载仓库根 .env；override=False，真实环境变量优先
load_dotenv(BASE / ".env")

# storage层开关，json存储 || SQLite存储
STORAGE_BACKEND = os.getenv("STORAGE_BACKEND", "json")

# ======================= LLM配置 =======================
LLM_API_KEY = (os.getenv("LLM_API_KEY")
               or os.getenv("DASHSCOPE_API_KEY"))

LLM_BASE_URL = (os.getenv("LLM_BASE_URL")
                or os.getenv("DASHSCOPE_BASE_URL"))

LLM_MODEL = os.getenv("LLM_MODEL") or "deepseek-flash"

# embedding 单独一套凭据：DeepSeek 没有 /embeddings 端点，向量仍走百炼
EMBEDDING_API_KEY = (os.getenv("EMBEDDING_API_KEY")
                     or os.getenv("DASHSCOPE_API_KEY")
                     or LLM_API_KEY)
EMBEDDING_BASE_URL = (os.getenv("EMBEDDING_BASE_URL")
                      or os.getenv("DASHSCOPE_BASE_URL")
                      or LLM_BASE_URL)

# ======================= agent循环 =======================
# 最大轮数，防止模型无限调工具
AGENT_MAX_TURNS = int(os.getenv("AGENT_MAX_TURNS", "8"))

# ======================= 上下文管理 =======================
CONTEXT_BUDGET_TOKENS = int(os.getenv("CONTEXT_BUDGET_TOKENS", "6000"))
KEEP_RECENT_BLOCKS = int(os.getenv("KEEP_RECENT_BLOCKS", "6"))

# ======================= RAG 检索 =======================
#  知识库语料：仓库根 NOTES.md（学习笔记，单文件）+ notes/ 目录（长笔记，可不存在）
#  覆盖方式：RAG_DOCS 用 os.pathsep 分隔多个路径
_docs_env = os.getenv("RAG_DOCS")
RAG_DOCS = (
    tuple(Path(p) for p in _docs_env.split(os.pathsep) if p.strip())
    if _docs_env
    else (BASE / "notes",)  # NOTES.md 仅作为索引页，不进语料
)

# 索引缓存：存向量与来源元数据，文件没变时不重复调 embedding
RAG_INDEX_FILE = BASE / "data" / "rag_index.json"

# embedding 用自己的客户端（EMBEDDING_API_KEY / EMBEDDING_BASE_URL），见 llm/client.get_embed_client
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL") or "qwen3.7-text-embedding"
EMBEDDING_DIM = int(os.getenv("EMBEDDING_DIM", "1024"))  # 建索引与查询必须同纬度

# 检索口径
RAG_TOP_K = int(os.getenv("RAG_TOP_K", "3"))
# 相似度下线：低于它视为「资料里没有」
RAG_MIN_SCORE = float(os.getenv("RAG_MIN_SCORE", "0.35"))

# 检索模式：vector（只用向量） | hybrid（向量 + BM25 + RRF 融合）
RAG_MODE = os.getenv("RAG_MODE", "hybrid").lower()

# 查询改写：写则多开一次模型调用，把口语问题改成检索友好 query（默认开启查询改写）
RAG_QUERY_REWRITE = os.getenv("RAG_QUERY_REWRITE", "1").lower() not in ("0", "false", "no", "")

# RRF 融合常熟：排名越大越平滑
RAG_RRF_K = int(os.getenv("RAG_RRF_K", "60"))

# BM25 参数：k1 控制词频饱和，b 控制文档长度归一化
BM25_K1 = float(os.getenv("BM25_K1", "1.5"))
BM25_B = float(os.getenv("BM25_B", "0.75"))

# 改写出的额外查询投票权重：原问题：1.0，改写句打折，避免泛化改写句把真答案挤出 top-k
RAG_EXTRA_QUERY_WEIGHT = float(os.getenv("RAG_EXTRA_QUERY_WEIGHT", "0.5"))

# ======================= MCP =======================
# MCP 工具配置；不设则不加载，测试不受影响
MCP_CONFIG = os.getenv("MCP_CONFIG")

# MCP 单次调用硬超时（秒），超时后把错误回传给模型
MCP_CALL_TIMEOUT = float(os.getenv("MCP_CALL_TIMEOUT", "15"))

# 风险覆盖表与审计日志：默认落在仓库根和 data/ 下，路径统一在这里管
MCP_RISK_FILE = os.getenv("MCP_RISK_FILE") or str(BASE / "mcp_risk.json")
MCP_LOG_FILE = os.getenv("MCP_LOG_FILE") or str(BASE / "data" / "mcp_calls.jsonl")
