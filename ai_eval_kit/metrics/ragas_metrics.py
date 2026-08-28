"""RAG 指标（faithfulness / answer_relevancy / context_precision）。

依赖 ragas + datasets（软导入）。
硬伤③：RAGAS 需再调裁判模型（单样本 2-4 倍 API 调用）；这里复用框架的 judge 适配器端点
（config.judge，默认 gpt-5.4 @ testvideo.site），通过 LangchainLLMWrapper 注入，避免 self-bias，
也不依赖全局 OPENAI_API_KEY。

【版本锁定】本框架锁定 ragas==0.2.15：该版本的 evaluate() 直接接受
LangchainLLMWrapper 包装的 ChatOpenAI，API 最简单稳定。ragas>=0.4 把指标拆成两套基类，
collections 版 Faithfulness 无法传给旧 evaluate()，会抛 TypeError。

【兼容性补丁】ragas>=0.2 在 ragas/llms/base.py 顶层硬导入
`langchain_community.chat_models.vertexai` 与 `langchain_community.llms`（VertexAI 类），
而 langchain-community>=0.3 已删除这两个模块，导致 import ragas 直接抛 ModuleNotFoundError。
下面在 import ragas 前注入桩模块。
"""
from __future__ import annotations

import sys
import types

from .base import register, Metric, get_judge_adapter
from ..schemas import SampleResult


def _patch_langchain_vertexai_imports() -> None:
    stubs = {
        "langchain_community.chat_models.vertexai": ["ChatVertexAI"],
        "langchain_community.llms": ["VertexAI"],
    }
    for modname, attrs in stubs.items():
        mod = sys.modules.get(modname)
        if mod is None:
            mod = types.ModuleType(modname)
            sys.modules[modname] = mod
        for a in attrs:
            if not hasattr(mod, a):
                setattr(mod, a, type(a, (), {}))


def _build_ragas_llm():
    judge = get_judge_adapter()
    if judge is None:
        raise RuntimeError(
            "ragas 指标需要裁判模型：请在 config.judge 配置 model/api_key/base_url，"
            "框架会自动注入 ragas；未配置则 ragas 会用默认 OpenAI 端点（可能烧钱/失败）。"
        )
    from langchain_openai import ChatOpenAI
    from ragas.llms import LangchainLLMWrapper
    cfg = judge.cfg
    lc = ChatOpenAI(
        model=cfg.model,
        api_key=cfg.api_key,
        base_url=cfg.base_url,
        temperature=0.0,
        streaming=False,
        timeout=cfg.timeout,
    )
    return LangchainLLMWrapper(lc)


def _ensure_ragas():
    _patch_langchain_vertexai_imports()
    try:
        from ragas import evaluate
        from datasets import Dataset
        try:
            from ragas.metrics.collections import (
                Faithfulness, AnswerRelevancy, ContextPrecision,
            )
        except ImportError:
            from ragas.metrics import (
                Faithfulness, AnswerRelevancy, ContextPrecision,
            )
    except ImportError as e:  # noqa: F841
        raise ImportError("RAG 指标需安装 ragas + datasets：pip install ragas datasets")
    return evaluate, Dataset, Faithfulness, AnswerRelevancy, ContextPrecision


@register
class Faithfulness(Metric):
    name = "faithfulness"
    applicable_types = ["rag"]
    needs_judge = True

    def compute(self, pred, ref, sample: SampleResult) -> float:
        evaluate, Dataset, RagFaith, _, _ = _ensure_ragas()
        llm = _build_ragas_llm()
        ds = Dataset.from_dict({
            "question": [sample.prompt],
            "answer": [str(pred)],
            "contexts": [[sample.context or ""]],
        })
        res = evaluate(ds, metrics=[RagFaith(llm=llm)])
        return float(res["faithfulness"][0])


@register
class AnswerRelevancy(Metric):
    name = "answer_relevancy"
    applicable_types = ["rag"]
    needs_judge = True

    def compute(self, pred, ref, sample: SampleResult) -> float:
        evaluate, Dataset, _, RagAns, _ = _ensure_ragas()
        llm = _build_ragas_llm()
        ds = Dataset.from_dict({
            "question": [sample.prompt],
            "answer": [str(pred)],
            "contexts": [[sample.context or ""]],
        })
        res = evaluate(ds, metrics=[RagAns(llm=llm)])
        return float(res["answer_relevancy"][0])


@register
class ContextPrecision(Metric):
    name = "context_precision"
    applicable_types = ["rag"]
    needs_judge = True

    def compute(self, pred, ref, sample: SampleResult) -> float:
        evaluate, Dataset, _, _, RagCp = _ensure_ragas()
        llm = _build_ragas_llm()
        ds = Dataset.from_dict({
            "question": [sample.prompt],
            "contexts": [[sample.context or ""]],
            "reference": [str(ref)],
            "response": [str(pred)],
        })
        res = evaluate(ds, metrics=[RagCp(llm=llm)])
        return float(res["context_precision"][0])
