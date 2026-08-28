"""
Locust 端到端压测 Dify Agent（ai-eval-kit 性能层 · 窗口A 用）
打 Dify 的 /v1/chat-messages，模拟真实用户并发问客服 Agent。

跑法（Dify 必须在本机/能访问的地址跑着）：
  locust -f scripts/locustfile_dify_agent.py --headless -u 5 -r 2 -t 60s \
         --csv=agent_perf
  → 生成 agent_perf_stats.csv（给 compare_layers.py 吃）

环境变量（已给默认值，可直接跑；要换就覆盖）：
  DIFY_HOST     默认 http://127.0.0.1（本机 docker；公司机 10.204.243.25 用 --host 或 $env:DIFY_HOST 覆盖）
  DIFY_API_KEY  默认已填你的 app key；换应用就覆盖
（host 已写进 User 类，命令行不用再加 --host）
"""
import os
import random
import time

from locust import HttpUser, task, between

DIFY_HOST = os.getenv("DIFY_HOST", "http://127.0.0.1")
DIFY_API_KEY = os.getenv("DIFY_API_KEY", "<你的Dify App Key>")

# 客服 Agent 常见真实问法（覆盖单步/多步/边界，挑短的避免长尾拖垮）
PROMPTS = [
    "帮我查一下订单 SO12345 的物流到哪了",
    "我要申请退换货，怎么操作",
    "我的优惠券怎么核销",
    "转人工",
    "我收到的货坏了要投诉",
]


class DifyAgentUser(HttpUser):
    host = DIFY_HOST  # ← 缺这个就会报 "You must specify the base host"
    # 思考间隔，模拟真人
    wait_time = between(1, 3)

    def on_start(self):
        self.user_id = f"loadtest_{random.randint(10000, 99999)}"

    @task
    def chat(self):
        prompt = random.choice(PROMPTS)
        headers = {
            "Authorization": f"Bearer {DIFY_API_KEY}",
            "Content-Type": "application/json",
        }
        # Agent App 只支持 streaming 模式；写 blocking 会被 400 拒（就是你刚看到的报错）
        payload = {
            "inputs": {},
            "query": prompt,
            "user": self.user_id,
            "response_mode": "streaming",
        }
        # stream=True：自己把 SSE 流读完，读完才算一次完整请求
        # ⚠️ 关键坑：Locust 对 stream=True 只记「首字节时间(TTFB)」≈140ms，不是完整回答时延
        #    （你 Dify 自己报的 latency 是 3.8~21s）。所以下面用手表自量端到端耗时并覆盖。
        # catch_response=True：非 200 / 流异常 时把 Dify 真实错误体打出来方便定位
        t0 = time.perf_counter()
        with self.client.post(
            "/v1/chat-messages",
            json=payload,
            headers=headers,
            name="dify_agent_chat",
            timeout=120,
            stream=True,
            catch_response=True,
        ) as resp:
            if resp.status_code != 200:
                resp.failure(f"HTTP {resp.status_code}: {resp.text[:400]}")
                return
            # 逐行消费 SSE：
            #   Dify Agent 流式以 event=message_end 结束（不一定发 [DONE] 哨兵）
            #   → 收到 message_end 或 [DONE] 即视为正常结束；收到 error 事件判失败
            chunks = 0
            done = False
            errored = False
            last_line = b""
            for line in resp.iter_lines():
                if not line:
                    continue
                chunks += 1
                last_line = line
                if b"message_end" in line or b"[DONE]" in line:
                    done = True
                    break
                if b'"event":"error"' in line:
                    errored = True
                    break
                if chunks > 100000:
                    break
            total_ms = (time.perf_counter() - t0) * 1000
            if errored:
                resp.failure(f"Dify stream error: {last_line!r}")
            elif not done:
                resp.failure(
                    f"stream ended without message_end/[DONE]; chunks={chunks}; last={last_line!r}"
                )
            else:
                # 用真实端到端时延覆盖 Locust 默认记的 TTFB（clients.py:137 算的是首字节）
                try:
                    resp.request_meta["response_time"] = total_ms
                except Exception:
                    pass
                resp.success()
