"""应用配置：提供商配置与全局参数。"""
from __future__ import annotations

import os
from dataclasses import dataclass, field


@dataclass
class ProviderConfig:
    """单个 AI 提供商的连接配置。"""

    api_key: str = ""
    base_url: str = ""
    timeout_seconds: float = 10.0
    enabled: bool = True
    proxy_url: str = ""

    def __getitem__(self, key: str):
        return getattr(self, key)

    def get(self, key: str, default=None):
        return getattr(self, key, default)


@dataclass
class AppConfig:
    """网关全局配置。"""

    default_tenants: dict[str, dict[str, str]] = field(
        default_factory=lambda: {
            "demo-key": {"tenant_id": "tenant-a", "region": "cn"},
            "global-key": {"tenant_id": "tenant-b", "region": "us"},
        }
    )
    providers: dict[str, ProviderConfig] = field(
        default_factory=lambda: {
            "openai": ProviderConfig(api_key="", base_url="https://api.openai.com/v1", timeout_seconds=10.0),
            "qwen": ProviderConfig(api_key="", base_url="https://dashscope.aliyuncs.com/compatible-mode/v1", timeout_seconds=10.0),
            "deepseek": ProviderConfig(api_key="", base_url="https://api.deepseek.com/v1", timeout_seconds=10.0),
            "doubao": ProviderConfig(api_key="", base_url="https://ark.cn-beijing.volces.com/api/v1", timeout_seconds=10.0),
        }
    )
    rate_limit_capacity: int = 10
    rate_limit_refill_rate: int = 2
    default_timeout_seconds: float = 10.0
    default_retry_count: int = 2
    default_model: str = "gpt-4o"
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
        """从环境变量加载配置：读取各提供商密钥、模型清单及限流/超时参数。"""
        config = cls()
        env_map = {
            "openai": "OPENAI_API_KEY",
            "qwen": "QWEN_API_KEY",
            "deepseek": "DEEPSEEK_API_KEY",
            "doubao": "DOUBAO_API_KEY",
        }
        for provider, env_name in env_map.items():
            config.providers[provider].api_key = os.getenv(env_name, "")

        # 仅对 OpenAI 生效的代理地址，留空直连。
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

        # capacity / refill_rate 仅接受非负整数；非法或缺失时回退到默认值。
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

        # 超时最小 0.1s，避免零/负值导致请求立即失败。
        raw_timeout = os.getenv("DEFAULT_TIMEOUT_SECONDS")
        if raw_timeout is not None and raw_timeout.strip() != "":
            try:
                timeout_value = float(raw_timeout.strip())
            except ValueError:
                timeout_value = config.default_timeout_seconds
            config.default_timeout_seconds = max(0.1, timeout_value)
        # 同步到各提供商，使 adapter 实际生效。
        for provider_config in config.providers.values():
            provider_config.timeout_seconds = config.default_timeout_seconds

        return config
