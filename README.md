# AI Gateway Py

A compact Python reference implementation for a multi-provider AI gateway covering:

- API key authentication and tenant context
- token-bucket rate limiting
- region-aware routing to Qwen or OpenAI-compatible endpoints
- prompt guardrails for JSON-mode output validation

## 环境需求

- **Python**: 3.11 或更高版本
- **操作系统**: Windows, macOS, Linux
- **依赖包**:
  - fastapi >= 0.111.0
  - uvicorn >= 0.30.0
  - pydantic >= 2.7.0
  - httpx >= 0.27.0
  - redis >= 5.0.5 (可选，用于分布式缓存)

## 安装步骤

### 1. 克隆或下载项目

```bash
cd ai-gateway-py
```

### 2. 创建虚拟环境（推荐）

```bash
# Windows
python -m venv venv
venv\Scripts\activate

# macOS/Linux
python3 -m venv venv
source venv/bin/activate
```

### 3. 安装依赖

```bash
# 安装基础依赖
pip install -e .

# 安装开发依赖（用于测试）
pip install -e ".[dev]"
```

## 配置方式

### 1. 环境变量配置

应用支持通过环境变量配置各个 AI 提供商的 API 密钥。创建 `.env` 文件或直接设置系统环境变量：

```bash
# OpenAI 配置
export OPENAI_API_KEY="your-openai-api-key"

# 阿里云通义千问配置
export QWEN_API_KEY="your-qwen-api-key"

# DeepSeek 配置
export DEEPSEEK_API_KEY="your-deepseek-api-key"

# 抖音豆包配置
export DOUBAO_API_KEY="your-doubao-api-key"
```

### 2. Python 代码配置

在代码中直接加载配置：

```python
from config import AppConfig

# 从环境变量加载配置
config = AppConfig.from_env()

# 或使用默认配置（需要手动填充 API 密钥）
config = AppConfig()
config.providers["openai"].api_key = "your-api-key"
config.providers["openai"].base_url = "https://api.openai.com/v1"
```

### 3. 配置参数说明

| 参数 | 默认值 | 说明 |
|------|--------|------|
| rate_limit_capacity | 10 | 令牌桶限流器的容量 |
| rate_limit_refill_rate | 2 | 令牌桶限流器的填充速率 (tokens/sec) |
| default_timeout_seconds | 10.0 | 默认请求超时时间（秒） |
| default_retry_count | 2 | 默认重试次数 |
| GATEWAY_DB_PATH | data/gateway.db | X-API-Key 持久化存储路径，设为 `:memory:` 则用内存库 |
| GATEWAY_ADMIN_KEY | （空） | 签发密钥接口的管理密钥；未设置时允许匿名签发 |

### 4. API 密钥持久化

X-API-Key 持久化在 SQLite 中（默认 `data/gateway.db`），进程重启后仍保留。内置的 `demo-key` / `global-key` 作为种子数据在启动时写入，已存在的不覆盖。通过 `/v1/api-keys` 签发的密钥会落库并立即可用于鉴权。

存储层采用可替换的 `KeyStore` 抽象（见 `core/keystore.py`），默认 `SqliteKeyStore`；如需 MySQL 等其他后端，实现 `KeyStore` 接口后在 `build_key_store` 中替换即可。

> 多 worker 部署：SQLite 文件模式同机多 worker 可共享；跨机部署需改用 MySQL 等共享存储。

## 运行方式

### 1. 开发模式（带热重载）

```bash
python app.py
```

应用将在 `http://0.0.0.0:8000` 启动，支持自动代码重新加载。

### 2. 生产模式

```bash
uvicorn app:app --host 0.0.0.0 --port 8000 --workers 4
```

### 3. 使用 Gunicorn 和 Uvicorn Workers（推荐生产环境）

```bash
pip install gunicorn
gunicorn app:app -w 4 -k uvicorn.workers.UvicornWorker --bind 0.0.0.0:8000
```

### 4. Docker 运行（可选）

```bash
# 构建镜像
docker build -t ai-gateway-py .

# 运行容器
docker run -p 8000:8000 \
  -e OPENAI_API_KEY="your-key" \
  -e QWEN_API_KEY="your-key" \
  ai-gateway-py
```

## 测试

### 运行所有测试

```bash
pytest -q
```

或使用 Python 解释器：

```bash
D:/env/python3/python.exe -m pytest -q
```

### 运行特定测试

```bash
pytest tests/test_gateway.py -v
```

### 查看测试覆盖率

```bash
pytest --cov=. tests/
```

## API 接口文档

网关对外暴露以下 HTTP 接口。除 `健康检查`、`模型列表`、`签发密钥` 外，业务接口均需在请求头携带 `X-API-Key` 进行鉴权（注意：使用 `X-API-Key`，而非 `Authorization: Bearer`）。每次鉴权请求会消耗一个令牌桶限流配额，超限返回 `429`。

### 1. 健康检查

- **方法**：`GET`
- **路径**：`/health`
- **请求头 / 参数**：无

```bash
curl http://localhost:8000/health
```

返回示例：

```json
{"status": "ok"}
```

### 2. 模型列表

- **方法**：`GET`
- **路径**：`/v1/models`
- **请求头 / 参数**：无

```bash
curl http://localhost:8000/v1/models
```

返回示例：

```json
{"data": ["gpt-4", "gpt-4o", "gpt-4-turbo", "gpt-3.5-turbo", "gpt-5.5", "qwen-max", "qwen-plus", "qwen-turbo", "qwen-long", "deepseek-chat", "deepseek-coder", "deepseek-v4-flash", "doubao-pro-32k", "doubao-lite-4k"]}
```

### 3. 签发 API 密钥

- **方法**：`POST`
- **路径**：`/v1/api-keys`
- **请求头**：

| 头部 | 必填 | 说明 |
|------|------|------|
| `X-Admin-Key` | 否 | 仅当设置了环境变量 `GATEWAY_ADMIN_KEY` 时必填，且必须与之匹配；未设置时允许匿名签发 |

- **请求体（JSON）**：

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `tenant_id` | string | 是 | 新密钥绑定的租户 ID |
| `region` | string | 是 | 新密钥绑定的区域，影响路由（如 `cn` / `us`） |

```bash
curl -X POST http://localhost:8000/v1/api-keys \
  -H "Content-Type: application/json" \
  -d '{"tenant_id": "tenant-a", "region": "cn"}'
```

返回示例：

```json
{"api_key": "gw_<random>", "tenant_id": "tenant-a", "region": "cn"}
```

### 4. 聊天补全

- **方法**：`POST`
- **路径**：`/v1/chat/completions`
- **请求头**：

| 头部 | 必填 | 说明 |
|------|------|------|
| `X-API-Key` | 是 | 租户 API 密钥（可用内置的 `demo-key` / `global-key`，或通过「签发 API 密钥」接口生成） |

- **请求体（JSON）**：

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `messages` | array | 是 | 聊天消息列表，至少 1 条；每条为 `{"role": "user", "content": "..."}` |
| `model` | string | 否 | 模型名称，省略时按租户区域路由默认模型（cn→`qwen-max`，us→`gpt-4o`） |
| `stream` | boolean | 否 | 是否流式返回，默认 `false` |
| `response_format` | object | 否 | 设为 `{"type": "json_object"}` 时强制 JSON 模式输出 |

> 模型支持按前缀匹配：以 `gpt`、`qwen`、`deepseek`、`doubao` 开头的模型名均可接受，详见「模型列表」。请求会先尝试主提供商，失败时按区域备用链自动切换（`fallback_trace` 字段记录每个提供商的尝试结果）。

#### 非流式请求

```bash
curl -X POST http://localhost:8000/v1/chat/completions \
  -H "X-API-Key: demo-key" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "gpt-4",
    "messages": [{"role": "user", "content": "Hello"}]
  }'
```

返回示例（关键字段）：

```json
{
  "provider": "openai",
  "region": "cn",
  "model": "gpt-4",
  "stream": false,
  "guardrail_prompt": "...",
  "usage": {"prompt_tokens": 120, "completion_tokens": 80, "total_tokens": 200},
  "fallback_trace": [{"provider": "openai", "model": "gpt-4", "status": "success"}],
  "response": {"provider": "openai", "model": "gpt-4o", "text": "...", "tokens": {...}}
}
```

若所有提供商均失败，返回 `502`，`detail` 中带 `fallback_trace`：

```json
{
  "detail": {
    "error": "Model request failed: ...",
    "fallback_trace": [{"provider": "openai", "model": "gpt-4", "status": "failed", "reason": "..."}]
  }
}
```

#### 流式请求

```bash
curl -X POST http://localhost:8000/v1/chat/completions \
  -H "X-API-Key: demo-key" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "qwen-plus",
    "messages": [{"role": "user", "content": "你好"}],
    "stream": true
  }'
```

返回 `text/event-stream`，数据帧原样透传 provider 的 `chat.completion.chunk`，末尾发 `data: [DONE]`；网关元数据（命中 provider、fallback 轨迹）以 SSE 注释行 `: gateway {...}` 携带，标准 SSE 客户端会忽略。流式 fallback 仅在首个 chunk 到达前生效，提交后中途失败转为 error 帧结束。

#### 指定区域路由

租户区域由 `X-API-Key` 绑定的区域决定（`demo-key`→cn，`global-key`→us），无需在请求中显式传入。若要更换区域，用对应区域的密钥或签发新密钥：

```bash
curl -X POST http://localhost:8000/v1/chat/completions \
  -H "X-API-Key: global-key" \
  -H "Content-Type: application/json" \
  -d '{
    "messages": [{"role": "user", "content": "Hello"}],
    "response_format": {"type": "json_object"}
  }'
```

### 错误码

| 状态码 | 含义 |
|--------|------|
| `400` | 请求的模型不受支持 |
| `401` | `X-API-Key` 无效 |
| `403` | 签发密钥时 `X-Admin-Key` 不匹配 |
| `429` | 令牌桶限流，请降低请求频率 |
| `502` | 所有提供商均失败 |

## Architecture overview

1. Access and security layer
2. Routing and resilience engine
3. Model adapter matrix
4. Observability and billing
5. Prompt governance and guardrails
