"""流式输出：SSE 帧化与带 fallback 的流式生成器。

数据帧原样透传 provider 的 chat.completion.chunk，末尾发 data: [DONE]；
网关元数据（命中 provider、fallback 轨迹）走 SSE 注释行（以 `:` 开头），
标准 SSE 客户端一律忽略。流式 fallback 只在首 chunk 到达前生效，
首个有效 chunk 产出后即提交，之后中途失败转为 error 帧结束，不再切换。
"""
from __future__ import annotations

import json
from typing import Any, Callable, Iterator


def frame_sse(chunk: dict[str, Any]) -> str:
    return f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n"


def frame_done() -> str:
    return "data: [DONE]\n\n"


def frame_metadata(provider: str, fallback_trace: list[dict[str, object]]) -> str:
    """以 SSE 注释行携带元数据，自定义客户端可解析 `: gateway {...}`。"""
    payload = json.dumps({"provider": provider, "fallback_trace": fallback_trace}, ensure_ascii=False)
    return f": gateway {payload}\n\n"


def frame_error(message: str) -> str:
    chunk = {"error": {"message": message, "type": "gateway_error"}}
    return f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n"


def error_chunk(message: str) -> dict[str, Any]:
    return {"error": {"message": message, "type": "gateway_error"}}


def stream_with_fallback(
    openers: list[tuple[str, str, Callable[[], Iterator[dict[str, Any]]]]],
    fallback_trace: list[dict[str, object]],
    state: dict[str, Any] | None = None,
) -> Iterator[dict[str, Any]]:
    """带 fallback 的流式生成器。

    openers 顺序即 fallback 链；每个 opener 执行熔断器检查并返回迭代器，
    首 chunk 前的失败会抛异常触发切换。fallback_trace 由调用方传入，本函数
    追加每个 provider 的尝试结果；最终命中的 provider 写入 state["resolved_provider"]。
    yield 的是 provider 的 chunk dict 或 error chunk dict，由端点统一帧化。
    """
    resolved_provider: str | None = None
    last_error = "no provider available"

    for provider, model, opener_fn in openers:
        try:
            it = opener_fn()
            first = next(it)
        except StopIteration:
            # 空流（如 provider 只回了 [DONE]）：视为成功提交，无内容产出。
            fallback_trace.append({"provider": provider, "model": model, "status": "success"})
            resolved_provider = provider
            if state is not None:
                state["resolved_provider"] = resolved_provider
            return
        except Exception as exc:
            # 首 chunk 前失败：记轨迹，尝试下一个 provider。
            fallback_trace.append({"provider": provider, "model": model, "status": "failed", "reason": str(exc)})
            last_error = str(exc)
            continue

        # provider 自身用 error 帧报告的业务错误（如模型不存在）：视作首 chunk 前失败，可切换。
        if isinstance(first, dict) and first.get("error"):
            fallback_trace.append(
                {"provider": provider, "model": model, "status": "failed", "reason": str(first["error"])}
            )
            last_error = str(first["error"])
            continue

        # 首个有效 chunk：提交给该 provider，此后不再 fallback。
        fallback_trace.append({"provider": provider, "model": model, "status": "success"})
        resolved_provider = provider
        if state is not None:
            state["resolved_provider"] = resolved_provider
        yield first
        try:
            yield from it
        except Exception as exc:
            # 提交后中途失败：不切换，吐 error 帧结束。
            yield error_chunk(f"{provider} stream interrupted: {exc}")
        return

    # 所有 provider 均在首 chunk 前失败。
    if state is not None:
        state["resolved_provider"] = None
    yield error_chunk(last_error)
