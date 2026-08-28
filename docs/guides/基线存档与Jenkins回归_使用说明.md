# 基线存档 + Jenkins 回归 —— 使用说明

> 解决什么：让评测从"跑一次看一眼"变成"可持续回归的体系"。
> 一句话：**存基线 → 重跑比退化 = 闭环**。

---

## 一、为什么要做这两块（大白话）

你 8/26 跑过一版客服 Agent 评测：tool_select 0.925、param_acc 0.925……这是**当前这版的水平**。

- **没基线、没回归**：下周改了提示词再跑出 0.88，你只能靠脑子记"上一版多少来着"——记混是必然的。每次都是孤立数字，前后不连通。
- **存基线** = 把"上次公认最好的成绩"冻在 `results/baseline/<评测集名>.json` 里，当墙上的参照物。
- **Jenkins 回归** = 雇个不用睡觉的助教：你改完点一下，它自动跑评测、拿新成绩和基线比、退步就亮红灯、结果自动归档。
- 两者合起来 = **任何一次改动都能立刻知道"有没有把质量搞坏"**——这才是评测工程师值钱的地方。

三句话面试版：
1. 基线存档解决"前后结果不连通、靠记忆对比会乱"。
2. Jenkins 回归解决"手动跑+手动比太累、容易漏"。
3. 合起来 = 评测从"一次性快照"变成"持续守卫质量不退化的闭环"。

---

## 二、两条命令

框架里 `ai-eval-kit` 已支持这两条（基座是 `runner.save_baseline` + `standard` 的 `baseline` 模式）：

### 1) 存基线（手动，满意时冻结）
```bat
cd /d E:\AI_Evaluation_Framework
call .venv\Scripts\activate.bat
set PYTHONUTF8=1
python -m ai_eval_kit baseline evalsets\dify_agent_full.yaml
```
- 会真实跑一遍评测（64题 × samples=3 ≈ 192 次调用，**有 token 成本**），把各指标均值写进
  `results\baseline\dify_agent_full.json`。
- **何时跑**：你对当前质量满意、决定"就以这版为标杆"时，手动跑一次。
- 辅助脚本：`scripts/ci/save_baseline.bat`（内容同上，双击即跑）。

### 2) 回归（对照基线比退化）
```bat
python -m ai_eval_kit run evalsets\dify_agent_full.yaml --regression
```
- `--regression` 会把所有指标切到 `baseline` 模式，自动读 `results\baseline\dify_agent_full.json`，
  算每个指标的 **Δ = 当前均值 − 基线值**。
- 判定：`Δ` 在容差 `tolerance`（默认 0.05）内 → 通过；超出 → **不通过（退化）**。
- 退出码：有退化 → `1`（CI 标红）；都在容差内 → `0`（绿）。
- 报告里**直接显示「当前值 | 基线值 | Δ」**，退步的 Δ 标红，不用自己心算。
- 辅助脚本：`scripts/ci/run_regression.bat`。

> 容差写在评测集 YAML 的 `tolerance` 字段（没写则用默认 0.05）。想更严就调小，比如 0.02。

---

## 三、Jenkins 接入（你之前拍板：手动触发、跑本机 localhost:8080）

### 方式 A：Pipeline（推荐，版本可控）
1. Jenkins → 新建 Item → 选 **Pipeline** → 确定。
2. 在 Pipeline 段选 **"Pipeline script"**，把仓库里的 `ci/Jenkinsfile` 整段粘进去。
3. 保存 → **立即构建**。
4. 想定时跑：在任务里加 **Build Triggers → Build periodically**，填 `H 3 * * *`（每天凌晨 3 点）。

`ci/Jenkinsfile` 做了三件事：
- 调 `scripts/ci/run_regression.bat` 的核心命令（`python -m ai_eval_kit run ... --regression`）；
- 退出码 1 → 构建标红（检测到退化），0 → 绿；
- `post` 里 `archiveArtifacts results/**/*` 把每次报告+基线都归档，事后可追溯。

### 方式 B：Freestyle（更直观）
1. 新建 Item → **Freestyle project** → 确定。
2. **Build → Add build step → Execute Windows batch command**，填：
   ```bat
   cd /d E:\AI_Evaluation_Framework
   call .venv\Scripts\activate.bat
   set PYTHONUTF8=1
   python -m ai_eval_kit run evalsets\dify_agent_full.yaml --regression
   ```
3. **Post-build Actions → Archive the artifacts**，填 `results/**/*`。
4. 保存 → **立即构建**。bat 的非零退出会自动让构建变红/绿。

---

## 四、闭环怎么转（日常用法）

```
① 你对当前质量满意
        ↓ 跑一次 scripts/ci/save_baseline.bat
② 基线被钉死（results/baseline/dify_agent_full.json）
        ↓ 之后每次改完 Agent/换模型
③ 点一下 Jenkins（或 scripts/ci/run_regression.bat）
        ↓ 自动跑评测 + 比基线
④ 没退化 → 绿，安心合并；有退化 → 红，立刻排查改动
        ↓ 确认是"真改善"而非"偶然"
⑤ 满意了再跑一次 save_baseline 把基线往前推
```

关键点：**基线是你手动决定的，CI 绝不自动覆盖基线**。否则"上次跑分"永远等于"这次跑分"，退化就被掩盖了。

---

## 五、诚实边界（面试/实操都别说错）

- 基线对比的是**指标均值**，LLM 有非确定性，所以评测集开了 `samples: 3` 取均值 + 95% 置信区间降噪。
- `n` 偏小（20~64）时单次分数仍有方差，**Δ 轻微超容差可能是噪声**，要结合置信区间判断，别一见红就慌。
- 框架只做"编排 + 聚合 + 比对 + 展示"，分数来自各指标/裁判本身，面试别说成自研算法。
- **密钥安全**：`config.yaml` 含真实 API Key，本地 Jenkins 可用，但**别提交到 Git**（仓库已 gitignore）；Jenkins 里也别把 Key 写进 Jenkinsfile。
- 真实回归监控还应补：性能层（Locust P95/错误率）、生产可观测（Langfuse），本步只闭环了"效果层回归"。
