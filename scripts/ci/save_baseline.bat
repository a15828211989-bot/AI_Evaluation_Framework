@echo off
REM 存基线：把你当前这版评测结果冻结为"参照物"
REM 何时跑：你对当前 Agent/模型质量满意时，手动跑一次，把成绩钉死成基线
REM 注意：会真实调用模型（64题×samples=3 ≈ 192 次调用，有 token 成本）
cd /d E:\AI_Evaluation_Framework
call .venv\Scripts\activate.bat
set PYTHONUTF8=1
python -m ai_eval_kit baseline evalsets\dify_agent_full.yaml
echo.
echo 基线已写入：results\baseline\dify_agent_full.json
echo 之后跑回归对比的就是这份基线。
