"""Gateway service logic."""
from __future__ import annotations

from config import AppConfig
from core.fallback import FallbackManager, RetryPolicy
from core.guardrails import PromptGuard
from core.rate_limiter import TokenBucket
from core.resilience import CircuitBreaker
from core.routing import RoutingEngine
from core.security import TenantContext
from monitoring import RequestMetricRecorder
from providers.registry import ProviderRegistry


class GatewayService:
    """Coordinates routing, auth, rate limits, and fallback handling."""

    def __init__(self, config: AppConfig | None = None):
        self.config = config or AppConfig.from_env()
        self.auth = None
        self.routing = RoutingEngine()
        self.rate_limiter = TokenBucket(
            capacity=self.config.rate_limit_capacity,
            refill_rate=self.config.rate_limit_refill_rate,
        )
        self.guard = PromptGuard()
        self.registry = ProviderRegistry(self.config)
        self.retry_policy = RetryPolicy(max_retries=self.config.default_retry_count, backoff_seconds=0.0)
        self.fallback_manager = FallbackManager(retry_policy=self.retry_policy)
        self.circuit_breakers: dict[str, CircuitBreaker] = {}
        self.metrics = RequestMetricRecorder(log_path="logs/metrics.jsonl")

    def authenticate(self, api_key: str, tenant_map: dict[str, dict[str, str]] | None = None):
        from core.security import TenantAuth

        tenant_map = tenant_map or self.config.default_tenants
        auth = TenantAuth(tenant_map)
        return auth.authenticate(api_key)

    def issue_api_key(self, tenant_id: str, region: str) -> str:
        """签发新的 X-API-Key 并登记到默认租户映射，使其立即可用于鉴权。"""
        from core.security import ApiKeyGenerator

        generator = ApiKeyGenerator(self.config.default_tenants)
        return generator.generate(tenant_id=tenant_id, region=region)

    def route(self, context: TenantContext, preferred_model: str | None = None):
        return self.routing.route(context, preferred_model, default_model=self.config.default_model)

    def validate_and_enforce_prompt(self, message: str, *, model: str, response_format: dict[str, str] | None = None) -> str:
        force_json = bool(response_format) or model in {"gpt-4o", "qwen-max", "deepseek-chat"}
        return self.guard.enforce(message, force_json=force_json)

    def record_usage(self, *, tenant_id: str, region: str, provider: str, model: str, prompt_tokens: int, completion_tokens: int):
        return self.metrics.record(
            tenant_id=tenant_id,
            region=region,
            provider=provider,
            model=model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
        )
