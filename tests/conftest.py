"""测试共享 fixture 与配置。"""
import os


def pytest_configure(config):
    # 测试用内存 SQLite，零文件残留；SqliteKeyStore 单一持久连接保证内存库不丢。
    os.environ["GATEWAY_DB_PATH"] = ":memory:"
