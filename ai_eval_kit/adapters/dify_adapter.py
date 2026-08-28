"""Dify RAG 应用适配器。

对接私有化 Dify Chat App（/v1/chat-messages）。
注意：context 由 Dify 内部检索生成，adapter 只负责转发 query 并解析流式回答。
流式（硬伤②）下逐 answer 增量计算 TTFT。
依赖：requests（可选）。
"""
from __future__ import annotations

import json
import time

import requests

from .base import BaseAdapter, Prediction


class DifyAdapter(BaseAdapter):
    def __init__(self, cfg, cost, judge=None):
        super().__init__(cfg, cost, judge)
        self.api_key = cfg.extra.get("dify_api_key", "")
        self.base = cfg.base_url.rstrip("/")
        # 连接复用：每次请求走同一 Session 的连接池，避免高并发下本机临时端口
        # 被 TIME_WAIT 占满（WinError 10048 端口耗尽）导致 baseline 跑崩。
        self.session = requests.Session()
        # 提高连接池上限，匹配默认并发
        adapter = requests.adapters.HTTPAdapter(pool_connections=16, pool_maxsize=16)
        self.session.mount("http://", adapter)
        self.session.mount("https://", adapter)

    def invoke(self, prompt, context=None, tools=None, **kwargs) -> Prediction:
        return self._safe_call(self._invoke_inner, prompt)

    def _invoke_inner(self, prompt) -> Prediction:
        url = f"{self.base}/chat-messages"
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        payload = {
            "inputs": {},
            "query": prompt,
            "user": "ai-eval-kit",
            "response_mode": "streaming" if self.cfg.streaming else "blocking",
        }
        t0 = time.perf_counter()
        if self.cfg.streaming:
            return self._stream(url, headers, payload, t0)
        return self._block(url, headers, payload, t0)

    def _stream(self, url, headers, payload, t0) -> Prediction:
        ttft = None
        parts: list[str] = []
        try:
            with self.session.post(url, headers=headers, json=payload, stream=True, timeout=self.cfg.timeout) as r:
                for line in r.iter_lines():
                    if not line:
                        continue
                    line = line.decode("utf-8")
                    if not line.startswith("data:"):
                        continue
                    data = line[len("data:"):].strip()
                    if data == "[DONE]":
                        break
                    try:
                        obj = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    answer = obj.get("answer") or ""
                    if answer:
                        if ttft is None:
                            ttft = time.perf_counter() - t0
                        parts.append(answer)
        except Exception as e:  # noqa: BLE001
            raise
        # Dify 流式不直接给 token 用量，按字符粗略估算
        text = "".join(parts)
        pt = len(text) // 2
        self._charge(pt, len(text) // 2)
        return Prediction(text=text or None, ttft=ttft, latency=time.perf_counter() - t0,
                          prompt_tokens=pt, completion_tokens=len(text) // 2)

    def _block(self, url, headers, payload, t0) -> Prediction:
        try:
            r = self.session.post(url, headers=headers, json=payload, timeout=self.cfg.timeout)
            obj = r.json()
            text = obj.get("answer", "")
        except Exception as e:  # noqa: BLE001
            raise
        pt = len(text) // 2
        self._charge(pt, len(text) // 2)
        return Prediction(text=text or None, latency=time.perf_counter() - t0,
                          prompt_tokens=pt, completion_tokens=len(text) // 2)
