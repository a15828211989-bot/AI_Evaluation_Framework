"""BLEU / ROUGE-L 文本指标。

中文友好版：
- 原实现走 evaluate 库，其默认 tokenizer 按空格分词，对无空格的中文直接失效
  （整句一个 token，LCS / n-gram 匹配全为 0）。
- 现改为统一的中文友好 tokenizer：英文/数字按词、中文按单字切分。
- ROUGE-L 复用 rouge_score（官方支持自定义 tokenizer）；BLEU 为轻量 n-gram 实现。
"""
from __future__ import annotations

import math
import re
from collections import Counter

from .base import register, Metric
from ..schemas import SampleResult

_RE_EN = re.compile(r"[a-z0-9]+")
_RE_ZH = re.compile(r"[\u4e00-\u9fff]")


def tokenize(text) -> list[str]:
    """英文按词、中文按单字，统一小写，丢弃标点/空白。"""
    text = (text or "").lower()
    return _RE_EN.findall(text) + _RE_ZH.findall(text)


def _ngrams(tokens: list[str], n: int) -> list[tuple]:
    return [tuple(tokens[i:i + n]) for i in range(len(tokens) - n + 1)]


def _bleu_score(pred: str, ref: str, max_n: int = 4) -> float:
    """字符/词级 n-gram BLEU（带长度惩罚），返回 0~1。"""
    pt, rt = tokenize(pred), tokenize(ref)
    if not pt or not rt:
        return 0.0
    matches = total = 0
    for n in range(1, max_n + 1):
        p_ng, r_ng = _ngrams(pt, n), _ngrams(rt, n)
        if not p_ng:
            continue
        r_counter = Counter(r_ng)
        matches += sum(min(c, r_counter.get(g, 0)) for g, c in Counter(p_ng).items())
        total += len(p_ng)
    precision = matches / total if total else 0.0
    bp = math.exp(1 - len(rt) / len(pt)) if len(pt) < len(rt) else 1.0  # brevity penalty
    return round(bp * precision, 4)


class _ZhEnTokenizer:
    """rouge_score 要求的自定义 tokenizer 接口。"""

    def tokenize(self, text: str) -> list[str]:
        return tokenize(text)


_ROUGE_SCORER = None


def _rouge_scorer():
    global _ROUGE_SCORER
    if _ROUGE_SCORER is None:
        try:
            from rouge_score import rouge_scorer
        except ImportError as e:  # noqa: F841
            raise ImportError("文本指标 ROUGE-L 需安装 rouge_score：pip install rouge_score")
        _ROUGE_SCORER = rouge_scorer.RougeScorer(["rougeL"], tokenizer=_ZhEnTokenizer())
    return _ROUGE_SCORER


@register
class BLEU(Metric):
    name = "bleu"
    applicable_types = ["text"]

    def compute(self, pred, ref, sample: SampleResult) -> float:
        return _bleu_score(str(pred), str(ref))


@register
class ROUGEL(Metric):
    name = "rouge_l"
    applicable_types = ["text"]

    def compute(self, pred, ref, sample: SampleResult) -> float:
        s = _rouge_scorer().score(str(ref), str(pred))
        return round(float(s["rougeL"].fmeasure), 4)
