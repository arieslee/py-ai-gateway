"""路由：按租户区域选择提供商，支持模型偏好与备用链。"""
from __future__ import annotations

from dataclasses import dataclass

from core.security import TenantContext


@dataclass
class RoutingDecision:
    provider: str
    model: str
    priority: int
    fallback_providers: list[str] | None = None


class RoutingEngine:
    """区域感知路由：cn -> qwen，us -> openai，并附带备用提供商链。"""

    REGION_PROVIDER_MAP = {
        "cn": "qwen",
        "us": "openai",
        "default": "openai",
    }

    PROVIDER_MODELS = {
        "openai": "gpt-4o",
        "qwen": "qwen-max",
        "deepseek": "deepseek-chat",
        "doubao": "doubao-pro-32k",
    }

    FALLBACK_PROVIDERS = {
        "openai": ["deepseek", "qwen"],
        "qwen": ["openai", "deepseek"],
        "deepseek": ["qwen", "openai"],
        "doubao": ["qwen", "openai"],
    }

    def route(
        self,
        context: TenantContext,
        preferred_model: str | None = None,
        default_model: str | None = None,
    ) -> RoutingDecision:
        provider = self.REGION_PROVIDER_MAP.get(
            context.region,
            self.REGION_PROVIDER_MAP["default"],
        )

        if preferred_model:
            model = preferred_model
        elif default_model:
            model = default_model
        else:
            model = self.PROVIDER_MODELS.get(provider, "gpt-4o")

        fallback_providers = self.FALLBACK_PROVIDERS.get(provider, [])

        return RoutingDecision(
            provider=provider,
            model=model,
            priority=1,
            fallback_providers=fallback_providers,
        )
