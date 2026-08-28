"""执行引擎（架构图第四节，run() = pytest）。

流程：load() → assemble() → invoke() → score() → judge() → aggregate()
- 按 type 装配适配器 + 指标（自动发现）
- 效果评测并发度 = run.concurrency（加速，非压测）
- 同题 samples 次采样 → 取均值 + 95% 置信区间（应对 LLM 非确定性）
- standard 双模式：absolute（绝对值）/ baseline（对照预存基线，更严谨）
- 顺带跑 perf（若 evalset.perf.enabled）
"""
from __future__ import annotations

import concurrent.futures
import json
import os
import statistics
from typing import Any

import yaml

from .adapters.factory import build_adapter
from .budget import CostTracker
from .metrics import get_metric, set_judge_adapter
from .perf import PerfRunner
from .schemas import (
    EvalSet,
    EvalType,
    StandardMode,
    StandardSpec,
    ModelConfig,
    PerfConfig,
    RunConfig,
    BudgetConfig,
    JudgeConfig,
    SampleResult,
    EvalReport,
)


def load_evalset(path: str) -> EvalSet:
    with open(path, encoding="utf-8") as f:
        d = yaml.safe_load(f)
    standards = [
        StandardSpec(
            metric=s["metric"],
            mode=StandardMode(s.get("mode", "absolute")),
            threshold=float(s.get("threshold", 0.0)),
            tolerance=float(s.get("tolerance", 0.05)),
        )
        for s in d.get("standard", [])
    ]
    pd = d.get("perf", {}) or {}
    perf = PerfConfig(
        enabled=bool(pd.get("enabled", False)),
        users=int(pd.get("users", 10)),
        spawn_rate=int(pd.get("spawn_rate", 2)),
        duration=int(pd.get("duration", 60)),
        timeout=int(pd.get("timeout", 180)),
    )
    return EvalSet(
        name=d.get("name", os.path.basename(path).rsplit(".", 1)[0]),
        type=EvalType(d["type"]),
        model=d["model"],
        dataset=d["dataset"],
        standard=standards,
        perf=perf,
        samples=int(d.get("samples", 1)),
        description=d.get("description", ""),
    )


def _to_modelcfg(d: dict) -> ModelConfig:
    known = {"adapter", "base_url", "model", "api_key", "streaming", "temperature",
             "timeout", "max_retries", "retry_base_delay"}
    extra = {k: v for k, v in d.items() if k not in known}
    return ModelConfig(
        adapter=d.get("adapter", "openai"),
        base_url=d.get("base_url", "https://testvideo.site/v1"),
        model=d.get("model", "gpt-5.5"),
        api_key=d.get("api_key", ""),
        streaming=bool(d.get("streaming", True)),
        temperature=float(d.get("temperature", 0.0)),
        timeout=int(d.get("timeout", 180)),
        max_retries=int(d.get("max_retries", 6)),
        retry_base_delay=float(d.get("retry_base_delay", 2.0)),
        extra=extra,
    )


class Runner:
    def __init__(self, config: dict, project_root: str):
        self.config = config
        self.project_root = project_root
        self.models = {k: _to_modelcfg(v) for k, v in config.get("models", {}).items()}
        self.run_cfg = RunConfig(**config.get("run", {}))
        self.perf_cfg = PerfConfig(**{k: v for k, v in config.get("perf", {}).items()})
        self.budget_cfg = BudgetConfig(**config.get("budget", {}))
        self.judge_cfg = JudgeConfig(**config.get("judge", {}))
        self.cost = CostTracker(max_cost=self.budget_cfg.max_cost, warn_cost=self.budget_cfg.warn_cost)
        self.results_dir = config.get("results_dir", "results")

    # —— 主入口 ——
    def run_evalset(self, evalset: EvalSet) -> EvalReport:
        model_cfg = self.models.get(evalset.model)
        if model_cfg is None:
            raise ValueError(f"评测集引用了未配置的模型：{evalset.model}（已配置：{list(self.models)}）")
        adapter = build_adapter(model_cfg, self.cost, self.judge_cfg)

        needs_judge = any(get_metric(s.metric).needs_judge for s in evalset.standard)
        # 配置了裁判模型就构建裁判适配器：既供 needs_judge 指标，也供 param_acc 的可选语义兜底
        if needs_judge or self.judge_cfg.model:
            jcfg = self._judge_model_cfg(model_cfg)
            if jcfg is None:
                print("[warn] llm_judge 未配置独立裁判，将复用被测模型（self-bias 风险）")
                jcfg = model_cfg
            set_judge_adapter(build_adapter(jcfg, self.cost, None))

        rows = self._load_dataset(evalset.dataset)
        print(f"[eval] 开始评测 {evalset.name}：{len(rows)} 题 × {evalset.samples} 采样 "
              f"≈ {len(rows) * max(1, evalset.samples)} 次调用", flush=True)
        samples = self._run_samples(adapter, rows, evalset)
        report = self._aggregate(evalset, samples)
        if evalset.perf.enabled:
            prompts = [r.get("prompt", "") for r in rows]
            report.perf = PerfRunner(adapter, prompts, evalset.perf).run()
        report.total_cost = round(self.cost.cost, 6)
        report.total_calls = self.cost.calls
        return report

    def save_baseline(self, evalset: EvalSet) -> dict:
        """跑一遍并保存各指标均值作为基线快照。"""
        report = self.run_evalset(evalset)
        snap = {m: report.metric_mean[m] for m in report.metric_mean}
        os.makedirs(os.path.join(self.project_root, self.results_dir, "baseline"), exist_ok=True)
        path = os.path.join(self.project_root, self.results_dir, "baseline", f"{evalset.name}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(snap, f, ensure_ascii=False, indent=2)
        return snap

    # —— 内部 ——
    def _judge_model_cfg(self, model_cfg: ModelConfig) -> ModelConfig | None:
        if not self.judge_cfg.model:
            return None
        # 裁判模型一律走 openai 兼容协议（judge 配置自带 base_url/model/api_key），
        # 不可复用被测模型的适配器（如 dify_agent），否则会误调被测系统而非裁判模型。
        return ModelConfig(
            adapter="openai",
            base_url=self.judge_cfg.base_url or model_cfg.base_url,
            model=self.judge_cfg.model,
            api_key=self.judge_cfg.api_key or model_cfg.api_key,
            streaming=True,
            temperature=0.0,
            timeout=model_cfg.timeout,
        )

    def _load_dataset(self, rel_path: str) -> list[dict]:
        path = rel_path if os.path.isabs(rel_path) else os.path.join(self.project_root, rel_path)
        rows: list[dict] = []
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
        return rows

    def _run_samples(self, adapter, rows: list[dict], evalset: EvalSet) -> list[SampleResult]:
        metric_instances = {s.metric: get_metric(s.metric)() for s in evalset.standard}
        total = len(rows)
        out: list[SampleResult] = []
        done = 0
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, self.run_cfg.concurrency)) as ex:
            futs = [
                ex.submit(self._run_one, adapter, row, i, evalset, metric_instances)
                for i, row in enumerate(rows)
            ]
            # 用 as_completed 实时打印进度，避免长任务看起来像卡死
            for f in concurrent.futures.as_completed(futs):
                out.append(f.result())
                done += 1
                print(f"[进度] 已完成 {done}/{total} 题", flush=True)
        return out

    def _run_one(self, adapter, row: dict, idx: int, evalset: EvalSet, metric_instances: dict) -> SampleResult:
        prompt = row.get("prompt", "")
        context = row.get("context")
        ref = row.get("reference")
        tools = row.get("tools") if evalset.type == EvalType.AGENT else None
        expected = row.get("expected_tool_calls")
        allow_refusal = bool(row.get("allow_refusal", False))
        n = max(1, evalset.samples)
        preds = [adapter.invoke(prompt, context=context, tools=tools) for _ in range(n)]
        last = preds[-1]
        sr = SampleResult(
            index=idx,
            prompt=prompt,
            reference=ref,
            context=context,
            expected_tool_calls=expected,
            allow_refusal=allow_refusal,
            prediction=last.text,
            pred_tool_calls=last.tool_calls,
            ttft=last.ttft,
            latency=last.latency,
            error=last.error,
        )
        for mname, minst in metric_instances.items():
            vals = []
            for p in preds:
                # agent 类型下：普通指标用「工具调用」判分；需裁判的指标(needs_judge)改用「文本回答」判分
                if evalset.type == EvalType.AGENT and not getattr(minst, "needs_judge", False):
                    pred_arg = p.tool_calls
                else:
                    pred_arg = p.text
                vals.append(minst.compute(pred_arg, ref, sr))
            sr.scores[mname] = statistics.mean(vals) if vals else 0.0
        return sr

    def _aggregate(self, evalset: EvalSet, samples: list[SampleResult]) -> EvalReport:
        baseline = self._load_baseline(evalset.name) if any(s.mode == StandardMode.BASELINE for s in evalset.standard) else {}
        report = EvalReport(
            name=evalset.name,
            type=evalset.type.value,
            model=evalset.model,
            total=len(samples),
            samples=samples,
        )
        all_pass = True
        for spec in evalset.standard:
            mcls = get_metric(spec.metric)
            score_list = [s.scores.get(spec.metric, 0.0) for s in samples]
            mean = statistics.mean(score_list) if score_list else 0.0
            report.metric_mean[spec.metric] = mean
            report.metric_ci[spec.metric] = self._ci(score_list)
            for s in samples:
                s.passed[spec.metric] = (
                    s.scores.get(spec.metric, 0.0) >= spec.threshold
                    if mcls.direction
                    else s.scores.get(spec.metric, 0.0) <= spec.threshold
                )
            if spec.mode == StandardMode.ABSOLUTE:
                report.metric_pass[spec.metric] = (
                    mean >= spec.threshold if mcls.direction else mean <= spec.threshold
                )
            else:
                bm = baseline.get(spec.metric)
                if bm is None:
                    report.metric_pass[spec.metric] = None
                    print(f"[warn] baseline 模式缺少指标 {spec.metric} 的基线，跳过整体判定；"
                          f"请先跑：ai-eval-kit baseline {evalset.name}")
                else:
                    report.metric_baseline[spec.metric] = bm
                    delta = (bm - mean) if mcls.direction else (mean - bm)
                    report.metric_pass[spec.metric] = delta <= spec.tolerance
                    # 带符号 Δ：当前均值 - 基线值。越高越好指标：负=退化；越低越好指标：正=退化
                    report.metric_delta[spec.metric] = round(mean - bm, 4)
            if report.metric_pass[spec.metric] is False:
                all_pass = False
        report.passed = all_pass
        return report

    @staticmethod
    def _ci(score_list: list[float]) -> tuple[float, float]:
        if len(score_list) < 2:
            m = score_list[0] if score_list else 0.0
            return (m, m)
        m = statistics.mean(score_list)
        se = statistics.stdev(score_list) / (len(score_list) ** 0.5)
        lo = max(0.0, m - 1.96 * se)
        hi = min(1.0, m + 1.96 * se)
        return (round(lo, 4), round(hi, 4))

    def _load_baseline(self, name: str) -> dict:
        path = os.path.join(self.project_root, self.results_dir, "baseline", f"{name}.json")
        if not os.path.exists(path):
            return {}
        with open(path, encoding="utf-8") as f:
            return json.load(f)
