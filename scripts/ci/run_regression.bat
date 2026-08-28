@echo off
REM 回归：对照已存基线，比"有没有退化"
REM 何时跑：改了 Agent 提示词 / 换了模型 / 升了版本后，点一下就知道质量有没有掉
REM 退出码：有指标 Δ 超出容差 → 退出码 1（Jenkins/CI 据此标红）；都在容差内 → 0（绿）
REM 前提：必须先跑过 save_baseline.bat 生成 results\baseline\dify_agent_full.json
cd /d E:\AI_Evaluation_Framework
call .venv\Scripts\activate.bat
set PYTHONUTF8=1
python -m ai_eval_kit run evalsets\dify_agent_full.yaml --regression
