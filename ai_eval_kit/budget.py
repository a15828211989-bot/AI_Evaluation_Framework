"""成本与预算计数（架构图硬伤③）。

RAGAS / LLM-judge 会再调一次裁判模型，单样本 2-4 倍 API 调用。
本模块统一记录调用次数、token、估算费用，并在超预算时抛出 BudgetExceeded。
所有适配器在每次调用后调用 record()，集中管控，避免失控烧钱。
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field


class BudgetExceeded(Exception):
    """预算上限被突破，评测应中断并告警。"""


@dataclass
class CostTracker:
    max_cost: float = 1.0
    warn_cost: float = 0.8
    _lock: threading.Lock = field(default_factory=threading.Lock)
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost: float = 0.0
    _warned: bool = False

    def record(
        self,
        calls: int = 1,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        cost: float = 0.0,
    ) -> None:
        with self._lock:
            self.calls += calls
            self.prompt_tokens += prompt_tokens
            self.completion_tokens += completion_tokens
            self.cost += cost
            if not self._warned and self.warn_cost and self.cost >= self.warn_cost:
                self._warned = True
                print(f"[budget] 预警：已花费 ${self.cost:.4f}（≥ 预警线 ${self.warn_cost:.4f}）")
            if self.max_cost and self.cost > self.max_cost:
                raise BudgetExceeded(
                    f"预算超限：已花费 ${self.cost:.4f} > 上限 ${self.max_cost:.4f}，"
                    f"共 {self.calls} 次调用。已中断评测，请调高 budget.max_cost 或缩减评测集。"
                )

    def snapshot(self) -> dict:
        return {
            "calls": self.calls,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "cost_usd": round(self.cost, 6),
        }
