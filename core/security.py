"""安全模块

处理身份验证、授权和租户隔离。
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class TenantContext:
    """租户上下文
    
    包含租户的基本信息，用于在网关中跟踪和隔离租户请求。
    
    属性：
        tenant_id: 租户唯一标识
        region: 租户所在区域（如 'cn' 表示中国，'us' 表示美国）
    """
    tenant_id: str
    region: str


class TenantAuth:
    """租户身份验证器
    
    根据 API 密钥验证租户，并返回租户上下文。
    实现了 API 密钥到租户信息的映射。
    """
    
    def __init__(self, tenant_map: dict[str, dict[str, str]]):
        """初始化身份验证器
        
        参数：
            tenant_map: 租户映射字典，格式为:
                {
                    "api-key": {"tenant_id": "tenant-id", "region": "region"},
                    ...
                }
        """
        self.tenant_map = tenant_map
    
    def authenticate(self, api_key: str) -> TenantContext:
        """验证 API 密钥并返回租户上下文
        
        参数：
            api_key: API 密钥
            
        返回：
            TenantContext: 租户上下文对象
            
        异常：
            ValueError: 如果 API 密钥无效
        """
        if api_key not in self.tenant_map:
            raise ValueError(f"Invalid API key: {api_key}")
        
        tenant_info = self.tenant_map[api_key]
        return TenantContext(
            tenant_id=tenant_info["tenant_id"],
            region=tenant_info["region"]
        )

