"""核心模块

包含网关的核心组件，如适配器、备用、防护等。
"""
# 导出公开接口
from core.adapters import (
    AdapterRegistry,
    BaseAdapter,
    DeepSeekAdapter,
    DoubaoAdapter,
    OpenAIAdapter,
    QwenAdapter,
)
from core.fallback import FallbackManager, RetryPolicy
from core.guardrails import PromptGuard
from core.metrics import TokenUsageTracker
from core.rate_limiter import TokenBucket
from core.resilience import CircuitBreaker, CircuitState
from core.routing import RoutingDecision, RoutingEngine
from core.security import TenantAuth, TenantContext

__all__ = [
    # Security
    "TenantAuth",
    "TenantContext",
    # Rate Limiting
    "TokenBucket",
    # Routing
    "RoutingEngine",
    "RoutingDecision",
    # Adapters
    "BaseAdapter",
    "OpenAIAdapter",
    "QwenAdapter",
    "DeepSeekAdapter",
    "DoubaoAdapter",
    "AdapterRegistry",
    # Resilience
    "CircuitBreaker",
    "CircuitState",
    # Fallback & Retry
    "FallbackManager",
    "RetryPolicy",
    # Metrics
    "TokenUsageTracker",
    # Guardrails
    "PromptGuard",
]

