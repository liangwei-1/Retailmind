from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from typing import Any


class InMemoryBusinessSystems:
    """Small business-system facade used by the Agent tool layer.

    In a real deployment these methods would call order, logistics, CRM, ticket,
    user, refund, and address services through internal APIs or MCP tools.
    """

    def __init__(self) -> None:
        self.orders: dict[str, dict[str, Any]] = {
            "RM202605060001": {
                "order_id": "RM202605060001",
                "user_id": "U10086",
                "product_id": "P1001",
                "product_name": "AuroraBuds Pro 真无线降噪耳机",
                "status": "delivered",
                "paid_amount": 499,
                "created_at": "2026-05-01T10:12:00+08:00",
                "address": "上海市浦东新区张江高科示例路 88 号",
                "after_sale_window": "2026-05-16",
            }
        }
        self.logistics: dict[str, dict[str, Any]] = {
            "RM202605060001": {
                "order_id": "RM202605060001",
                "carrier": "京东物流",
                "tracking_no": "JDVA202605010001",
                "status": "signed",
                "latest_event": "已签收，签收人：本人",
                "updated_at": "2026-05-03T18:22:00+08:00",
                "timeline": [
                    "2026-05-01 14:08 已揽收",
                    "2026-05-02 09:30 到达上海分拣中心",
                    "2026-05-03 15:18 派送中",
                    "2026-05-03 18:22 已签收",
                ],
            }
        }
        self.users: dict[str, dict[str, Any]] = {
            "U10086": {
                "user_id": "U10086",
                "name": "演示用户",
                "level": "PLUS",
                "tags": ["数码配件偏好", "通勤场景", "售后响应敏感"],
                "last_contact": "2026-05-06T14:00:00+08:00",
            }
        }
        self.refunds: dict[str, dict[str, Any]] = {}
        self.address_updates: list[dict[str, Any]] = []

    def query_order(self, order_id: str) -> dict[str, Any]:
        order = self.orders.get(order_id)
        return deepcopy(order) if order else {"order_id": order_id, "status": "not_found"}

    def query_logistics(self, order_id: str) -> dict[str, Any]:
        info = self.logistics.get(order_id)
        return deepcopy(info) if info else {"order_id": order_id, "status": "not_found"}

    def crm_profile(self, user_id: str) -> dict[str, Any]:
        profile = self.users.get(user_id)
        return deepcopy(profile) if profile else {"user_id": user_id, "status": "not_found"}

    def update_address(self, order_id: str, new_address: str | None = None) -> dict[str, Any]:
        order = self.orders.get(order_id)
        if not order:
            return {"order_id": order_id, "status": "not_found"}
        event = {
            "order_id": order_id,
            "status": "pending_confirm" if not new_address else "updated",
            "old_address": order["address"],
            "new_address": new_address,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        if new_address:
            order["address"] = new_address
        self.address_updates.append(event)
        return deepcopy(event)

    def apply_refund(self, order_id: str, reason: str) -> dict[str, Any]:
        order = self.orders.get(order_id)
        if not order:
            return {"order_id": order_id, "status": "not_found"}
        refund_id = f"RF-{order_id[-6:]}"
        refund = {
            "refund_id": refund_id,
            "order_id": order_id,
            "status": "submitted",
            "reason": reason[:160],
            "amount": order["paid_amount"],
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        self.refunds[refund_id] = refund
        return deepcopy(refund)

    def catalog(self) -> dict[str, Any]:
        return {
            "systems": [
                {"name": "order_system", "description": "订单查询、订单状态、支付金额、收货地址。"},
                {"name": "logistics_system", "description": "物流轨迹、承运商、签收状态。"},
                {"name": "ticket_system", "description": "售后工单、投诉升级、人工介入留痕。"},
                {"name": "crm_system", "description": "用户等级、用户标签、服务历史。"},
                {"name": "refund_system", "description": "退款申请、退款状态、退款金额。"},
            ],
            "orders": deepcopy(list(self.orders.values())),
            "logistics": deepcopy(list(self.logistics.values())),
            "users": deepcopy(list(self.users.values())),
            "refunds": deepcopy(list(self.refunds.values())),
            "address_updates": deepcopy(self.address_updates),
        }
