from dataclasses import dataclass, field
from openai import OpenAI
from openai.types.chat import ChatCompletionMessage

from app.config import (
    LLM_API_KEY,
    LLM_BASE_URL,
    LLM_MODEL,
    EMBEDDING_API_KEY,
    EMBEDDING_BASE_URL,
    EMBEDDING_MODEL,
    EMBEDDING_DIM,
)

"""LLM 调用层：全项目唯一创建 OpenAI 客户端的地方.
分层原因：
1.上层（agent/tools）不直接依赖openai SDK，换provider只改这一个文件；
2.只返回纯dict，message才能json.dump
3.加超时/重试/降级只动这个文件
"""

_client: OpenAI | None = None
_embed_client: OpenAI | None = None


def get_client() -> OpenAI:
    global _client
    if _client is None:
        if not LLM_API_KEY:
            raise RuntimeError(
                "未找到 API key：请设置环境变量 LLM_API_KEY 或 DASHSCOPE_API_KEY"
            )
        _client = OpenAI(api_key=LLM_API_KEY, base_url=LLM_BASE_URL)
    return _client


def get_embed_client() -> OpenAI:
    """embedding 专用客户端

       DeepSeek 没有 /embeddings 端点，向量必须继续走百炼，
       所以不能复用对话模型那套 key / base_url
    """
    global _embed_client
    if _embed_client is None:
        if not EMBEDDING_API_KEY:
            raise RuntimeError(
                "未找到 embedding key：请设置 EMBEDDING_API_KEY 或 DASHSCOPE_API_KEY"
            )
        _embed_client = OpenAI(api_key=EMBEDDING_API_KEY, base_url=EMBEDDING_BASE_URL)
    return _embed_client


def _to_message_dict(message: ChatCompletionMessage) -> dict:
    """只挑协议需要的字段回转

       转换原因：
       SDK对象不能直接放进messages传给接口，接口只认字典
       同时方便json.dumps序列化
    """
    data: dict = {"role": "assistant", "content": message.content or ""}
    if message.tool_calls:
        data["tool_calls"] = [
            {
                "id": tc.id,
                "type": "function",
                "function": {
                    "name": tc.function.name,
                    "arguments": tc.function.arguments,
                },
            }
            for tc in message.tool_calls
        ]
    return data


@dataclass
class LLMReply:
    """一次调用的结果：assistant 消息 + token用量

    usage 存 API 返回的原值(prompt_tokens/completion_tokens/total_tokens)
    """
    message: dict
    usage: dict = field(default_factory=dict)


def chat(
        messages: list[dict],
        tools: list[dict] | None = None,
        tool_choice: dict | str | None = None,
) -> LLMReply:
    """发一次chat.completions请求，返回assistant message的纯dict

       tool_choice 只在调用方明确要求时才传（例如事后自检要强制检索一次）；
       默认不传，避免把【本来能直接回答】的问题也强制调用一次工具
       暂不做重试/超时/降级
    """

    kwargs = {
        "model": LLM_MODEL,
        "messages": messages,
        "temperature": 0,  # 低温拿到稳定回复
    }
    # deepseek 默认开思考模式：带 tools 时必须回传 reasoning_content，否则 400。
    # 本项目是工具循环，不需要思维链，统一关掉
    if LLM_MODEL.startswith("deepseek"):
        kwargs["extra_body"] = {"thinking": {"type": "disabled"}}

    if tools:  # 不能把None塞给SDK
        kwargs["tools"] = tools
        if tool_choice is not None:
            kwargs["tool_choice"] = tool_choice

    resp = get_client().chat.completions.create(**kwargs)
    # resp.usage在非流式下一定有；模型/网关异常可能为None
    usage = resp.usage.model_dump() if resp.usage else {}
    return LLMReply(message=_to_message_dict(resp.choices[0].message), usage=usage)


# ============ embedding ============
# 单请求条数上限：服务端对批大小有限制，超了整批一起失败，失败还要整批重来
EMBEDDING_BATCH_SIZE = 10


def embed(texts: list[str]) -> list[list[float]]:
    """把一批文本向量化，返回与输入等长、同序的向量列表。

    放LLM：在创建客户端存rag，不碰 SDK，密钥和 base_url
    """
    vectors: list[list[float]] = []
    for start in range(0, len(texts), EMBEDDING_BATCH_SIZE):
        batch = texts[start:start + EMBEDDING_BATCH_SIZE]
        resp = get_embed_client().embeddings.create(
            model=EMBEDDING_MODEL,
            input=batch,
            dimensions=EMBEDDING_DIM,  # 维度写进索引指纹，换维度会自动重建
        )
        # 不假设返回顺序：按 index 排回去，否则 【来源】和 【文本】会错位
        vectors.extend([list(d.embedding) for d in sorted(resp.data, key=lambda d: d.index)])

    return vectors
