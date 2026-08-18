"""指标模块

收集和记录与 API 请求相关的性能指标和使用数据。
"""
from __future__ import annotations

from typing import Any


class TokenUsageTracker:
    """令牌使用追踪器
    
    记录和追踪 AI 模型请求的令牌使用情况。
    """
    
    def __init__(self):
        """初始化令牌使用追踪器"""
        # 存储所有记录的使用数据
        self.records: list[dict[str, Any]] = []
        # 累计统计数据
        self.total_prompt_tokens = 0
        self.total_completion_tokens = 0
        self.total_requests = 0
    
    def record(
        self,
        prompt_tokens: int,
        completion_tokens: int,
        model: str | None = None,
        provider: str | None = None
    ) -> dict[str, Any]:
        """记录一次令牌使用
        
        参数：
            prompt_tokens: 提示令牌数
            completion_tokens: 完成令牌数
            model: 使用的模型名称（可选）
            provider: 提供商名称（可选）
            
        返回：
            dict: 包含令牌使用信息的字典
        """
        total_tokens = prompt_tokens + completion_tokens
        
        # 更新累计统计
        self.total_prompt_tokens += prompt_tokens
        self.total_completion_tokens += completion_tokens
        self.total_requests += 1
        
        # 创建使用记录
        usage = {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "model": model,
            "provider": provider,
        }
        
        # 存储记录
        self.records.append(usage)
        
        return usage
    
    def get_total_tokens(self) -> int:
        """获取总令牌数
        
        返回：
            int: 总令牌数
        """
        return self.total_prompt_tokens + self.total_completion_tokens
    
    def get_average_tokens_per_request(self) -> float:
        """获取平均每个请求的令牌数
        
        返回：
            float: 平均令牌数
        """
        if self.total_requests == 0:
            return 0.0
        return self.get_total_tokens() / self.total_requests
    
    def get_summary(self) -> dict[str, Any]:
        """获取使用统计摘要
        
        返回：
            dict: 包含统计信息的字典
        """
        return {
            "total_requests": self.total_requests,
            "total_prompt_tokens": self.total_prompt_tokens,
            "total_completion_tokens": self.total_completion_tokens,
            "total_tokens": self.get_total_tokens(),
            "average_tokens_per_request": self.get_average_tokens_per_request(),
        }
    
    def reset(self) -> None:
        """重置所有统计数据"""
        self.records = []
        self.total_prompt_tokens = 0
        self.total_completion_tokens = 0
        self.total_requests = 0

