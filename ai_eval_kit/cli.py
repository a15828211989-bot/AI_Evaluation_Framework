"""命令行入口（一条命令跑评测）。

用法：
  python -m ai_eval_kit run evalsets/text_qa.yaml
  python -m ai_eval_kit baseline evalsets/rag_qa.yaml     # 生成基线快照
  python -m ai_eval_kit list-metrics
  python -m ai_eval_kit list-adapters
"""
from __future__ import annotations

import argparse
import os
import re
import sys

import yaml

from .runner import Runner, load_evalset
from . import reporter
from .metrics import list_metrics
from .schemas import StandardMode
from .adapters.factory import _REGISTRY


def _find_config() -> str:
    for cand in (os.environ.get("AI_EVAL_CONFIG"), "config.yaml", "config.example.yaml"):
        if cand and os.path.exists(cand):
            return cand
    raise FileNotFoundError("未找到 config.yaml，请用 --config 指定或置于当前目录")


_ENV_RE = re.compile(r"\$\{([^}]+)\}")


def _expand_env(obj):
    """递归展开配置中的 ${ENV_VAR}（架构图：key 用环境变量注入）。"""
    if isinstance(obj, str):
        return _ENV_RE.sub(lambda m: os.environ.get(m.group(1), ""), obj)
    if isinstance(obj, dict):
        return {k: _expand_env(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_expand_env(v) for v in obj]
    return obj


def _resolve_evalset(arg: str, project_root: str, config: dict) -> str:
    if os.path.exists(arg):
        return arg
    ed = config.get("evalsets_dir", "evalsets")
    for cand in (
        os.path.join(project_root, arg),
        os.path.join(project_root, ed, arg),
        os.path.join(project_root, ed, os.path.basename(arg)),
    ):
        if os.path.exists(cand):
            return cand
    raise FileNotFoundError(f"未找到评测集：{arg}")


def _summary(report, html, js) -> str:
    lines = [f"\n===== {report.name} =====", f"状态：{'PASS' if report.passed else 'FAIL'}"]
    for m, mean in report.metric_mean.items():
        ps = report.metric_pass.get(m)
        pstxt = "通过" if ps is True else ("未通过" if ps is False else "跳过(无基线)")
        bm = report.metric_baseline.get(m)
        d = report.metric_delta.get(m)
        if bm is not None and d is not None:
            tag = " ⚠退化" if ps is False else ""
            lines.append(f"  {m}: 当前 {mean:.4f} | 基线 {bm:.4f} | Δ {d:+.4f}{tag}  [{pstxt}]")
        else:
            lines.append(f"  {m}: {mean:.4f}  [{report.metric_ci.get(m)}]  {pstxt}")
    lines.append(f"调用：{report.total_calls}　费用：${report.total_cost:.4f}")
    if report.perf:
        p = report.perf
        lines.append(
            f"性能[模型层]：RPS={p.get('rps')} P95={p.get('latency_p95')}s "
            f"TTFT={p.get('ttft_mean')}s TPS={p.get('tps')} 错误率={p.get('error_rate')} "
            f"成本=${p.get('total_cost_usd')}"
        )
    lines.append(f"报告：{html}")
    lines.append(f"JSON：{js}")
    return "\n".join(lines)


def main() -> None:
    p = argparse.ArgumentParser(prog="ai-eval-kit", description="AI 评测框架（效果+性能+自动化）")
    sub = p.add_subparsers(dest="cmd")
    run_p = sub.add_parser("run", help="运行一次评测")
    run_p.add_argument("evalset", help="评测集 YAML 路径")
    run_p.add_argument("--config", default=None)
    run_p.add_argument("--regression", action="store_true",
                       help="回归模式：把所有 standard 切到 baseline，对照 results/baseline/<name>.json 比退化")
    base_p = sub.add_parser("baseline", help="生成基线快照")
    base_p.add_argument("evalset")
    base_p.add_argument("--config", default=None)
    sub.add_parser("list-metrics", help="列出已注册指标")
    sub.add_parser("list-adapters", help="列出已注册适配器")

    args = p.parse_args()
    if args.cmd == "list-metrics":
        for n, c in list_metrics().items():
            arrow = "↑越高越好" if c.direction else "↓越低越好"
            print(f"  {n:16} 适用={c.applicable_types} {arrow}")
        return
    if args.cmd == "list-adapters":
        print("  已注册适配器：" + ", ".join(_REGISTRY.keys()))
        return
    if args.cmd in ("run", "baseline"):
        config_path = args.config or _find_config()
        with open(config_path, encoding="utf-8") as f:
            config = yaml.safe_load(f)
        config = _expand_env(config)
        project_root = os.path.dirname(os.path.abspath(config_path))
        evalset = load_evalset(_resolve_evalset(args.evalset, project_root, config))
        runner = Runner(config, project_root)
        if args.cmd == "baseline":
            snap = runner.save_baseline(evalset)
            print(f"[baseline] 已保存 {evalset.name} 基线：{snap}")
            return
        if args.regression:
            # 回归模式：覆盖各 standard 为 baseline 模式，对照已存基线比退化
            for s in evalset.standard:
                s.mode = StandardMode.BASELINE
            print(f"[regression] 已进入基线对照模式，容差 tolerance={evalset.standard[0].tolerance if evalset.standard else 0.05}")
        report = runner.run_evalset(evalset)
        html, js = reporter.write_report(
            report, os.path.join(project_root, config.get("results_dir", "results")), project_root
        )
        print(_summary(report, html, js))
        sys.exit(0 if report.passed else 1)
    p.print_help()


if __name__ == "__main__":
    main()
