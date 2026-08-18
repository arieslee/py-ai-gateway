"""令牌桶限流。"""
from __future__ import annotations

import time


class TokenBucket:
    """经典令牌桶：固定容量、匀速填充，每次请求消耗令牌。"""

    def __init__(self, capacity: int, refill_rate: float):
        self.capacity = capacity
        self.refill_rate = refill_rate
        self.tokens = float(capacity)
        self.last_refill_time = time.time()

    def _refill(self) -> None:
        now = time.time()
        elapsed = now - self.last_refill_time
        self.tokens = min(self.capacity, self.tokens + elapsed * self.refill_rate)
        self.last_refill_time = now

    def consume(self, amount: int = 1) -> bool:
        self._refill()
        if self.tokens >= amount:
            self.tokens -= amount
            return True
        return False

    def get_available_tokens(self) -> float:
        self._refill()
        return self.tokens
