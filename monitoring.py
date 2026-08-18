"""请求监控和指标记录模块

定义请求指标的数据结构和记录功能。
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class RequestMetric:
    """请求指标数据类
    
    用于记录每一个 AI 请求的相关指标信息。
    
    属性：
        tenant_id: 租户 ID
        region: 区域信息
        provider: AI 提供商名称
        model: 使用的 AI 模型名称
        prompt_tokens: 输入令牌数量
        completion_tokens: 输出令牌数量
        total_tokens: 总令牌数量
    """
    tenant_id: str
    region: str
    provider: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class RequestMetricRecorder:
    """请求指标记录器
    
    用于记录和管理所有的请求指标数据。
    """
    
    def __init__(self):
        """初始化指标记录器"""
        # 存储所有记录的请求指标
        self.records: list[RequestMetric] = []

    def record(self, *, tenant_id: str, region: str, provider: str, model: str, prompt_tokens: int, completion_tokens: int) -> RequestMetric:
        """记录一个请求的指标信息
        
        参数：
            tenant_id: 租户 ID
            region: 区域信息
            provider: AI 提供商名称
            model: 使用的模型名称
            prompt_tokens: 输入令牌数量
            completion_tokens: 输出令牌数量
            
        返回：
            RequestMetric: 创建的请求指标对象
        """
        # 创建新的请求指标对象
        metric = RequestMetric(
            tenant_id=tenant_id,
            region=region,
            provider=provider,
            model=model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            # 计算总令牌数
            total_tokens=prompt_tokens + completion_tokens,
        )
        # 将指标添加到记录列表
        self.records.append(metric)
        return metric
