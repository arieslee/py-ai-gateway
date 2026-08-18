"""API 密钥持久化存储。

定义统一的 KeyStore 抽象，默认实现为单文件 SQLite，可按需替换为 MySQL 等。
内置的 default_tenants（demo-key/global-key）作为种子数据在初始化时灌入，
已存在的 key 不会被覆盖，保证内置密钥始终可用。
"""
from __future__ import annotations

import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

from core.security import ApiKeyGenerator, TenantContext


class KeyStore:
    """密钥存储抽象基类。"""

    def get(self, api_key: str) -> TenantContext | None:
        raise NotImplementedError

    def put(self, tenant_id: str, region: str, *, api_key: str | None = None) -> str:
        raise NotImplementedError

    def exists(self, api_key: str) -> bool:
        raise NotImplementedError


class SqliteKeyStore(KeyStore):
    """单文件 SQLite 密钥存储。

    使用单一持久连接（check_same_thread=False）配合一把互斥锁，保证内存库
    （:memory:）的数据在连接生命周期内不丢失，并兼容 FastAPI 的异步多线程调用。
    """

    def __init__(
        self,
        path: str | Path = "data/gateway.db",
        seed: dict[str, dict[str, str]] | None = None,
    ):
        self.path = str(path)
        self._lock = threading.Lock()
        self._generator = ApiKeyGenerator()

        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)

        # 单一连接：内存库依赖连接存活，文件库复用同一连接避免每次重连。
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

        if seed:
            self._seed(seed)

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS api_keys (
                    api_key    TEXT PRIMARY KEY,
                    tenant_id  TEXT NOT NULL,
                    region     TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            self._conn.commit()

    def _seed(self, seed: dict[str, dict[str, str]]) -> None:
        """灌入种子密钥，已存在的不覆盖。"""
        with self._lock:
            for api_key, info in seed.items():
                cur = self._conn.execute("SELECT 1 FROM api_keys WHERE api_key = ?", (api_key,))
                if cur.fetchone() is None:
                    self._conn.execute(
                        "INSERT INTO api_keys (api_key, tenant_id, region, created_at) VALUES (?, ?, ?, ?)",
                        (
                            api_key,
                            info["tenant_id"],
                            info["region"],
                            datetime.now(timezone.utc).isoformat(),
                        ),
                    )
            self._conn.commit()

    def get(self, api_key: str) -> TenantContext | None:
        with self._lock:
            cur = self._conn.execute(
                "SELECT tenant_id, region FROM api_keys WHERE api_key = ?",
                (api_key,),
            )
            row = cur.fetchone()
        if row is None:
            return None
        return TenantContext(tenant_id=row["tenant_id"], region=row["region"])

    def put(self, tenant_id: str, region: str, *, api_key: str | None = None) -> str:
        """登记一个密钥；未指定 api_key 时自动生成 gw_<random>。已存在则原样返回。"""
        key = api_key or self._generator.generate(tenant_id=tenant_id, region=region)
        with self._lock:
            cur = self._conn.execute("SELECT 1 FROM api_keys WHERE api_key = ?", (key,))
            if cur.fetchone() is None:
                self._conn.execute(
                    "INSERT INTO api_keys (api_key, tenant_id, region, created_at) VALUES (?, ?, ?, ?)",
                    (key, tenant_id, region, datetime.now(timezone.utc).isoformat()),
                )
                self._conn.commit()
        return key

    def exists(self, api_key: str) -> bool:
        return self.get(api_key) is not None

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except sqlite3.ProgrammingError:
                # 连接已关闭，幂等忽略
                pass


def build_key_store(config) -> KeyStore:
    """按配置构建 KeyStore，默认 SQLite；未配置路径时落在 data/gateway.db。"""
    db_path = os.getenv("GATEWAY_DB_PATH", "data/gateway.db")
    return SqliteKeyStore(path=db_path, seed=config.default_tenants)
