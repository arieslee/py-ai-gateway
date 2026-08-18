"""重试与备用：主请求失败时按备用链切换。"""
from __future__ import annotations

import time
from typing import Any, Callable, TypeVar


T = TypeVar("T")


class RetryPolicy:
    """指数退避重试。"""

    def __init__(
        self,
        max_retries: int = 3,
        backoff_seconds: float = 1.0,
        backoff_multiplier: float = 2.0,
    ):
        self.max_retries = max_retries
        self.backoff_seconds = backoff_seconds
        self.backoff_multiplier = backoff_multiplier

    def execute(self, func: Callable[..., T], *args, **kwargs) -> T:
        last_exception = None
        wait_time = self.backoff_seconds

        for attempt in range(self.max_retries + 1):
            try:
                return func(*args, **kwargs)
            except Exception as e:
                last_exception = e
                if attempt < self.max_retries:
                    if wait_time > 0:
                        time.sleep(wait_time)
                    wait_time *= self.backoff_multiplier

        if last_exception:
            raise last_exception


class FallbackManager:
    """主请求失败时依次尝试备用请求。"""

    def __init__(self, retry_policy: RetryPolicy | None = None):
        self.retry_policy = retry_policy or RetryPolicy()

    def execute(
        self,
        primary: Callable[..., T],
        secondary: Callable[..., T],
        *,
        on_primary_failure: Callable[[Exception], None] | None = None,
    ) -> T:
        primary_exception = None

        try:
            return primary()
        except Exception as e:
            primary_exception = e
            if on_primary_failure:
                on_primary_failure(e)

        try:
            return secondary()
        except Exception as e:
            raise RuntimeError(
                f"Both primary and secondary requests failed. "
                f"Primary error: {primary_exception}, "
                f"Secondary error: {e}"
            ) from e

    def execute_with_fallbacks(
        self,
        primary: Callable[..., T],
        fallbacks: list[Callable[..., T]],
    ) -> T:
        last_exception = None

        try:
            return primary()
        except Exception as e:
            last_exception = e

        for fallback in fallbacks:
            try:
                return fallback()
            except Exception as e:
                last_exception = e
                continue

        raise RuntimeError(
            f"All requests failed. Last error: {last_exception}"
        ) from last_exception
