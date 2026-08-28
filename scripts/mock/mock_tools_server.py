#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
客服 Agent 的 Mock 工具服务（练手用，不需要连真实业务系统）

功能：
    起一个本地 HTTP 服务，提供 6 个客服常用工具的假数据接口：
    查物流 / 查订单 / 申请退换货 / 核销优惠券 / 转人工 / 登记投诉
    同时提供 /openapi.json，供 Dify 一键导入成"OpenAPI 工具"。

怎么跑：
    python mock_tools_server.py
    （默认监听 0.0.0.0:5001，可用 --port 改端口）

Dify 怎么接：
    1) 先把这个服务跑起来
    2) Dify 工作室 -> 工具 -> 创建自定义工具 -> 选 OpenAPI
    3) 填 URL： http://host.docker.internal:5001/openapi.json
       （注意：Dify 跑在 docker 里，访问宿主机服务要用 host.docker.internal，
        不是 127.0.0.1；如果你 Dify 也是本地映射，就用你本机局域网 IP）
    4) 导入后，在"物流客服agent"应用的工具里把它开启
    5) Agent 就会在需要时自动调用这些工具了
"""

import json
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs

# ============ Mock 数据（练手假数据，真实上线替换成真实系统） ============

ORDERS = {
    "SO12345": {
        "order_id": "SO12345", "product": "无线蓝牙耳机", "spec": "白色/标准版",
        "amount": 199.0, "qty": 1, "status": "已发货", "pay_time": "2026-08-20 10:12",
        "receiver": "张先生", "address": "广东省深圳市南山区科技园路1号", "phone_tail": "8888",
        "logistics_no": "SF1234567890", "logistics_status": "运输中",
        "logistics_trace": "已到达深圳分拨中心，正在转运", "eta": "2026-08-24",
    },
    "SO88888": {
        "order_id": "SO88888", "product": "陶瓷马克杯", "spec": "300ml/天蓝",
        "amount": 89.0, "qty": 2, "status": "已发货", "pay_time": "2026-08-18 09:30",
        "receiver": "李女士", "address": "广东省广州市天河区体育西路2号", "phone_tail": "6677",
        "logistics_no": "YT9876543210", "logistics_status": "异常",
        "logistics_trace": "运输中破损，已拦截", "eta": "未知",
    },
    "SO77777": {
        "order_id": "SO77777", "product": "机械键盘", "spec": "87键/青轴",
        "amount": 359.0, "qty": 1, "status": "已完成", "pay_time": "2026-08-10 20:05",
        "receiver": "王先生", "address": "北京市海淀区中关村大街3号", "phone_tail": "1234",
        "logistics_no": "JD1112223334", "logistics_status": "已签收",
        "logistics_trace": "已签收，签收人：王先生", "eta": "2026-08-13",
    },
    "SO55555": {
        "order_id": "SO55555", "product": "运动水壶", "spec": "750ml/黑色",
        "amount": 59.0, "qty": 1, "status": "已付款", "pay_time": "2026-08-26 08:00",
        "receiver": "赵女士", "address": "上海市浦东新区世纪大道4号", "phone_tail": "0000",
        "logistics_no": "", "logistics_status": "待揽收",
        "logistics_trace": "未发货", "eta": "待发货",
    },
}

COUPONS = {
    "SAVE20": {"code": "SAVE20", "type": "满减", "threshold": 100, "discount": 20,
               "status": "未使用", "expire": "2026-09-30", "stackable": False},
    "SAVE30": {"code": "SAVE30", "type": "满减", "threshold": 150, "discount": 30,
               "status": "已使用", "expire": "2026-09-15", "stackable": False},
    "NEW10": {"code": "NEW10", "type": "新人券", "threshold": 0, "discount": 10,
              "status": "未使用", "expire": "2026-12-31", "stackable": False},
}


# ============ 工具业务逻辑（全部返回 dict，脚本自动转 JSON） ============

def track_logistics(order_id: str):
    o = ORDERS.get(order_id)
    if not o:
        return {"found": False, "message": f"未找到订单 {order_id} 的物流信息"}
    return {
        "found": True, "order_id": order_id, "logistics_no": o["logistics_no"],
        "logistics_status": o["logistics_status"], "trace": o["logistics_trace"],
        "eta": o["eta"],
    }


def query_order(order_id: str):
    o = ORDERS.get(order_id)
    if not o:
        return {"found": False, "message": f"未找到订单 {order_id}"}
    return {"found": True, **o}


def apply_return(order_id: str, reason: str, return_type: str):
    o = ORDERS.get(order_id)
    if not o:
        return {"success": False, "message": f"未找到订单 {order_id}"}
    if o["status"] in ("待付款", "已取消"):
        return {"success": False, "message": f"订单状态为{o['status']}，不可申请退换货"}
    ticket = "RM" + str(int(time.time()))[-8:]
    return {
        "success": True, "ticket": ticket, "order_id": order_id,
        "return_type": return_type, "reason": reason,
        "audit_time": "1-2 个工作日", "refund_time": "审核通过后 3-5 个工作日原路退回",
        "message": f"已提交申请，单号 {ticket}",
    }


def redeem_coupon(coupon_code: str, order_id: str):
    c = COUPONS.get(coupon_code)
    if not c:
        return {"success": False, "message": f"券 {coupon_code} 不存在"}
    if c["status"] != "未使用":
        return {"success": False, "message": f"券 {coupon_code} 状态为{c['status']}，无法核销"}
    o = ORDERS.get(order_id)
    if c["threshold"] > 0 and (not o or o["amount"] < c["threshold"]):
        gap = c["threshold"] - (o["amount"] if o else 0)
        return {"success": False, "message": f"该券需满 {c['threshold']} 元，还差 {gap:.0f} 元"}
    return {
        "success": True, "code": coupon_code, "discount": c["discount"],
        "message": f"优惠券 {coupon_code} 已核销，立减 {c['discount']} 元",
    }


def transfer_to_human(reason: str):
    ticket = "H" + str(int(time.time()))[-8:]
    return {
        "success": True, "ticket": ticket, "reason": reason,
        "wait": "预计 2 分钟内接入人工", "message": f"已为您转接人工，工单 {ticket}",
    }


def register_complaint(order_id: str, content: str, level: int):
    if level not in (1, 2, 3):
        return {"success": False, "message": "投诉等级必须是 1/2/3"}
    sla = {1: "24 小时内给方案", 2: "2 小时内响应", 3: "30 分钟内升级主管"}[level]
    ticket = "C" + str(int(time.time()))[-8:]
    return {
        "success": True, "ticket": ticket, "order_id": order_id, "level": level,
        "sla": sla, "message": f"投诉已登记，单号 {ticket}，{sla}",
    }


# ============ OpenAPI 文档（Dify 一键导入用） ============

OPENAPI = {
    "openapi": "3.0.0",
    "info": {"title": "客服 Agent Mock 工具", "version": "1.0.0",
             "description": "练手用 mock 工具集，覆盖查物流/查订单/退换货/核销券/转人工/投诉"},
    "servers": [{"url": "http://host.docker.internal:5001"}],
    "paths": {
        "/track_logistics": {
            "get": {
                "operationId": "track_logistics", "summary": "查询物流轨迹与状态",
                "parameters": [{"name": "order_id", "in": "query", "required": True,
                               "schema": {"type": "string"}, "description": "订单号，如 SO12345"}],
                "responses": {"200": {"description": "物流信息"}},
            }
        },
        "/query_order": {
            "get": {
                "operationId": "query_order", "summary": "查询订单详情",
                "parameters": [{"name": "order_id", "in": "query", "required": True,
                               "schema": {"type": "string"}, "description": "订单号，如 SO77777"}],
                "responses": {"200": {"description": "订单详情"}},
            }
        },
        "/apply_return": {
            "post": {
                "operationId": "apply_return", "summary": "申请退换货",
                "requestBody": {"required": True, "content": {"application/json": {
                    "schema": {"type": "object",
                               "properties": {"order_id": {"type": "string"},
                                              "reason": {"type": "string"},
                                              "return_type": {"type": "string",
                                                              "enum": ["退货", "换货"]}},
                               "required": ["order_id", "reason", "return_type"]}}}},
                "responses": {"200": {"description": "申请结果"}},
            }
        },
        "/redeem_coupon": {
            "post": {
                "operationId": "redeem_coupon", "summary": "核销优惠券",
                "requestBody": {"required": True, "content": {"application/json": {
                    "schema": {"type": "object",
                               "properties": {"coupon_code": {"type": "string"},
                                              "order_id": {"type": "string"}},
                               "required": ["coupon_code", "order_id"]}}}},
                "responses": {"200": {"description": "核销结果"}},
            }
        },
        "/transfer_to_human": {
            "post": {
                "operationId": "transfer_to_human", "summary": "转接人工客服",
                "requestBody": {"required": True, "content": {"application/json": {
                    "schema": {"type": "object",
                               "properties": {"reason": {"type": "string"}},
                               "required": ["reason"]}}}},
                "responses": {"200": {"description": "转接结果"}},
            }
        },
        "/register_complaint": {
            "post": {
                "operationId": "register_complaint", "summary": "登记投诉工单",
                "requestBody": {"required": True, "content": {"application/json": {
                    "schema": {"type": "object",
                               "properties": {"order_id": {"type": "string"},
                                              "content": {"type": "string"},
                                              "level": {"type": "integer", "enum": [1, 2, 3]}},
                               "required": ["order_id", "content", "level"]}}}},
                "responses": {"200": {"description": "投诉结果"}},
            }
        },
    },
}


# ============ HTTP 服务 ============

class Handler(BaseHTTPRequestHandler):
    def _send(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/openapi.json":
            self._send(OPENAPI)
            return
        if u.path == "/healthz":
            self._send({"ok": True})
            return
        qs = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == "/track_logistics":
            self._send(track_logistics(qs.get("order_id", "")))
        elif u.path == "/query_order":
            self._send(query_order(qs.get("order_id", "")))
        else:
            self._send({"error": "unknown path"}, 404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            body = {}
        u = urlparse(self.path)
        if u.path == "/apply_return":
            self._send(apply_return(body.get("order_id", ""), body.get("reason", ""),
                                     body.get("return_type", "")))
        elif u.path == "/redeem_coupon":
            self._send(redeem_coupon(body.get("coupon_code", ""), body.get("order_id", "")))
        elif u.path == "/transfer_to_human":
            self._send(transfer_to_human(body.get("reason", "")))
        elif u.path == "/register_complaint":
            self._send(register_complaint(body.get("order_id", ""), body.get("content", ""),
                                           body.get("level", 0)))
        else:
            self._send({"error": "unknown path"}, 404)

    def log_message(self, fmt, *args):
        print("[mock-tools] " + fmt % args)


def main():
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=5001)
    a = p.parse_args()
    srv = HTTPServer((a.host, a.port), Handler)
    print(f"客服 Mock 工具服务已启动: http://{a.host}:{a.port}")
    print(f"OpenAPI 文档: http://{a.host}:{a.port}/openapi.json")
    print("按 Ctrl+C 停止")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")


if __name__ == "__main__":
    main()
