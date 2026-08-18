"""FastAPI app for the AI gateway."""
from __future__ import annotations

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from config import AppConfig
from core.security import TenantContext
from services.gateway_service import GatewayService

app = FastAPI(title="AI Gateway", version="0.1.0")
config = AppConfig()
service = GatewayService(config)


class ChatCompletionRequest(BaseModel):
    model: str | None = None
    messages: list[dict[str, str]] = Field(..., min_length=1)
    stream: bool = False
    response_format: dict[str, str] | None = None


async def require_tenant_context(x_api_key: str = Header(..., alias="X-API-Key")) -> TenantContext:
    try:
        context = service.authenticate(x_api_key, config.default_tenants)
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc

    if not service.rate_limiter.consume(1):
        raise HTTPException(status_code=429, detail="Rate limit exceeded")

    return context


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/v1/models")
async def list_models() -> dict[str, list[str]]:
    return {"data": service.registry.list_models()}


@app.post("/v1/chat/completions")
async def chat_completions(
    payload: ChatCompletionRequest,
    context: TenantContext = Depends(require_tenant_context),
) -> dict[str, object]:
    model_name = payload.model or service.route(context).model
    decision = service.route(context, preferred_model=model_name)
    provider_key = decision.provider

    service.circuit_breakers.setdefault(
        provider_key,
        __import__("core.resilience", fromlist=["CircuitBreaker"]).CircuitBreaker(
            failure_threshold=3, reset_timeout=10.0
        ),
    )
    breaker = service.circuit_breakers[provider_key]
    selected_adapter = service.registry.get(decision.model)
    last_message = payload.messages[-1].get("content", "")
    enforced = service.validate_and_enforce_prompt(
        last_message,
        model=decision.model,
        response_format=payload.response_format,
    )

    def primary_call() -> dict[str, object]:
        if not breaker.allow_request():
            raise RuntimeError(f"{provider_key} circuit open")

        result = selected_adapter.invoke(
            payload.messages,
            model=decision.model,
            stream=payload.stream,
            force_json=bool(payload.response_format) or decision.model in {"gpt-4o", "qwen-max", "deepseek-chat"},
            system_prompt="You are a production-grade AI gateway assistant.",
        )
        breaker.record_success()
        return result

    def fallback_call() -> dict[str, object]:
        fallback_provider = "qwen" if provider_key != "qwen" else "openai"
        fallback_decision = service.route(context, preferred_model="qwen-max" if fallback_provider == "qwen" else "gpt-4o")
        fallback_adapter = service.registry.get(fallback_decision.model)

        result = fallback_adapter.invoke(
            payload.messages,
            model=fallback_decision.model,
            stream=payload.stream,
            force_json=True,
            system_prompt="Fallback due to primary provider failure.",
        )
        breaker.record_failure()
        return result

    try:
        result = service.fallback_manager.execute(primary_call, fallback_call)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Model request failed: {exc}") from exc

    usage = service.record_usage(
        tenant_id=context.tenant_id,
        region=context.region,
        provider=result.get("provider", decision.provider),
        model=decision.model,
        prompt_tokens=120,
        completion_tokens=80,
    )

    return {
        "provider": result.get("provider", decision.provider),
        "endpoint": decision.endpoint,
        "region": context.region,
        "guardrail_prompt": enforced,
        "stream": payload.stream,
        "model": decision.model,
        "usage": {"prompt_tokens": usage.prompt_tokens, "completion_tokens": usage.completion_tokens, "total_tokens": usage.total_tokens},
        "response": result,
    }
