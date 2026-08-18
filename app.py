# 导入应用程序实例
from gateway_app import app

# 应用程序入口点
if __name__ == "__main__":
    import uvicorn

    # 使用 uvicorn 服务器运行 FastAPI 应用
    # host="0.0.0.0" - 在所有网络接口上监听
    # port=8000 - 监听端口 8000
    # reload=True - 启用自动重新加载模式（适用于开发环境）
    uvicorn.run("app:app", host="0.0.0.0", port=8000, reload=True)
