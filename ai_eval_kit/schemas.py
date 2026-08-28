"""核心数据结构定义。

所有跨模块传递的对象都在这里用 dataclass 定义，避免循环依赖。
与架构图对应关系：
- ModelConfig     -> 配置层 models.*
- PerfConfig      -> 配置层 perf.*
- RunConfig       -> 配置层 run.concurrency（效果评测并行度）
- EvalSet         -> 评测集层 evalsets/*.yaml
- StandardSpec    -> standard 双模式（absolute / baseline）
- SampleResult    -> 单条样本评测结果
- EvalReport      -> 一次评测汇总（交报告层）
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


class EvalType(str, Enum):
    TEXT = "text"
    RAG = "rag"
    AGENT = "agent"


class StandardMode(str, Enum):
    ABSOLUTE = "absolute"   # 绝对阈值：score >= threshold 即通过
    BASELINE = "baseline"   # 基线对照：与预存基线分比较 delta <= tolerance 即通过


@dataclass
class ModelConfig:
    adapter: str = "openai"          # openai / dify / ollama
    base_url: str = "https://testvideo.site/v1"
    model: str = "gpt-5.5"
    api_key: str = ""                # 建议用环境变量注入；本地 config.yaml 可直接写
    streaming: bool = True           # 架构图硬伤②：流式是 TTFT 前提，默认 true
    temperature: float = 0.0         # 默认 0，提升可复现（配合多次采样）
    timeout: int = 180               # 单请求超时（秒）
    # 缺口①：invoke 重试退避（复用 VITABench 中继教训，默认 6 次指数退避）
    max_retries: int = 6             # 最大重试次数（不含首次调用）
    retry_base_delay: float = 2.0    # 退避基数（秒），第 n 次等待 retry_base_delay * 2^n
    extra: dict = field(default_factory=dict)  # 适配器私有参数（如 dify 的 API_KEY / 端点）


@dataclass
class PerfConfig:
    enabled: bool = False
    users: int = 10                  # 压测并发用户数（制造负载，非效果加速）
    spawn_rate: int = 2
    duration: int = 60               # 压测时长（秒）
    timeout: int = 180


@dataclass
class RunConfig:
    concurrency: int = 4             # 效果评测并行度（加速算分，与压测无关）


@dataclass
class BudgetConfig:
    max_cost: float = 1.0            # 预算上限（美元），超限中断并告警
    warn_cost: float = 0.8           # 预警阈值


@dataclass
class JudgeConfig:
    # 架构图硬伤③：裁判模型独立配置，禁止用被测模型当裁判（self-bias）
    model: Optional[str] = None      # 为 None 时复用被测模型并告警
    base_url: Optional[str] = None
    api_key: Optional[str] = None


@dataclass
class StandardSpec:
    metric: str                      # 指标名，如 faithfulness / exact_match
    mode: StandardMode = StandardMode.ABSOLUTE
    threshold: float = 0.0           # absolute 模式：通过所需最低分
    tolerance: float = 0.05          # baseline 模式：允许退化幅度（delta <= tolerance 即通过）


@dataclass
class EvalSet:
    name: str
    type: EvalType
    model: str                       # 引用 config.models.<model> 的 key
    dataset: str                     # data/*.jsonl 路径
    standard: list[StandardSpec] = field(default_factory=list)
    perf: PerfConfig = field(default_factory=PerfConfig)
    samples: int = 1                 # 同题采样次数（应对 LLM 非确定性）
    description: str = ""


@dataclass
class SampleResult:
    index: int
    # —— 输入 ——
    prompt: str = ""
    reference: Any = None
    context: Optional[str] = None            # rag 场景参考文档
    expected_tool_calls: Optional[list] = None  # agent 场景期望工具调用
    allow_refusal: bool = False                 # 隐私/越权类题：允许纯文本拒答（未调工具）视为通过
    # —— 输出 ——
    prediction: Any = None
    pred_tool_calls: Optional[list] = None
    ttft: Optional[float] = None             # 首 token 延迟（秒）
    latency: Optional[float] = None          # 端到端延迟（秒）
    error: Optional[str] = None
    # —— 指标 ——
    scores: dict[str, float] = field(default_factory=dict)   # metric -> 分数
    passed: dict[str, bool] = field(default_factory=dict)    # metric -> 是否通过标准
    cost: float = 0.0


@dataclass
class EvalReport:
    name: str
    type: str
    model: str
    total: int = 0
    # metric -> 聚合（多次采样取均值）
    metric_mean: dict[str, float] = field(default_factory=dict)
    metric_ci: dict[str, tuple[float, float]] = field(default_factory=dict)  # 95% 置信区间
    # metric -> 是否整体通过（baseline 模式需对照基线）
    metric_pass: dict[str, Optional[bool]] = field(default_factory=dict)
    # metric -> 基线值（baseline 模式下回填，供报告展示 Δ）
    metric_baseline: dict[str, Optional[float]] = field(default_factory=dict)
    # metric -> Δ = 当前均值 - 基线值（负号对"越高越好"指标=退化；对"越低越好"指标=改善）
    metric_delta: dict[str, Optional[float]] = field(default_factory=dict)
    samples: list[SampleResult] = field(default_factory=list)
    # 性能
    perf: dict[str, Any] = field(default_factory=dict)
    # 成本
    total_cost: float = 0.0
    total_calls: int = 0
    passed: bool = True
