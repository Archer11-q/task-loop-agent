from .client import chat, embed, get_client, LLMReply

"""LLM 调度层入口：外部只从这里拿 chat / embed / get_client """

__all__ = ["chat", "embed", "get_client", "LLMReply"]
