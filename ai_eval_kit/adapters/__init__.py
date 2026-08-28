"""适配器包导出。"""
from .base import BaseAdapter, Prediction
from .factory import build_adapter

__all__ = ["BaseAdapter", "Prediction", "build_adapter"]
