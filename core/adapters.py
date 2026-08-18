"""适配器模块

为不同的 AI 提供商提供统一的适配器接口。
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Iterator


class BaseAdapter(ABC):
    """基础适配器抽象类
    
    所有 AI 提供商适配器的基类，定义通用的适配器接口。
    """
    
    def __init__(self, api_key: str, base_url: str, timeout_seconds: float = 10.0, proxy_url: str = ""):
        """初始化适配器
        
        参数：
            api_key: API 密钥
            base_url: API 基础 URL
            timeout_seconds: 请求超时时间（秒）
            proxy_url: 出站请求使用的代理地址，留空表示直连
        """
        self.api_key = api_key
        self.base_url = base_url
        self.timeout_seconds = timeout_seconds
        self.proxy_url = proxy_url
        self.provider_name = self.__class__.__name__

    def _build_request_kwargs(self, payload: dict[str, Any]) -> dict[str, Any]:
        """构造发给 provider 的 httpx 请求参数（url/headers/body/proxy/timeout）。

        invoke 与 invoke_stream 共用此方法，避免两处重复拼装与校验。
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

        # 仅在配置了代理时才传入 proxy 参数，留空则保持直连行为不变。
        request_kwargs: dict[str, Any] = {"url": url, "json": payload, "headers": headers, "timeout": self.timeout_seconds}
        if self.proxy_url:
            request_kwargs["proxy"] = self.proxy_url
        return request_kwargs

    def invoke(self, messages: list[dict[str, str]], **kwargs) -> dict[str, Any]:
        """向对应 provider 发起请求并解析返回值。"""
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
        """以流式方式向 provider 发起请求，按 OpenAI 兼容 SSE 协议逐帧 yield chunk dict。

        与 invoke 共用 _build_request_kwargs；payload 强制 stream=True 并请求末尾 usage 帧。
        HTTP 错误在首 chunk 前即抛出，便于上层在提交给客户端前做 fallback 切换。
        """
        import httpx

        payload = self.format_request(messages, **kwargs)
        payload["stream"] = True
        # 请求 provider 在流末尾返回 usage 帧，供网关记录真实 token 用量。
        payload.setdefault("stream_options", {"include_usage": True})
        request_kwargs = self._build_request_kwargs(payload)

        # httpx.stream 进入上下文时才真正发送请求；raise_for_status 在首字节前校验状态码，
        # 4xx/5xx 在此抛出，正好落在 fallback 的“首 chunk 前”窗口内。
        with httpx.stream("POST", **request_kwargs) as response:
            try:
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                detail = response.read().decode("utf-8", errors="replace")
                raise RuntimeError(f"{self.provider_name} request failed ({response.status_code}): {detail}") from exc

            for line in response.iter_lines():
                if not line or line.startswith(":"):
                    # 空行（帧分隔）或 SSE 注释（如 provider 的 keep-alive 心跳），跳过。
                    continue
                if line.startswith("data:"):
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    import json

                    yield json.loads(data)
    
    @abstractmethod
    def format_request(self, messages: list[dict[str, str]], **kwargs) -> dict[str, Any]:
        """格式化请求数据
        
        参数：
            messages: 聊天消息列表
            **kwargs: 其他参数（如 model, temperature 等）
            
        返回：
            dict: 格式化后的请求体
        """
        pass
    
    @abstractmethod
    def parse_response(self, response: dict[str, Any]) -> dict[str, Any]:
        """解析响应数据
        
        参数：
            response: 原始 API 响应
            
        返回：
            dict: 统一格式的响应数据
        """
        pass


class OpenAIAdapter(BaseAdapter):
    """OpenAI 适配器
    
    处理与 OpenAI API 的交互。
    支持的模型：gpt-4, gpt-4o, gpt-3.5-turbo 等
    """
    
    SUPPORTED_MODELS = [
        "gpt-4",
        "gpt-4o",
        "gpt-4-turbo",
        "gpt-3.5-turbo",
        "gpt-5.5",
    ]
    
    def format_request(self, messages: list[dict[str, str]], **kwargs) -> dict[str, Any]:
        """格式化 OpenAI 请求
        
        返回：
            dict: OpenAI API 兼容的请求体
        """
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
        """解析 OpenAI 响应"""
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
    """阿里云通义千问适配器
    
    处理与阿里云通义千问 API 的交互。
    支持的模型：qwen-max, qwen-plus, qwen-turbo 等
    """
    
    SUPPORTED_MODELS = [
        "qwen-max",
        "qwen-plus",
        "qwen-turbo",
        "qwen-long",
    ]
    
    def format_request(self, messages: list[dict[str, str]], **kwargs) -> dict[str, Any]:
        """格式化通义千问请求
        
        返回：
            dict: 阿里云 API 兼容的请求体
        """
        return {
            "model": kwargs.get("model", "qwen-max"),
            "messages": messages,
            "temperature": kwargs.get("temperature", 0.7),
            "max_tokens": kwargs.get("max_tokens", 2048),
            "top_p": kwargs.get("top_p", 1.0),
        }
    
    def parse_response(self, response: dict[str, Any]) -> dict[str, Any]:
        """解析通义千问响应（兼容 OpenAI-compatible 与原生 DashScope 两种格式）"""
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
    """DeepSeek 适配器
    
    处理与 DeepSeek API 的交互。
    支持的模型：deepseek-chat, deepseek-coder 等
    """
    
    SUPPORTED_MODELS = [
        "deepseek-chat",
        "deepseek-coder",
        "deepseek-v4-flash",
    ]
    
    def format_request(self, messages: list[dict[str, str]], **kwargs) -> dict[str, Any]:
        """格式化 DeepSeek 请求
        
        返回：
            dict: DeepSeek API 兼容的请求体
        """
        return {
            "model": kwargs.get("model", "deepseek-chat"),
            "messages": messages,
            "temperature": kwargs.get("temperature", 0.7),
            "max_tokens": kwargs.get("max_tokens", 2048),
            "top_p": kwargs.get("top_p", 1.0),
        }
    
    def parse_response(self, response: dict[str, Any]) -> dict[str, Any]:
        """解析 DeepSeek 响应"""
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
    """抖音豆包适配器
    
    处理与抖音豆包 API 的交互。
    支持的模型：doubao-pro-32k, doubao-lite-4k 等
    """
    
    SUPPORTED_MODELS = [
        "doubao-pro-32k",
        "doubao-lite-4k",
    ]
    
    def format_request(self, messages: list[dict[str, str]], **kwargs) -> dict[str, Any]:
        """格式化豆包请求
        
        返回：
            dict: 豆包 API 兼容的请求体
        """
        return {
            "model": kwargs.get("model", "doubao-pro-32k"),
            "messages": messages,
            "temperature": kwargs.get("temperature", 0.7),
            "max_tokens": kwargs.get("max_tokens", 2048),
        }
    
    def parse_response(self, response: dict[str, Any]) -> dict[str, Any]:
        """解析豆包响应"""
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
    """适配器注册表
    
    管理所有可用的 AI 提供商适配器，提供模型到适配器的映射。
    """
    
    # 模型到适配器类的映射
    MODEL_ADAPTER_MAP = {
        # OpenAI 模型
        "gpt-4": OpenAIAdapter,
        "gpt-4o": OpenAIAdapter,
        "gpt-4-turbo": OpenAIAdapter,
        "gpt-3.5-turbo": OpenAIAdapter,
        "gpt-5.5": OpenAIAdapter,
        
        # 阿里云通义千问模型
        "qwen-max": QwenAdapter,
        "qwen-plus": QwenAdapter,
        "qwen-turbo": QwenAdapter,
        "qwen-long": QwenAdapter,
        
        # DeepSeek 模型
        "deepseek-chat": DeepSeekAdapter,
        "deepseek-coder": DeepSeekAdapter,
        "deepseek-v4-flash": DeepSeekAdapter,
        
        # 抖音豆包模型
        "doubao-pro-32k": DoubaoAdapter,
        "doubao-lite-4k": DoubaoAdapter,
    }
    
    def __init__(self):
        """初始化适配器注册表"""
        self.adapters: dict[str, BaseAdapter] = {}
    
    def register(self, model: str, adapter: BaseAdapter) -> None:
        """注册模型适配器
        
        参数：
            model: 模型名称
            adapter: 适配器实例
        """
        self.adapters[model] = adapter
    
    def get(self, model: str) -> BaseAdapter | None:
        """获取指定模型的适配器
        
        参数：
            model: 模型名称
            
        返回：
            BaseAdapter: 适配器实例，如果不存在则返回 None
        """
        # 首先检查已注册的适配器
        if model in self.adapters:
            return self.adapters[model]
        
        # 然后检查映射表并创建适配器实例
        adapter_class = self.MODEL_ADAPTER_MAP.get(model)
        if adapter_class:
            # 创建一个不带真实 API 密钥的适配器实例
            # 在实际使用时会被替换为真实的适配器
            adapter = adapter_class(api_key="", base_url="")
            return adapter
        
        return None
    
    def list_models(self) -> list[str]:
        """获取所有支持的模型列表
        
        返回：
            list: 模型名称列表
        """
        return list(self.MODEL_ADAPTER_MAP.keys())

