"""F1 文本重叠指标（词级 / 字符级混合分词）。

对齐客服 Agent 需求：衡量“生成回答”与“标准答案”的精确率 / 召回率调和均值。
- 英文 / 数字按词（转小写），中文按单字，统一成 token 多重集
- 适用于 text / rag / agent：
  text、rag 场景直接比较 pred 文本与 reference；
  agent 场景 runner 传入的是 tool_calls 列表，这里自动回退到 sample.prediction 文本回答
- direction=True（越高越好）
"""
from __future__ import annotations

import re
from collections import Counter

from .base import register, Metric
from ..schemas import SampleResult

_TOKEN_RE_EN = re.compile(r"[a-z0-9]+")
_TOKEN_RE_ZH = re.compile(r"[\u4e00-\u9fff]")


def _tokenize(s: str) -> list[str]:
    s = (s or "").lower()
    return _TOKEN_RE_EN.findall(s) + _TOKEN_RE_ZH.findall(s)


@register
class F1Score(Metric):
    name = "f1"
    applicable_types = ["text", "rag", "agent"]

    def compute(self, pred, ref, sample: SampleResult) -> float:
        # agent 场景 runner 传入的是 tool_calls 列表，这里回退到文本回答
        if isinstance(pred, (list, tuple)):
            text = sample.prediction or ""
        else:
            text = pred or ""
        ref_text = ref or ""
        if not ref_text:
            return 0.0
        pred_tok = Counter(_tokenize(text))
        ref_tok = Counter(_tokenize(ref_text))
        if not pred_tok:
            return 0.0
        common = sum((pred_tok & ref_tok).values())
        precision = common / sum(pred_tok.values())
        recall = common / sum(ref_tok.values())
        if precision + recall == 0:
            return 0.0
        return round(2 * precision * recall / (precision + recall), 4)
