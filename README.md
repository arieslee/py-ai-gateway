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

## API 使用示例

### 健康检查

```bash
curl http://localhost:8000/health
```

### 发送聊天请求

```bash
curl -X POST http://localhost:8000/v1/chat/completions \
  -H "Authorization: Bearer demo-key" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "gpt-4",
    "messages": [{"role": "user", "content": "Hello"}],
    "temperature": 0.7
  }'
```

### 指定租户和区域

```bash
curl -X POST http://localhost:8000/v1/chat/completions \
  -H "Authorization: Bearer demo-key" \
  -H "X-Tenant-Region: cn" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "qwen-plus",
    "messages": [{"role": "user", "content": "你好"}],
    "temperature": 0.7
  }'
```

## Architecture overview

1. Access and security layer
2. Routing and resilience engine
3. Model adapter matrix
4. Observability and billing
5. Prompt governance and guardrails
