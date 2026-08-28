"""Ollama 本地模型适配器（/api/chat）。

注意：用户铁规矩"禁止本地 qwen 跑评测"，本适配器保留供其他本地模型或离线验证使用。
流式（硬伤②）下逐 content 增量计算 TTFT。
依赖：requests（可选）。
"""
from __future__ import annotations

import json
import time

import requests

from .base import BaseAdapter, Prediction


class OllamaAdapter(BaseAdapter):
    def __init__(self, cfg, cost, judge=None):
        super().__init__(cfg, cost, judge)
        self.base = cfg.base_url.rstrip("/")  # 如 http://localhost:11434

    def invoke(self, prompt, context=None, tools=None, **kwargs) -> Prediction:
        return self._safe_call(self._invoke_inner, prompt, context)

    def _invoke_inner(self, prompt, context) -> Prediction:
        url = f"{self.base}/api/chat"
        user = f"参考文档：\n{context}\n\n问题：{prompt}" if context else prompt
        payload = {
            "model": self.cfg.model,
            "messages": [{"role": "user", "content": user}],
            "stream": self.cfg.streaming,
            "options": {"temperature": self.cfg.temperature},
        }
        t0 = time.perf_counter()
        if self.cfg.streaming:
            return self._stream(url, payload, t0)
        return self._block(url, payload, t0)

    def _stream(self, url, payload, t0) -> Prediction:
        ttft = None
        parts: list[str] = []
        try:
            with requests.post(url, json=payload, stream=True, timeout=self.cfg.timeout) as r:
                for line in r.iter_lines():
                    if not line:
                        continue
                    obj = json.loads(line.decode("utf-8"))
                    content = obj.get("message", {}).get("content", "")
                    if content:
                        if ttft is None:
                            ttft = time.perf_counter() - t0
                        parts.append(content)
                    if obj.get("done"):
                        break
        except Exception as e:  # noqa: BLE001
            raise
        text = "".join(parts)
        pt = len(text) // 2
        self._charge(pt, len(text) // 2)
        return Prediction(text=text or None, ttft=ttft, latency=time.perf_counter() - t0,
                          prompt_tokens=pt, completion_tokens=len(text) // 2)

    def _block(self, url, payload, t0) -> Prediction:
        try:
            r = requests.post(url, json=payload, timeout=self.cfg.timeout)
            obj = r.json()
            text = obj.get("message", {}).get("content", "")
        except Exception as e:  # noqa: BLE001
            raise
        pt = len(text) // 2
        self._charge(pt, len(text) // 2)
        return Prediction(text=text or None, latency=time.perf_counter() - t0,
                          prompt_tokens=pt, completion_tokens=len(text) // 2)
