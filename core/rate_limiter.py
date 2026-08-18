"""速率限制模块

实现令牌桶算法，控制 API 请求的速率。
"""
from __future__ import annotations

import time


class TokenBucket:
    """令牌桶限流器
    
    实现经典的令牌桶算法，用于限制请求频率。
    桶的容量是固定的，以固定的速率填充，每个请求消耗一定数量的令牌。
    """
    
    def __init__(self, capacity: int, refill_rate: float):
        """初始化令牌桶
        
        参数：
            capacity: 桶的最大容量（令牌数）
            refill_rate: 填充速率（每秒令牌数）
        """
        self.capacity = capacity
        self.refill_rate = refill_rate
        # 初始令牌数等于容量
        self.tokens = float(capacity)
        # 上次填充的时间戳
        self.last_refill_time = time.time()
    
    def _refill(self) -> None:
        """根据经过的时间填充令牌"""
        now = time.time()
        # 计算经过的时间（秒）
        elapsed = now - self.last_refill_time
        # 计算应该添加的令牌数
        tokens_to_add = elapsed * self.refill_rate
        # 更新令牌数，不超过容量
        self.tokens = min(self.capacity, self.tokens + tokens_to_add)
        # 更新最后填充时间
        self.last_refill_time = now
    
    def consume(self, amount: int = 1) -> bool:
        """尝试消费指定数量的令牌
        
        参数：
            amount: 要消费的令牌数（默认 1）
            
        返回：
            bool: 如果成功消费返回 True，否则返回 False
        """
        # 首先填充令牌
        self._refill()
        
        # 检查是否有足够的令牌
        if self.tokens >= amount:
            # 消费令牌
            self.tokens -= amount
            return True
        else:
            # 没有足够的令牌
            return False
    
    def get_available_tokens(self) -> float:
        """获取当前可用的令牌数
        
        返回：
            float: 当前可用的令牌数
        """
        self._refill()
        return self.tokens

