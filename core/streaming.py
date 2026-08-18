"""流式输出支持

提供 SSE 帧化与流式 fallback 生成器。

帧格式采用 OpenAI 兼容透传：数据帧原样转发 provider 的 chat.completion.chunk，
末尾发 data: [DONE]。网关自身的元数据（命中的 provider、fallback 轨迹）通过
SSE 注释行（以 `:` 开头）携带，所有 SSE 客户端（含 OpenAI SDK）一律忽略注释，
不影响透传。

fallback 策略：流式下只在“首 chunk 到达之前”允许切换 provider。首个有效 chunk
一旦产出即提交给该 provider，之后中途失败不再切换，转为吐 error 帧并结束。
"""
from __future__ import annotations

import json
from typing import Any, Callable, Iterator


def frame_sse(chunk: dict[str, Any]) -> str:
    """把一个 chunk dict 编码成 SSE 数据帧。"""
    return f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n"


def frame_done() -> str:
    """流终止帧。"""
    return "data: [DONE]\n\n"


def frame_metadata(provider: str, fallback_trace: list[dict[str, object]]) -> str:
    """以 SSE 注释行携带网关元数据（命中 provider + fallback 轨迹）。

    注释行以 `:` 开头，标准 SSE 客户端会忽略；自定义客户端可解析 `: gateway {...}`。
    """
    payload = json.dumps({"provider": provider, "fallback_trace": fallback_trace}, ensure_ascii=False)
    return f": gateway {payload}\n\n"


def frame_error(message: str) -> str:
    """OpenAI 风格的 error chunk 的 SSE 帧。"""
    chunk = {"error": {"message": message, "type": "gateway_error"}}
    return f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n"


def error_chunk(message: str) -> dict[str, Any]:
    """构造一个 error chunk dict（供生成器内部 yield，由端点统一帧化）。"""
    return {"error": {"message": message, "type": "gateway_error"}}


def stream_with_fallback(
    openers: list[tuple[str, str, Callable[[], Iterator[dict[str, Any]]]]],
    fallback_trace: list[dict[str, object]],
    state: dict[str, Any] | None = None,
) -> Iterator[dict[str, Any]]:
    """带 fallback 的流式生成器。

    参数：
        openers: [(provider, model, opener_fn), ...]，顺序即 fallback 链。
            opener_fn() 执行熔断器检查并返回 adapter.invoke_stream(...) 的迭代器；
            熔断打开/adapter 缺失等“首 chunk 前”的失败应抛异常。
        fallback_trace: 调用方传入的列表，本函数会向其追加每个被尝试 provider 的结果，
            供端点在流结束后写入 metadata 注释。
        state: 调用方传入的可变 dict；本函数会写入键 "resolved_provider"
            （最终命中的 provider 名；全部失败时为 None）。生成器无法附加属性，
            故借可变容器把结果回传给端点。

    yield：
        provider 的 chunk dict（OpenAI 兼容）或 error chunk dict。
        端点负责用 frame_sse 编码。
    """
    resolved_provider: str | None = None
    last_error = "no provider available"

    for provider, model, opener_fn in openers:
        try:
            it = opener_fn()
            first = next(it)
        except StopIteration:
            # 空流（如 provider 只回了 [DONE]）：视为成功提交，无内容产出，结束。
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
        # 已提交并完成（无论正常结束还是中途失败），都不再尝试下一个 provider。
        return

    # 所有 provider 均在首 chunk 前失败。
    if state is not None:
        state["resolved_provider"] = None
    yield error_chunk(last_error)
