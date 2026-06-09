from __future__ import annotations

from dataclasses import asdict
from time import perf_counter
from typing import Any, TypedDict

from .evaluation import evaluate_rag
from .nlp import classify_intent
from .tracing import TraceSession


class RetailMindGraphState(TypedDict, total=False):
    message: str
    product_id: str | None
    session_id: str | None
    order_id: str | None
    persist: bool
    history: list[dict[str, Any]]
    trace: TraceSession
    intent: dict[str, Any]
    route: Any
    agent: dict[str, Any]
    effective_product_id: str | None
    supervisor_state: Any
    sources: list[dict[str, Any]]
    answer: str
    metrics: dict[str, Any]
    business_calls: list[Any]
    task_plan: list[dict[str, Any]]
    task_results: list[dict[str, Any]]
    graph_node_path: list[str]
    result: dict[str, Any]


def build_langgraph_app(runtime: Any) -> Any:
    """Build the primary RetailMind LangGraph workflow.

    The graph owns orchestration. The runtime object owns data, retrieval, LLM,
    tools, compliance, conversation storage, and response assembly.
    """

    try:
        from langgraph.graph import END, StateGraph
    except ImportError as exc:  # pragma: no cover - optional dependency fallback.
        raise RuntimeError(
            "LangGraph support requires optional dependencies. "
            "Install them with: pip install -r requirements-ai.txt"
        ) from exc

    def mark(state: RetailMindGraphState, node: str) -> RetailMindGraphState:
        path = list(state.get("graph_node_path", []))
        path.append(node)
        return {**state, "graph_node_path": path}

    def prepare_session(state: RetailMindGraphState) -> RetailMindGraphState:
        next_state = mark(state, "prepare_session")
        session_id = runtime.conversations.ensure_session(next_state.get("session_id"))
        return {
            **next_state,
            "session_id": session_id,
            "history": runtime.conversations.history(session_id),
            "trace": TraceSession(session_id=session_id),
            "persist": bool(next_state.get("persist", True)),
        }

    def classify(state: RetailMindGraphState) -> RetailMindGraphState:
        next_state = mark(state, "classify_intent")
        return {**next_state, "intent": classify_intent(next_state["message"])}

    def route_agent(state: RetailMindGraphState) -> RetailMindGraphState:
        next_state = mark(state, "route_agent")
        started = perf_counter()
        intent = next_state["intent"]
        route = runtime.agent_router.route(intent)
        effective_product_id = runtime._effective_product_scope(
            next_state["message"],
            intent,
            next_state.get("product_id"),
        )
        supervisor_state = runtime.supervisor.create_state(
            session_id=str(next_state["session_id"]),
            user_id="anonymous",
            message=next_state["message"],
            intent=intent,
            route=asdict(route),
            product_id=next_state.get("product_id"),
        )
        next_state["trace"].record(
            "langgraph.route_agent",
            started,
            intent=intent["intent"],
            agent=route.name,
            scoped_product=effective_product_id or "",
        )
        return {
            **next_state,
            "route": route,
            "agent": asdict(route),
            "effective_product_id": effective_product_id,
            "supervisor_state": supervisor_state,
        }

    def choose_next_node(state: RetailMindGraphState) -> str:
        intent_name = state.get("intent", {}).get("intent", "qa")
        if runtime._should_use_multi_task(state.get("intent", {})):
            return "multi_task_supervisor"
        if intent_name == "system":
            return "system_agent"
        if intent_name == "market_trend":
            return "trend_agent"
        if intent_name in {"order", "logistics", "refund", "address", "after_sale"}:
            return "support_agent"
        if intent_name == "review_insight":
            return "review_insight_agent"
        if intent_name == "copywriting":
            return "copywriting_agent"
        return "rag_agent"

    def system_agent(state: RetailMindGraphState) -> RetailMindGraphState:
        next_state = mark(state, "system_agent")
        started = perf_counter()
        answer = runtime._system_answer()
        next_state["trace"].record("langgraph.system_agent", started, model=runtime.llm.model)
        return {**next_state, "sources": [], "business_calls": [], "answer": answer}

    def trend_agent(state: RetailMindGraphState) -> RetailMindGraphState:
        next_state = mark(state, "trend_agent")
        started = perf_counter()
        context = runtime.retrieve(
            next_state["message"],
            top_k=6,
            product_id=next_state.get("effective_product_id"),
        )
        next_state["trace"].record("langgraph.trend.retrieve", started, source_count=len(context))
        started = perf_counter()
        answer = runtime._market_trend_answer(context)
        next_state["trace"].record("langgraph.trend.generate", started)
        return {**next_state, "sources": context, "business_calls": [], "answer": answer}

    def multi_task_supervisor(state: RetailMindGraphState) -> RetailMindGraphState:
        next_state = mark(state, "multi_task_supervisor")
        started = perf_counter()
        multi_result = runtime._execute_multi_intent_plan(
            message=next_state["message"],
            intent=next_state["intent"],
            product_id=next_state.get("product_id"),
            effective_product_id=next_state.get("effective_product_id"),
            order_id=next_state.get("order_id"),
            session_id=str(next_state["session_id"]),
            history=next_state.get("history", []),
            trace=next_state["trace"],
        )
        next_state["trace"].record(
            "langgraph.multi_task_supervisor",
            started,
            task_count=len(multi_result["task_plan"]),
            needs_clarification=bool(next_state["intent"].get("needs_clarification")),
        )
        return {
            **next_state,
            "answer": multi_result["answer"],
            "sources": multi_result["context"],
            "business_calls": multi_result["business_calls"],
            "task_plan": multi_result["task_plan"],
            "task_results": multi_result["task_results"],
        }

    def run_task_agent(node_name: str):
        def _node(state: RetailMindGraphState) -> RetailMindGraphState:
            next_state = mark(state, node_name)
            started = perf_counter()
            answer, context, business_calls, generator = runtime._execute_task(
                message=next_state["message"],
                task_intent=next_state["intent"],
                product_id=next_state.get("product_id"),
                effective_product_id=next_state.get("effective_product_id"),
                order_id=next_state.get("order_id"),
                session_id=str(next_state["session_id"]),
                history=next_state.get("history", []),
                trace=next_state["trace"],
            )
            next_state["trace"].record(
                f"langgraph.{node_name}.execute",
                started,
                source_count=len(context),
                tool_call_count=len(business_calls),
                generator=generator,
            )
            return {
                **next_state,
                "answer": answer,
                "sources": context,
                "business_calls": business_calls,
            }

        return _node

    def post_process(state: RetailMindGraphState) -> RetailMindGraphState:
        next_state = mark(state, "post_process")
        context = next_state.get("sources", [])
        metrics = evaluate_rag(next_state["message"], next_state.get("answer", ""), context)
        result = runtime._chat_result(
            session_id=str(next_state["session_id"]),
            message=next_state["message"],
            answer=next_state.get("answer", ""),
            intent=next_state["intent"],
            route=next_state["route"],
            context=context,
            metrics=metrics,
            product_id=next_state.get("product_id"),
            order_id=next_state.get("order_id"),
            persist=bool(next_state.get("persist", True)),
            supervisor_state=next_state["supervisor_state"],
            trace=next_state["trace"],
            precomputed_business_calls=next_state.get("business_calls", []),
            task_plan=next_state.get("task_plan"),
            task_results=next_state.get("task_results"),
            graph_node_path=next_state.get("graph_node_path", []),
        )
        return {**next_state, "metrics": metrics, "result": result}

    graph = StateGraph(RetailMindGraphState)
    graph.add_node("prepare_session", prepare_session)
    graph.add_node("classify_intent", classify)
    graph.add_node("route_agent", route_agent)
    graph.add_node("system_agent", system_agent)
    graph.add_node("trend_agent", trend_agent)
    graph.add_node("multi_task_supervisor", multi_task_supervisor)
    graph.add_node("rag_agent", run_task_agent("rag_agent"))
    graph.add_node("support_agent", run_task_agent("support_agent"))
    graph.add_node("review_insight_agent", run_task_agent("review_insight_agent"))
    graph.add_node("copywriting_agent", run_task_agent("copywriting_agent"))
    graph.add_node("post_process", post_process)

    graph.set_entry_point("prepare_session")
    graph.add_edge("prepare_session", "classify_intent")
    graph.add_edge("classify_intent", "route_agent")
    graph.add_conditional_edges(
        "route_agent",
        choose_next_node,
        {
            "system_agent": "system_agent",
            "trend_agent": "trend_agent",
            "multi_task_supervisor": "multi_task_supervisor",
            "rag_agent": "rag_agent",
            "support_agent": "support_agent",
            "review_insight_agent": "review_insight_agent",
            "copywriting_agent": "copywriting_agent",
        },
    )
    for node_name in (
        "system_agent",
        "trend_agent",
        "multi_task_supervisor",
        "rag_agent",
        "support_agent",
        "review_insight_agent",
        "copywriting_agent",
    ):
        graph.add_edge(node_name, "post_process")
    graph.add_edge("post_process", END)
    return graph.compile()
