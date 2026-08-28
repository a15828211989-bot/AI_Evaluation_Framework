"""OpenAI 兼容适配器（覆盖中转站 / OneAPI）。

支持流式（默认），流式下能正确采集 TTFT（首 token 延迟）。
agent 场景传 tools 时解析流式增量 tool_calls。
"""
from __future__ import annotations

import json
import time

from openai import OpenAI

from .base import BaseAdapter, Prediction


class OpenAIAdapter(BaseAdapter):
    def __init__(self, cfg, cost, judge=None):
        super().__init__(cfg, cost, judge)
        self.client = OpenAI(base_url=cfg.base_url, api_key=cfg.api_key, timeout=cfg.timeout)

    # —— 公开接口（缺口①：统一走基类重试）——
    def invoke(self, prompt, context=None, tools=None, **kwargs) -> Prediction:
        return self._safe_call(self._invoke_inner, prompt, context, tools)

    # —— 内部 ——
    def _invoke_inner(self, prompt, context, tools) -> Prediction:
        messages = self._build_messages(prompt, context)
        if self.cfg.streaming:
            return self._invoke_stream(messages, tools)
        return self._invoke_sync(messages, tools)

    def _build_messages(self, prompt, context):
        if context:
            user = f"参考文档：\n{context}\n\n用户问题：{prompt}"
        else:
            user = prompt
        return [{"role": "user", "content": user}]

    def _create_kwargs(self, messages, tools):
        kw = dict(model=self.cfg.model, messages=messages, temperature=self.cfg.temperature)
        if tools:
            kw["tools"] = tools
            kw["tool_choice"] = "auto"
        return kw

    def _invoke_stream(self, messages, tools) -> Prediction:
        t0 = time.perf_counter()
        ttft = None
        content_parts: list[str] = []
        tool_acc: dict[int, dict] = {}
        usage = None
        try:
            stream = self.client.chat.completions.create(
                **self._create_kwargs(messages, tools),
                stream=True,
                stream_options={"include_usage": True},
            )
            for chunk in stream:
                if chunk.choices:
                    delta = chunk.choices[0].delta
                    if ttft is None and (delta.content or delta.tool_calls):
                        ttft = time.perf_counter() - t0
                    if delta.content:
                        content_parts.append(delta.content)
                    if delta.tool_calls:
                        for tc in delta.tool_calls:
                            idx = tc.index or 0
                            acc = tool_acc.setdefault(idx, {"name": "", "arguments": ""})
                            if tc.function and tc.function.name:
                                acc["name"] += tc.function.name
                            if tc.function and tc.function.arguments:
                                acc["arguments"] += tc.function.arguments
                if getattr(chunk, "usage", None):
                    usage = chunk.usage
        except Exception as e:  # noqa: BLE001
            raise

        latency = time.perf_counter() - t0
        return self._assemble(content_parts, tool_acc, usage, ttft, latency)

    def _invoke_sync(self, messages, tools) -> Prediction:
        t0 = time.perf_counter()
        try:
            resp = self.client.chat.completions.create(
                **self._create_kwargs(messages, tools), stream=False
            )
        except Exception as e:  # noqa: BLE001
            raise
        latency = time.perf_counter() - t0
        msg = resp.choices[0].message
        tool_acc: dict[int, dict] = {}
        if msg.tool_calls:
            for i, tc in enumerate(msg.tool_calls):
                tool_acc[i] = {"name": tc.function.name or "", "arguments": tc.function.arguments or ""}
        usage = resp.usage
        return self._assemble([msg.content or ""], tool_acc, usage, None, latency)

    def _assemble(self, content_parts, tool_acc, usage, ttft, latency) -> Prediction:
        text = "".join(content_parts)
        tool_list = None
        if tool_acc:
            tool_list = [{"name": v["name"], "arguments": v["arguments"]} for v in tool_acc.values()]
        pt = getattr(usage, "prompt_tokens", 0) or 0
        ct = getattr(usage, "completion_tokens", 0) or 0
        self._charge(pt, ct)
        return Prediction(
            text=text or None,
            tool_calls=tool_list,
            ttft=ttft,
            latency=latency,
            prompt_tokens=pt,
            completion_tokens=ct,
        )
