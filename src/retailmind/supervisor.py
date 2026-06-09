from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class SupervisorState:
    session_id: str
    user_id: str
    message: str
    intent: dict[str, Any]
    route: dict[str, Any]
    product_id: str | None = None
    sub_results: dict[str, Any] = field(default_factory=dict)
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    compliance: dict[str, Any] | None = None
    reasoning_steps: list[dict[str, Any]] = field(default_factory=list)
    final_response: str = ""
    current_agent: str = "supervisor"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class RetailSupervisor:
    """Lightweight Supervisor Pattern adapted from smart-cs-multi-agent."""

    def create_state(
        self,
        session_id: str,
        user_id: str,
        message: str,
        intent: dict[str, Any],
        route: dict[str, Any],
        product_id: str | None,
    ) -> SupervisorState:
        return SupervisorState(
            session_id=session_id,
            user_id=user_id,
            message=message,
            intent=intent,
            route=route,
            product_id=product_id,
            current_agent="supervisor.route",
        )

    def route_summary(self, state: SupervisorState) -> dict[str, Any]:
        intent_name = state.intent.get("intent", "qa")
        agent_name = state.route.get("name", "qa_agent")
        return {
            "pattern": "supervisor",
            "decision": agent_name,
            "intent": intent_name,
            "reason": self._reason_for_intent(intent_name),
        }

    def synthesize(
        self,
        state: SupervisorState,
        answer: str,
        compliance: dict[str, Any],
        tool_calls: list[dict[str, Any]],
        trace: dict[str, Any],
        task_plan: list[dict[str, Any]] | None = None,
        task_results: list[dict[str, Any]] | None = None,
        graph_node_path: list[str] | None = None,
    ) -> dict[str, Any]:
        if task_plan:
            state.sub_results = {
                "task_plan": task_plan,
                "task_results": task_results or [],
            }
        reasoning_steps = self._build_reasoning_steps(state, answer, tool_calls)
        state.final_response = answer
        state.compliance = compliance
        state.tool_calls = tool_calls
        state.reasoning_steps = reasoning_steps
        merged_sub_results = {
            "primary_agent": state.route.get("name"),
            "compliance_passed": compliance.get("passed"),
            "trace_id": trace.get("trace_id"),
            "tool_call_count": len(tool_calls),
            "graph_node_path": graph_node_path or [],
        }
        if task_plan:
            merged_sub_results.update(
                {
                    "execution_mode": "multi_task",
                    "task_count": len(task_plan),
                    "task_plan": task_plan,
                    "task_results": task_results or [],
                }
            )
        else:
            merged_sub_results["execution_mode"] = "single_agent"
        state.sub_results = merged_sub_results
        state.current_agent = "supervisor.synthesize"
        return {
            **state.to_dict(),
            "routing": {
                **self.route_summary(state),
                "graph_node_path": graph_node_path or [],
            },
            "trace": trace,
        }

    def _build_reasoning_steps(
        self,
        state: SupervisorState,
        answer: str,
        tool_calls: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        intent_name = state.intent.get("intent", "qa")
        steps: list[dict[str, Any]] = [
            {
                "type": "thought",
                "title": "意图与路由",
                "content": self._reason_for_intent(intent_name),
                "agent": state.route.get("name", "qa_agent"),
            }
        ]
        task_plan = state.sub_results.get("task_plan") if isinstance(state.sub_results, dict) else None
        task_results = state.sub_results.get("task_results") if isinstance(state.sub_results, dict) else None
        if task_plan:
            labels = "、".join(str(task.get("label") or task.get("intent")) for task in task_plan)
            steps.append(
                {
                    "type": "thought",
                    "title": "任务拆解",
                    "content": f"该请求被拆成 {len(task_plan)} 个子任务：{labels}。",
                    "agent": "supervisor",
                }
            )
            for task in task_plan:
                steps.append(
                    {
                        "type": "action",
                        "title": f"执行子任务：{task.get('label')}",
                        "intent": task.get("intent"),
                        "agent": (task.get("agent") or {}).get("name"),
                        "status": task.get("status"),
                        "requires_tool": task.get("requires_tool"),
                    }
                )
            for result in task_results or []:
                steps.append(
                    {
                        "type": "observation",
                        "title": f"子任务结果：{result.get('label')}",
                        "intent": result.get("intent"),
                        "status": result.get("status"),
                        "source_count": result.get("source_count", 0),
                        "tool_call_count": result.get("tool_call_count", 0),
                    }
                )
        if tool_calls:
            steps.append(
                {
                    "type": "thought",
                    "title": "工具决策",
                    "content": f"该请求需要调用 {len(tool_calls)} 个工具完成风险检查、业务查询或工单留痕。",
                    "agent": state.route.get("name", "qa_agent"),
                }
            )
        else:
            steps.append(
                {
                    "type": "thought",
                    "title": "工具决策",
                    "content": "该请求不需要业务工具，直接基于知识检索和回答生成处理。",
                    "agent": state.route.get("name", "qa_agent"),
                }
            )
        for call in tool_calls:
            steps.append(
                {
                    "type": "action",
                    "title": f"调用工具：{call.get('name')}",
                    "tool": call.get("name"),
                    "input": call.get("input", {}),
                    "status": call.get("status"),
                }
            )
            steps.append(
                {
                    "type": "observation",
                    "title": f"工具结果：{call.get('name')}",
                    "tool": call.get("name"),
                    "status": call.get("status"),
                    "observation": self._summarize_tool_output(call),
                }
            )
        steps.append(
            {
                "type": "final",
                "title": "最终回复",
                "content": answer[:240],
            }
        )
        return steps

    @staticmethod
    def _summarize_tool_output(call: dict[str, Any]) -> str:
        output = call.get("output") or {}
        name = call.get("name")
        if name == "risk_check":
            risks = output.get("risks") or []
            return "无明显风险。" if not risks else f"发现风险：{'、'.join(risks)}。"
        if name == "order_query":
            return f"订单状态：{output.get('status', '-')}; 商品：{output.get('product_name', '-')}。"
        if name == "logistics_query":
            return f"物流状态：{output.get('status', '-')}; 最新节点：{output.get('latest_event', '-')}。"
        if name == "refund_apply":
            return f"退款单：{output.get('refund_id', '-')}; 状态：{output.get('status', '-')}。"
        if name == "address_update":
            return f"地址修改状态：{output.get('status', '-')}。"
        if name == "crm_profile":
            return f"用户等级：{output.get('level', '-')}; 标签：{'、'.join(output.get('tags', [])[:3])}。"
        if name == "ticket_create":
            return (
                f"工单：{output.get('ticket_id', '-')}; 优先级：{output.get('priority', '-')}; "
                f"状态：{output.get('status', '-')}。"
            )
        return f"工具状态：{call.get('status', '-')}。"

    @staticmethod
    def _reason_for_intent(intent_name: str) -> str:
        reasons = {
            "system": "系统类问题直接读取运行状态，不进入商品 RAG。",
            "market_trend": "热销趋势类问题需要先检查实时数据边界。",
            "after_sale": "售后/投诉类问题需要风险检查和工单留痕。",
            "recommendation": "推荐类问题交给推荐 Agent 并结合证据解释。",
            "search": "搜索类问题优先走检索与推荐链路。",
            "comparison": "对比类问题需要多商品证据融合。",
            "copywriting": "营销文案类问题需要事实约束生成。",
            "logistics": "物流类问题需要提示实时履约信息边界。",
            "order": "订单类问题需要调用订单系统确认状态。",
            "refund": "退款类问题需要调用退款系统并留痕。",
            "address": "地址修改类问题需要调用用户/订单系统并二次确认。",
        }
        return reasons.get(intent_name, "普通商品问答走知识检索 Agent。")
