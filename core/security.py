"""身份认证与租户隔离。"""
from __future__ import annotations

import secrets
from dataclasses import dataclass


@dataclass
class TenantContext:
    tenant_id: str
    region: str


class TenantAuth:
    """根据 X-API-Key 解析租户上下文。"""

    def __init__(self, tenant_map: dict[str, dict[str, str]]):
        self.tenant_map = tenant_map

    def authenticate(self, api_key: str) -> TenantContext:
        if api_key not in self.tenant_map:
            raise ValueError(f"Invalid API key: {api_key}")

        tenant_info = self.tenant_map[api_key]
        return TenantContext(
            tenant_id=tenant_info["tenant_id"],
            region=tenant_info["region"],
        )


class ApiKeyGenerator:
    """签发随机 X-API-Key，可选择直接登记到租户映射使其立即生效。"""

    PREFIX = "gw"

    def __init__(self, tenant_map: dict[str, dict[str, str]] | None = None):
        self.tenant_map = tenant_map

    def generate(
        self,
        tenant_id: str,
        region: str,
        *,
        register: bool = True,
        prefix: str | None = None,
    ) -> str:
        token = secrets.token_urlsafe(32)
        api_key = f"{prefix or self.PREFIX}_{token}"

        if register and self.tenant_map is not None:
            self.tenant_map[api_key] = {"tenant_id": tenant_id, "region": region}

        return api_key
