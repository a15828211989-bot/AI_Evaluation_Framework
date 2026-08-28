"""适配器抽象基类与统一预测结果。

设计要点（对齐架构图）：
- 所有适配器返回统一的 Prediction（text / tool_calls / ttft / latency / usage）
- 默认 streaming=true（硬伤②：流式是 TTFT 前提）
- 每次调用后把用量记录进 CostTracker（硬伤③：成本集中管控）
"""
from __future__ import annotations

import logging
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from ..budget import CostTracker
from ..schemas import ModelConfig, JudgeConfig

logger = logging.getLogger("ai_eval_kit")

# 可重试的瞬时错误特征（对齐 VITABench 中继教训：限流/TLS 重置/空 SSE/超时）
_RETRYABLE_MARKERS = (
    "429", "ratelimit", "rate limit", "too many requests",
    "503", "502", "500", "service unavailable", "bad gateway",
    "tls", "remote disconnected", "remotedisconnected", "connection",
    "reset", "timeout", "timed out", "empt", "connectionerror",
    "sslerror", "broken pipe", "connection aborted", "eof", "unexpected",
)


@dataclass
class Prediction:
    text: str = ""
    tool_calls: Optional[list[dict]] = None   # agent 场景：[{"name":..,"arguments":..}]
    ttft: Optional[float] = None              # 首 token 延迟（秒），非流式为 None
    latency: float = 0.0                       # 端到端延迟（秒）
    prompt_tokens: int = 0
    completion_tokens: int = 0
    error: Optional[str] = None
    retries: int = 0                           # 实际重试次数（0=首次成功，缺口①）


class BaseAdapter(ABC):
    def __init__(self, cfg: ModelConfig, cost: CostTracker, judge: Optional[JudgeConfig] = None):
        self.cfg = cfg
        self.cost = cost
        self.judge = judge

    @abstractmethod
    def invoke(
        self,
        prompt: str,
        context: Optional[str] = None,
        tools: Optional[list] = None,
        **kwargs: Any,
    ) -> Prediction:
        """执行一次推理。

        - text/rag 场景：返回 text（rag 可把 context 拼进 prompt 或单独传）
        - agent 场景：传 tools，返回 tool_calls
        """
        ...

    # —— 成本估算（近似，可在 README 注明）——
    _PROMPT_RATE = 0.01 / 1000.0   # $/token 近似
    _COMPLETION_RATE = 0.03 / 1000.0

    def _charge(self, prompt_tokens: int, completion_tokens: int, calls: int = 1) -> float:
        cost = prompt_tokens * self._PROMPT_RATE + completion_tokens * self._COMPLETION_RATE
        self.cost.record(calls=calls, prompt_tokens=prompt_tokens, completion_tokens=completion_tokens, cost=cost)
        return cost

    # —— 缺口①：invoke 重试退避（指数退避，复用 VITABench 6 次经验）——
    @staticmethod
    def _is_retryable(exc: Exception) -> bool:
        s = str(exc).lower()
        return any(m in s for m in _RETRYABLE_MARKERS)

    def _safe_call(self, fn: Callable[..., Prediction], *args: Any, what: str = "invoke", **kwargs: Any) -> Prediction:
        """统一包装一次网络调用：可重试错误按指数退避重发，不可重试/耗尽则返回 Prediction(error=...)。

        子类 invoke 内部应调用本方法（如 `return self._safe_call(self._do_invoke, ...)`），
        并把真正的网络调用放到 fn 里、在网络失败时 `raise`（而非自行吞掉返回 error）。
        """
        last_exc: Optional[Exception] = None
        max_retries = self.cfg.max_retries
        for attempt in range(max_retries + 1):
            t0 = time.perf_counter()
            try:
                pred = fn(*args, **kwargs)
                if isinstance(pred, Prediction):
                    pred.retries = attempt
                    return pred
                return pred
            except Exception as e:  # noqa: BLE001
                last_exc = e
                if attempt < max_retries and self._is_retryable(e):
                    delay = self.cfg.retry_base_delay * (2 ** attempt)
                    logger.warning(
                        "[retry] %s.%s 第 %d/%d 次失败: %s；%.1fs 后重试",
                        self.__class__.__name__, what, attempt + 1, max_retries, e, delay,
                    )
                    time.sleep(delay)
                    continue
                return Prediction(
                    error=f"{what} 在 {attempt + 1} 次尝试后仍失败: {e}",
                    latency=time.perf_counter() - t0,
                    retries=attempt,
                )
        return Prediction(error=f"{what} 重试次数耗尽: {last_exc}", retries=max_retries)
