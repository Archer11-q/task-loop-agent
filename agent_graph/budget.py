"""上下文预算与 DeepSeek 前缀缓存统计。

预算按三份配额切：system 恒定保留，工具结果与历史各自有上限。
裁剪顺序：先按配额丢 [旧的] 工具结果（最新一轮的必须保留），再从新到旧丢掉装不下的历史。
缓存命中率直接读 DeepSeek 返回的 prompt_cache_hit_tokens / prompt_cache_miss_tokens
"""

from __future__ import annotations

from dataclasses import dataclass

from langchain.messages import SystemMessage, ToolMessage
from langchain_core.messages import BaseMessage


def estimate_tokens(text: str) -> int:
    """粗略估算：中日韩字符约 1 token/字，其余按 4 字符 1 token"""
    text = text or ""
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    return cjk + max(1, (len(text) - cjk) // 4)


def _text(message: BaseMessage) -> str:
    """把消息内容转成字符串，非文本块统一交给 str()"""
    content = message.content
    return content if isinstance(content, str) else str(content)


@dataclass
class BudgetStats:
    total: int  # 总配额
    system: int  # system 实际占用
    tool: int  # 保留下来的工具结果占用
    history: int  # 保留下来的历史占用
    dropped: int  # 被裁掉的消息条数

    @property
    def used(self) -> int:
        return self.system + self.tool + self.history


class ContextBudget:
    """三份配额：system 15%、工具结果 35%、剩下的给历史"""

    def __init__(
            self,
            total_tokens: int = 6000,
            system_ratio: float = 0.15,
            tool_ratio: float = 0.35,
    ):
        self.total = total_tokens
        self.system_limit = int(total_tokens * system_ratio)
        self.tool_limit = int(total_tokens * tool_ratio)
        self.history_limit = total_tokens - self.system_limit - self.tool_limit

    def pack(self, messages: list[BaseMessage]) -> tuple[list[BaseMessage], BudgetStats]:
        """返回（裁剪后的消息，统计）。system 永远排第一，其余保持原顺序"""
        system = [m for m in messages if isinstance(m, SystemMessage)]
        rest = [m for m in messages if not isinstance(m, SystemMessage)]
        system_tokens = sum(estimate_tokens(_text(m)) for m in system)

        # 第一遍：工具结果从新往旧装，超出 tool_limit 的旧结果直接不要
        tool_indexes, tool_tokens = set(), 0
        all_tools = [i for i, m in enumerate(rest) if isinstance(m, ToolMessage)]
        for idx in reversed(all_tools):
            cost = estimate_tokens(_text(rest[idx]))
            if tool_tokens + cost > self.tool_limit:  # 旧工具不存下标，直接丢弃
                break
            tool_indexes.add(idx)
            tool_tokens += cost

        rest = [
            m for i, m in enumerate(rest)
            if not isinstance(m, ToolMessage) or i in tool_indexes
        ]

        # 第二遍：剩下的历史从新往旧装，装不下就整条丢弃
        left = self.total - system_tokens
        kept_indexes, history_tokens, dropped = [], 0, 0
        for idx in reversed(range(len(rest))):
            cost = estimate_tokens(_text(rest[idx]))
            if cost <= left:
                kept_indexes.append(idx)
                left -= cost
                # 工具消息已经记在 tool 里，不再累加到 history
                if not isinstance(rest[idx], ToolMessage):
                    history_tokens += cost
            else:
                dropped += 1

        kept = [rest[i] for i in sorted(kept_indexes)]
        # 被第一遍丢掉的旧工具结果也要计入 dropped，统计才不撒谎
        dropped += len(all_tools) - len(tool_indexes)
        stats = BudgetStats(
            total=self.total,
            system=system_tokens,
            tool=tool_tokens,
            history=history_tokens,
            dropped=dropped,
        )
        # system 固定队首；其余按原顺序，保证 tool_calls 与 tool 结果不被打散
        return system[:1] + kept, stats


@dataclass
class CacheStats:
    """累计前缀缓存命中/未命中 token"""

    hit: int = 0
    miss: int = 0

    def record(self, reply) -> None:
        usage = (reply.response_metadata or {}).get("token_usage") or {}
        self.hit += usage.get("prompt_cache_hit_tokens") or 0
        self.miss += usage.get("prompt_cache_miss_tokens") or 0

    @property
    def rate(self) -> float:
        total = self.hit + self.miss
        return self.hit / total if total else 0.0


class TokenMeter:
    """按模型统计输入/输出 token，用来算两层路由的成本差"""

    def __init__(self) -> None:
        self.by_model: dict[str, dict[str, int]] = {}

    def record(self, model_name: str, reply) -> None:
        usage = (reply.response_metadata or {}).get("token_usage") or {}
        row = self.by_model.setdefault(model_name, {"in": 0, "out": 0})
        row["in"] += usage.get("prompt_tokens") or 0
        row["out"] += usage.get("completion_tokens") or 0

    def cost(self, model_name: str, price_in: float, price_out: float) -> float:
        """元；价格参数单位是 元/百万 token"""
        row = self.by_model.get(model_name, {"in": 0, "out": 0})
        return row["in"] / 1e6 * price_in + row["out"] / 1e6 * price_out
