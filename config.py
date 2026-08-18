"""应用程序配置模块

定义所有应用所需的配置类，包括提供商配置和应用程序全局配置。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field


@dataclass
class ProviderConfig:
    """AI 提供商配置类
    
    属性：
        api_key: 提供商 API 密钥
        base_url: 提供商 API 基础 URL
        timeout_seconds: 请求超时时间（秒）
        enabled: 提供商是否启用
        proxy_url: 出站请求使用的代理地址，留空表示直连
    """
    api_key: str = ""
    base_url: str = ""
    timeout_seconds: float = 10.0
    enabled: bool = True
    proxy_url: str = ""

    def __getitem__(self, key: str):
        """支持字典式访问配置属性"""
        return getattr(self, key)

    def get(self, key: str, default=None):
        """支持字典式 get 方法获取配置属性"""
        return getattr(self, key, default)


@dataclass
class AppConfig:
    """应用程序全局配置类
    
    属性：
        default_tenants: 默认租户映射，包含租户 ID 和区域信息
        providers: AI 提供商配置映射
        rate_limit_capacity: 速率限制桶的容量
        rate_limit_refill_rate: 速率限制桶的填充速率
        default_timeout_seconds: 默认请求超时时间
        default_retry_count: 默认重试次数
    """
    # 默认租户配置映射
    default_tenants: dict[str, dict[str, str]] = field(
        default_factory=lambda: {
            "demo-key": {"tenant_id": "tenant-a", "region": "cn"},
            "global-key": {"tenant_id": "tenant-b", "region": "us"},
        }
    )
    # AI 提供商配置映射（OpenAI、Qwen、DeepSeek、Doubao）
    providers: dict[str, ProviderConfig] = field(
        default_factory=lambda: {
            "openai": ProviderConfig(api_key="", base_url="https://api.openai.com/v1", timeout_seconds=10.0),
            "qwen": ProviderConfig(api_key="", base_url="https://dashscope.aliyuncs.com/compatible-mode/v1", timeout_seconds=10.0),
            "deepseek": ProviderConfig(api_key="", base_url="https://api.deepseek.com/v1", timeout_seconds=10.0),
            "doubao": ProviderConfig(api_key="", base_url="https://ark.cn-beijing.volces.com/api/v1", timeout_seconds=10.0),
        }
    )
    # 令牌桶限流器的容量
    rate_limit_capacity: int = 10
    # 令牌桶限流器的填充速率
    rate_limit_refill_rate: int = 2
    # 默认请求超时时间
    default_timeout_seconds: float = 10.0
    # 默认重试次数
    default_retry_count: int = 2
    # 未指定模型时使用的默认模型
    default_model: str = "gpt-4o"
    # 各提供商支持的模型列表，可通过环境变量动态扩展
    provider_models: dict[str, list[str]] = field(
        default_factory=lambda: {
            "openai": ["gpt-4", "gpt-4o", "gpt-4-turbo", "gpt-3.5-turbo", "gpt-5.5"],
            "qwen": ["qwen-max", "qwen-plus", "qwen-turbo", "qwen-long"],
            "deepseek": ["deepseek-chat", "deepseek-coder", "deepseek-v4-flash"],
            "doubao": ["doubao-pro-32k", "doubao-lite-4k"],
        }
    )

    @classmethod
    def from_env(cls) -> "AppConfig":
        """从环境变量加载配置
        
        从环境变量中读取各个 AI 提供商的 API 密钥，并填充到配置对象中。
        
        返回：
            AppConfig: 从环境变量加载的应用配置对象
        """
        # 创建默认配置
        config = cls()
        # 环境变量名称映射
        env_map = {
            "openai": "OPENAI_API_KEY",
            "qwen": "QWEN_API_KEY",
            "deepseek": "DEEPSEEK_API_KEY",
            "doubao": "DOUBAO_API_KEY",
        }
        # 从环境变量中读取每个提供商的 API 密钥
        for provider, env_name in env_map.items():
            value = os.getenv(env_name, "")
            config.providers[provider].api_key = value

        # OpenAI 代理地址：仅对 GPT/OpenAI 模型生效，留空则直连。
        config.providers["openai"].proxy_url = os.getenv("OPENAI_PROXY_URL", "").strip()

        model_env_map = {
            "openai": "OPENAI_MODELS",
            "qwen": "QWEN_MODELS",
            "deepseek": "DEEPSEEK_MODELS",
            "doubao": "DOUBAO_MODELS",
        }

        for provider, env_name in model_env_map.items():
            raw = os.getenv(env_name, "")
            if raw:
                config.provider_models[provider] = [item.strip() for item in raw.split(",") if item.strip()]

        config.default_model = os.getenv("DEFAULT_MODEL", config.default_model)

        # 本地应用参数：限流、超时、重试。读取环境变量以使 .env 的修改真正生效。
        # capacity / refill_rate 仅校验为非负整数；非法或缺失时回退到数据类默认值。
        def _parse_int(env_name: str, default: int) -> int:
            raw = os.getenv(env_name)
            if raw is None or raw.strip() == "":
                return default
            try:
                value = int(raw.strip())
            except ValueError:
                return default
            return value if value >= 0 else default

        config.rate_limit_capacity = _parse_int("RATE_LIMIT_CAPACITY", config.rate_limit_capacity)
        config.rate_limit_refill_rate = _parse_int("RATE_LIMIT_REFILL_RATE", config.rate_limit_refill_rate)
        config.default_retry_count = _parse_int("DEFAULT_RETRY_COUNT", config.default_retry_count)

        # 超时：非法或缺失时回退到数据类默认值，并保证最小 0.1 秒，避免零/负值导致请求立即失败。
        raw_timeout = os.getenv("DEFAULT_TIMEOUT_SECONDS")
        if raw_timeout is not None and raw_timeout.strip() != "":
            try:
                timeout_value = float(raw_timeout.strip())
            except ValueError:
                timeout_value = config.default_timeout_seconds
            config.default_timeout_seconds = max(0.1, timeout_value)
        # 将全局默认超时同步到各提供商配置，使 DEFAULT_TIMEOUT_SECONDS 通过 adapter 实际生效。
        for provider_config in config.providers.values():
            provider_config.timeout_seconds = config.default_timeout_seconds

        return config
