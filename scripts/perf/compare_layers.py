"""两层性能对照 + 瓶颈定位（对应 requirements_performance.md 第 6 节硬交付物）。

把「大模型层 perf」和「Agent 端到端 Locust」两套数据放一起，自动算：
  - 两层各自达标情况（按合格线）
  - 瓶颈定位：端到端 P95 − 模型层 P95 = 编排/工具/检索开销

用法：
  # 1) 先跑模型层（perf.py 写进报告 JSON）
  python -m ai_eval_kit run evalsets/xxx.yaml
  # 2) 再跑 Agent 端到端（Locust 导出 stats.csv）
  locust -f locustfile_minimal_v2.py --host http://10.204.243.25 --headless \
      --users 5 --spawn-rate 1 --run-time 3m --csv=agent_perf
  # 3) 对照
  python compare_layers.py \
      --model-perf results/xxx.json \
      --agent-csv agent_perf_stats.csv \
      --agent-users 5 \
      [--agent-name chat] \
      [--out results/compare_layers.md]
"""
from __future__ import annotations

import argparse
import csv
import json
import os


# —— 合格线（源自 requirements_performance.md，初版经验值）——
MODEL_THRESHOLDS = {
    "ttft_mean": ("≤", 3.0, "TTFT 首字延迟(s)"),
    "tps": ("≥", 20.0, "吞吐 TPS(token/s)"),
    "error_rate": ("≤", 0.01, "错误率"),
    "users": ("≥", 10, "并发能力(路)"),
}
AGENT_THRESHOLDS = {
    "p95_s": ("≤", 5.0, "端到端 P95(s)"),
    "rps": ("≥", 5.0, "吞吐 RPS"),
    "error_rate": ("≤", 0.01, "错误率"),
    "concurrency": ("≥", 50, "并发承载(用户)"),
}


def _norm(col: str) -> str:
    return (
        col.strip()
        .lower()
        .replace("%", "pct")
        .replace(" ", "_")
        .replace("(", "")
        .replace(")", "")
        .replace("/", "_")
    )


def load_model_perf(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    perf = data.get("perf") or {}
    return {
        "ttft_mean": perf.get("ttft_mean"),
        "tps": perf.get("tps"),
        "error_rate": perf.get("error_rate"),
        "users": perf.get("users"),
        "latency_p50": perf.get("latency_p50"),
        "latency_p95": perf.get("latency_p95"),
        "latency_p99": perf.get("latency_p99"),
        "total_cost_usd": perf.get("total_cost_usd"),
        "chars_per_sec": perf.get("chars_per_sec"),
    }


def load_agent_csv(path: str, name_filter: str | None = None) -> dict:
    with open(path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    # 取数据行（Name 非空、非 Aggregated），可选按 name_filter 过滤
    cand = [
        r for r in rows
        if r.get("Name") and r["Name"].strip() and r["Name"].strip().lower() != "aggregated"
    ]
    if name_filter:
        cand = [r for r in cand if name_filter.lower() in r["Name"].lower()]
    if not cand:
        raise ValueError(f"Locust stats.csv 未找到可用数据行（name_filter={name_filter!r}）")
    r = cand[0]
    cols = {_norm(k): k for k in r.keys()}

    def _get(*cands: str):
        for c in cands:
            if c in cols:
                v = r[cols[c]]
                try:
                    return float(v)
                except (TypeError, ValueError):
                    return None
        return None

    p95_ms = _get("95pct_ms", "95pct", "95pctile_ms", "95ile_ms")
    median_ms = _get("median_response_time", "median", "50pct_ms")
    rps = _get("requests_s", "rps")
    fail_rate = _get("failure_rate")
    fail_count = _get("failure_count")
    req_count = _get("request_count", "request_count", "number_of_requests")
    error_rate = None
    if fail_rate is not None:
        # 若已是百分比形式（如 0.5 表示 50%），归一化
        error_rate = fail_rate / 100.0 if fail_rate > 1 else fail_rate
    elif fail_count is not None and req_count:
        error_rate = fail_count / req_count if req_count else None
    return {
        "p50_ms": median_ms,
        "p95_ms": p95_ms,
        "rps": rps,
        "error_rate": error_rate,
    }


def judge(value, op, thr):
    if value is None:
        return "—"
    if op == "≤":
        return "✅达标" if value <= thr else "❌不达标"
    if op == "≥":
        return "✅达标" if value >= thr else "❌不达标"
    return "?"


def main() -> None:
    ap = argparse.ArgumentParser(description="两层性能对照 + 瓶颈定位")
    ap.add_argument("--model-perf", required=True, help="ai-eval-kit run 导出的报告 JSON（含 perf 字段）")
    ap.add_argument("--agent-csv", required=True, help="locust --csv 生成的 stats.csv")
    ap.add_argument("--agent-users", type=int, default=None, help="端到端压测并发用户数（Locust CSV 不含，需手填）")
    ap.add_argument("--agent-name", default=None, help="Locust 中端到端请求的 Name 过滤（如 chat / rag_chat_full）")
    ap.add_argument("--out", default=None, help="输出 markdown 路径，默认 results/compare_layers.md")
    args = ap.parse_args()

    mp = load_model_perf(args.model_perf)
    ag = load_agent_csv(args.agent_csv, args.agent_name)
    ag["concurrency"] = args.agent_users

    # 单位统一：Locust 毫秒 → 秒
    ag_p95_s = (ag["p95_ms"] / 1000.0) if ag["p95_ms"] is not None else None
    ag_p50_s = (ag["p50_ms"] / 1000.0) if ag["p50_ms"] is not None else None

    # 瓶颈定位：端到端 P95 − 模型层 P95 = 编排/工具/检索开销
    overhead = None
    if ag_p95_s is not None and mp["latency_p95"] is not None:
        overhead = round(ag_p95_s - mp["latency_p95"], 4)

    lines: list[str] = ["# 两层性能对照与瓶颈定位", ""]

    # —— 一、模型层 ——
    lines.append("## 一、大模型层（perf.py）")
    lines.append("| 指标 | 值 | 合格线 | 判定 |")
    lines.append("|---|---|---|---|")
    for k, (op, thr, label) in MODEL_THRESHOLDS.items():
        v = mp.get(k)
        lines.append(f"| {label} | {v} | {op}{thr} | {judge(v, op, thr)} |")
    lines.append(f"| 延迟 P95(s) | {mp['latency_p95']} | — | — |")
    lines.append(f"| 估算成本(USD) | {mp['total_cost_usd']} | ≤预算 | — |")
    lines.append("")

    # —— 二、Agent 端到端层 ——
    lines.append("## 二、Agent 端到端层（Locust）")
    lines.append("| 指标 | 值 | 合格线 | 判定 |")
    lines.append("|---|---|---|---|")
    ag_rows = {
        "p95_s": ag_p95_s,
        "rps": ag["rps"],
        "error_rate": ag["error_rate"],
        "concurrency": ag["concurrency"],
    }
    for k, (op, thr, label) in AGENT_THRESHOLDS.items():
        v = ag_rows.get(k)
        lines.append(f"| {label} | {v} | {op}{thr} | {judge(v, op, thr)} |")
    lines.append("")

    # —— 三、对照 + 瓶颈 ——
    lines.append("## 三、两层对照与瓶颈定位")
    lines.append(f"- 模型层 P95 延迟：{mp['latency_p95']} s")
    lines.append(f"- Agent 端到端 P95 延迟：{ag_p95_s} s")
    lines.append(f"- **开销（端到端 − 模型层）= {overhead if overhead is not None else 'N/A'} s**")
    if overhead is not None:
        if overhead <= 0.5:
            lines.append("- 结论：开销极小，慢点基本在**模型层**（生成慢/首字慢），优先优化模型或推理端点。")
        elif overhead <= 2:
            lines.append("- 结论：开销中等，瓶颈在**模型层 + Agent 编排**（工具调用/检索/调度），两边一起看。")
        else:
            lines.append("- 结论：开销很大，慢点主要在 **Agent 层**（工具调用耗时 / 检索慢 / 多轮编排 / 上下文拼装），优先查 Langfuse 链路定位慢步骤。")
    lines.append("")

    # —— 四、遗留风险 ——
    lines.append("## 四、遗留风险与补齐建议")
    lines.append("- 端到端首响 TTFT：可用 locustfile_minimal_v2.py 的 `[AI指标] TTFT` 事件单独统计后补入（本次未自动合并）。")
    lines.append("- Agent 层端到端成本：按 `单轮调用次数 × 单轮 token` 估算，本次仅模型层有精确成本。")
    lines.append("- 并发承载结论依赖你手填的 `--agent-users`，请与实际 Locust `--users` 一致。")

    md = "\n".join(lines)
    out = args.out or os.path.join(os.path.dirname(os.path.abspath(args.model_perf)), "compare_layers.md")
    with open(out, "w", encoding="utf-8") as f:
        f.write(md)
    print(md)
    print(f"\n[compare] 已保存对照报告：{out}")


if __name__ == "__main__":
    main()
