"""指标注册表入口（自动发现）。

导入本包即触发所有指标模块自注册（见 __init__.py）。
这里统一导出注册相关 API，便于 runner / CLI 引用。
"""
from .base import (
    Metric,
    register,
    get_metric,
    list_metrics,
    set_judge_adapter,
    get_judge_adapter,
)

__all__ = [
    "Metric",
    "register",
    "get_metric",
    "list_metrics",
    "set_judge_adapter",
    "get_judge_adapter",
]
