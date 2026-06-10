from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from .business_systems import InMemoryBusinessSystems
from .langchain_adapters import LangChainToolBridge, langchain_available


@dataclass(frozen=True)
class ToolCall:
    name: str
    status: str
    input: dict[str, Any]
    output: dict[str, Any]


class RetailToolRegistry:
    def __init__(self, data_plane: Any | None = None) -> None:
        self.data_plane = data_plane
        self._tickets: dict[str, dict[str, Any]] = {}
        self._tool_logs: list[dict[str, Any]] = []
        self.business = InMemoryBusinessSystems()
        self.langchain = LangChainToolBridge(self)

    def list_tools(self) -> list[dict[str, Any]]:
        return [
            {
                "name": "ticket_create",
                "description": "创建客服工单，适用于售后、投诉、合规拦截和人工介入。",
            },
            {
                "name": "risk_check",
                "description": "基于规则检查问题是否涉及敏感信息、绝对承诺或人工介入风险。",
            },
            {
                "name": "ticket_query",
                "description": "查询当前运行时内已创建的客服工单。",
            },
            {
                "name": "order_query",
                "description": "查询订单状态、商品、支付金额和售后窗口。",
            },
            {
                "name": "logistics_query",
                "description": "查询物流承运商、运单号、签收状态和轨迹。",
            },
            {
                "name": "address_update",
                "description": "提交或预提交订单收货地址修改。",
            },
            {
                "name": "refund_apply",
                "description": "提交退款申请并生成退款单。",
            },
            {
                "name": "crm_profile",
                "description": "查询用户等级、偏好标签和服务画像。",
            },
        ]

    def risk_check(self, query: str, intent: str) -> ToolCall:
        risks: list[str] = []
        if any(word in query for word in ["投诉", "赔偿", "举报", "威胁"]):
            risks.append("投诉升级风险")
        if any(word in query for word in ["身份证", "手机号", "银行卡"]):
            risks.append("个人敏感信息风险")
        if intent in {"after_sale"}:
            risks.append("售后处理需要留痕")
        output = {
            "risk_level": "high" if any("敏感" in risk for risk in risks) else ("medium" if risks else "low"),
            "risks": risks,
            "need_ticket": bool(risks),
        }
        return ToolCall(
            name="risk_check",
            status="ok",
            input={"query": query[:160], "intent": intent},
            output=output,
        )

    def ticket_create(
        self,
        query: str,
        reason: str,
        session_id: str,
        product_id: str | None = None,
    ) -> ToolCall:
        ticket_id = f"RM-{uuid4().hex[:8].upper()}"
        complaint_type = self._complaint_type(query, reason)
        priority = self._priority(query, complaint_type)
        ticket = {
            "ticket_id": ticket_id,
            "status": "open",
            "reason": reason,
            "complaint_type": complaint_type,
            "priority": priority,
            "handoff_required": priority in {"high", "urgent"} or "人工" in query,
            "session_id": session_id,
            "product_id": product_id,
            "query": query[:240],
            "created_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        self._tickets[ticket_id] = ticket
        if self.data_plane:
            self.data_plane.record_ticket(ticket)
        return ToolCall(
            name="ticket_create",
            status="ok",
            input={
                "reason": reason,
                "session_id": session_id,
                "product_id": product_id,
                "complaint_type": complaint_type,
                "priority": priority,
            },
            output=ticket,
        )

    def ticket_query(self, ticket_id: str) -> ToolCall:
        ticket = self._tickets.get(ticket_id)
        return ToolCall(
            name="ticket_query",
            status="ok" if ticket else "not_found",
            input={"ticket_id": ticket_id},
            output=ticket or {"ticket_id": ticket_id, "status": "not_found"},
        )

    def order_query(self, order_id: str) -> ToolCall:
        output = self.business.query_order(order_id)
        return ToolCall(
            name="order_query",
            status="ok" if output.get("status") != "not_found" else "not_found",
            input={"order_id": order_id},
            output=output,
        )

    def logistics_query(self, order_id: str) -> ToolCall:
        output = self.business.query_logistics(order_id)
        return ToolCall(
            name="logistics_query",
            status="ok" if output.get("status") != "not_found" else "not_found",
            input={"order_id": order_id},
            output=output,
        )

    def address_update(self, order_id: str, new_address: str | None = None) -> ToolCall:
        output = self.business.update_address(order_id, new_address)
        return ToolCall(
            name="address_update",
            status="ok" if output.get("status") != "not_found" else "not_found",
            input={"order_id": order_id, "new_address": new_address},
            output=output,
        )

    def refund_apply(self, order_id: str, reason: str) -> ToolCall:
        output = self.business.apply_refund(order_id, reason)
        return ToolCall(
            name="refund_apply",
            status="ok" if output.get("status") != "not_found" else "not_found",
            input={"order_id": order_id, "reason": reason[:160]},
            output=output,
        )

    def crm_profile(self, user_id: str) -> ToolCall:
        output = self.business.crm_profile(user_id)
        return ToolCall(
            name="crm_profile",
            status="ok" if output.get("status") != "not_found" else "not_found",
            input={"user_id": user_id},
            output=output,
        )

    def list_tickets(self) -> list[dict[str, Any]]:
        if self.data_plane:
            persisted = self.data_plane.list_tickets()
            if persisted:
                return persisted
        return list(reversed(list(self._tickets.values())))

    def langchain_status(self) -> dict[str, Any]:
        return {
            "enabled": langchain_available(),
            "tool_type": "langchain_core.tools.StructuredTool" if langchain_available() else "fallback",
            "tool_count": len(self.langchain.tools),
        }

    def invoke_langchain_tool(self, name: str, **arguments: Any) -> ToolCall:
        payload = self.langchain.invoke(name, arguments)
        return ToolCall(
            name=str(payload.get("name", name)),
            status=str(payload.get("status", "ok")),
            input=dict(payload.get("input", {})),
            output=dict(payload.get("output", {})),
        )

    def record_tool_call(
        self,
        call: dict[str, Any],
        session_id: str,
        intent: str,
        agent: str,
        trace_id: str | None = None,
    ) -> dict[str, Any]:
        entry = {
            "id": len(self._tool_logs) + 1,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "session_id": session_id,
            "intent": intent,
            "agent": agent,
            "trace_id": trace_id,
            "tool": call.get("name"),
            "status": call.get("status"),
            "input": call.get("input", {}),
            "output": call.get("output", {}),
        }
        self._tool_logs.append(entry)
        if len(self._tool_logs) > 300:
            del self._tool_logs[: len(self._tool_logs) - 300]
        if self.data_plane:
            self.data_plane.record_tool_log(entry)
        return entry

    def list_tool_logs(self, limit: int = 80, session_id: str | None = None) -> list[dict[str, Any]]:
        if self.data_plane:
            persisted = self.data_plane.list_tool_logs(limit=limit, session_id=session_id)
            if persisted:
                return persisted
        logs = self._tool_logs
        if session_id:
            logs = [entry for entry in logs if entry.get("session_id") == session_id]
        limit = max(1, min(limit, 300))
        return list(reversed(logs[-limit:]))

    def tool_stats(self) -> dict[str, Any]:
        counts: dict[str, int] = {}
        status_counts: dict[str, int] = {}
        logs = self.list_tool_logs(limit=300) if self.data_plane else self._tool_logs
        for entry in logs:
            tool = str(entry.get("tool") or "unknown")
            status = str(entry.get("status") or "unknown")
            counts[tool] = counts.get(tool, 0) + 1
            status_counts[status] = status_counts.get(status, 0) + 1
        return {
            "total_calls": len(logs),
            "by_tool": counts,
            "by_status": status_counts,
        }

    def business_catalog(self) -> dict[str, Any]:
        return self.business.catalog()

    @staticmethod
    def serialize(call: ToolCall) -> dict[str, Any]:
        return asdict(call)

    @staticmethod
    def _complaint_type(query: str, reason: str) -> str:
        text = f"{query} {reason}"
        if any(word in text for word in ["退款", "退钱", "退差价"]):
            return "refund"
        if any(word in text for word in ["物流", "快递", "配送", "发货"]):
            return "logistics"
        if any(word in text for word in ["断连", "坏了", "质量", "故障"]):
            return "product_quality"
        if any(word in text for word in ["投诉", "举报", "赔偿"]):
            return "complaint"
        return "after_sale"

    @staticmethod
    def _priority(query: str, complaint_type: str) -> str:
        if any(word in query for word in ["举报", "威胁", "曝光", "投诉到底"]):
            return "urgent"
        if complaint_type in {"complaint", "product_quality"}:
            return "high"
        if complaint_type in {"refund", "logistics"}:
            return "medium"
        return "normal"
