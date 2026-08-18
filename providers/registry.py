from __future__ import annotations

from config import AppConfig
from core.adapters import AdapterRegistry


class ProviderRegistry(AdapterRegistry):
    """提供者注册表 - 用于生产环境提供者配置的显式注册管理。"""

    def __init__(self, config: AppConfig | None = None):
        """
        初始化提供者注册表。
        
        参数：
            config: 应用配置对象，如果为 None 则从环境变量加载
        """
        super().__init__()
        # 如果没有提供配置，则从环境变量加载应用配置
        self.config = config or AppConfig.from_env()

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
