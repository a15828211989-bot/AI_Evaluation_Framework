# -*- coding: utf-8 -*-
"""
模型性能探针（最小并发 · 直连 LLM 端点 · 跑完自动出报告）
=====================================================================
目的：隔离测「模型性能」这一层（不走 Dify，不混 RAG/编排），
      拿到 TTFT / TPOT / Token 吞吐 / 端到端时延 的可信数字。

设计贴合练手环境：
  - 并发 = 1（顺序跑，不压），默认只 5 轮、prompt 中等长度 → token 成本极低
  - 仅依赖 Python 标准库（urllib），能跑 Locust 的 Python 直接能跑，不用装包
  - 强制不走代理（ProxyHandler({})），避开「VPN 关了→死代理 7890→连不上中转站」
  - 流式消费 SSE，用 stream_options.include_usage 取准确 completion_tokens

用法（在 E:/AI_Evaluation_Framework 下，用你跑 Locust 的那个 Python）：
  python model_perf_probe.py
  # 想换端点/模型/轮数，用环境变量覆盖：
  set MODEL_BASE_URL=https://api1.aisz.mom/v1
  set MODEL_API_KEY=sk-你的key
  set MODEL_NAME=gpt-5.5
  set MODEL_ROUNDS=5
  python model_perf_probe.py

跑完报告落在： results/model_perf_report_<时间戳>.html
"""
import os
import sys
import json
import time
import html
import datetime
import urllib.request
import urllib.error
import statistics

# ------------------------- 配置（均可 env 覆盖） -------------------------
BASE_URL = os.getenv("MODEL_BASE_URL", "https://api1.aisz.mom/v1")
API_KEY  = os.getenv(
    "MODEL_API_KEY",
    "<你的模型 API Key>",  # 默认占位：请通过环境变量 MODEL_API_KEY 注入，勿将真实 key 落盘/提交
)
MODEL    = os.getenv("MODEL_NAME", "gpt-5.5")
ROUNDS   = int(os.getenv("MODEL_ROUNDS", "5"))
GAP      = float(os.getenv("MODEL_GAP", "1.0"))  # 轮间间隔秒，对借来的 key 温柔点
PROMPT   = os.getenv(
    "MODEL_PROMPT",
    "请详细解释大模型推理性能评测中的 TTFT、TPOT、Token 吞吐三个指标，"
    "各举一个通俗例子，控制在 400 字左右。",
)

RESULTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results")


# ------------------------- 单次探测 -------------------------
def probe_once(prompt):
    """发一次流式请求，返回本轮指标 dict；任何失败都进 error 字段。"""
    url = BASE_URL.rstrip("/") + "/chat/completions"
    payload = {
        "model": MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "stream": True,
        "stream_options": {"include_usage": True},  # 让端点回 completion_tokens
        "temperature": 0.7,
    }
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Authorization", f"Bearer {API_KEY}")
    req.add_header("Content-Type", "application/json")
    req.add_header("Accept", "text/event-stream")
    req.add_header("Connection", "close")

    # 强制直连，忽略系统 HTTP(S)_PROXY，避免死代理导致连不上
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    t_start = time.perf_counter()
    t_first = None
    t_end = None
    n_deltas = 0
    usage_tokens = None
    content_parts = []
    first_non_data = None

    try:
        with opener.open(req, timeout=120) as resp:
            for raw in resp:
                line = raw.decode("utf-8", "replace").strip()
                if not line:
                    continue
                if not line.startswith("data:"):
                    if first_non_data is None:
                        first_non_data = line[:200]
                    continue
                payload_str = line[len("data:"):].strip()
                if payload_str == "[DONE]":
                    t_end = time.perf_counter()
                    break
                try:
                    obj = json.loads(payload_str)
                except json.JSONDecodeError:
                    continue
                # 注意：include_usage 的 usage 专用块 "choices":[] 是空列表，
                # 不能无脑 [0]，否则 IndexError。先判空再取。
                choices = obj.get("choices") or []
                if choices:
                    delta = choices[0].get("delta", {})
                    piece = delta.get("content")
                    if piece:
                        if t_first is None:
                            t_first = time.perf_counter()
                        content_parts.append(piece)
                        n_deltas += 1
                if obj.get("usage"):
                    usage_tokens = obj["usage"].get("completion_tokens")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:300]
        return {"error": f"HTTP {e.code}: {body}"}
    except Exception as e:  # 连接错误/超时等
        return {"error": f"{type(e).__name__}: {e}"}

    if t_end is None:
        t_end = time.perf_counter()
    if t_first is None:
        hint = f" (首包内容: {first_non_data})" if first_non_data else ""
        return {"error": f"未收到任何内容（空流）{hint}"}

    # 优先用端点给的 completion_tokens，缺失则按 delta 数近似
    tokens = usage_tokens if usage_tokens else n_deltas
    ttft = (t_first - t_start) * 1000.0
    gen_time = (t_end - t_first)
    tpot = (gen_time / (tokens - 1)) * 1000.0 if tokens > 1 and gen_time > 0 else 0.0
    e2e = (t_end - t_start) * 1000.0
    throughput = tokens / gen_time if gen_time > 0 else 0.0

    return {
        "ttft_ms": round(ttft, 1),
        "tpot_ms": round(tpot, 1),
        "e2e_ms": round(e2e, 1),
        "tokens": tokens,
        "throughput_tps": round(throughput, 2),
        "answer_len": len("".join(content_parts)),
        "error": None,
    }


# ------------------------- 报告生成 -------------------------
CSS = """
:root{--bg:#f5f7fa;--card:#fff;--ink:#1f2933;--sub:#6b7280;--line:#e5e7eb;--accent:#2563eb;--green:#2e7d32;}
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;background:var(--bg);color:var(--ink);line-height:1.6;padding:32px 16px;}
.wrap{max-width:920px;margin:0 auto;}
header{border-bottom:3px solid var(--accent);padding-bottom:14px;margin-bottom:22px;}
header h1{font-size:24px;font-weight:700;}
header .meta{color:var(--sub);font-size:13px;margin-top:6px;display:flex;flex-wrap:wrap;gap:6px 18px;}
header .meta b{color:var(--ink);font-weight:600;}
.banner{background:#eef2ff;border:1px solid #c7d2fe;border-left:4px solid var(--accent);border-radius:8px;padding:12px 16px;margin-bottom:22px;font-size:13.5px;}
.grid{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin-bottom:26px;}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px 12px;text-align:center;}
.kpi .v{font-size:21px;font-weight:700;color:var(--accent);}
.kpi .l{font-size:12px;color:var(--sub);margin-top:4px;}
.section{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:18px 20px;margin-bottom:22px;}
.section h2{font-size:16px;margin-bottom:14px;display:flex;align-items:center;gap:8px;}
.section h2::before{content:"";width:4px;height:16px;background:var(--accent);border-radius:2px;display:inline-block;}
table{width:100%;border-collapse:collapse;font-size:13px;}
th,td{border:1px solid var(--line);padding:8px 10px;text-align:left;}
th{background:#f0f4f8;color:var(--sub);font-weight:600;}
td.num{text-align:right;font-variant-numeric:tabular-nums;}
.fail{color:#c62828;font-weight:600;}
.foot{color:var(--sub);font-size:12px;text-align:center;margin-top:10px;}
ul{margin:8px 0 0 18px;font-size:13px;} li{margin:4px 0;}
"""

def build_report(cfg, rows, agg):
    ok = [r for r in rows if r["error"] is None]
    n_ok = len(ok)
    n_fail = len(rows) - n_ok
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    cards = f"""
    <div class="grid">
      <div class="kpi"><div class="v">{agg['ttft']}</div><div class="l">TTFT 首token延迟 (ms)</div></div>
      <div class="kpi"><div class="v">{agg['tpot']}</div><div class="l">TPOT 每token延迟 (ms)</div></div>
      <div class="kpi"><div class="v">{agg['tps']}</div><div class="l">Token 吞吐 (tokens/s)</div></div>
      <div class="kpi"><div class="v">{agg['e2e']}</div><div class="l">端到端时延 (ms)</div></div>
    </div>"""

    body_rows = ""
    for i, r in enumerate(rows, 1):
        if r["error"] is None:
            body_rows += (
                f"<tr><td>{i}</td><td class='num'>{r['ttft_ms']}</td>"
                f"<td class='num'>{r['tpot_ms']}</td><td class='num'>{r['tokens']}</td>"
                f"<td class='num'>{r['throughput_tps']}</td>"
                f"<td class='num'>{r['e2e_ms']}</td><td>成功</td></tr>"
            )
        else:
            body_rows += (
                f"<tr><td>{i}</td><td colspan='5' class='fail'>失败：{html.escape(r['error'])}</td></tr>"
            )

    meta_items = (
        f"<span>端点：<b>{html.escape(cfg['base_url'])}</b></span>"
        f"<span>模型：<b>{html.escape(cfg['model'])}</b></span>"
        f"<span>并发：<b>1（顺序）</b></span>"
        f"<span>轮数：<b>{cfg['rounds']}</b>（成功 {n_ok} / 失败 {n_fail}）</span>"
        f"<span>生成时间：<b>{now}</b></span>"
    )

    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>模型性能探针报告</title><style>{CSS}</style></head>
<body><div class="wrap">
<header><h1>模型性能探针报告（LLM 层隔离）</h1>
<div class="meta">{meta_items}</div></header>

<div class="banner">
<b>说明：</b>本报告直连 LLM 端点测「模型性能」层，<b>不含</b> RAG 检索 / Dify 编排开销。
与之前 Locust 的「Agent 端到端」报告互补：那张是链路总时延，这张是模型本身快慢。
指标取 {n_ok} 次成功请求的平均；若失败多，先看失败行（多为 key / 端点 / 代理问题）。
</div>

{cards}

<div class="section"><h2>逐轮明细</h2>
<table>
<tr><th>#</th><th>TTFT(ms)</th><th>TPOT(ms)</th><th>Tokens</th><th>吞吐(t/s)</th><th>端到端(ms)</th><th>状态</th></tr>
{body_rows}
</table></div>

<div class="section"><h2>指标含义（速记）</h2>
<ul>
<li><b>TTFT</b>：发完问题到吐第一个字等多久 —— 用户最直观的「卡没卡」体感。</li>
<li><b>TPOT</b>：相邻两个字平均隔多久 —— 决定「吐字流不流畅」，越低越顺。</li>
<li><b>Token 吞吐</b>：每秒生成多少字 —— 决定并发能力与推理成本。</li>
<li><b>端到端时延</b>：发请求到完整回答的总耗时（≈ TTFT + TPOT×字数）。</li>
</ul></div>

<p class="foot">由 model_perf_probe.py 生成 · 仅标准库依赖 · 强制直连（忽略系统代理）· 仅供学习参考</p>
</div></body></html>"""


# ------------------------- 主流程 -------------------------
def main():
    print(f"[配置] 端点={BASE_URL}  模型={MODEL}  轮数={ROUNDS}  并发=1(顺序)")
    print(f"[配置] prompt={PROMPT[:40]}...")
    rows = []
    for i in range(1, ROUNDS + 1):
        r = probe_once(PROMPT)
        if r["error"] is None:
            print(f"  第{i}轮 OK  TTFT={r['ttft_ms']}ms  TPOT={r['tpot_ms']}ms  "
                  f"tokens={r['tokens']}  吞吐={r['throughput_tps']}t/s  E2E={r['e2e_ms']}ms")
        else:
            print(f"  第{i}轮 失败：{r['error']}")
        rows.append(r)
        if i < ROUNDS:
            time.sleep(GAP)

    ok = [r for r in rows if r["error"] is None]
    if ok:
        agg = {
            "ttft": round(statistics.mean(r["ttft_ms"] for r in ok), 1),
            "tpot": round(statistics.mean(r["tpot_ms"] for r in ok), 1),
            "tps": round(statistics.mean(r["throughput_tps"] for r in ok), 2),
            "e2e": round(statistics.mean(r["e2e_ms"] for r in ok), 1),
        }
    else:
        agg = {"ttft": "—", "tpot": "—", "tps": "—", "e2e": "—"}

    os.makedirs(RESULTS_DIR, exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = os.path.join(RESULTS_DIR, f"model_perf_report_{ts}.html")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(build_report(
            {"base_url": BASE_URL, "model": MODEL, "rounds": ROUNDS},
            rows, agg,
        ))
    print(f"\n[完成] 报告已生成：{out_path}")
    print(f"[汇总] 成功 {len(ok)}/{len(rows)}  平均 TTFT={agg['ttft']}ms  "
          f"TPOT={agg['tpot']}ms  吞吐={agg['tps']}t/s  E2E={agg['e2e']}ms")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n已手动中断。")
        sys.exit(1)
