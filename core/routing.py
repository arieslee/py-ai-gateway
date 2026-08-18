"""路由模块

根据租户上下文和偏好选择合适的 AI 模型和提供商。
"""
from __future__ import annotations

from dataclasses import dataclass

from core.security import TenantContext


@dataclass
class RoutingDecision:
    """路由决策
    
    包含路由决策的结果，指定要使用的提供商、模型和优先级。
    
    属性：
        provider: AI 提供商名称（如 'openai', 'qwen'）
        model: 推荐的模型名称
        priority: 优先级（1 为高优先级）
        fallback_providers: 备用提供商列表
    """
    provider: str
    model: str
    priority: int
    fallback_providers: list[str] | None = None


class RoutingEngine:
    """路由引擎
    
    基于租户区域和其他条件选择合适的 AI 提供商和模型。
    实现了区域感知的路由策略。
    """
    
    # 区域到提供商的映射
    REGION_PROVIDER_MAP = {
        "cn": "qwen",  # 中国区域使用阿里云通义千问
        "us": "openai",  # 美国区域使用 OpenAI
        "default": "openai",  # 默认使用 OpenAI
    }
    
    # 提供商的推荐模型
    PROVIDER_MODELS = {
        "openai": "gpt-4o",
        "qwen": "qwen-max",
        "deepseek": "deepseek-chat",
        "doubao": "doubao-pro-32k",
    }
    
    # 备用提供商顺序
    FALLBACK_PROVIDERS = {
        "openai": ["deepseek", "qwen"],
        "qwen": ["openai", "deepseek"],
        "deepseek": ["qwen", "openai"],
        "doubao": ["qwen", "openai"],
    }
    
    def route(
        self,
        context: TenantContext,
        preferred_model: str | None = None
    ) -> RoutingDecision:
        """根据租户上下文进行路由
        
        参数：
            context: 租户上下文
            preferred_model: 首选模型名称（可选）
            
        返回：
            RoutingDecision: 路由决策对象
        """
        # 根据区域选择提供商
        provider = self.REGION_PROVIDER_MAP.get(
            context.region,
            self.REGION_PROVIDER_MAP["default"]
        )
        
        # 确定模型
        if preferred_model:
            # 如果指定了首选模型，使用它
            model = preferred_model
        else:
            # 否则使用提供商的默认推荐模型
            model = self.PROVIDER_MODELS.get(provider, "gpt-4o")
        
        # 获取备用提供商列表
        fallback_providers = self.FALLBACK_PROVIDERS.get(provider, [])
        
        return RoutingDecision(
            provider=provider,
            model=model,
            priority=1,
            fallback_providers=fallback_providers
        )

