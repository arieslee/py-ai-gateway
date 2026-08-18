"""FastAPI app for the AI gateway."""
from __future__ import annotations

import os
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from config import AppConfig
from core.resilience import CircuitBreaker
from core.security import TenantContext
from core.streaming import frame_done, frame_error, frame_metadata, frame_sse, stream_with_fallback
from services.gateway_service import GatewayService


def _load_dotenv(path: str | Path | None = None) -> None:
    """Load KEY=VALUE pairs from a .env file into the process environment.

    Variables already set in the environment take precedence and are not overridden.
    """
    env_file = Path(path) if path else Path(__file__).resolve().parent / ".env"
    if not env_file.is_file():
        return
    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if key:
            os.environ.setdefault(key, value.strip())


_load_dotenv()

app = FastAPI(title="AI Gateway", version="0.1.0")
config = AppConfig.from_env()
service = GatewayService(config)


@app.on_event("shutdown")
async def _close_key_store() -> None:
    service.key_store.close()


class ChatCompletionRequest(BaseModel):
    model: str | None = None
    messages: list[dict[str, str]] = Field(..., min_length=1)
    stream: bool = False
    response_format: dict[str, str] | None = None


class CreateApiKeyRequest(BaseModel):
    tenant_id: str = Field(..., min_length=1, description="新密钥绑定的租户 ID")
    region: str = Field(..., min_length=1, description="新密钥绑定的区域，影响路由（如 cn/us）")


async def require_tenant_context(x_api_key: str = Header(..., alias="X-API-Key")) -> TenantContext:
    try:
        context = service.authenticate(x_api_key)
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


@app.post("/v1/api-keys")
async def create_api_key(
    payload: CreateApiKeyRequest,
    x_admin_key: str | None = Header(default=None, alias="X-Admin-Key"),
) -> dict[str, str]:
    """自动生成并登记一个新的 X-API-Key。

    设置了 GATEWAY_ADMIN_KEY 时，请求必须携带匹配的 X-Admin-Key 头；
    未设置时允许匿名签发（便于本地开发）。
    """
    admin_key = os.getenv("GATEWAY_ADMIN_KEY", "").strip()
    if admin_key and x_admin_key != admin_key:
        raise HTTPException(status_code=403, detail="Invalid admin key")

    api_key = service.issue_api_key(tenant_id=payload.tenant_id, region=payload.region)
    return {"api_key": api_key, "tenant_id": payload.tenant_id, "region": payload.region}


@app.post("/v1/chat/completions")
async def chat_completions(
    payload: ChatCompletionRequest,
    context: TenantContext = Depends(require_tenant_context),
) -> dict[str, object]:
    model_name = payload.model or service.route(context).model
    decision = service.route(context, preferred_model=model_name)
    provider_key = decision.provider

    if service.registry.get(decision.model) is None:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Model '{decision.model}' is not supported. "
                f"Available models: {', '.join(service.registry.list_models())}. "
                "Models matching provider prefixes (gpt*, qwen*, deepseek*, doubao*) are accepted."
            ),
        )
    last_message = payload.messages[-1].get("content", "")
    enforced = service.validate_and_enforce_prompt(
        last_message,
        model=decision.model,
        response_format=payload.response_format,
    )

    provider_chain = _build_provider_chain(decision, provider_key)

    if payload.stream:
        return _stream_chat_completions(payload, context, decision, provider_chain, enforced)

    # 记录每个被尝试过的提供商及其结果，用于在响应报文中输出切换原因。
    fallback_trace: list[dict[str, object]] = []

    def _provider_call(provider: str, model: str, *, is_primary: bool) -> dict[str, object]:
        """调用单个提供商；每个提供商各自走熔断器，失败抛异常交给 fallback 链。"""
        adapter = service.registry.get(model)
        if adapter is None:
            fallback_trace.append({"provider": provider, "model": model, "status": "skipped", "reason": "adapter not found"})
            raise RuntimeError(f"adapter not found for {provider}/{model}")

        br = service.circuit_breakers.setdefault(
            provider,
            CircuitBreaker(failure_threshold=3, recovery_timeout=10.0),
        )
        if not br.allow_request():
            fallback_trace.append({"provider": provider, "model": model, "status": "skipped", "reason": "circuit open"})
            raise RuntimeError(f"{provider} circuit open")

        try:
            result = adapter.invoke(
                payload.messages,
                model=model,
                stream=payload.stream,
                force_json=bool(payload.response_format) or model in {"gpt-4o", "qwen-max", "deepseek-chat"},
                system_prompt="You are a production-grade AI gateway assistant." if is_primary else "Fallback due to primary provider failure.",
            )
        except Exception as exc:
            # 记录失败原因后重新抛出，交由 fallback 链尝试下一个提供商。
            fallback_trace.append({"provider": provider, "model": model, "status": "failed", "reason": str(exc)})
            raise
        br.record_success()
        fallback_trace.append({"provider": provider, "model": model, "status": "success"})
        return result

    call_chain = [
        (lambda p=p, m=m, primary=(i == 0): _provider_call(p, m, is_primary=primary))
        for i, (p, m) in enumerate(provider_chain)
    ]

    try:
        result = service.fallback_manager.execute_with_fallbacks(call_chain[0], call_chain[1:])
    except Exception as exc:
        import traceback

        traceback.print_exc()
        # 全部失败时把切换轨迹一并带出，便于排查每家失败原因。
        raise HTTPException(
            status_code=502,
            detail={"error": f"Model request failed: {exc}", "fallback_trace": fallback_trace},
        ) from exc

    # 记录实际命中（而非请求）的模型，便于排查 fallback 是否生效。
    resolved_provider = result.get("provider", decision.provider)
    resolved_model = result.get("model", decision.model)
    for p, m in provider_chain:
        if p == resolved_provider or m == resolved_model:
            decision_model_for_usage = m
            break
    else:
        decision_model_for_usage = decision.model

    usage = service.record_usage(
        tenant_id=context.tenant_id,
        region=context.region,
        provider=resolved_provider,
        model=decision_model_for_usage,
        prompt_tokens=120,
        completion_tokens=80,
    )

    return {
        "provider": resolved_provider,
        "region": context.region,
        "guardrail_prompt": enforced,
        "stream": payload.stream,
        "model": decision_model_for_usage,
        "usage": {"prompt_tokens": usage.prompt_tokens, "completion_tokens": usage.completion_tokens, "total_tokens": usage.total_tokens},
        "fallback_trace": fallback_trace,
        "response": result,
    }


def _build_provider_chain(decision, provider_key: str) -> list[tuple[str, str]]:
    """主提供商 + 路由引擎给出的备用提供商顺序，构成多级兜底链。"""
    chain: list[tuple[str, str]] = [(provider_key, decision.model)]
    for fb_provider in decision.fallback_providers or []:
        fb_model = service.routing.PROVIDER_MODELS.get(fb_provider)
        if fb_model and fb_provider != provider_key:
            chain.append((fb_provider, fb_model))
    return chain


def _stream_chat_completions(payload, context, decision, provider_chain, enforced):
    """流式分支：返回 StreamingResponse，按 OpenAI 兼容 SSE 透传 provider chunk。

    fallback 只在首 chunk 到达前生效；提交后中途失败转为 error 帧结束，不再切换。
    """
    fallback_trace: list[dict[str, object]] = []
    stream_state: dict[str, object] = {}

    def _make_opener(provider: str, model: str, *, is_primary: bool):
        def _opener():
            adapter = service.registry.get(model)
            if adapter is None:
                fallback_trace.append({"provider": provider, "model": model, "status": "skipped", "reason": "adapter not found"})
                raise RuntimeError(f"adapter not found for {provider}/{model}")

            br = service.circuit_breakers.setdefault(
                provider,
                CircuitBreaker(failure_threshold=3, recovery_timeout=10.0),
            )
            if not br.allow_request():
                fallback_trace.append({"provider": provider, "model": model, "status": "skipped", "reason": "circuit open"})
                raise RuntimeError(f"{provider} circuit open")

            it = adapter.invoke_stream(
                payload.messages,
                model=model,
                force_json=bool(payload.response_format) or model in {"gpt-4o", "qwen-max", "deepseek-chat"},
                system_prompt="You are a production-grade AI gateway assistant." if is_primary else "Fallback due to primary provider failure.",
            )
            # 首 chunk 拿到才算成功；熔断器在首 chunk 后由 stream_with_fallback 提交时记录。
            # opener 本身不在此处 record_success——交给生成器在提交后统一处理。
            return it

        return _opener

    openers = [
        (p, m, _make_opener(p, m, is_primary=(i == 0)))
        for i, (p, m) in enumerate(provider_chain)
    ]

    # 熔断器成功/失败记录需与提交时机对齐：拿到首 chunk 的 provider 视为提交成功，
    # 在生成器结束后补记 record_success（首 chunk 前的失败已在 _opener 内抛出，不会被误记）。
    chunk_gen = stream_with_fallback(openers, fallback_trace, stream_state)

    def _record_breaker_after_commit():
        """生成器提交首个 provider 后，补记其熔断器成功。"""
        resolved = stream_state.get("resolved_provider")
        if resolved:
            br = service.circuit_breakers.get(resolved)
            if br is not None:
                br.record_success()

    def _sse_generator():
        last_usage: dict[str, int] | None = None
        for chunk in chunk_gen:
            # 捕获末尾 usage 帧（OpenAI 在 stream_options.include_usage 时由最后一帧携带）。
            if isinstance(chunk, dict) and not chunk.get("error"):
                usage = chunk.get("usage")
                if isinstance(usage, dict):
                    last_usage = usage
            yield frame_sse(chunk)

        # 生成器结束后补记熔断器成功（与提交时机对齐）。
        _record_breaker_after_commit()

        resolved_provider = stream_state.get("resolved_provider") or decision.provider
        # 取末帧 usage；取不到则沿用非流式硬编码值，保持每请求一条 metrics 记录。
        prompt_tokens = last_usage.get("prompt_tokens", 120) if last_usage else 120
        completion_tokens = last_usage.get("completion_tokens", 80) if last_usage else 80
        service.record_usage(
            tenant_id=context.tenant_id,
            region=context.region,
            provider=resolved_provider,
            model=decision.model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
        )

        yield frame_metadata(resolved_provider, fallback_trace)
        yield frame_done()

    return StreamingResponse(
        _sse_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accelerate-Buffering": "no"},
    )
