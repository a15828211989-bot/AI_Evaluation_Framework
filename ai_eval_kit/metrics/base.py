"""指标抽象基类与注册表（可插拔设计，对齐架构图第五节）。

- Metric.compute(prediction, reference, sample) -> float，归一化 0~1
- direction: True=越高越好（默认），False=越低越好（如过度调用/漏调用）
- 全局注册表 REGISTRY：指标类 import 时自注册，runner 按 name 取用（自动发现）
- 裁判模型通过 set_judge_adapter 注入（硬伤③：llm_judge 独立裁判）
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Optional, Type

from ..schemas import SampleResult
from ..adapters.base import BaseAdapter


class Metric(ABC):
    name: str = ""
    applicable_types: list[str] = []
    needs_judge: bool = False
    direction: bool = True   # True: 越高越好；False: 越低越好

    @abstractmethod
    def compute(self, pred: Any, ref: Any, sample: SampleResult) -> float:
        ...


_REGISTRY: dict[str, Type[Metric]] = {}
_JUDGE_ADAPTER: Optional[BaseAdapter] = None


def register(m: Type[Metric]) -> Type[Metric]:
    if not m.name:
        raise ValueError("Metric 子类必须定义类属性 name")
    _REGISTRY[m.name] = m
    return m


def get_metric(name: str) -> Type[Metric]:
    if name not in _REGISTRY:
        raise KeyError(f"未注册指标：{name}（已注册：{list(_REGISTRY)}）")
    return _REGISTRY[name]


def list_metrics() -> dict[str, Type[Metric]]:
    return dict(_REGISTRY)


def set_judge_adapter(a: Optional[BaseAdapter]) -> None:
    global _JUDGE_ADAPTER
    _JUDGE_ADAPTER = a


def get_judge_adapter() -> Optional[BaseAdapter]:
    return _JUDGE_ADAPTER
