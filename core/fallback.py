"""备用管理模块

提供备用策略和重试机制，在主要请求失败时使用备用提供商。
"""
from __future__ import annotations

import time
from typing import Any, Callable, TypeVar


T = TypeVar("T")


class RetryPolicy:
    """重试策略
    
    定义重试行为，包括最大重试次数、退避算法等。
    """
    
    def __init__(
        self,
        max_retries: int = 3,
        backoff_seconds: float = 1.0,
        backoff_multiplier: float = 2.0
    ):
        """初始化重试策略
        
        参数：
            max_retries: 最大重试次数
            backoff_seconds: 初始退避时间（秒）
            backoff_multiplier: 退避时间乘数（指数退避）
        """
        self.max_retries = max_retries
        self.backoff_seconds = backoff_seconds
        self.backoff_multiplier = backoff_multiplier
    
    def execute(self, func: Callable[..., T], *args, **kwargs) -> T:
        """执行函数并在失败时重试
        
        参数：
            func: 要执行的函数
            *args: 位置参数
            **kwargs: 关键字参数
            
        返回：
            T: 函数的返回值
            
        异常：
            Exception: 如果重试次数用尽，抛出最后一个异常
        """
        last_exception = None
        wait_time = self.backoff_seconds
        
        for attempt in range(self.max_retries + 1):
            try:
                return func(*args, **kwargs)
            except Exception as e:
                last_exception = e
                
                # 如果这不是最后一次尝试，进行退避等待
                if attempt < self.max_retries:
                    if wait_time > 0:
                        time.sleep(wait_time)
                    # 更新等待时间（指数退避）
                    wait_time *= self.backoff_multiplier
        
        # 重试次数用尽，抛出最后一个异常
        if last_exception:
            raise last_exception


class FallbackManager:
    """备用管理器
    
    管理主请求失败时的备用策略，自动尝试备用提供商。
    """
    
    def __init__(self, retry_policy: RetryPolicy | None = None):
        """初始化备用管理器
        
        参数：
            retry_policy: 重试策略（可选）
        """
        self.retry_policy = retry_policy or RetryPolicy()
    
    def execute(
        self,
        primary: Callable[..., T],
        secondary: Callable[..., T],
        *,
        on_primary_failure: Callable[[Exception], None] | None = None
    ) -> T:
        """执行主请求，失败时执行备用请求
        
        参数：
            primary: 主请求函数
            secondary: 备用请求函数
            on_primary_failure: 主请求失败时的回调函数
            
        返回：
            T: 请求的返回值（来自主请求或备用请求）
            
        异常：
            Exception: 如果主请求和备用请求都失败，抛出最后的异常
        """
        primary_exception = None
        
        try:
            # 首先尝试主请求
            return primary()
        except Exception as e:
            primary_exception = e
            
            # 执行回调函数
            if on_primary_failure:
                on_primary_failure(e)
        
        # 主请求失败，尝试备用请求
        try:
            return secondary()
        except Exception as e:
            # 备用请求也失败，抛出异常
            raise RuntimeError(
                f"Both primary and secondary requests failed. "
                f"Primary error: {primary_exception}, "
                f"Secondary error: {e}"
            ) from e
    
    def execute_with_fallbacks(
        self,
        primary: Callable[..., T],
        fallbacks: list[Callable[..., T]]
    ) -> T:
        """执行主请求，失败时依次尝试备用请求列表
        
        参数：
            primary: 主请求函数
            fallbacks: 备用请求函数列表
            
        返回：
            T: 请求的返回值
            
        异常：
            Exception: 如果所有请求都失败
        """
        last_exception = None
        
        # 首先尝试主请求
        try:
            return primary()
        except Exception as e:
            last_exception = e
        
        # 依次尝试备用请求
        for fallback in fallbacks:
            try:
                return fallback()
            except Exception as e:
                last_exception = e
                continue
        
        # 所有请求都失败
        raise RuntimeError(
            f"All requests failed. Last error: {last_exception}"
        ) from last_exception

