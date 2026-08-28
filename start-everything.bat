@echo off
chcp 65001 >nul

echo [1/3] 停止 Windows 原生 Ollama ...
net stop Ollama >nul 2>&1 || echo [提示] 原生 Ollama 未运行或无需停止（建议右键"以管理员身份运行"）

echo [2/3] 启动 ai-eval-kit 服务（Mock + Ollama）...
cd /d E:\AI_Evaluation_Framework
docker compose up -d

echo [3/3] 启动 Dify ...
if exist "D:\dify-main\docker\docker-compose.yaml" (
    cd /d D:\dify-main\docker
    docker compose up -d
) else (
    echo [跳过] 未找到 Dify compose（D:\dify-main\docker\docker-compose.yaml），请确认路径
)

echo.
echo ============ 全部服务已尝试拉起 ============
echo   Mock 工具 : http://localhost:5001
echo   Ollama    : http://localhost:11434
echo   Dify      : http://localhost  ^(或你的配置端口^)
echo   停止全部  : 分别在各目录执行 docker compose down
echo ============================================
pause
