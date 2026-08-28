"""指标包：导入即自动注册所有内置指标。"""
from .base import (
    Metric,
    register,
    get_metric,
    list_metrics,
    set_judge_adapter,
    get_judge_adapter,
)
from . import exact_match, bleu_rouge, ragas_metrics, llm_judge, toolcall, f1_score  # noqa: F401 触发注册

__all__ = [
    "Metric",
    "register",
    "get_metric",
    "list_metrics",
    "set_judge_adapter",
    "get_judge_adapter",
]
