"""Dify Agent 应用适配器（流式，解析工具调用）。

对接 Dify Agent 应用（/v1/chat-messages，response_mode=streaming）。
Dify 在 agent_thought 事件中给出工具调用：tool=工具名，tool_input=JSON 字符串
形如 {"tool_name": {...参数...}}。本适配器把它解析成框架统一的
[{name, arguments}] 格式，供 agent 工具调用指标（意图/参数/漏调/多调）判分。
注意：Dify Agent 不支持 blocking 模式，必须流式。
"""
from __future__ import annotations

import json
import time

import requests

from .base import BaseAdapter, Prediction


class DifyAgentAdapter(BaseAdapter):
    def __init__(self, cfg, cost, judge=None):
        super().__init__(cfg, cost, judge)
        extra = getattr(cfg, "extra", None) or {}
        self.api_key = extra.get("dify_api_key", "")
        self.base = cfg.base_url.rstrip("/")

    def invoke(self, prompt, context=None, tools=None, **kwargs) -> Prediction:
        return self._safe_call(self._invoke_inner, prompt)

    def _invoke_inner(self, prompt) -> Prediction:
        url = f"{self.base}/chat-messages"
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        payload = {
            "inputs": {},
            "query": prompt,
            "user": "ai-eval-kit",
            "response_mode": "streaming",
            "conversation_id": "",
        }
        t0 = time.perf_counter()
        parts: list[str] = []
        tool_calls: list[dict] = []
        seen = set()  # 去重：同一个 (工具名, 参数) 只记一次
        try:
            with requests.post(url, headers=headers, json=payload, stream=True, timeout=self.cfg.timeout) as r:
                r.raise_for_status()
                for line in r.iter_lines():
                    if not line:
                        continue
                    line = line.decode("utf-8", errors="replace")
                    if not line.startswith("data:"):
                        continue
                    data = line[len("data:"):].strip()
                    if data == "[DONE]":
                        break
                    try:
                        obj = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    event = obj.get("event")
                    if event == "agent_message":
                        ans = obj.get("answer") or ""
                        if ans:
                            parts.append(ans)
                    elif event == "agent_thought":
                        tool = obj.get("tool") or ""
                        tool_input = obj.get("tool_input") or ""
                        if tool and tool_input:
                            parsed = self._parse_tool(tool, tool_input)
                            if parsed:
                                key = (parsed["name"], parsed["arguments"])
                                if key not in seen:
                                    seen.add(key)
                                    tool_calls.append(parsed)
        except Exception:
            raise
        text = "".join(parts)
        pt = len(prompt)
        ct = len(text)
        self._charge(pt, ct)
        return Prediction(
            text=text or None, tool_calls=tool_calls, ttft=None,
            latency=time.perf_counter() - t0, prompt_tokens=pt, completion_tokens=ct,
        )

    @staticmethod
    def _parse_tool(tool: str, tool_input: str) -> dict | None:
        """tool_input 形如 {"track_logistics": {"order_id": "SO88888"}}，
        提取内层参数，返回 {"name": "track_logistics", "arguments": '{"order_id":"SO88888"}'}。"""
        try:
            inner = json.loads(tool_input)
        except json.JSONDecodeError:
            return None
        if isinstance(inner, dict) and tool in inner:
            args = inner[tool]
        elif isinstance(inner, dict):
            args = inner
        else:
            args = inner
        return {"name": tool, "arguments": json.dumps(args, ensure_ascii=False)}
