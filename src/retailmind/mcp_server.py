from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from .engine import RetailMindEngine

try:
    from mcp.server.fastmcp import FastMCP
except ImportError as exc:  # pragma: no cover - optional runtime path.
    raise RuntimeError(
        "RetailMind MCP server requires the optional MCP SDK. "
        "Install it with: pip install -r requirements-ai.txt"
    ) from exc


mcp = FastMCP("retailmind-backend-mcp")
_engine: RetailMindEngine | None = None

MCP_SERVER_NAME = "retailmind-backend-mcp"
MCP_SERVER_VERSION = "0.4.0"

MCP_TOOL_MANIFEST: list[dict[str, Any]] = [
    {
        "category": "observability",
        "tools": [
            "get_runtime_status",
            "get_governance_snapshot",
            "get_ops_metrics",
            "query_ops_traces",
            "query_enterprise_audit",
            "build_agentops_report",
        ],
        "purpose": "Expose health, RBAC, audit, traces, latency, failures, and AgentOps diagnostics.",
        "risk": "read",
    },
    {
        "category": "knowledge_governance",
        "tools": [
            "get_knowledge_summary",
            "search_retailmind_knowledge",
            "run_rag_eval_case",
            "submit_runtime_knowledge_import",
            "submit_public_product_import",
            "submit_index_rebuild_job",
            "list_async_jobs",
            "get_async_job",
        ],
        "purpose": "Inspect retrieval evidence, evaluate RAG quality, and manage async knowledge jobs.",
        "risk": "read_write",
    },
    {
        "category": "business_tools",
        "tools": [
            "query_order_tool",
            "query_logistics_tool",
            "apply_refund_tool",
            "update_address_tool",
            "create_service_ticket_tool",
            "query_crm_profile_tool",
        ],
        "purpose": "Let external Agents call mock enterprise order, logistics, refund, address, CRM, and ticket tools.",
        "risk": "business_write",
    },
    {
        "category": "ai_application",
        "tools": [
            "ask_retailmind",
            "recommend_retailmind_products",
            "analyze_customer_feedback",
            "get_product_graph",
            "get_product_insights",
        ],
        "purpose": "Expose RetailMind chat, recommendation, review insight, and graph capabilities.",
        "risk": "read",
    },
]


def engine() -> RetailMindEngine:
    global _engine
    if _engine is None:
        _engine = RetailMindEngine()
    return _engine


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clean_optional(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


def _bounded_int(value: int, default: int, minimum: int, maximum: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = default
    return max(minimum, min(parsed, maximum))


def _require_text(value: str, field: str) -> str:
    value = str(value or "").strip()
    if not value:
        raise ValueError(f"{field} is required")
    return value


def _envelope(
    tool: str,
    result: Any,
    category: str,
    risk: str = "read",
    session_id: str | None = None,
    trace_id: str | None = None,
) -> dict[str, Any]:
    return {
        "ok": True,
        "tool": tool,
        "category": category,
        "risk": risk,
        "server": {"name": MCP_SERVER_NAME, "version": MCP_SERVER_VERSION},
        "timestamp": _now(),
        "session_id": session_id or "",
        "trace_id": trace_id or "",
        "result": result,
    }


def _record_business_tool(
    name: str,
    call: Any,
    session_id: str | None = None,
    intent: str = "mcp_business_tool",
    agent: str = "external_mcp_agent",
    trace_id: str | None = None,
) -> dict[str, Any]:
    trace_id = trace_id or f"mcp-{uuid4().hex[:12]}"
    session_id = session_id or "mcp-external"
    payload = engine().tools.serialize(call)
    log_entry = engine().tools.record_tool_call(
        payload,
        session_id=session_id,
        intent=intent,
        agent=agent,
        trace_id=trace_id,
    )
    return _envelope(
        name,
        {"call": payload, "log_entry": log_entry},
        category="business_tools",
        risk="business_write",
        session_id=session_id,
        trace_id=trace_id,
    )


def _trim_knowledge(limit: int = 20) -> dict[str, Any]:
    knowledge = engine().knowledge_base()
    documents = knowledge.get("documents", [])
    limit = _bounded_int(limit, default=20, minimum=1, maximum=100)
    return {
        "products": knowledge.get("products", []),
        "review_count": knowledge.get("review_count", 0),
        "document_count": len(documents),
        "runtime_document_count": knowledge.get("runtime_document_count", 0),
        "current_knowledge_version": knowledge.get("current_knowledge_version", "base"),
        "knowledge_versions": knowledge.get("knowledge_versions", [])[:20],
        "documents": documents[:limit],
        "vector_store": knowledge.get("vector_store", {}),
        "runtime_data": knowledge.get("runtime_data", {}),
    }


@mcp.tool()
def get_mcp_capability_manifest(category: str | None = None) -> dict[str, Any]:
    """Discover RetailMind MCP tool categories, risk levels, and intended external-Agent workflows."""

    selected = MCP_TOOL_MANIFEST
    category = _clean_optional(category)
    if category:
        selected = [item for item in MCP_TOOL_MANIFEST if item["category"] == category]
    return _envelope(
        "get_mcp_capability_manifest",
        {
            "categories": selected,
            "integration_boundary": {
                "function_calling": "Internal Supervisor Agents call low-latency business tools.",
                "mcp": "External Agents call standardized RetailMind backend, governance, knowledge, and business tools.",
            },
            "recommended_workflows": [
                "AgentOps: get_ops_metrics -> query_ops_traces -> get_tool_execution_logs -> get_session_trace",
                "KnowledgeOps: run_rag_eval_case -> search_retailmind_knowledge -> submit_runtime_knowledge_import -> submit_index_rebuild_job",
                "BusinessOps: query_order_tool -> query_logistics_tool -> create_service_ticket_tool",
            ],
        },
        category="observability",
    )


@mcp.tool()
def list_public_sources() -> dict[str, Any]:
    """List public data sources supported by RetailMind."""

    return engine().public_sources()


@mcp.tool()
def get_runtime_status() -> dict[str, Any]:
    """View backend health, model configuration, vector store status, and enterprise mode."""

    return engine().health()


@mcp.tool()
def get_governance_snapshot(limit: int = 30) -> dict[str, Any]:
    """View enterprise governance snapshot: RBAC, runtime metrics, audit, traces, and jobs."""

    limit = _bounded_int(limit, default=30, minimum=1, maximum=100)
    result = {
        "rbac": engine().enterprise_rbac(),
        "metrics": engine().ops_metrics(),
        "audit": engine().enterprise_audit_filtered(limit=limit),
        "traces": engine().ops_traces(limit=limit),
        "jobs": engine().list_jobs(limit=limit),
    }
    return _envelope("get_governance_snapshot", result, category="observability")


@mcp.tool()
def get_rbac_policy() -> dict[str, Any]:
    """View RetailMind role-permission and action-permission mappings."""

    return _envelope("get_rbac_policy", engine().enterprise_rbac(), category="observability")


@mcp.tool()
def get_ops_metrics() -> dict[str, Any]:
    """View request volume, error rate, latency, AI workload, tool stats, and component status."""

    return _envelope("get_ops_metrics", engine().ops_metrics(), category="observability")


@mcp.tool()
def query_ops_traces(
    limit: int = 50,
    request_id: str | None = None,
    session_id: str | None = None,
    trace_id: str | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    """Query request-level traces by request_id, session_id, trace_id, or status."""

    result = engine().ops_traces(
        limit=_bounded_int(limit, default=50, minimum=1, maximum=200),
        request_id=_clean_optional(request_id),
        session_id=_clean_optional(session_id),
        trace_id=_clean_optional(trace_id),
        status=_clean_optional(status),
    )
    return _envelope("query_ops_traces", result, category="observability", session_id=session_id, trace_id=trace_id)


@mcp.tool()
def query_enterprise_audit(
    limit: int = 50,
    tenant_id: str | None = None,
    user_id: str | None = None,
    action: str | None = None,
    status: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Query persisted audit events with governance filters."""

    result = engine().enterprise_audit_filtered(
        limit=_bounded_int(limit, default=50, minimum=1, maximum=200),
        tenant_id=_clean_optional(tenant_id),
        user_id=_clean_optional(user_id),
        action=_clean_optional(action),
        status=_clean_optional(status),
        session_id=_clean_optional(session_id),
    )
    return _envelope("query_enterprise_audit", result, category="observability", session_id=session_id)


@mcp.tool()
def get_dashboard_summary() -> dict[str, Any]:
    """View product, review, retrieval, model, and enterprise runtime summary."""

    return engine().dashboard()


@mcp.tool()
def list_retailmind_products() -> list[dict[str, Any]]:
    """List products currently loaded in the RetailMind knowledge base."""

    return engine().list_products()


@mcp.tool()
def get_knowledge_summary(limit: int = 20) -> dict[str, Any]:
    """View knowledge documents and vector store status without opening an admin frontend."""

    return _trim_knowledge(limit=limit)


@mcp.tool()
def search_retailmind_knowledge(
    query: str,
    top_k: int = 6,
    product_id: str | None = None,
    source: str | None = None,
) -> dict[str, Any]:
    """Run RetailMind hybrid retrieval and return evidence for external Agent inspection."""

    query = _require_text(query, "query")
    top_k = _bounded_int(top_k, default=6, minimum=1, maximum=20)
    hits = engine().retrieve(query, top_k=max(top_k, 10), product_id=_clean_optional(product_id))
    source = _clean_optional(source)
    if source:
        hits = [hit for hit in hits if str(hit.get("source") or "").lower() == source.lower()]
    result = {
        "query": query,
        "product_id": product_id or "",
        "source_filter": source or "",
        "top_k": top_k,
        "hits": hits[:top_k],
        "retrieval_policy": "BM25 keyword recall + Qdrant/BGE-M3 vector recall + BGE-Reranker top-N evidence selection",
    }
    return _envelope("search_retailmind_knowledge", result, category="knowledge_governance")


@mcp.tool()
def get_rag_eval_report() -> dict[str, Any]:
    """View the built-in RAG evaluation report and failed cases."""

    return engine().rag_report()


@mcp.tool()
def run_rag_eval_case(
    query: str,
    product_id: str | None = None,
    expected_product_id: str | None = None,
    required_keywords: str = "",
) -> dict[str, Any]:
    """Run a single RAG evaluation case and return answer, sources, and quality metrics."""

    query = _require_text(query, "query")
    keywords = [item.strip() for item in required_keywords.split(",") if item.strip()]
    case = {
        "id": f"mcp-eval-{uuid4().hex[:8]}",
        "query": query,
        "product_id": _clean_optional(product_id),
        "expected_product_id": _clean_optional(expected_product_id),
        "required_keywords": keywords,
    }
    return _envelope("run_rag_eval_case", engine().rag_report(cases=[case]), category="knowledge_governance")


@mcp.tool()
def get_enterprise_audit(limit: int = 50) -> dict[str, Any]:
    """View recent backend audit events for enterprise observability."""

    return engine().enterprise_audit(limit=limit)


@mcp.tool()
def get_tool_catalog() -> dict[str, Any]:
    """View MCP-style tool registry and current service tickets."""

    return engine().tool_catalog()


@mcp.tool()
def get_tool_execution_logs(limit: int = 80, session_id: str | None = None) -> dict[str, Any]:
    """View recent Agent tool execution logs, optionally scoped to a session."""

    return engine().tool_logs(limit=limit, session_id=session_id)


@mcp.tool()
def get_session_trace(session_id: str) -> dict[str, Any]:
    """View messages, routing metadata, tool calls, and audit-safe ReAct steps for a session."""

    return engine().session_trace(session_id=session_id)


@mcp.tool()
def build_agentops_report(
    session_id: str | None = None,
    request_id: str | None = None,
    trace_id: str | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    """Build a consolidated AgentOps report for troubleshooting a bad answer or failed tool call."""

    limit = _bounded_int(limit, default=50, minimum=1, maximum=120)
    session_id = _clean_optional(session_id)
    request_id = _clean_optional(request_id)
    trace_id = _clean_optional(trace_id)
    result = {
        "metrics": engine().ops_metrics(),
        "traces": engine().ops_traces(
            limit=limit,
            request_id=request_id,
            session_id=session_id,
            trace_id=trace_id,
        ),
        "audit": engine().enterprise_audit_filtered(limit=limit, session_id=session_id),
        "tool_logs": engine().tool_logs(limit=limit, session_id=session_id),
        "session_trace": engine().session_trace(session_id) if session_id else {},
    }
    return _envelope(
        "build_agentops_report",
        result,
        category="observability",
        session_id=session_id,
        trace_id=trace_id,
    )


@mcp.tool()
def list_service_tickets() -> dict[str, Any]:
    """List after-sale and complaint tickets created by the Agent."""

    return engine().tickets()


@mcp.tool()
def get_business_systems() -> dict[str, Any]:
    """View simulated order, logistics, CRM, refund, ticket, and user systems."""

    return engine().business_systems()


@mcp.tool()
def query_order_tool(order_id: str, session_id: str | None = None) -> dict[str, Any]:
    """Call the RetailMind order_query business tool and record the MCP tool execution."""

    call = engine().tools.order_query(_require_text(order_id, "order_id"))
    return _record_business_tool("query_order_tool", call, session_id=session_id)


@mcp.tool()
def query_logistics_tool(order_id: str, session_id: str | None = None) -> dict[str, Any]:
    """Call the RetailMind logistics_query business tool and record the MCP tool execution."""

    call = engine().tools.logistics_query(_require_text(order_id, "order_id"))
    return _record_business_tool("query_logistics_tool", call, session_id=session_id)


@mcp.tool()
def apply_refund_tool(
    order_id: str,
    reason: str,
    session_id: str | None = None,
    execute: bool = True,
) -> dict[str, Any]:
    """Apply for a mock refund through the RetailMind refund tool; set execute=false for dry-run."""

    order_id = _require_text(order_id, "order_id")
    reason = _require_text(reason, "reason")
    if not execute:
        return _envelope(
            "apply_refund_tool",
            {
                "status": "dry_run",
                "order_id": order_id,
                "reason": reason,
                "message": "Refund tool was not executed because execute=false.",
            },
            category="business_tools",
            risk="business_write",
            session_id=session_id,
        )
    call = engine().tools.refund_apply(order_id, reason)
    return _record_business_tool("apply_refund_tool", call, session_id=session_id)


@mcp.tool()
def update_address_tool(
    order_id: str,
    new_address: str | None = None,
    session_id: str | None = None,
    execute: bool = True,
) -> dict[str, Any]:
    """Update or preview an order address through the RetailMind address_update tool."""

    order_id = _require_text(order_id, "order_id")
    new_address = _clean_optional(new_address)
    if not execute:
        return _envelope(
            "update_address_tool",
            {
                "status": "dry_run",
                "order_id": order_id,
                "new_address": new_address or "",
                "message": "Address tool was not executed because execute=false.",
            },
            category="business_tools",
            risk="business_write",
            session_id=session_id,
        )
    call = engine().tools.address_update(order_id, new_address)
    return _record_business_tool("update_address_tool", call, session_id=session_id)


@mcp.tool()
def create_service_ticket_tool(
    query: str,
    reason: str = "external_mcp_handoff",
    session_id: str | None = None,
    product_id: str | None = None,
) -> dict[str, Any]:
    """Create a service or complaint ticket and record the tool execution."""

    call = engine().tools.ticket_create(
        query=_require_text(query, "query"),
        reason=reason.strip() or "external_mcp_handoff",
        session_id=session_id or "mcp-external",
        product_id=_clean_optional(product_id),
    )
    return _record_business_tool("create_service_ticket_tool", call, session_id=session_id)


@mcp.tool()
def query_crm_profile_tool(user_id: str = "U10086", session_id: str | None = None) -> dict[str, Any]:
    """Call the RetailMind CRM profile tool and record the MCP tool execution."""

    call = engine().tools.crm_profile(_require_text(user_id, "user_id"))
    return _record_business_tool("query_crm_profile_tool", call, session_id=session_id)


@mcp.tool()
def search_public_products(query: str, limit: int = 8, source_id: str = "open_food_facts") -> dict[str, Any]:
    """Search public product data from a supported source."""

    return engine().search_public_products(
        query=_require_text(query, "query"),
        source_id=source_id,
        limit=_bounded_int(limit, default=8, minimum=1, maximum=20),
    )


@mcp.tool()
def import_public_products(query: str, limit: int = 6, source_id: str = "open_food_facts") -> dict[str, Any]:
    """Import public products into the RetailMind runtime knowledge base and rebuild the index."""

    return engine().import_public_products(
        query=_require_text(query, "query"),
        source_id=source_id,
        limit=_bounded_int(limit, default=6, minimum=1, maximum=20),
    )


@mcp.tool()
def submit_public_product_import(query: str, limit: int = 6, source_id: str = "open_food_facts") -> dict[str, Any]:
    """Submit an async public product import job for external KnowledgeOps Agents."""

    result = engine().start_public_import_job(
        query=_require_text(query, "query"),
        source_id=source_id,
        limit=_bounded_int(limit, default=6, minimum=1, maximum=20),
    )
    return _envelope("submit_public_product_import", result, category="knowledge_governance", risk="write")


@mcp.tool()
def import_runtime_knowledge(
    title: str,
    content: str,
    source: str = "external",
    content_type: str = "text",
    product_id: str | None = None,
) -> dict[str, Any]:
    """Import txt/md/json/csv knowledge into the runtime knowledge base and rebuild the index."""

    return engine().import_knowledge(
        title=title,
        content=content,
        source=source,
        content_type=content_type,
        product_id=product_id,
    )


@mcp.tool()
def submit_runtime_knowledge_import(
    title: str,
    content: str,
    source: str = "external",
    content_type: str = "text",
    product_id: str | None = None,
) -> dict[str, Any]:
    """Submit an async txt/md/json/csv knowledge import job and return job metadata."""

    result = engine().start_knowledge_import_job(
        title=_require_text(title, "title"),
        content=_require_text(content, "content"),
        source=source,
        content_type=content_type,
        product_id=_clean_optional(product_id),
    )
    return _envelope("submit_runtime_knowledge_import", result, category="knowledge_governance", risk="write")


@mcp.tool()
def rebuild_retailmind_index() -> dict[str, Any]:
    """Rebuild the RetailMind keyword and vector indexes."""

    return engine().rebuild_index()


@mcp.tool()
def submit_index_rebuild_job() -> dict[str, Any]:
    """Submit an async index rebuild job and return job metadata."""

    return _envelope(
        "submit_index_rebuild_job",
        engine().start_rebuild_job(),
        category="knowledge_governance",
        risk="write",
    )


@mcp.tool()
def list_async_jobs(limit: int = 80) -> dict[str, Any]:
    """List async knowledge import, public import, and index rebuild jobs."""

    return _envelope(
        "list_async_jobs",
        engine().list_jobs(limit=_bounded_int(limit, default=80, minimum=1, maximum=300)),
        category="knowledge_governance",
    )


@mcp.tool()
def get_async_job(job_id: str) -> dict[str, Any]:
    """Get one async job by ID."""

    job = engine().get_job(_require_text(job_id, "job_id"))
    return _envelope(
        "get_async_job",
        job or {"status": "not_found", "job_id": job_id},
        category="knowledge_governance",
    )


@mcp.tool()
def ask_retailmind(
    message: str,
    product_id: str | None = None,
    session_id: str | None = None,
    order_id: str | None = None,
) -> dict[str, Any]:
    """Ask RetailMind a grounded product question."""

    return engine().ask(message=message, product_id=product_id, session_id=session_id, order_id=order_id)


@mcp.tool()
def recommend_retailmind_products(query: str) -> dict[str, Any]:
    """Get semantic product recommendations from RetailMind."""

    return _envelope(
        "recommend_retailmind_products",
        engine().recommend(_require_text(query, "query")),
        category="ai_application",
    )


@mcp.tool()
def analyze_customer_feedback(text: str, rating: int | None = None) -> dict[str, Any]:
    """Analyze sentiment and aspect-level opinions from one customer review."""

    return _envelope(
        "analyze_customer_feedback",
        engine().analyze(_require_text(text, "text"), rating=rating),
        category="ai_application",
    )


@mcp.tool()
def get_product_graph(product_id: str | None = None) -> dict[str, Any]:
    """Get product knowledge graph nodes and edges."""

    return _envelope(
        "get_product_graph",
        engine().graph(product_id=_clean_optional(product_id)),
        category="ai_application",
    )


@mcp.tool()
def get_product_insights(product_id: str) -> dict[str, Any]:
    """Get review insight summary for one product."""

    product_id = _require_text(product_id, "product_id")
    return _envelope(
        "get_product_insights",
        {"product_id": product_id, "insights": engine().product_insights(product_id)},
        category="ai_application",
    )


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
