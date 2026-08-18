"""指标：令牌使用量追踪与统计。"""
from __future__ import annotations

from typing import Any


class TokenUsageTracker:
    """记录并聚合 AI 请求的 token 用量。"""

    def __init__(self):
        self.records: list[dict[str, Any]] = []
        self.total_prompt_tokens = 0
        self.total_completion_tokens = 0
        self.total_requests = 0

    def record(
        self,
        prompt_tokens: int,
        completion_tokens: int,
        model: str | None = None,
        provider: str | None = None,
    ) -> dict[str, Any]:
        total_tokens = prompt_tokens + completion_tokens

        self.total_prompt_tokens += prompt_tokens
        self.total_completion_tokens += completion_tokens
        self.total_requests += 1

        usage = {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "model": model,
            "provider": provider,
        }
        self.records.append(usage)

        return usage

    def get_total_tokens(self) -> int:
        return self.total_prompt_tokens + self.total_completion_tokens

    def get_average_tokens_per_request(self) -> float:
        if self.total_requests == 0:
            return 0.0
        return self.get_total_tokens() / self.total_requests

    def get_summary(self) -> dict[str, Any]:
        return {
            "total_requests": self.total_requests,
            "total_prompt_tokens": self.total_prompt_tokens,
            "total_completion_tokens": self.total_completion_tokens,
            "total_tokens": self.get_total_tokens(),
            "average_tokens_per_request": self.get_average_tokens_per_request(),
        }

    def reset(self) -> None:
        self.records = []
        self.total_prompt_tokens = 0
        self.total_completion_tokens = 0
        self.total_requests = 0
