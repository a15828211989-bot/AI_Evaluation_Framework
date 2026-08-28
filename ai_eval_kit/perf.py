"""性能评测模块（架构图第六节）。

思想来自你 Locust 实战，但内置化、避免之前踩的坑：
- 强制流式采集 TTFT（硬伤②）
- 正确统计 RPS / 延迟分布 / 错误率（之前 RPS=0 是模型太慢非 bug，这里正确画）
- 超时与错误单独统计，不掩盖真实延迟

用 asyncio + 线程池并发调同步适配器；users=压测并发，duration=时长。
"""
from __future__ import annotations

import asyncio
import random
import statistics
import time

from .adapters.base import BaseAdapter
from .schemas import PerfConfig


class PerfRunner:
    def __init__(self, adapter: BaseAdapter, prompts: list[str], cfg: PerfConfig):
        self.adapter = adapter
        self.prompts = prompts or [""]
        self.cfg = cfg

    def run(self) -> dict:
        return asyncio.run(self._run())

    async def _run(self) -> dict:
        results: list[tuple[float, float | None, str | None]] = []
        stop = time.perf_counter() + self.cfg.duration

        async def worker() -> None:
            while time.perf_counter() < stop:
                prompt = random.choice(self.prompts)
                t0 = time.perf_counter()
                try:
                    pred = await asyncio.to_thread(self.adapter.invoke, prompt)
                    # 补全指标：把 token 长度也带上，供 TPS / 成本统计
                    results.append((
                        pred.latency, pred.ttft, pred.error,
                        pred.completion_tokens, pred.prompt_tokens,
                        len(pred.text or ""),
                    ))
                except Exception as e:  # noqa: BLE001
                    results.append((time.perf_counter() - t0, None, str(e), 0, 0, 0))

        tasks = [asyncio.create_task(worker()) for _ in range(max(1, self.cfg.users))]
        await asyncio.gather(*tasks)
        return self._summarize(results)

    @staticmethod
    def _pct(data: list[float], p: float) -> float | None:
        if not data:
            return None
        s = sorted(data)
        k = max(0, min(len(s) - 1, int(p / 100.0 * (len(s) - 1))))
        return round(s[k], 4)

    def _summarize(self, results) -> dict:
        lats = [r[0] for r in results]
        ttfts = [r[1] for r in results if r[1] is not None]
        errs = sum(1 for r in results if r[2])
        comps = [r[3] for r in results]
        pts = [r[4] for r in results]
        chars = [r[5] for r in results]
        total = len(results)
        sum_lat = sum(lats)
        sum_comp = sum(comps)
        sum_chars = sum(chars)
        # TPS：token 级吞吐（token/秒，近似全链路）；字级吞吐对应需求"每秒生成多少字"
        tps = round(sum_comp / sum_lat, 4) if sum_lat else None
        chars_per_sec = round(sum_chars / sum_lat, 4) if sum_lat else None
        # 成本：与 BaseAdapter._charge 费率一致（近似估算）
        total_cost_usd = round(
            sum(pts) * BaseAdapter._PROMPT_RATE + sum_comp * BaseAdapter._COMPLETION_RATE, 6
        )
        return {
            "total_requests": total,
            "duration_s": self.cfg.duration,
            "users": self.cfg.users,
            "rps": round(total / self.cfg.duration, 4) if self.cfg.duration else None,
            "error_rate": round(errs / total, 4) if total else None,
            "latency_p50": self._pct(lats, 50),
            "latency_p95": self._pct(lats, 95),
            "latency_p99": self._pct(lats, 99),
            "latency_mean": round(statistics.mean(lats), 4) if lats else None,
            "ttft_mean": round(statistics.mean(ttfts), 4) if ttfts else None,
            "ttft_p50": self._pct(ttfts, 50),
            "ttft_p95": self._pct(ttfts, 95),
            "tps": tps,
            "chars_per_sec": chars_per_sec,
            "total_prompt_tokens": sum(pts),
            "total_completion_tokens": sum_comp,
            "total_cost_usd": total_cost_usd,
        }
