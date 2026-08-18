## 目标
当请求使用 GPT/OpenAI 模型时，自动通过 `.env` 中配置的代理地址发起请求；其他提供商（qwen / deepseek / doubao）不受影响。未配置代理时 GPT 请求正常直连，保持向后兼容。

## 实现方案

### 1. `config.py` — 给 `ProviderConfig` 增加 `proxy_url` 字段，并从环境变量读取
- 在 `ProviderConfig` 数据类中新增 `proxy_url: str = ""`。
- 在 `AppConfig.from_env()` 中读取 `OPENAI_PROXY_URL` 环境变量，仅注入到 `openai` 这个 provider 的配置上（其他 provider 保持空字符串）。
- 这样把"是否走代理"完全收敛到配置层，adapter 只看 `proxy_url` 是否非空，无需硬编码"GPT 模型"判断——而只有 openai 的配置会有值，自然就只对 GPT 生效。

### 2. `core/adapters.py` — `BaseAdapter` 接收并使用 `proxy_url`
- `BaseAdapter.__init__` 增加 `proxy_url: str = ""` 参数并保存为 `self.proxy_url`（带默认值，保持现有调用兼容）。
- `invoke()` 中构造 `httpx.post(...)` 的调用：当 `self.proxy_url` 非空时传入 `proxy=self.proxy_url`；为空时不传 `proxy` 参数，行为与现状完全一致。
  - httpx 模块级函数支持 `proxy=` 关键字（httpx≥0.27，项目约束满足）。
  - 用条件构造 kwargs dict 的方式，避免空字符串被传入导致 httpx 报错。

### 3. `providers/registry.py` — 创建 adapter 时传入 `proxy_url`
- 在 `ProviderRegistry.get()` 里构造 adapter 时，把 `provider_config.proxy_url` 一并传给 adapter 构造函数。

### 4. `.env.example` — 增加配置项说明
- 新增 `OPENAI_PROXY_URL=` 并加注释说明：仅对 GPT/OpenAI 模型生效，留空则直连。

### 5. 测试 — `tests/test_gateway.py`
- 新增测试：设置 `OPENAI_PROXY_URL` 后，`ProviderRegistry.get("gpt-4o")` 返回的 `OpenAIAdapter` 实例 `proxy_url` 等于配置值。
- 新增测试：不设置 `OPENAI_PROXY_URL` 时，`proxy_url` 为空字符串（验证向后兼容）。
- 可选：用 monkeypatch 拦截 `httpx.post`，验证非空 proxy_url 时确实带上了 `proxy=` 参数。

## 涉及文件
- `config.py`
- `core/adapters.py`
- `providers/registry.py`
- `.env.example`
- `tests/test_gateway.py`

## 不改动的部分
- `services/gateway_service.py`、`gateway_app.py` 无需改动：它们已经通过 `ProviderRegistry.get()` 拿到带配置的 adapter，配置层一变，链路自动生效。
- 其他 provider 的配置不引入 proxy 相关逻辑。

## 风险与验证
- httpx `proxy=` 在 ≥0.27 可用，与 `pyproject.toml` 中 `httpx>=0.27.0` 一致。
- 通过"空字符串不传 proxy 参数"保证未配置时行为不变，现有测试不受影响。
- 实现完成后运行 `pytest` 确认全绿。