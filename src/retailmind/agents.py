from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class AgentRoute:
    name: str
    label: str
    description: str
    steps: list[dict[str, str]]


class AgentRouter:
    def route(self, intent: dict[str, Any]) -> AgentRoute:
        intent_name = intent.get("intent", "qa")
        if intent_name == "system":
            return self._route(
                "system_agent",
                "系统说明 Agent",
                "回答模型配置、系统能力和服务状态问题，不触发商品知识库检索。",
                steps=[
                    {"name": "intent", "label": "意图识别"},
                    {"name": "status", "label": "读取模型状态"},
                    {"name": "generate", "label": "生成说明"},
                ],
            )
        if intent_name == "market_trend":
            return self._route(
                "trend_agent",
                "热销趋势 Agent",
                "识别实时销量诉求，校验证据边界后给出可解释推荐。",
                steps=[
                    {"name": "intent", "label": "意图识别"},
                    {"name": "boundary", "label": "数据边界检查"},
                    {"name": "retrieve", "label": "商品证据检索"},
                    {"name": "generate", "label": "生成回答"},
                ],
            )
        if intent_name in {"recommendation", "search", "comparison"}:
            return self._route(
                "recommendation_agent",
                "商品推荐 Agent",
                "解析自然语言需求，结合商品资料和评论证据生成推荐理由。",
            )
        if intent_name == "after_sale":
            return self._route(
                "after_sale_agent",
                "售后/投诉 Agent",
                "定位体验异常和售后风险，输出处理建议和证据。",
            )
        if intent_name == "copywriting":
            return self._route(
                "copywriting_agent",
                "营销文案 Agent",
                "基于商品卖点和真实评论生成事实约束文案。",
            )
        if intent_name == "review_insight":
            return self._route(
                "review_insight_agent",
                "评论洞察 Agent",
                "检索评论证据并结合情感、方面级观点和风险点生成商品口碑洞察。",
                steps=[
                    {"name": "intent", "label": "意图识别"},
                    {"name": "retrieve", "label": "评论证据检索"},
                    {"name": "analyze", "label": "方面/情感分析"},
                    {"name": "generate", "label": "生成洞察"},
                ],
            )
        if intent_name in {"logistics", "order", "refund", "address"}:
            return self._route(
                "support_agent",
                "客服支持 Agent",
                "调用订单、物流、地址、退款等业务系统工具，处理履约与售后服务请求。",
                steps=[
                    {"name": "intent", "label": "意图识别"},
                    {"name": "tool_decision", "label": "工具决策"},
                    {"name": "tool_call", "label": "调用业务系统"},
                    {"name": "generate", "label": "生成回复"},
                ],
            )
        return self._route(
            "qa_agent",
            "商品问答 Agent",
            "基于商品资料、FAQ 和评论证据回答商品咨询。",
        )

    @staticmethod
    def _route(
        name: str,
        label: str,
        description: str,
        steps: list[dict[str, str]] | None = None,
    ) -> AgentRoute:
        return AgentRoute(
            name=name,
            label=label,
            description=description,
            steps=steps
            or [
                {"name": "intent", "label": "意图识别"},
                {"name": "retrieve", "label": "混合检索"},
                {"name": "rerank", "label": "证据重排"},
                {"name": "generate", "label": "生成回答"},
            ],
        )
