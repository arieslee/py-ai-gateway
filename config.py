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
    """
    api_key: str = ""
    base_url: str = ""
    timeout_seconds: float = 10.0
    enabled: bool = True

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
            "qwen": ProviderConfig(api_key="", base_url="https://dashscope.aliyuncs.com/api/v1", timeout_seconds=10.0),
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
        return config
