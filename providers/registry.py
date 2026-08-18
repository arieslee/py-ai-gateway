from __future__ import annotations

from config import AppConfig
from core.adapters import AdapterRegistry


class ProviderRegistry(AdapterRegistry):
    """生产环境注册表：按配置显式注册 provider，并按模型名前缀匹配未注册模型。"""

    MODEL_PREFIX_MAP = {
        "openai": ["gpt"],
        "qwen": ["qwen"],
        "deepseek": ["deepseek"],
        "doubao": ["doubao"],
    }

    def __init__(self, config: AppConfig | None = None):
        super().__init__()
        self.config = config or AppConfig.from_env()
        self._load_dynamic_models()

    def _load_dynamic_models(self):
        for provider, models in self.config.provider_models.items():
            for model_name in models:
                self.MODEL_ADAPTER_MAP.setdefault(model_name, self._get_adapter_class(provider))

    def _get_adapter_class(self, provider_name: str):
        from core.adapters import OpenAIAdapter, QwenAdapter, DeepSeekAdapter, DoubaoAdapter

        mapping = {
            "openai": OpenAIAdapter,
            "qwen": QwenAdapter,
            "deepseek": DeepSeekAdapter,
            "doubao": DoubaoAdapter,
        }
        return mapping.get(provider_name.lower())

    def _resolve_provider_name(self, model: str) -> str | None:
        """先精确匹配已注册模型，再按前缀匹配。"""
        for provider_name, models in self.config.provider_models.items():
            if model in models:
                return provider_name
        for provider_name, prefixes in self.MODEL_PREFIX_MAP.items():
            if any(model.startswith(prefix) for prefix in prefixes):
                return provider_name
        return None

    def get(self, model: str):
        """获取适配器，并注入真实 provider 配置。"""
        if model in self.adapters:
            return self.adapters[model]

        provider_name = self._resolve_provider_name(model)
        adapter_class = self._get_adapter_class(provider_name) if provider_name else self.MODEL_ADAPTER_MAP.get(model)
        if adapter_class is None:
            return None

        if provider_name is None:
            return adapter_class(api_key="", base_url="")

        provider_config = self.config.providers.get(provider_name)
        if provider_config is None:
            return adapter_class(api_key="", base_url="")

        adapter = adapter_class(
            api_key=provider_config.api_key,
            base_url=provider_config.base_url,
            timeout_seconds=provider_config.timeout_seconds,
            proxy_url=provider_config.proxy_url,
        )
        self.adapters[model] = adapter
        return adapter

    def get_provider_config(self, provider_name: str):
        return self.config.providers.get(provider_name.lower())

    def resolve_api_key(self, provider_name: str) -> str:
        config = self.get_provider_config(provider_name)
        return config.api_key if config else ""
