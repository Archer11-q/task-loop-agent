"""两层模型路由：便宜模型判 [这步简不简单]，旗舰模型只接复杂推理。

分类只用便宜模型加一段固定 prompt，输出 single 词，避免路由本身太贵。
每一步都记一条日志：步骤、判定、实际用的模型、token 与耗时。
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from langchain.messages import HumanMessage, SystemMessage

from .budget import CacheStats, TokenMeter

# 固定前缀：调用方每一步都把它放在 system 最前面，DeepSeek 的前缀缓存才可能命中
BASE_SYSTEM = (
    "你是一个严谨的学习助理。回答只基于给出的材料，不编造；"
    "材料里没有的内容直接写「未记录」。输出要短，不加寒暄，不重复题目。"
)

CLASSIFY_PROMPT = (
    "判断下面这一步属于 simple 还是 complex。"
    "simple：摘录、压缩、格式整理、复制要点、改语气；"
    "complex：需要推理、规划、取舍、或写一份完整报告。"
    "只输出一个词：simple 或 complex。"
)


@dataclass
class RouteEntry:
    step: str  # 调用方传入的字符串（如：摘要）
    decision: str  # simple / complex
    model: str  # 实际使用的模型名
    reason: str
    input_tokens: int
    output_tokens: int
    seconds: float = 0.0  # 墙钟耗时


class ModelRouter:
    def __init__(self, cheap, cheap_name: str, flagship, flagship_name: str):
        self.cheap = cheap
        self.cheap_name = cheap_name
        self.flagship = flagship
        self.flagship_name = flagship_name
        self.log: list[RouteEntry] = []
        self.cache = CacheStats()
        self.meter = TokenMeter()

    def route(self, step: str, messages: list, force: str | None = None) -> tuple:
        """跑一步：先判定，再选模型；force 用于测试或强制指定"""
        started = time.time()
        decision = force or self._classify(step, messages)

        if decision == "simple":
            model, name = self.cheap, self.cheap_name
        else:
            model, name = self.flagship, self.flagship_name

        # 调用方负责把稳定前缀（BASE_SYSTEM + 材料）放在 messages 最前面，
        # 这里不再拼：前缀稳定，DeepSeek 的前缀缓存才可能命中
        reply = model.invoke(messages)

        self.cache.record(reply)
        self.meter.record(name, reply)
        usage = (reply.response_metadata or {}).get("token_usage") or {}
        entry = RouteEntry(
            step=step,
            decision=decision,
            model=name,
            reason="分类模型判定" if force is None else "强制指定",
            input_tokens=usage.get("prompt_tokens") or 0,
            output_tokens=usage.get("completion_tokens") or 0,
            seconds=time.time() - started,
        )
        self.log.append(entry)
        return reply, entry

    def _classify(self, step: str, messages: list) -> str:
        """用便宜模型做二分类；判不出来一律按复杂处理，宁可多花钱不乱答"""
        preview = "\n".join(str(m.content)[:200] for m in messages[-2:])
        reply = self.cheap.invoke(
            [
                SystemMessage(content=CLASSIFY_PROMPT),
                HumanMessage(content=f"步骤：{step}\n内容：{preview}"),
            ]
        )
        self.cache.record(reply)
        self.meter.record(self.cheap_name, reply)

        text = (reply.content or "").strip().lower()
        if "complex" in text:
            return "complex"
        if "simple" in text:
            return "simple"
        return "complex"

    def cheap_steps(self) -> list[RouteEntry]:
        return [e for e in self.log if e.decision == "simple"]
