"""报告层（架构图第七节）：JSON + HTML。

- JSON：机器可读，供趋势对比 / 入库
- HTML：可视化，含指标均值 + 95% 置信区间 + 整体判定 + 性能 + 失败样本明细
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict

from .schemas import EvalReport


def _report_to_dict(report: EvalReport) -> dict:
    return asdict(report)


def write_report(report: EvalReport, results_dir: str, project_root: str) -> tuple[str, str]:
    os.makedirs(results_dir, exist_ok=True)
    json_path = os.path.join(results_dir, f"{report.name}.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(_report_to_dict(report), f, ensure_ascii=False, indent=2, default=str)
    html_path = os.path.join(results_dir, f"{report.name}.html")
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(render_html(report))
    return html_path, json_path


def render_html(report: EvalReport) -> str:
    status = "✅ PASS" if report.passed else "❌ FAIL"
    rows = ""
    for m, mean in report.metric_mean.items():
        ci = report.metric_ci.get(m, (0, 0))
        ps = report.metric_pass.get(m)
        pstxt = "通过" if ps is True else ("未通过" if ps is False else "跳过(无基线)")
        bm = report.metric_baseline.get(m)
        d = report.metric_delta.get(m)
        if bm is not None and d is not None:
            bcol = f"{bm:.4f}"
            dcol = f'<span class="{"fail" if ps is False else "pass"}">{d:+.4f}</span>'
        else:
            bcol, dcol = "—", "—"
        rows += (
            f"<tr><td>{m}</td><td>{mean:.4f}</td>"
            f"<td>[{ci[0]:.4f}, {ci[1]:.4f}]</td><td>{bcol}</td><td>{dcol}</td><td>{pstxt}</td></tr>"
        )
    perf = ""
    if report.perf:
        p = report.perf

        def _fv(k):
            v = p.get(k)
            return f"{v:.4f}" if isinstance(v, float) else (str(v) if v is not None else "—")

        perf = (
            "<h3>性能（模型层 perf）</h3><table><tr><th>指标</th><th>值</th></tr>"
            f"<tr><td>并发 users</td><td>{p.get('users')}</td></tr>"
            f"<tr><td>总请求</td><td>{p.get('total_requests')}</td></tr>"
            f"<tr><td>RPS</td><td>{_fv('rps')}</td></tr>"
            f"<tr><td>错误率</td><td>{_fv('error_rate')}</td></tr>"
            f"<tr><td>延迟 P50/P95/P99(s)</td><td>{_fv('latency_p50')} / {_fv('latency_p95')} / {_fv('latency_p99')}</td></tr>"
            f"<tr><td>TTFT 均值/P50/P95(s)</td><td>{_fv('ttft_mean')} / {_fv('ttft_p50')} / {_fv('ttft_p95')}</td></tr>"
            f"<tr><td>吞吐 TPS(token/s)</td><td>{_fv('tps')}</td></tr>"
            f"<tr><td>吞吐(字/s)</td><td>{_fv('chars_per_sec')}</td></tr>"
            f"<tr><td>总 token(提示/生成)</td><td>{p.get('total_prompt_tokens')} / {p.get('total_completion_tokens')}</td></tr>"
            f"<tr><td>估算成本(USD)</td><td>${p.get('total_cost_usd')}</td></tr>"
            "</table>"
        )
    # 失败样本明细（error 或 任一标准未过）
    fail_rows = ""
    for s in report.samples:
        failed = s.error or any(v is False for v in s.passed.values())
        if not failed:
            continue
        pred_disp = s.prediction if s.prediction is not None else (s.pred_tool_calls if s.pred_tool_calls is not None else "")
        fail_rows += (
            f"<tr><td>{s.index}</td><td>{_esc(s.error or '标准未达标')}</td>"
            f"<td>{_esc(str(s.prompt)[:80])}</td><td>{_esc(str(pred_disp)[:120])}</td>"
            f"<td>{_esc(str(s.scores))}</td></tr>"
        )
    fail_html = ""
    if fail_rows:
        fail_html = (
            "<h3>失败样本明细</h3><table><tr><th>#</th><th>原因</th><th>输入</th>"
            "<th>输出</th><th>分数</th></tr>" + fail_rows + "</table>"
        )
    return f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<style>body{{font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;background:#f5f7fa;color:#1f2937;padding:24px;}}
h1{{color:#1e3a8a;}} h3{{color:#0f172a;margin-top:20px;}} table{{border-collapse:collapse;width:100%;margin-top:8px;font-size:13px;}}
th,td{{border:1px solid #e2e8f0;padding:6px 8px;text-align:left;}} th{{background:#f8fafc;}}
.card{{background:#fff;border:1px solid #e3e8ef;border-radius:10px;padding:16px 20px;margin-top:14px;}}
.pass{{color:#059669;font-weight:700;}} .fail{{color:#dc2626;font-weight:700;}}</style></head>
<body><div class="card"><h1>{report.name} — <span class="{'pass' if report.passed else 'fail'}">{status}</span></h1>
<p>类型：{report.type}　模型：{report.model}　样本数：{report.total}</p>
<p>总调用：{report.total_calls}　估算费用：${report.total_cost:.4f}</p></div>
<div class="card"><h3>指标汇总（均值 + 95% 置信区间 + 基线对照 Δ）</h3>
<table><tr><th>指标</th><th>均值</th><th>95% CI</th><th>基线</th><th>Δ(当前-基线)</th><th>整体判定</th></tr>{rows}</table></div>
<div class="card">{perf}</div>
<div class="card">{fail_html}</div>
<footer style="color:#94a3b8;font-size:12px;margin-top:16px;">ai-eval-kit 报告 · 仅本地产物</footer>
</body></html>"""


def _esc(s: str) -> str:
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
