"""深度融入第五轮 - CodeArts Agent 订阅/计费 API (参考 codearts-pay)。

能力参考: ``F:\\CodeArts Agent\\resources\\app\\extensions\\codearts-pay\\
dist\\extension.js`` (订阅/计费 API 面)。

能力面 (纯端点目录/请求构造, 可离线校验; 实际计费需账号授权):
1. **CBC 计费端点**: ``PUT /v1/cbc/orderpayment`` (订阅/升级/降级)、
   ``POST /v1/cbc/ips-online-pay-code`` (在线支付二维码)、
   ``POST /v1/cbc/ips-online-pay-status`` (支付状态, 5s 超时)。
2. **IAM 项目**: ``GET https://iam.{region}.myhuaweicloud.com/v3/projects?domain_id=``。
3. **套餐/定价 URL 面**: personalComparePlans / enterpriseComparePlans /
   serviceDeclaration / priceCalculator / billingrules (region cn-north-4)。
4. **请求模型**: orderpayment body {orders, beId, customerId, payMode:2};
   pay-code body {payment_id, handler, dev_id, product_subfamilys} + headers {customerId}。

工具: ``codearts_billing_catalog`` / ``codearts_billing_endpoint`` /
``codearts_billing_order_payload`` / ``codearts_billing_plan_url``。
"""

from __future__ import annotations

import json
from typing import Any

from ..core.kernel import Kernel, Plugin
from .base import Tool, ToolContext, string_prop

_REGION = "cn-north-4"

# 参考 extension.js 端点面
_ENDPOINTS = {
    "orderpayment": {"method": "PUT", "path": "/v1/cbc/orderpayment", "timeout_ms": 30000},
    "ips_online_pay_code": {"method": "POST", "path": "/v1/cbc/ips-online-pay-code",
                            "timeout_ms": 30000},
    "ips_online_pay_status": {"method": "POST", "path": "/v1/cbc/ips-online-pay-status",
                              "timeout_ms": 5000},
    "iam_projects": {"method": "GET",
                     "path": f"https://iam.{_REGION}.myhuaweicloud.com/v3/projects",
                     "query": "domain_id={domainId}"},
}

# 参考套餐/定价 URL 面 (region cn-north-4)
_PLAN_URLS = {
    "region": _REGION,
    "personalComparePlans": "https://www.huaweicloud.com/pricing.html#/codeartsagent_billing_0029",
    "enterpriseComparePlans": "https://www.huaweicloud.com/pricing.html#/codeartsagent_billing_0030",
    "serviceDeclaration": "https://www.huaweicloud.com/declaration/tsa-codearts-doer.html",
    "priceCalculator": "https://www.huaweicloud.com/pricing.html#/codeartsagent",
    "billingrules": "https://support.huaweicloud.com/billing/",
}

# 参考支付请求模型
_PAY_MODEL = {
    "orderpayment": {
        "body": {"orders": [{"orderId": "<orderId>", "promotions": []}],
                 "beId": "<beId>", "customerId": "<customerId>", "payMode": 2},
        "headers": ["customerId"],
        "note": "payMode: 2 (在线支付); orders[].promotions 可空",
    },
    "ips_online_pay_code": {
        "body": {"payment_id": "<payment_id>", "handler": "<handler>",
                 "dev_id": "<dev_id>", "product_subfamilys": []},
        "headers": ["customerId"],
        "note": "返回 {ips_trade_no, ...}",
    },
    "ips_online_pay_status": {
        "body": {"ips_trade_no": "<ips_trade_no>", "handler": "<handler>",
                 "payment_id": "<payment_id>"},
        "headers": ["customerId"],
        "note": "返回 {pay_status, ...}; 5s 超时",
    },
}


def codearts_billing_catalog(ctx: ToolContext) -> str:
    """CodeArts Agent 订阅/计费 API 目录 (参考 codearts-pay 端点面)。"""
    return json.dumps({
        "region": _REGION,
        "endpoints": _ENDPOINTS,
        "pay_model": _PAY_MODEL,
        "plan_urls": _PLAN_URLS,
        "commands": ["codearts-pay.openWebview", "codearts-pay.previewQr"],
        "qr": {"library": "qrcode (bundled)", "dialog": {"width": 1080, "height": 649}},
    }, ensure_ascii=False, indent=2)


def codearts_billing_endpoint(ctx: ToolContext, name: str = "", base_url: str = "") -> str:
    """查询/构造 CBC 计费端点 URL (参考 endpoint + base 前缀)。"""
    name = (name or "").strip()
    if not name:
        return json.dumps(_ENDPOINTS, ensure_ascii=False, indent=2)
    if name not in _ENDPOINTS:
        return f"[错误] 未知端点 '{name}' ({', '.join(_ENDPOINTS)})。"
    ep = dict(_ENDPOINTS[name])
    if base_url and name != "iam_projects":
        ep["url"] = base_url.rstrip("/") + ep["path"]
    else:
        ep["url"] = ep["path"]
    return json.dumps(ep, ensure_ascii=False, indent=2)


def codearts_billing_order_payload(ctx: ToolContext, kind: str = "orderpayment",
                                   customer_id: str = "", order_id: str = "",
                                   be_id: str = "", payment_id: str = "",
                                   handler: str = "", dev_id: str = "",
                                   ips_trade_no: str = "") -> str:
    """构造 CBC 计费请求体 (参考 pay 请求模型)。"""
    kind = (kind or "").strip()
    if kind not in _PAY_MODEL:
        return f"[错误] 未知 kind '{kind}' ({', '.join(_PAY_MODEL)})。"
    if kind == "orderpayment":
        if not order_id:
            return "[错误] orderpayment 需要 order_id。"
        body = {"orders": [{"orderId": order_id, "promotions": []}],
                "beId": be_id, "customerId": customer_id, "payMode": 2}
    elif kind == "ips_online_pay_code":
        body = {"payment_id": payment_id, "handler": handler, "dev_id": dev_id,
                "product_subfamilys": []}
    else:
        body = {"ips_trade_no": ips_trade_no, "handler": handler, "payment_id": payment_id}
    return json.dumps({
        "kind": kind,
        "body": body,
        "headers": {"customerId": customer_id} if customer_id else {},
        "model": _PAY_MODEL[kind],
    }, ensure_ascii=False, indent=2)


def codearts_billing_plan_url(ctx: ToolContext, plan: str = "") -> str:
    """查询套餐/定价 URL (参考 plan 配置面)。"""
    plan = (plan or "").strip()
    if not plan:
        return json.dumps(_PLAN_URLS, ensure_ascii=False, indent=2)
    if plan not in _PLAN_URLS:
        return f"[错误] 未知 plan '{plan}' ({', '.join(_PLAN_URLS)})。"
    return json.dumps({"plan": plan, "url": _PLAN_URLS[plan]}, ensure_ascii=False, indent=2)


_TOOL_SPECS = [
    ("codearts_billing_catalog", codearts_billing_catalog,
     "CodeArts Agent 订阅/计费 API 目录 (参考 codearts-pay): CBC 计费端点 + 支付请求模型 "
     "+ 套餐/定价 URL 面。", {}),
    ("codearts_billing_endpoint", codearts_billing_endpoint,
     "查询/构造 CBC 计费端点 URL (参考 endpoint + base 前缀)。",
     {"name": "orderpayment|ips_online_pay_code|ips_online_pay_status|iam_projects",
      "base_url": "可选 CBC 前置 URL"}),
    ("codearts_billing_order_payload", codearts_billing_order_payload,
     "构造 CBC 计费请求体 (参考 pay 请求模型)。",
     {"kind": "orderpayment|ips_online_pay_code|ips_online_pay_status",
      "customer_id": "客户 id (headers)", "order_id": "订单 id (orderpayment)",
      "be_id": "业务实体 id", "payment_id": "支付 id", "handler": "处理者",
      "dev_id": "设备 id", "ips_trade_no": "IPS 交易号"}),
    ("codearts_billing_plan_url", codearts_billing_plan_url,
     "查询套餐/定价 URL (参考 plan 配置面)。",
     {"plan": "personalComparePlans|enterpriseComparePlans|serviceDeclaration|"
              "priceCalculator|billingrules"}),
]


class CodeArtsBillingPlugin(Plugin):
    """参考 CodeArts codearts-pay (订阅/计费 API 端点目录 + 请求模型)。"""

    name = "deep_integration.codearts_billing"
    requires = ["tool_registry"]

    def activate(self, kernel: Kernel) -> None:
        registry = kernel.require("tool_registry")
        for tool_name, handler, desc, props in _TOOL_SPECS:
            registry.register(Tool(
                name=tool_name,
                description=desc,
                parameters={
                    "type": "object",
                    "properties": {k: string_prop(v) for k, v in props.items()},
                    "required": [],
                },
                handler=handler, group="codearts_billing",
            ))


__all__ = [
    "CodeArtsBillingPlugin",
    "codearts_billing_catalog", "codearts_billing_endpoint",
    "codearts_billing_order_payload", "codearts_billing_plan_url",
]
