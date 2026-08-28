"""精确匹配（text 场景硬指标，内置、零依赖）。

比较前做归一化：小写、去除全部空白与标点，避免“答案。”与“答案”这类仅因
格式差异导致的误判（评测框架通用做法）。
"""
from __future__ import annotations

import re

from .base import register, Metric
from ..schemas import SampleResult

_NORMALIZE_RE = re.compile(r"[\s\W_]+", flags=re.UNICODE)


@register
class ExactMatch(Metric):
    name = "exact_match"
    applicable_types = ["text"]

    def compute(self, pred, ref, sample: SampleResult) -> float:
        return 1.0 if _normalize(pred) == _normalize(ref) else 0.0


def _normalize(text) -> str:
    return _NORMALIZE_RE.sub("", str(text or "")).lower()
