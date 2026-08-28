@echo off
chcp 65001 >nul
cd /d E:\AI_Evaluation_Framework

echo 正在停止 Windows 原生 Ollama（避免 11434 端口冲突 / 模型目录被双写）...
net stop Ollama >nul 2>&1 || echo [提示] 原生 Ollama 未运行或无需停止（如需彻底停止请右键"以管理员身份运行"本脚本）

echo 正在拉起 Docker 服务：Mock 工具 + Ollama ...
docker compose up -d

echo.
echo ============ 启动完成 ============
echo  Mock 工具服务 : http://localhost:5001   ^(OpenAPI: http://localhost:5001/openapi.json^)
echo  Ollama API    : http://localhost:11434
echo  查看日志     : docker compose logs -f
echo  停止服务     : docker compose down
echo ================================
pause
