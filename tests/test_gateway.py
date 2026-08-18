"""网关测试模块

为 AI 网关的各个功能组件编写单元测试。
"""
import os

import pytest

from config import AppConfig
from core.adapters import AdapterRegistry, DeepSeekAdapter, DoubaoAdapter, OpenAIAdapter, QwenAdapter
from core.fallback import FallbackManager, RetryPolicy
from core.guardrails import PromptGuard
from core.metrics import TokenUsageTracker
from core.rate_limiter import TokenBucket
from core.routing import RoutingEngine
from core.security import TenantAuth, TenantContext


# ===== 身份验证测试 Fixture =====
@pytest.fixture
def tenant_auth():
    """创建租户身份验证器的 Fixture
    
    返回：
        TenantAuth: 配置了测试租户数据的身份验证器
    """
    return TenantAuth({
        "demo-key": {"tenant_id": "tenant-a", "region": "cn"},
        "global-key": {"tenant_id": "tenant-b", "region": "us"},
    })


# ===== 身份验证测试 =====
def test_api_key_auth_approves_known_key(tenant_auth):
    """测试：身份验证器接受已知的 API 密钥"""
    context = tenant_auth.authenticate("demo-key")
    assert context.tenant_id == "tenant-a"
    assert context.region == "cn"


def test_api_key_auth_rejects_unknown_key(tenant_auth):
    """测试：身份验证器拒绝未知的 API 密钥"""
    with pytest.raises(ValueError):
        tenant_auth.authenticate("unknown")


# ===== 令牌桶限流测试 =====
def test_token_bucket_enforces_capacity():
    """测试：令牌桶限流器强制执行容量限制"""
    # 创建容量为 2、填充速率为 1 的令牌桶
    bucket = TokenBucket(capacity=2, refill_rate=1)
    # 第一个请求消耗 1 个令牌，应该成功
    assert bucket.consume(1) is True
    # 第二个请求消耗 1 个令牌，应该成功
    assert bucket.consume(1) is True
    # 第三个请求消耗 1 个令牌，应该失败（令牌已用尽）
    assert bucket.consume(1) is False


# ===== 路由测试 =====
def test_routing_engine_selects_provider_by_region():
    """测试：路由引擎根据区域选择正确的提供商"""
    # 创建路由引擎
    engine = RoutingEngine()
    
    # 测试中国区域
    decision = engine.route(TenantContext(tenant_id="t1", region="cn"))
    assert decision.provider == "qwen"  # 中国区域使用 Qwen
    assert decision.priority == 1

    # 测试美国区域
    decision = engine.route(TenantContext(tenant_id="t2", region="us"))
    assert decision.provider == "openai"  # 美国区域使用 OpenAI
    assert decision.priority == 1


# ===== 提示词防护测试 =====
def test_prompt_guard_forces_json_mode():
    """测试：提示词防护守卫强制 JSON 模式"""
    guard = PromptGuard()
    
    # 测试强制 JSON 模式
    prompt = guard.enforce("Return plain text", force_json=True)
    assert '"json"' in prompt.lower() or 'json' in prompt.lower()

    # 测试响应验证
    data = guard.validate_response('{"answer": "ok"}', expected_schema={"answer": str})
    assert data["answer"] == "ok"

    # 测试无效响应
    with pytest.raises(ValueError):
        guard.validate_response('{"wrong": 1}', expected_schema={"answer": str})


# ===== 适配器注册表测试 =====
def test_adapter_registry_maps_public_models():
    """测试：适配器注册表正确映射公开模型"""
    registry = AdapterRegistry()
    # 验证每个模型是否映射到正确的适配器
    assert isinstance(registry.get("gpt-4o"), OpenAIAdapter)
    assert isinstance(registry.get("qwen-max"), QwenAdapter)
    assert isinstance(registry.get("deepseek-chat"), DeepSeekAdapter)
    assert isinstance(registry.get("doubao-pro-32k"), DoubaoAdapter)


# ===== 重试策略测试 =====
def test_retry_policy_retries_until_success():
    """测试：重试策略在成功前重新尝试"""
    # 用于追踪尝试次数的计数器
    attempts = {"count": 0}

    def flaky():
        """模拟不稳定的函数，第二次调用时成功"""
        attempts["count"] += 1
        if attempts["count"] < 2:
            raise TimeoutError("temporary")
        return "ok"

    # 使用最多 3 次重试
    result = RetryPolicy(max_retries=3, backoff_seconds=0).execute(flaky)
    assert result == "ok"
    # 验证执行了 2 次（第一次失败，第二次成功）
    assert attempts["count"] == 2


# ===== 备用管理器测试 =====
def test_fallback_manager_switches_to_secondary_provider():
    """测试：备用管理器在主提供商失败时切换到备用提供商"""
    manager = FallbackManager()
    # 追踪主调用和备用调用
    calls = {"primary": 0, "secondary": 0}

    def primary():
        """主提供商调用（会失败）"""
        calls["primary"] += 1
        raise RuntimeError("provider down")

    def secondary():
        """备用提供商调用（会成功）"""
        calls["secondary"] += 1
        return {"provider": "qwen", "text": "fallback ok"}

    # 执行备用逻辑
    result = manager.execute(primary, secondary)
    assert result["provider"] == "qwen"
    # 验证主提供商被调用过一次
    assert calls["primary"] == 1
    # 验证备用提供商被调用过一次
    assert calls["secondary"] == 1


# ===== 令牌使用追踪测试 =====
def test_token_usage_tracker_counts_prompt_and_completion_tokens():
    """测试：令牌使用追踪器正确计数提示和完成令牌"""
    tracker = TokenUsageTracker()
    # 记录令牌使用情况
    usage = tracker.record(prompt_tokens=120, completion_tokens=80)
    # 验证总令牌数
    assert usage["total_tokens"] == 200
    # 验证完成令牌数
    assert usage["completion_tokens"] == 80


# ===== 应用配置测试 =====
def test_app_config_reads_provider_keys_from_environment(monkeypatch):
    """测试：应用配置从环境变量读取提供商 API 密钥"""
    # 设置环境变量
    monkeypatch.setenv("OPENAI_API_KEY", "openai-test")
    monkeypatch.setenv("QWEN_API_KEY", "qwen-test")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "deepseek-test")
    monkeypatch.setenv("DOUBAO_API_KEY", "doubao-test")

    # 从环境变量加载配置
    config = AppConfig.from_env()
    # 验证每个提供商的 API 密钥
    assert config.providers["openai"]["api_key"] == "openai-test"
    assert config.providers["qwen"]["api_key"] == "qwen-test"
    assert config.providers["deepseek"]["api_key"] == "deepseek-test"
    assert config.providers["doubao"]["api_key"] == "doubao-test"
