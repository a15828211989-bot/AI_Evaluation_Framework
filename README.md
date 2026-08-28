# ai-eval-kit

> 把「AI 评测」当成「软件测试工程」来做：评测集 = 测试用例，评测标准（阈值）= 测试通过标准，指标 = 断言，runner = pytest。

一个**轻量、配置驱动、开箱即用**的 AI 评测脚手架，集成三类能力：

- **AI 效果评测**：文本生成（text）/ RAG 问答（rag）/ Agent 工具调用（agent）
- **AI 性能评测**：TTFT、RPS、P50/P95/P99 延迟、错误率（内置并发压测，思想来自 Locust 实战）
- **AI 自动化评测**：一条命令跑全部，结果可接入 CI/CD（GitHub Actions）

## ✨ 特性

- 🧪 **效果评测**：文本 / RAG / Agent 工具调用，指标可插拔（exact_match、BLEU、ROUGE、ragas、llm_judge、toolcall、f1…）
- 🚀 **性能评测**：TTFT、RPS、P50/P95/P99 延迟、错误率（内置并发压测，思想来自 Locust 实战）
- 🔁 **非确定性处理**：`samples` 多次采样取均值 + **95% 置信区间**，区间重叠不下"显著"结论
- 📊 **可视化报告**：HTML（人读）+ JSON（机读），CI 红绿门禁（退出码 0/1）
- 🛡️ **裁判校准意识**：judge 独立配置、禁止 self-bias；附真实校准案例（对齐率 7/12 → 10/12）
- 🔌 **易扩展**：指标 / 适配器自动注册，引擎零改动即可加新能力

## 📑 目录

- [一、为什么做这个](#一为什么做这个)
- [二、安装](#二安装)
- [三、配置](#三配置)
- [四、快速开始](#四快速开始三步)
- [五、评测集格式](#五评测集格式)
- [六、standard 双模式](#六standard-双模式判定严谨性)
- [七、性能评测](#七性能评测perf)
- [八、扩展：自定义指标 / 适配器](#八扩展自定义指标--适配器)
- [九、目录结构](#九目录结构)
- [十、设计决策与诚实边界](#十设计决策与诚实边界面试请如实讲)
- [十一、已知限制 / 路线图](#十一已知限制--路线图)
- [十二、示例评测报告（本仓库自带）](#十二示例评测报告本仓库自带)
- [十三、配置与密钥安全](#十三配置与密钥安全重要)
- [License](#license)

---

## 一、为什么做这个

传统测试工程师转型 AI 测试时，最大的 gap 是「评测工程化」。本框架把你已经熟悉的测试工程思维平移到 AI 评测：

| 传统测试 | AI 评测（本框架） |
|---|---|
| 测试用例 | 评测集（evalsets/*.yaml + data/*.jsonl） |
| 测试通过标准 | standard（阈值 / 基线对照） |
| 断言 | 指标（Metric.compute → 分数） |
| pytest runner | `ai_eval_kit run` |
| jmeter / locust 性能测试 | 内置 perf 模块 |
| CI/CD | GitHub Actions |

**定位**：业务评测的「开箱即用脚手架」，**不对标** EvalScope / OpenCompass（它们是 benchmark 平台）。指标复用成熟库（evaluate / ragas），框架价值在「标准化流程 + 自动化 + 接入工作流」。

---

## 二、安装

```bash
# 建议用 Python 3.12（避开 3.13 部分包的源码编译坑）
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# 只跑 text 评测（最小依赖）：
pip install openai pyyaml evaluate

# rag 评测额外需要：
pip install ragas datasets
```

---

## 三、配置

复制模板并填 key（或保留 `${RAG_API_KEY}` 用环境变量）：

```bash
cp config.example.yaml config.yaml
# 编辑 config.yaml 填入你的 api_key
export RAG_API_KEY=sk-xxxx        # 若用环境变量方式
```

`config.yaml` 关键字段（注意**两类并发已拆分**，见设计说明）：

```yaml
models:
  prod:                       # 被测模型
    adapter: openai
    base_url: https://testvideo.site/v1
    model: gpt-5.5
    api_key: ${RAG_API_KEY}   # 推荐环境变量，避免落盘
    streaming: true           # 必须 true：流式是 TTFT 的前提
    temperature: 0.0
    timeout: 180
    max_retries: 6            # 重试：瞬时错误指数退避（缺口①），应对中继限流/TLS重置/空SSE
    retry_base_delay: 2.0     # 退避基数（秒），第 n 次等待 retry_base_delay * 2^n

run:
  concurrency: 4              # 效果评测并行度（加速算分，非压测）

perf:
  enabled: false             # 评测集里可逐任务开启
  users: 10                  # 压测并发用户数（制造负载）
  spawn_rate: 2
  duration: 60

budget:
  max_cost: 1.0              # 预算上限（美元），超限中断；应对 RAGAS/LLM-judge 二次调用烧钱
  warn_cost: 0.8

judge:                       # 裁判模型独立配置（硬伤③：禁止 self-bias）
  model: null                # 建议填独立 key；为 null 复用被测模型并告警
```

> ⚠️ **安全**：`config.yaml` 含真实 key，已被 `.gitignore` 忽略。**开源前务必删除或改用 `config.example.yaml` + 环境变量**。

---

## 四、快速开始（三步）

```bash
# 1) 写/改评测集（evalsets/*.yaml，已附 3 个示例）
# 2) 填 config.yaml（api_key / 并发 / 时间）
# 3) 一条命令跑
python -m ai_eval_kit run evalsets/text_qa.yaml
```

输出：`results/<name>.html`（可视化报告）+ `results/<name>.json`（机器可读）。

CLI 子命令：

```bash
python -m ai_eval_kit run evalsets/rag_qa.yaml          # 跑一次评测
python -m ai_eval_kit baseline evalsets/rag_qa.yaml    # 生成基线快照（baseline 模式用）
python -m ai_eval_kit list-metrics                     # 列出已注册指标
python -m ai_eval_kit list-adapters                    # 列出已注册适配器
```

退出码：全部标准通过 = 0，有未通过 = 1（方便 CI 卡质量门禁）。

---

## 五、评测集格式

每个 `evalsets/*.yaml` = 一个评测任务，声明 `type` 切换场景。

### text（文本生成）

```yaml
name: 文本问答评测
type: text
model: prod
dataset: data/text_qa.jsonl
standard:
  - metric: exact_match
    mode: absolute
    threshold: 0.6
  - metric: rouge_l
    mode: absolute
    threshold: 0.5
```
`data/text_qa.jsonl` 每行：`{"prompt": "...", "reference": "..."}`

### rag（RAG 问答）

```yaml
name: RAG知识库问答评测
type: rag
model: prod
dataset: data/rag_qa.jsonl
standard:
  - metric: faithfulness
    mode: absolute
    threshold: 0.8
```
`data/rag_qa.jsonl` 每行：`{"prompt": "...", "reference": "...", "context": "参考文档"}`
> 需先 `pip install ragas datasets`；ragas 默认用 OpenAI 客户端，配置 `OPENAI_API_KEY` 或 `config.judge`。

### agent（工具调用）

```yaml
name: Agent工具调用评测
type: agent
model: prod
dataset: data/agent_toolcall.jsonl
standard:
  - metric: tool_select
    mode: absolute
    threshold: 0.8
  - metric: param_acc
    mode: absolute
    threshold: 0.7
  - metric: over_call       # direction=False，越低越好
    mode: absolute
    threshold: 0.1
  - metric: miss_call       # direction=False，越低越好
    mode: absolute
    threshold: 0.1
```
`data/agent_toolcall.jsonl` 每行含 `prompt` / `tools`（OpenAI function schema）/ `expected_tool_calls`。

#### 实战：客服 Agent 评测（含 F1）

需求规格见 [`docs/requirements/customer_service_agent.md`](docs/requirements/customer_service_agent.md)：把「客服回答要实现什么效果」翻译成量化指标（幻觉率 ≤5%、意图识别准确率 ≥90%、F1 ≥0.6、工具调用准确率 ≥85%、过度/漏调用 ≤10%、TTFT ≤3s、解答完整度 ≥0.85）。

```yaml
# evalsets/customer_service_agent.yaml
name: 客服Agent评测
type: agent
model: prod
dataset: data/customer_service_agent.jsonl
standard:
  - metric: tool_select      # 意图识别准确率
    threshold: 0.9
  - metric: param_acc        # 工具调用准确率（参数填对）
    threshold: 0.85
  - metric: over_call        # 过度调用率（越低越好）
    threshold: 0.1
  - metric: miss_call        # 漏调用率（越低越好）
    threshold: 0.1
  - metric: f1               # 回答与标准话术重叠度（新增指标）
    threshold: 0.6
  - metric: llm_judge        # 解答完整度/正确性（需裁判模型）
    threshold: 0.85
samples: 3                   # 同题采样 3 次取均值 + 95% 置信区间
```
`data/customer_service_agent.jsonl` 5 条场景：查物流 / 退换货 / 查订单 / 优惠券核销 / 转人工，每条含 `tools` + `expected_tool_calls` + `reference`（标准话术）。
> 含糊率（faithfulness）需 ragas embedding 端点，暂未纳入；`llm_judge` 需独立裁判（见 `config.judge`）。

---

## 六、standard 双模式（判定严谨性）

| 模式 | 含义 | 适用 |
|---|---|---|
| `absolute` | `score ≥ threshold`（或越低越好指标 `score ≤ threshold`）即通过 | 快速验证、有业务依据的硬指标 |
| `baseline` | 先跑一次 baseline 存基线分，新模型对比基线，退化幅度 `delta ≤ tolerance` 即通过 | 模型迭代回归、跨版本对比 |

`baseline` 用法：

```yaml
standard:
  - metric: faithfulness
    mode: baseline
    tolerance: 0.05
```
```bash
python -m ai_eval_kit baseline evalsets/rag_qa.yaml   # 存 results/baseline/rag_qa.json
python -m ai_eval_kit run evalsets/rag_qa.yaml         # 对比基线判「是否退化」
```
> `absolute` 阈值跨模型/跨集不可比；推荐用 `baseline` 做严谨回归。

---

## 七、性能评测（perf）

在每个评测集里加 `perf:` 块即随效果评测附带压测（**perf 不是独立 type**，贴合「填并发数+时间就能用」）：

```yaml
perf:
  enabled: true
  users: 10          # 压测并发用户数
  duration: 30
```
报告里包含：RPS、错误率、P50/P95/P99 延迟、TTFT 均值。**流式是 TTFT 的前提**——适配器默认 `streaming=true`，否则 TTFT 测不出（只会拿到整体延迟）。

---

## 八、扩展：自定义指标 / 适配器

**加一个新指标**（自动注册，引擎无需改动）：

```python
# ai_eval_kit/metrics/my_metric.py
from .base import register, Metric
from ..schemas import SampleResult

@register
class MyMetric(Metric):
    name = "my_metric"
    applicable_types = ["text"]
    # direction = True  # 默认越高越好；越低越好设 False

    def compute(self, pred, ref, sample: SampleResult) -> float:
        return 1.0 if pred == ref else 0.0
```
在 `ai_eval_kit/metrics/__init__.py` 里 `from . import my_metric` 即生效。

**加一个新适配器**（openai / dify / ollama 之外）：

```python
# ai_eval_kit/adapters/my_adapter.py
from .base import BaseAdapter, Prediction

class MyAdapter(BaseAdapter):
    def invoke(self, prompt, context=None, tools=None, **kwargs) -> Prediction:
        ...
```
在 `ai_eval_kit/adapters/factory.py` 的 `_REGISTRY` 注册 `{"my": MyAdapter}`。

---

## 九、目录结构

```
AI_Evaluation_Framework/
├── ai_eval_kit/              # 框架源码
│   ├── schemas.py            # 核心数据结构（ModelConfig/PerfConfig/EvalSet/SampleResult/EvalReport）
│   ├── adapters/             # 模型适配器：openai(含OneAPI) / dify / ollama
│   ├── metrics/              # 指标插件：exact_match / bleu / rouge_l / ragas / llm_judge / toolcall / f1
│   ├── runner.py             # 执行引擎（load→assemble→invoke→score→judge→aggregate）
│   ├── perf.py               # 性能评测（asyncio 并发 + TTFT/延迟分布）
│   ├── budget.py             # 成本与预算计数
│   ├── reporter.py           # HTML + JSON 报告（含 95% 置信区间）
│   └── cli.py                # 命令行入口
├── evalsets/                 # 你主要写这里：评测集 YAML（text/rag/agent）
├── data/                     # 评测集引用的数据集（jsonl）
├── knowledge_base/           # RAG 知识库文档
├── results/                  # 评测产物（已 gitignore）
├── examples/                 # 脱敏示例报告（已提交，供快速预览）
├── scripts/                  # 可执行辅助脚本
│   ├── calibration/          # 裁判校准：calibrate_judge.py + _calib_one.py
│   ├── mock/                 # Mock 工具服务：mock_tools_server.py
│   ├── perf/                 # 性能对照：compare_layers.py
│   └── ci/                   # CI 辅助脚本：save_baseline.bat / run_regression.bat
├── ci/                       # Jenkins Pipeline
│   └── Jenkinsfile
├── docs/                     # 文档与笔记
│   ├── requirements/         # 需求文档（客服 Agent / 选型 / 性能）
│   ├── guides/               # 使用说明与指标体系
│   ├── interviews/           # 面试问答稿
│   ├── architecture.html     # 框架大白话图解
│   ├── roadmap.md            # 评测体系补全路线图
│   └── handoff_*.md          # 上下文交接
├── config.yaml               # 本地配置（含 key，已 gitignore）
├── config.example.yaml       # 配置模板（提交用）
├── requirements.txt          # 依赖清单
└── .github/workflows/        # GitHub Actions CI
```

---

## 十、设计决策与诚实边界（面试请如实讲）

1. **指标复用成熟库**：BLEU/ROUGE 用 `evaluate`，RAG 用 `ragas`，**不重写算法**。框架价值在「流程标准化 + 自动化 + 接入工作流」，不是发明新指标。
2. **轻量脚手架定位**：不对标 EvalScope / OpenCompass，定位「业务评测开箱即用」。
3. **两类并发拆分**：`run.concurrency`（效果评测加速）与 `perf.users`（压测负载）语义不同，勿混。
4. **流式是 TTFT 前提**：适配器默认 `streaming=true`；非流式测不出 TTFT。
5. **二次调用成本**：RAGAS / LLM-judge 需再调裁判模型（单样本 2-4 倍调用），内置 `budget.max_cost` 预算上限 + 调用计数；裁判模型独立配置，禁止 self-bias。
6. **非确定性**：`samples` 多次采样取均值 + 95% 置信区间；配合 `baseline` 判「是否退化」比绝对阈值更严谨。
7. **缺口①已补：invoke 重试退避**：所有适配器 `invoke` 统一走 `BaseAdapter._safe_call`，对**可重试瞬时错误**（限流 429/503/502、TLS 重置、RemoteDisconnected、空流、超时）做指数退避（默认 6 次，`retry_base_delay * 2^n`）。打中转站压测/评测时不再因单次抖动误判错误、白烧 token；不可重试错误（如 400 参数错）直接失败不重试。重试次数记进 `Prediction.retries` 并在报告可见。
7. **与旧 eval-pipeline 关系**：本框架为独立沉淀的工程化产品；旧 eval-pipeline 是研究性实践（ceval/mmlu 等 benchmark 仍建议交给 EvalScope）。

---

## 十一、已知限制 / 路线图

- 多模态评测：type 预留 `multimodal`，MVP 未实现（优先级低）。
- 安全评测（越狱/提示注入）：尚未作为独立 type，可后续补充。
- 多轮对话评测：当前 dataset 为单行，后续支持 `history` 字段。
- 评测集质量校验：reference 正确性由使用者保证（rubbish in → rubbish out）。

---

## 十二、示例评测报告（本仓库自带）

为方便快速了解产物形态，仓库 `examples/` 内置几份**脱敏后的真实评测报告**（仅去掉端点与 key，数据可复现）：

| 文件 | 内容 | 关键数据（示例） |
|---|---|---|
| `examples/sample_agent_eval.html` / `.json` | 客服 Agent 全面评测（64 题 / 9 类 / 6 指标） | 工具选择 / 参数准确率 / 过度-漏调用 / F1 / llm_judge 多维量化，带 95% 置信区间 |
| `examples/sample_agent_load.html` | Locust 端到端压测 Dify Agent | Avg 8651ms / P95 12000ms / 0 失败（轻负载 smoke，正确时延口径） |
| `examples/sample_model_perf.html` | 模型层性能探针 | TTFT 4288ms / TPOT 16.2ms / 吞吐 62 t/s |

> 这些报告由本框架真实跑出，仅脱敏端点与 key，数字可复现、经得起问。

---

## 十三、配置与密钥安全（重要）

- **`config.yaml` 含真实 API Key，已被 `.gitignore` 忽略，不会提交到仓库。**
- 开源 / 协作时：复制 `config.example.yaml` 为 `config.yaml`，并通过**环境变量**注入 key（如 `export RAG_API_KEY=...`），不要把 key 写进文件提交。
- 所有脚本默认从环境变量读取 key，缺省值为占位符 `<你的...Key>`，运行前请自行设置，切勿提交真实 key。
- 若你 fork / 二次开发，请在提交前执行 `git status` 确认无 `config.yaml`、无 `*.json` 密钥泄露。

---

## License

MIT —— 自由使用、修改、分发，注明出处即可。

