from __future__ import annotations

from config import AppConfig
from core.adapters import AdapterRegistry


class ProviderRegistry(AdapterRegistry):
    """提供者注册表 - 用于生产环境提供者配置的显式注册管理。"""

    # 模型名前缀 → 提供商名称，用于按前缀匹配未注册的模型（如 qwen3.8-max → qwen）
    MODEL_PREFIX_MAP = {
        "openai": ["gpt"],
        "qwen": ["qwen"],
        "deepseek": ["deepseek"],
        "doubao": ["doubao"],
    }

    def __init__(self, config: AppConfig | None = None):
        """
        初始化提供者注册表。
        
        参数：
            config: 应用配置对象，如果为 None 则从环境变量加载
        """
        super().__init__()
        self.config = config or AppConfig.from_env()
        self._load_dynamic_models()

    def _load_dynamic_models(self):
        """从配置中的 provider_models 动态注册所有已知模型。"""
        for provider, models in self.config.provider_models.items():
            for model_name in models:
                self.MODEL_ADAPTER_MAP.setdefault(model_name, self._get_adapter_class(provider))

    def _get_adapter_class(self, provider_name: str):
        """根据 provider 解析对应 adapter 类。"""
        from core.adapters import OpenAIAdapter, QwenAdapter, DeepSeekAdapter, DoubaoAdapter

        provider = provider_name.lower()
        mapping = {
            "openai": OpenAIAdapter,
            "qwen": QwenAdapter,
            "deepseek": DeepSeekAdapter,
            "doubao": DoubaoAdapter,
        }
        return mapping.get(provider)

    def _resolve_provider_name(self, model: str) -> str | None:
        """根据模型名解析对应 provider（先精确匹配已注册模型，再按前缀匹配）。"""
        for provider_name, models in self.config.provider_models.items():
            if model in models:
                return provider_name
        for provider_name, prefixes in self.MODEL_PREFIX_MAP.items():
            if any(model.startswith(prefix) for prefix in prefixes):
                return provider_name
        return None

    def get(self, model: str):
        """获取指定模型的适配器，并注入真实 provider 配置。"""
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
        """
        获取指定提供者的配置信息。
        
        参数：
            provider_name: 提供者名称（不区分大小写）
            
        返回：
            提供者配置对象，如果不存在则返回 None
        """
        # 将提供者名称转换为小写以支持不区分大小写的查询
        provider = provider_name.lower()
        # 从配置对象中获取对应提供者的配置
        return self.config.providers.get(provider)

    def resolve_api_key(self, provider_name: str) -> str:
        """
        解析并获取指定提供者的 API 密钥。
        
        参数：
            provider_name: 提供者名称（不区分大小写）
            
        返回：
            提供者的 API 密钥字符串；如果提供者不存在则返回空字符串
        """
        # 将提供者名称转换为小写
        provider = provider_name.lower()
        # 获取提供者配置
        config = self.get_provider_config(provider)
        # 如果配置存在，返回其 API 密钥，否则返回空字符串
        return config.api_key if config else ""
