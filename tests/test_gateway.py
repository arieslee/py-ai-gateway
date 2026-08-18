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
from core.security import ApiKeyGenerator, TenantAuth, TenantContext
from monitoring import RequestMetricRecorder
from providers.registry import ProviderRegistry
from services.gateway_service import GatewayService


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


# ===== X-API-Key 自动签发测试 =====
def test_api_key_generator_produces_unique_prefixed_keys():
    """测试：签发器产出带前缀、足够随机的密钥，且两次签发互不相同"""
    tenant_map: dict[str, dict[str, str]] = {}
    generator = ApiKeyGenerator(tenant_map)

    key1 = generator.generate(tenant_id="tenant-a", region="cn")
    key2 = generator.generate(tenant_id="tenant-a", region="cn")

    assert key1.startswith("gw_")
    assert key2.startswith("gw_")
    # 随机性：两次签发结果不应相同
    assert key1 != key2
    # 登记到租户映射
    assert tenant_map[key1] == {"tenant_id": "tenant-a", "region": "cn"}
    assert tenant_map[key2] == {"tenant_id": "tenant-a", "region": "cn"}


def test_api_key_generator_register_false_skips_tenant_map():
    """测试：register=False 时只返回密钥，不写入租户映射"""
    tenant_map: dict[str, dict[str, str]] = {}
    generator = ApiKeyGenerator(tenant_map)

    key = generator.generate(tenant_id="tenant-a", region="us", register=False)

    assert key not in tenant_map
    assert tenant_map == {}


def test_generated_key_is_immediately_authenticatable():
    """测试：签发的密钥立即可用于 TenantAuth 鉴权，并携带正确的租户上下文"""
    tenant_map: dict[str, dict[str, str]] = {
        "demo-key": {"tenant_id": "tenant-a", "region": "cn"},
    }
    generator = ApiKeyGenerator(tenant_map)
    auth = TenantAuth(tenant_map)

    new_key = generator.generate(tenant_id="tenant-c", region="us")

    context = auth.authenticate(new_key)
    assert context.tenant_id == "tenant-c"
    assert context.region == "us"


def test_create_api_key_endpoint_issues_working_key(monkeypatch):
    """测试：POST /v1/api-keys 签发的密钥可立即通过 X-API-Key 鉴权调用聊天接口。"""
    import gateway_app
    from fastapi.testclient import TestClient

    # 未设置 GATEWAY_ADMIN_KEY，允许匿名签发。
    monkeypatch.delenv("GATEWAY_ADMIN_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "openai-key")
    config = AppConfig.from_env()
    gateway_app.config = config
    gateway_app.service = GatewayService(config)
    gateway_app.service.registry = ProviderRegistry(config)

    client = TestClient(gateway_app.app)
    resp = client.post(
        "/v1/api-keys",
        json={"tenant_id": "tenant-c", "region": "us"},
    )
    assert resp.status_code == 200
    body = resp.json()
    api_key = body["api_key"]
    assert api_key.startswith("gw_")
    assert body["tenant_id"] == "tenant-c"
    assert body["region"] == "us"

    # 新密钥应能通过鉴权进入聊天链路（不关心 provider 是否真实可用，401 之外即代表鉴权通过）。
    chat_resp = client.post(
        "/v1/chat/completions",
        headers={"X-API-Key": api_key},
        json={"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert chat_resp.status_code != 401


def test_create_api_key_endpoint_requires_admin_key_when_configured(monkeypatch):
    """测试：设置 GATEWAY_ADMIN_KEY 后，无 X-Admin-Key 或不匹配均被 403 拒绝。"""
    import gateway_app
    from fastapi.testclient import TestClient

    monkeypatch.setenv("GATEWAY_ADMIN_KEY", "secret-admin")
    config = AppConfig.from_env()
    gateway_app.config = config
    gateway_app.service = GatewayService(config)
    gateway_app.service.registry = ProviderRegistry(config)

    client = TestClient(gateway_app.app)

    # 缺少 X-Admin-Key
    no_header = client.post("/v1/api-keys", json={"tenant_id": "t", "region": "us"})
    assert no_header.status_code == 403

    # 错误的 X-Admin-Key
    wrong = client.post(
        "/v1/api-keys",
        headers={"X-Admin-Key": "wrong"},
        json={"tenant_id": "t", "region": "us"},
    )
    assert wrong.status_code == 403

    # 正确的 X-Admin-Key
    ok = client.post(
        "/v1/api-keys",
        headers={"X-Admin-Key": "secret-admin"},
        json={"tenant_id": "t", "region": "us"},
    )
    assert ok.status_code == 200
    assert ok.json()["api_key"].startswith("gw_")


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
    assert isinstance(registry.get("gpt-5.5"), OpenAIAdapter)
    assert isinstance(registry.get("qwen-max"), QwenAdapter)
    assert isinstance(registry.get("deepseek-chat"), DeepSeekAdapter)
    assert isinstance(registry.get("deepseek-v4-flash"), DeepSeekAdapter)
    assert isinstance(registry.get("doubao-pro-32k"), DoubaoAdapter)


def test_provider_registry_uses_configured_provider_details(monkeypatch):
    """测试：ProviderRegistry 会使用真实 provider 配置注入到 adapter 实例中。"""
    monkeypatch.setenv("DEEPSEEK_API_KEY", "deepseek-real-key")
    config = AppConfig.from_env()
    registry = ProviderRegistry(config)

    adapter = registry.get("deepseek-v4-flash")
    assert isinstance(adapter, DeepSeekAdapter)
    assert adapter.api_key == "deepseek-real-key"
    assert adapter.base_url == "https://api.deepseek.com/v1"
    assert hasattr(adapter, "invoke")


def test_provider_registry_matches_models_by_prefix(monkeypatch):
    """测试：ProviderRegistry 支持按模型名前缀匹配提供商，未知模型返回 None。"""
    monkeypatch.setenv("QWEN_API_KEY", "qwen-real-key")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "deepseek-real-key")
    config = AppConfig.from_env()
    registry = ProviderRegistry(config)

    # 未注册但匹配 qwen* 前缀 → QwenAdapter，且注入真实配置
    adapter = registry.get("qwen3.8-max")
    assert isinstance(adapter, QwenAdapter)
    assert adapter.api_key == "qwen-real-key"
    assert adapter.base_url == "https://dashscope.aliyuncs.com/compatible-mode/v1"

    # 未注册但匹配 deepseek* 前缀 → DeepSeekAdapter
    adapter = registry.get("deepseek-reasoner")
    assert isinstance(adapter, DeepSeekAdapter)
    assert adapter.api_key == "deepseek-real-key"

    # 前缀和注册表都对不上的模型 → None
    assert registry.get("unknown-model-xyz") is None
    assert registry.get("gemini-pro") is None


# ===== OpenAI 代理配置测试 =====
def test_openai_proxy_url_injected_into_adapter(monkeypatch):
    """测试：配置 OPENAI_PROXY_URL 后，OpenAI 适配器会携带代理地址，且不影响其他提供商。"""
    monkeypatch.setenv("OPENAI_API_KEY", "openai-real-key")
    monkeypatch.setenv("OPENAI_PROXY_URL", "http://127.0.0.1:7890")
    monkeypatch.setenv("QWEN_API_KEY", "qwen-real-key")
    config = AppConfig.from_env()
    registry = ProviderRegistry(config)

    openai_adapter = registry.get("gpt-4o")
    assert isinstance(openai_adapter, OpenAIAdapter)
    assert openai_adapter.proxy_url == "http://127.0.0.1:7890"

    # 其他提供商不应受代理配置影响
    qwen_adapter = registry.get("qwen-max")
    assert isinstance(qwen_adapter, QwenAdapter)
    assert qwen_adapter.proxy_url == ""


def test_openai_proxy_url_empty_when_not_configured(monkeypatch):
    """测试：未配置 OPENAI_PROXY_URL 时，OpenAI 适配器直连（proxy_url 为空）。"""
    monkeypatch.setenv("OPENAI_API_KEY", "openai-real-key")
    monkeypatch.delenv("OPENAI_PROXY_URL", raising=False)
    config = AppConfig.from_env()
    registry = ProviderRegistry(config)

    openai_adapter = registry.get("gpt-4o")
    assert isinstance(openai_adapter, OpenAIAdapter)
    assert openai_adapter.proxy_url == ""


def test_openai_adapter_invoke_passes_proxy_to_httpx(monkeypatch):
    """测试：proxy_url 非空时，invoke 会把 proxy 参数透传给 httpx.post。"""
    monkeypatch.setenv("OPENAI_API_KEY", "openai-real-key")
    monkeypatch.setenv("OPENAI_PROXY_URL", "http://127.0.0.1:7890")
    config = AppConfig.from_env()
    registry = ProviderRegistry(config)

    captured: dict = {}

    def fake_post(url, **kwargs):
        captured["url"] = url
        captured["kwargs"] = kwargs

        class _Resp:
            status_code = 200

            def raise_for_status(self):
                return None

            def json(self):
                return {"model": "gpt-4o", "choices": [{"message": {"content": "ok"}}], "usage": {}}

        return _Resp()

    import httpx

    monkeypatch.setattr(httpx, "post", fake_post)

    adapter = registry.get("gpt-4o")
    adapter.invoke([{"role": "user", "content": "hi"}], model="gpt-4o")

    assert captured["kwargs"].get("proxy") == "http://127.0.0.1:7890"


def test_openai_adapter_invoke_omits_proxy_when_empty(monkeypatch):
    """测试：proxy_url 为空时，invoke 不传 proxy 参数，保持直连行为。"""
    monkeypatch.setenv("OPENAI_API_KEY", "openai-real-key")
    monkeypatch.delenv("OPENAI_PROXY_URL", raising=False)
    config = AppConfig.from_env()
    registry = ProviderRegistry(config)

    captured: dict = {}

    def fake_post(url, **kwargs):
        captured["kwargs"] = kwargs

        class _Resp:
            status_code = 200

            def raise_for_status(self):
                return None

            def json(self):
                return {"model": "gpt-4o", "choices": [{"message": {"content": "ok"}}], "usage": {}}

        return _Resp()

    import httpx

    monkeypatch.setattr(httpx, "post", fake_post)

    adapter = registry.get("gpt-4o")
    adapter.invoke([{"role": "user", "content": "hi"}], model="gpt-4o")

    assert "proxy" not in captured["kwargs"]


# ===== 多级 Fallback 兜底测试 =====
def _build_gateway_service(monkeypatch, region):
    """构造一个绑定指定区域租户的 GatewayService，并替换到 gateway_app 模块全局。"""
    import gateway_app

    monkeypatch.setenv("OPENAI_API_KEY", "openai-key")
    monkeypatch.setenv("QWEN_API_KEY", "qwen-key")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "deepseek-key")
    config = AppConfig.from_env()
    config.default_tenants = {
        "global-key": {"tenant_id": "tenant-b", "region": region},
    }

    service = gateway_app.GatewayService(config)
    service.registry = ProviderRegistry(config)
    gateway_app.config = config
    gateway_app.service = service
    return service


def test_fallback_chain_tries_each_provider_until_one_succeeds(monkeypatch):
    """测试：主提供商失败时，按路由引擎的 FALLBACK_PROVIDERS 顺序依次尝试，直到成功。

    场景：区域 us → 主提供商 openai；FALLBACK_PROVIDERS["openai"] = ["deepseek","qwen"]。
    让 openai、deepseek 都失败，应继续切到 qwen 并返回结果，不再回头撞 openai。
    """
    import gateway_app
    from fastapi.testclient import TestClient

    service = _build_gateway_service(monkeypatch, "us")

    invoke_calls: list[str] = []

    class FailingOpenAI(OpenAIAdapter):
        def invoke(self, messages, **kwargs):
            invoke_calls.append("openai")
            raise RuntimeError("openai 429 insufficient_quota")

    class FailingDeepSeek(DeepSeekAdapter):
        def invoke(self, messages, **kwargs):
            invoke_calls.append("deepseek")
            raise RuntimeError("deepseek down")

    class OkQwen(QwenAdapter):
        def invoke(self, messages, **kwargs):
            invoke_calls.append("qwen")
            return {"provider": "qwen", "model": kwargs.get("model"), "text": "fallback ok"}

    service.registry.adapters["gpt-4o"] = FailingOpenAI(api_key="openai-key", base_url="https://api.openai.com/v1")
    service.registry.adapters["deepseek-chat"] = FailingDeepSeek(api_key="deepseek-key", base_url="https://x")
    service.registry.adapters["qwen-max"] = OkQwen(api_key="qwen-key", base_url="https://x")

    client = TestClient(gateway_app.app)
    resp = client.post(
        "/v1/chat/completions",
        headers={"X-API-Key": "global-key"},
        json={"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["provider"] == "qwen"
    # 关键断言：按 openai -> deepseek -> qwen 顺序尝试，每个最多一次，成功后不再继续
    assert invoke_calls == ["openai", "deepseek", "qwen"]
    # 切换轨迹：前两家失败（带原因），最后一家成功
    trace = body["fallback_trace"]
    assert [t["provider"] for t in trace] == ["openai", "deepseek", "qwen"]
    assert trace[0]["status"] == "failed"
    assert "insufficient_quota" in trace[0]["reason"]
    assert trace[1]["status"] == "failed"
    assert trace[1]["reason"] == "deepseek down"
    assert trace[2]["status"] == "success"


def test_fallback_chain_returns_502_when_all_providers_fail(monkeypatch):
    """测试：主提供商与所有备用提供商都失败时，返回 502 并提示全部失败。"""
    import gateway_app
    from fastapi.testclient import TestClient

    service = _build_gateway_service(monkeypatch, "us")

    class FailingOpenAI(OpenAIAdapter):
        def invoke(self, messages, **kwargs):
            raise RuntimeError("openai down")

    class FailingDeepSeek(DeepSeekAdapter):
        def invoke(self, messages, **kwargs):
            raise RuntimeError("deepseek down")

    class FailingQwen(QwenAdapter):
        def invoke(self, messages, **kwargs):
            raise RuntimeError("qwen down")

    service.registry.adapters["gpt-4o"] = FailingOpenAI(api_key="openai-key", base_url="https://x")
    service.registry.adapters["deepseek-chat"] = FailingDeepSeek(api_key="deepseek-key", base_url="https://x")
    service.registry.adapters["qwen-max"] = FailingQwen(api_key="qwen-key", base_url="https://x")

    client = TestClient(gateway_app.app)
    resp = client.post(
        "/v1/chat/completions",
        headers={"X-API-Key": "global-key"},
        json={"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
    )

    assert resp.status_code == 502
    detail = resp.json()["detail"]
    # detail 为结构化对象：含错误总述和每家失败原因的切换轨迹
    assert "All requests failed" in detail["error"]
    trace = detail["fallback_trace"]
    assert [t["provider"] for t in trace] == ["openai", "deepseek", "qwen"]
    assert all(t["status"] == "failed" for t in trace)
    assert trace[0]["reason"] == "openai down"
    assert trace[2]["reason"] == "qwen down"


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


def test_app_config_reads_default_model_from_environment(monkeypatch):
    """测试：应用配置从环境变量读取默认模型"""
    monkeypatch.setenv("DEFAULT_MODEL", "qwen-max")

    config = AppConfig.from_env()

    assert config.default_model == "qwen-max"


def test_app_config_reads_provider_model_lists_from_environment(monkeypatch):
    """测试：应用配置从环境变量读取提供商模型列表并动态注册"""
    monkeypatch.setenv("OPENAI_MODELS", "gpt-4o,gpt-5.5")
    monkeypatch.setenv("DEEPSEEK_MODELS", "deepseek-chat,deepseek-v4-flash")

    config = AppConfig.from_env()
    assert "gpt-5.5" in config.provider_models["openai"]
    assert "deepseek-v4-flash" in config.provider_models["deepseek"]

    registry = ProviderRegistry(config)
    assert registry.get("gpt-5.5") is not None
    assert registry.get("deepseek-v4-flash") is not None


def test_metric_recorder_writes_jsonl_log(tmp_path):
    """测试：埋点记录会写入 JSON Lines 日志文件"""
    log_path = tmp_path / "metrics.jsonl"
    recorder = RequestMetricRecorder(log_path=log_path)

    recorder.record(
        tenant_id="tenant-a",
        region="cn",
        provider="qwen",
        model="qwen-max",
        prompt_tokens=120,
        completion_tokens=80,
    )

    assert recorder.records[-1].total_tokens == 200
    assert log_path.exists()

    with log_path.open("r", encoding="utf-8") as fh:
        payload = fh.readline().strip()

    assert '"tenant_id": "tenant-a"' in payload
    assert '"total_tokens": 200' in payload


# ===== 流式输出测试 =====
def test_adapter_invoke_stream_sets_stream_flag_and_yields_chunks(monkeypatch):
    """测试：invoke_stream 在 payload 里强制 stream=True 并请求 usage 帧，按序解析 SSE chunk。"""
    monkeypatch.setenv("OPENAI_API_KEY", "openai-real-key")
    config = AppConfig.from_env()
    registry = ProviderRegistry(config)

    captured: dict = {}

    class _FakeStreamResponse:
        def __init__(self):
            self.status_code = 200

        def raise_for_status(self):
            return None

        def read(self):
            return b""

        def iter_lines(self):
            yield 'data: {"choices":[{"delta":{"content":"你"}}]}'
            yield 'data: {"choices":[{"delta":{"content":"好"}}]}'
            yield "data: [DONE]"

    class _FakeStreamCM:
        def __enter__(self):
            return _FakeStreamResponse()

        def __exit__(self, *exc):
            return False

    def fake_stream(method, **kwargs):
        captured["method"] = method
        captured["kwargs"] = kwargs
        return _FakeStreamCM()

    import httpx

    monkeypatch.setattr(httpx, "stream", fake_stream)

    adapter = registry.get("gpt-4o")
    chunks = list(adapter.invoke_stream([{"role": "user", "content": "hi"}], model="gpt-4o"))

    # 请求体强制 stream + stream_options.include_usage
    payload = captured["kwargs"]["json"]
    assert payload["stream"] is True
    assert payload["stream_options"]["include_usage"] is True
    assert captured["method"] == "POST"
    # [DONE] 不作为 chunk 产出，只解析两段 delta
    assert [c["choices"][0]["delta"]["content"] for c in chunks] == ["你", "好"]


def test_adapter_invoke_stream_wraps_http_error_before_first_chunk(monkeypatch):
    """测试：首 chunk 前的 HTTP 错误被包装成 RuntimeError，便于上层 fallback 捕获。"""
    monkeypatch.setenv("OPENAI_API_KEY", "openai-real-key")
    config = AppConfig.from_env()
    registry = ProviderRegistry(config)

    class _FakeStreamResponse:
        status_code = 429

        def raise_for_status(self):
            import httpx

            raise httpx.HTTPStatusError(
                "rate limited",
                request=httpx.Request("POST", "https://x"),
                response=httpx.Response(429, request=httpx.Request("POST", "https://x")),
            )

        def read(self):
            return b"rate limited"

        def iter_lines(self):
            yield from []

    class _FakeStreamCM:
        def __enter__(self):
            return _FakeStreamResponse()

        def __exit__(self, *exc):
            return False

    import httpx

    monkeypatch.setattr(httpx, "stream", lambda *a, **kw: _FakeStreamCM())

    adapter = registry.get("gpt-4o")
    with pytest.raises(RuntimeError, match="request failed \\(429\\)"):
        list(adapter.invoke_stream([{"role": "user", "content": "hi"}], model="gpt-4o"))


def _stream_chunks(*deltas):
    """构造一个产出若干 delta chunk 的 invoke_stream 替身迭代器。"""
    for d in deltas:
        yield {"choices": [{"delta": {"content": d}}]}


def test_streaming_endpoint_passes_through_primary_provider(monkeypatch):
    """场景 1：主 provider 成功 → 客户端收到 delta 帧、: gateway metadata 注释、[DONE]。"""
    import gateway_app
    from fastapi.testclient import TestClient

    service = _build_gateway_service(monkeypatch, "us")

    class StreamingOpenAI(OpenAIAdapter):
        def invoke_stream(self, messages, **kwargs):
            yield {"choices": [{"delta": {"content": "hello"}}]}
            yield {"choices": [{"delta": {"content": " world"}}], "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7}}

    service.registry.adapters["gpt-4o"] = StreamingOpenAI(api_key="openai-key", base_url="https://x")

    client = TestClient(gateway_app.app)
    with client.stream(
        "POST",
        "/v1/chat/completions",
        headers={"X-API-Key": "global-key"},
        json={"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}], "stream": True},
    ) as resp:
        assert resp.status_code == 200
        assert "text/event-stream" in resp.headers["content-type"]
        lines = list(resp.iter_lines())

    data_payloads = [ln[len("data: "):] for ln in lines if ln.startswith("data: ")]
    # 最后一帧是 [DONE]
    assert data_payloads[-1] == "[DONE]"
    # 中间帧是 OpenAI 兼容 chunk
    chunks = [__import__("json").loads(p) for p in data_payloads[:-1]]
    contents = [c["choices"][0]["delta"]["content"] for c in chunks if c.get("choices")]
    assert contents == ["hello", " world"]
    # metadata 注释行携带命中 provider
    meta_lines = [ln for ln in lines if ln.startswith(": gateway ")]
    assert meta_lines
    meta = __import__("json").loads(meta_lines[0][len(": gateway "):])
    assert meta["provider"] == "openai"
    assert meta["fallback_trace"][-1]["status"] == "success"


def test_streaming_endpoint_falls_back_before_first_chunk(monkeypatch):
    """场景 2：主 provider 首 chunk 前失败 → 切到备用 provider，客户端只收到备用 chunk。"""
    import gateway_app
    from fastapi.testclient import TestClient

    service = _build_gateway_service(monkeypatch, "us")

    class FailingOpenAI(OpenAIAdapter):
        def invoke_stream(self, messages, **kwargs):
            raise RuntimeError("openai down")
            yield  # 让函数成为生成器

    class OkDeepSeek(DeepSeekAdapter):
        def invoke_stream(self, messages, **kwargs):
            yield {"choices": [{"delta": {"content": "from deepseek"}}]}

    service.registry.adapters["gpt-4o"] = FailingOpenAI(api_key="openai-key", base_url="https://x")
    service.registry.adapters["deepseek-chat"] = OkDeepSeek(api_key="deepseek-key", base_url="https://x")

    client = TestClient(gateway_app.app)
    with client.stream(
        "POST",
        "/v1/chat/completions",
        headers={"X-API-Key": "global-key"},
        json={"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}], "stream": True},
    ) as resp:
        assert resp.status_code == 200
        lines = list(resp.iter_lines())

    chunks = [__import__("json").loads(ln[len("data: "):]) for ln in lines if ln.startswith("data: ") and ln[len("data: "):] != "[DONE]"]
    contents = [c["choices"][0]["delta"]["content"] for c in chunks if c.get("choices")]
    assert contents == ["from deepseek"]
    # metadata 记录主失败、备用成功
    meta = __import__("json").loads([ln for ln in lines if ln.startswith(": gateway ")][0][len(": gateway "):])
    assert meta["provider"] == "deepseek"
    assert [t["provider"] for t in meta["fallback_trace"]] == ["openai", "deepseek"]
    assert meta["fallback_trace"][0]["status"] == "failed"
    assert meta["fallback_trace"][1]["status"] == "success"


def test_streaming_endpoint_no_fallback_after_first_chunk(monkeypatch):
    """场景 3：主 provider 产出首 chunk 后失败 → 不切换，客户端收到首 chunk + error 帧。"""
    import gateway_app
    from fastapi.testclient import TestClient

    service = _build_gateway_service(monkeypatch, "us")

    class MidFailOpenAI(OpenAIAdapter):
        def invoke_stream(self, messages, **kwargs):
            yield {"choices": [{"delta": {"content": "partial"}}]}
            raise RuntimeError("upstream cut off")
            yield  # 让函数成为生成器

    class OkDeepSeek(DeepSeekAdapter):
        def invoke_stream(self, messages, **kwargs):
            yield {"choices": [{"delta": {"content": "should not appear"}}]}

    service.registry.adapters["gpt-4o"] = MidFailOpenAI(api_key="openai-key", base_url="https://x")
    service.registry.adapters["deepseek-chat"] = OkDeepSeek(api_key="deepseek-key", base_url="https://x")

    client = TestClient(gateway_app.app)
    with client.stream(
        "POST",
        "/v1/chat/completions",
        headers={"X-API-Key": "global-key"},
        json={"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}], "stream": True},
    ) as resp:
        assert resp.status_code == 200
        lines = list(resp.iter_lines())

    chunks = [__import__("json").loads(ln[len("data: "):]) for ln in lines if ln.startswith("data: ") and ln[len("data: "):] != "[DONE]"]
    # 首个是正常 delta
    assert chunks[0]["choices"][0]["delta"]["content"] == "partial"
    # 随后是 error 帧（不再 fallback 到 deepseek）
    assert "error" in chunks[1]
    assert "upstream cut off" in chunks[1]["error"]["message"]
    # metadata 只含主一项（成功，因首帧已提交）
    meta = __import__("json").loads([ln for ln in lines if ln.startswith(": gateway ")][0][len(": gateway "):])
    assert [t["provider"] for t in meta["fallback_trace"]] == ["openai"]
    assert meta["fallback_trace"][0]["status"] == "success"


def test_streaming_endpoint_all_providers_fail_before_first_chunk(monkeypatch):
    """场景 4：三家都在首 chunk 前失败 → 客户端收到 error 帧 + [DONE]，无内容帧。"""
    import gateway_app
    from fastapi.testclient import TestClient

    service = _build_gateway_service(monkeypatch, "us")

    class FailingOpenAI(OpenAIAdapter):
        def invoke_stream(self, messages, **kwargs):
            raise RuntimeError("openai down")
            yield

    class FailingDeepSeek(DeepSeekAdapter):
        def invoke_stream(self, messages, **kwargs):
            raise RuntimeError("deepseek down")
            yield

    class FailingQwen(QwenAdapter):
        def invoke_stream(self, messages, **kwargs):
            raise RuntimeError("qwen down")
            yield

    service.registry.adapters["gpt-4o"] = FailingOpenAI(api_key="openai-key", base_url="https://x")
    service.registry.adapters["deepseek-chat"] = FailingDeepSeek(api_key="deepseek-key", base_url="https://x")
    service.registry.adapters["qwen-max"] = FailingQwen(api_key="qwen-key", base_url="https://x")

    client = TestClient(gateway_app.app)
    with client.stream(
        "POST",
        "/v1/chat/completions",
        headers={"X-API-Key": "global-key"},
        json={"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}], "stream": True},
    ) as resp:
        assert resp.status_code == 200
        lines = list(resp.iter_lines())

    chunks = [__import__("json").loads(ln[len("data: "):]) for ln in lines if ln.startswith("data: ") and ln[len("data: "):] != "[DONE]"]
    # 仅一个 error 帧，无任何 delta 内容
    assert len(chunks) == 1
    assert "error" in chunks[0]
    # metadata 记录三家全部失败
    meta = __import__("json").loads([ln for ln in lines if ln.startswith(": gateway ")][0][len(": gateway "):])
    assert [t["provider"] for t in meta["fallback_trace"]] == ["openai", "deepseek", "qwen"]
    assert all(t["status"] == "failed" for t in meta["fallback_trace"])


# ===== KeyStore 持久化测试 =====
def test_sqlite_key_store_seeds_builtin_keys():
    """测试：内置 default_tenants 作为种子灌入，demo-key/global-key 立即可查。"""
    from core.keystore import SqliteKeyStore

    store = SqliteKeyStore(
        path=":memory:",
        seed={
            "demo-key": {"tenant_id": "tenant-a", "region": "cn"},
            "global-key": {"tenant_id": "tenant-b", "region": "us"},
        },
    )

    ctx = store.get("demo-key")
    assert ctx is not None
    assert ctx.tenant_id == "tenant-a"
    assert ctx.region == "cn"

    ctx = store.get("global-key")
    assert ctx is not None
    assert ctx.region == "us"

    # 未登记的 key 返回 None
    assert store.get("not-exist") is None
    assert store.exists("not-exist") is False


def test_sqlite_key_store_put_generates_and_persists_key():
    """测试：put 不传 api_key 时自动生成 gw_ 前缀密钥并落库，立即可查。"""
    from core.keystore import SqliteKeyStore

    store = SqliteKeyStore(path=":memory:")
    key = store.put(tenant_id="tenant-c", region="us")

    assert key.startswith("gw_")
    assert store.exists(key) is True
    ctx = store.get(key)
    assert ctx.tenant_id == "tenant-c"
    assert ctx.region == "us"


def test_sqlite_key_store_put_with_explicit_key_idempotent():
    """测试：传入已存在的 api_key 时不重复插入，原样返回。"""
    from core.keystore import SqliteKeyStore

    store = SqliteKeyStore(path=":memory:")
    k1 = store.put(tenant_id="t", region="cn", api_key="custom-key")
    k2 = store.put(tenant_id="t", region="cn", api_key="custom-key")

    assert k1 == k2 == "custom-key"
    assert store.exists("custom-key")


def test_sqlite_key_store_persists_across_calls_on_same_connection():
    """测试：同一 store 实例（单一连接）内多次 get 能读到先前 put 的数据。"""
    from core.keystore import SqliteKeyStore

    store = SqliteKeyStore(path=":memory:", seed={"demo-key": {"tenant_id": "a", "region": "cn"}})
    new_key = store.put(tenant_id="b", region="us")

    # 种子与新签发的 key 都在
    assert store.get("demo-key").tenant_id == "a"
    assert store.get(new_key).tenant_id == "b"


def test_gateway_service_issues_key_persisted_to_store():
    """测试：GatewayService.issue_api_key 写入 key_store，authenticate 能查到。"""
    from core.keystore import SqliteKeyStore

    store = SqliteKeyStore(
        path=":memory:",
        seed={"demo-key": {"tenant_id": "tenant-a", "region": "cn"}},
    )
    service = GatewayService(AppConfig.from_env(), key_store=store)

    new_key = service.issue_api_key(tenant_id="tenant-d", region="us")
    ctx = service.authenticate(new_key)
    assert ctx.tenant_id == "tenant-d"
    assert ctx.region == "us"

    # 内置种子 key 仍可鉴权
    assert service.authenticate("demo-key").tenant_id == "tenant-a"

    # 未知 key 抛 ValueError
    with pytest.raises(ValueError):
        service.authenticate("unknown")


def test_shutdown_closes_key_store_without_error(monkeypatch):
    """测试：FastAPI 关闭时调用 key_store.close() 不报错。"""
    import gateway_app
    from fastapi.testclient import TestClient

    monkeypatch.delenv("GATEWAY_ADMIN_KEY", raising=False)
    config = AppConfig.from_env()
    gateway_app.config = config
    gateway_app.service = GatewayService(config)

    # with 语句触发 lifespan 的 shutdown 阶段，执行 _close_key_store
    with TestClient(gateway_app.app) as client:
        resp = client.get("/health")
        assert resp.status_code == 200

    # 关闭后再调用 close 应安全（幂等，不抛异常）
    gateway_app.service.key_store.close()

