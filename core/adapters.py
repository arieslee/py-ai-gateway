"""适配器：为各 AI 提供商提供统一接口。"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Iterator


class BaseAdapter(ABC):
    """所有提供商适配器的基类。"""

    def __init__(self, api_key: str, base_url: str, timeout_seconds: float = 10.0, proxy_url: str = ""):
        self.api_key = api_key
        self.base_url = base_url
        self.timeout_seconds = timeout_seconds
        self.proxy_url = proxy_url
        self.provider_name = self.__class__.__name__

    def _build_request_kwargs(self, payload: dict[str, Any]) -> dict[str, Any]:
        """构造发给 provider 的 httpx 请求参数（url/headers/body/proxy/timeout）。

        invoke 与 invoke_stream 共用，避免两处重复拼装。
        """
        import httpx

        if not self.base_url:
            raise RuntimeError(f"{self.provider_name}: missing provider base_url")
        if not self.api_key:
            raise RuntimeError(
                f"{self.provider_name}: missing api_key, set the provider API key "
                f"(e.g. {self.provider_name.removesuffix('Adapter').upper()}_API_KEY) and restart the gateway"
            )

        url = self.base_url.rstrip("/") + "/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        request_kwargs: dict[str, Any] = {"url": url, "json": payload, "headers": headers, "timeout": self.timeout_seconds}
        if self.proxy_url:
            request_kwargs["proxy"] = self.proxy_url
        return request_kwargs

    def invoke(self, messages: list[dict[str, str]], **kwargs) -> dict[str, Any]:
        import httpx

        payload = self.format_request(messages, **kwargs)
        request_kwargs = self._build_request_kwargs(payload)

        response = httpx.post(**request_kwargs)
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            detail = response.text
            raise RuntimeError(f"{self.provider_name} request failed ({response.status_code}): {detail}") from exc

        return self.parse_response(response.json())

    def invoke_stream(self, messages: list[dict[str, str]], **kwargs) -> Iterator[dict[str, Any]]:
        """流式请求，按 OpenAI 兼容 SSE 协议逐帧 yield chunk dict。

        HTTP 错误在首 chunk 前即抛出，便于上层在提交给客户端前做 fallback 切换。
        """
        import httpx

        payload = self.format_request(messages, **kwargs)
        payload["stream"] = True
        # 请求 provider 在流末尾返回 usage 帧，供网关记录真实 token 用量。
        payload.setdefault("stream_options", {"include_usage": True})
        request_kwargs = self._build_request_kwargs(payload)

        # httpx.stream 进入上下文时才真正发送请求；raise_for_status 在首字节前校验状态码，
        # 4xx/5xx 在此抛出，正好落在 fallback 的"首 chunk 前"窗口内。
        with httpx.stream("POST", **request_kwargs) as response:
            try:
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                detail = response.read().decode("utf-8", errors="replace")
                raise RuntimeError(f"{self.provider_name} request failed ({response.status_code}): {detail}") from exc

            for line in response.iter_lines():
                if not line or line.startswith(":"):
                    # 空行（帧分隔）或 SSE 注释（provider 心跳），跳过。
                    continue
                if line.startswith("data:"):
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    import json

                    yield json.loads(data)

    @abstractmethod
    def format_request(self, messages: list[dict[str, str]], **kwargs) -> dict[str, Any]:
        """格式化请求数据。"""

    @abstractmethod
    def parse_response(self, response: dict[str, Any]) -> dict[str, Any]:
        """解析响应数据为统一格式。"""


class OpenAIAdapter(BaseAdapter):
    """OpenAI 适配器。"""

    SUPPORTED_MODELS = [
        "gpt-4",
        "gpt-4o",
        "gpt-4-turbo",
        "gpt-3.5-turbo",
        "gpt-5.5",
    ]

    def format_request(self, messages: list[dict[str, str]], **kwargs) -> dict[str, Any]:
        return {
            "model": kwargs.get("model", "gpt-4o"),
            "messages": messages,
            "temperature": kwargs.get("temperature", 0.7),
            "max_tokens": kwargs.get("max_tokens", 2048),
            "top_p": kwargs.get("top_p", 1.0),
            "frequency_penalty": kwargs.get("frequency_penalty", 0.0),
            "presence_penalty": kwargs.get("presence_penalty", 0.0),
        }

    def parse_response(self, response: dict[str, Any]) -> dict[str, Any]:
        return {
            "provider": "openai",
            "model": response.get("model"),
            "text": response.get("choices", [{}])[0].get("message", {}).get("content", ""),
            "tokens": {
                "prompt": response.get("usage", {}).get("prompt_tokens", 0),
                "completion": response.get("usage", {}).get("completion_tokens", 0),
                "total": response.get("usage", {}).get("total_tokens", 0),
            },
        }


class QwenAdapter(BaseAdapter):
    """阿里云通义千问适配器。"""

    SUPPORTED_MODELS = [
        "qwen-max",
        "qwen-plus",
        "qwen-turbo",
        "qwen-long",
    ]

    def format_request(self, messages: list[dict[str, str]], **kwargs) -> dict[str, Any]:
        return {
            "model": kwargs.get("model", "qwen-max"),
            "messages": messages,
            "temperature": kwargs.get("temperature", 0.7),
            "max_tokens": kwargs.get("max_tokens", 2048),
            "top_p": kwargs.get("top_p", 1.0),
        }

    def parse_response(self, response: dict[str, Any]) -> dict[str, Any]:
        # 兼容 OpenAI-compatible 与原生 DashScope 两种格式。
        text = (
            response.get("choices", [{}])[0].get("message", {}).get("content", "")
            or response.get("output", {}).get("text", "")
        )
        return {
            "provider": "qwen",
            "model": response.get("model"),
            "text": text,
            "tokens": {
                "prompt": response.get("usage", {}).get("prompt_tokens", 0),
                "completion": response.get("usage", {}).get("completion_tokens", 0),
                "total": response.get("usage", {}).get("total_tokens", 0),
            },
        }


class DeepSeekAdapter(BaseAdapter):
    """DeepSeek 适配器。"""

    SUPPORTED_MODELS = [
        "deepseek-chat",
        "deepseek-coder",
        "deepseek-v4-flash",
    ]

    def format_request(self, messages: list[dict[str, str]], **kwargs) -> dict[str, Any]:
        return {
            "model": kwargs.get("model", "deepseek-chat"),
            "messages": messages,
            "temperature": kwargs.get("temperature", 0.7),
            "max_tokens": kwargs.get("max_tokens", 2048),
            "top_p": kwargs.get("top_p", 1.0),
        }

    def parse_response(self, response: dict[str, Any]) -> dict[str, Any]:
        return {
            "provider": "deepseek",
            "model": response.get("model"),
            "text": response.get("choices", [{}])[0].get("message", {}).get("content", ""),
            "tokens": {
                "prompt": response.get("usage", {}).get("prompt_tokens", 0),
                "completion": response.get("usage", {}).get("completion_tokens", 0),
                "total": response.get("usage", {}).get("total_tokens", 0),
            },
        }


class DoubaoAdapter(BaseAdapter):
    """抖音豆包适配器。"""

    SUPPORTED_MODELS = [
        "doubao-pro-32k",
        "doubao-lite-4k",
    ]

    def format_request(self, messages: list[dict[str, str]], **kwargs) -> dict[str, Any]:
        return {
            "model": kwargs.get("model", "doubao-pro-32k"),
            "messages": messages,
            "temperature": kwargs.get("temperature", 0.7),
            "max_tokens": kwargs.get("max_tokens", 2048),
        }

    def parse_response(self, response: dict[str, Any]) -> dict[str, Any]:
        return {
            "provider": "doubao",
            "model": response.get("model"),
            "text": response.get("choices", [{}])[0].get("message", {}).get("content", ""),
            "tokens": {
                "prompt": response.get("usage", {}).get("prompt_tokens", 0),
                "completion": response.get("usage", {}).get("completion_tokens", 0),
                "total": response.get("usage", {}).get("total_tokens", 0),
            },
        }


class AdapterRegistry:
    """模型到适配器的映射注册表。"""

    MODEL_ADAPTER_MAP = {
        "gpt-4": OpenAIAdapter,
        "gpt-4o": OpenAIAdapter,
        "gpt-4-turbo": OpenAIAdapter,
        "gpt-3.5-turbo": OpenAIAdapter,
        "gpt-5.5": OpenAIAdapter,
        "qwen-max": QwenAdapter,
        "qwen-plus": QwenAdapter,
        "qwen-turbo": QwenAdapter,
        "qwen-long": QwenAdapter,
        "deepseek-chat": DeepSeekAdapter,
        "deepseek-coder": DeepSeekAdapter,
        "deepseek-v4-flash": DeepSeekAdapter,
        "doubao-pro-32k": DoubaoAdapter,
        "doubao-lite-4k": DoubaoAdapter,
    }

    def __init__(self):
        self.adapters: dict[str, BaseAdapter] = {}

    def register(self, model: str, adapter: BaseAdapter) -> None:
        self.adapters[model] = adapter

    def get(self, model: str) -> BaseAdapter | None:
        if model in self.adapters:
            return self.adapters[model]

        adapter_class = self.MODEL_ADAPTER_MAP.get(model)
        if adapter_class:
            # 未注册真实配置时返回空配置实例，实际使用前会被替换。
            return adapter_class(api_key="", base_url="")

        return None

    def list_models(self) -> list[str]:
        return list(self.MODEL_ADAPTER_MAP.keys())
