"""适配器工厂：按配置字符串实例化（延迟导入，避免未用适配器拖入其依赖）。

例如只装 openai 跑 text 场景时，不会因 dify/ollama 顶层 import requests 而失败。
"""
from __future__ import annotations

import importlib

from ..budget import CostTracker
from ..schemas import ModelConfig, JudgeConfig

# 适配器位置（模块:类名），用到时才 importlib 加载
_REGISTRY = {
    "openai": ("openai_adapter", "OpenAIAdapter"),
    "dify": ("dify_adapter", "DifyAdapter"),
    "dify_agent": ("dify_agent_adapter", "DifyAgentAdapter"),
    "ollama": ("ollama_adapter", "OllamaAdapter"),
}


def build_adapter(cfg: ModelConfig, cost: CostTracker, judge: JudgeConfig | None = None):
    spec = _REGISTRY.get(cfg.adapter)
    if spec is None:
        raise ValueError(f"未知适配器类型: {cfg.adapter}（可选：{list(_REGISTRY)}）")
    mod_name, cls_name = spec
    module = importlib.import_module(f".{mod_name}", __package__)
    cls = getattr(module, cls_name)
    return cls(cfg, cost, judge)
