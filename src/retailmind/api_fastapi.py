from __future__ import annotations

import json
import time
from typing import Any, Iterator
from uuid import uuid4

from .config import get_settings
from .engine import RetailMindEngine
from .enterprise import AuthError, EnterpriseContext, RateLimitError

try:
    from fastapi import FastAPI, HTTPException, Request
    from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
    from fastapi.staticfiles import StaticFiles
    from .api_models import (
        AnalyzeRequest,
        ChatRequest,
        ChatResponse,
        HealthResponse,
        KnowledgeImportRequest,
        PublicImportRequest,
        PublicSearchRequest,
        RecommendRequest,
    )
except ImportError as exc:  # pragma: no cover - only hit when optional deps are absent.
    raise RuntimeError(
        "FastAPI support requires optional dependencies. "
        "Install them with: pip install -r requirements-ai.txt"
    ) from exc


ENGINE = RetailMindEngine()
SETTINGS = get_settings()
app = FastAPI(title="RetailMind API", version="0.2.0")


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    request_id = request.headers.get("x-request-id") or uuid4().hex[:16]
    request.state.request_id = request_id
    try:
        response = await call_next(request)
    except Exception as exc:  # noqa: BLE001
        action = _action_for_request(request)
        ENGINE.record_enterprise_event(
            action,
            "error",
            metadata={"path": request.url.path, "method": request.method, "error": str(exc)},
            request_id=request_id,
        )
        response = JSONResponse(
            status_code=500,
            content=_error_payload("internal_error", str(exc), request_id, action, 500),
        )
    response.headers["X-Request-Id"] = request_id
    return response


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    request_id = getattr(request.state, "request_id", "") or uuid4().hex[:16]
    action = _action_for_request(request)
    detail = exc.detail if isinstance(exc.detail, str) else json.dumps(exc.detail, ensure_ascii=False)
    return JSONResponse(
        status_code=exc.status_code,
        content=_error_payload("http_error", detail, request_id, action, exc.status_code),
        headers={"X-Request-Id": request_id},
    )


@app.get("/", include_in_schema=False)
def customer_frontend() -> FileResponse:
    return FileResponse(SETTINGS.app_dir / "customer.html")


@app.get("/customer.html", include_in_schema=False)
def customer_html() -> FileResponse:
    return FileResponse(SETTINGS.app_dir / "customer.html", media_type="text/html; charset=utf-8")


@app.get("/customer.js", include_in_schema=False)
def customer_script(request: Request):
    if _is_document_navigation(request):
        return RedirectResponse(url="/", status_code=307)
    return FileResponse(
        SETTINGS.app_dir / "customer.js",
        media_type="application/javascript; charset=utf-8",
    )


@app.get("/customer.css", include_in_schema=False)
def customer_styles(request: Request):
    if _is_document_navigation(request):
        return RedirectResponse(url="/", status_code=307)
    return FileResponse(SETTINGS.app_dir / "customer.css", media_type="text/css; charset=utf-8")


@app.get("/admin", include_in_schema=False)
@app.get("/admin/", include_in_schema=False)
@app.get("/admin.html", include_in_schema=False)
def admin_html() -> FileResponse:
    return FileResponse(SETTINGS.app_dir / "admin.html", media_type="text/html; charset=utf-8")


@app.get("/admin.js", include_in_schema=False)
def admin_script() -> FileResponse:
    return FileResponse(
        SETTINGS.app_dir / "admin.js",
        media_type="application/javascript; charset=utf-8",
    )


@app.get("/admin.css", include_in_schema=False)
def admin_styles() -> FileResponse:
    return FileResponse(SETTINGS.app_dir / "admin.css", media_type="text/css; charset=utf-8")


@app.get("/api/dashboard")
def dashboard(request: Request) -> dict[str, Any]:
    _enterprise_context(request, action="dashboard")
    return ENGINE.dashboard()


@app.get("/api/products")
def products(request: Request) -> list[dict[str, Any]]:
    _enterprise_context(request, action="products")
    return ENGINE.list_products()


@app.get("/api/health", response_model=HealthResponse)
def health(request: Request) -> dict[str, Any]:
    _enterprise_context(request, action="health")
    return ENGINE.health()


@app.get("/api/knowledge")
def knowledge(request: Request) -> dict[str, Any]:
    _enterprise_context(request, action="knowledge")
    return ENGINE.knowledge_base()


@app.get("/api/admin/config")
def admin_config(request: Request) -> dict[str, Any]:
    context = _enterprise_context(request, admin=True, action="admin.config")
    ENGINE.record_enterprise_event("admin.config", "ok", context)
    return ENGINE.enterprise_config()


@app.get("/api/admin/usage")
def admin_usage(request: Request) -> dict[str, Any]:
    context = _enterprise_context(request, admin=True, action="admin.usage")
    ENGINE.record_enterprise_event("admin.usage", "ok", context)
    return ENGINE.enterprise_usage()


@app.get("/api/admin/audit")
def admin_audit(
    request: Request,
    limit: int = 50,
    tenant_id: str | None = None,
    user_id: str | None = None,
    action: str | None = None,
    status: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    context = _enterprise_context(request, admin=True, action="admin.audit")
    ENGINE.record_enterprise_event("admin.audit", "ok", context, {"limit": limit})
    return ENGINE.enterprise_audit_filtered(
        limit=limit,
        tenant_id=tenant_id,
        user_id=user_id,
        action=action,
        status=status,
        session_id=session_id,
    )


@app.get("/api/admin/rbac")
def admin_rbac(request: Request) -> dict[str, Any]:
    context = _enterprise_context(request, admin=True, action="admin.rbac")
    ENGINE.record_enterprise_event("admin.rbac", "ok", context)
    return ENGINE.enterprise_rbac()


@app.get("/api/ops/metrics")
def ops_metrics(request: Request) -> dict[str, Any]:
    context = _enterprise_context(request, action="ops.metrics")
    ENGINE.record_enterprise_event("ops.metrics", "ok", context)
    return ENGINE.ops_metrics()


@app.get("/api/ops/traces")
def ops_traces(
    request: Request,
    limit: int = 50,
    request_id: str | None = None,
    session_id: str | None = None,
    trace_id: str | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    context = _enterprise_context(request, action="ops.traces")
    ENGINE.record_enterprise_event("ops.traces", "ok", context, {"limit": limit})
    return ENGINE.ops_traces(
        limit=limit,
        request_id=request_id,
        session_id=session_id,
        trace_id=trace_id,
        status=status,
    )


@app.get("/api/public/sources")
@app.get("/api/mcp/sources")
def public_sources(request: Request) -> dict[str, Any]:
    _enterprise_context(request, action="public.sources")
    return ENGINE.public_sources()


@app.get("/api/tools")
def tools(request: Request) -> dict[str, Any]:
    _enterprise_context(request, action="tools")
    return ENGINE.tool_catalog()


@app.get("/api/tools/logs")
def tool_logs(request: Request, limit: int = 80, session_id: str | None = None) -> dict[str, Any]:
    _enterprise_context(request, action="tools.logs")
    return ENGINE.tool_logs(limit=limit, session_id=session_id)


@app.get("/api/business")
def business(request: Request) -> dict[str, Any]:
    _enterprise_context(request, action="business")
    return ENGINE.business_systems()


@app.get("/api/tickets")
def tickets(request: Request) -> dict[str, Any]:
    _enterprise_context(request, action="tickets")
    return ENGINE.tickets()


@app.get("/api/session/trace")
def session_trace(request: Request, session_id: str) -> dict[str, Any]:
    _enterprise_context(request, action="session.trace")
    if not session_id.strip():
        raise HTTPException(status_code=400, detail="session_id is required")
    return ENGINE.session_trace(session_id.strip())


@app.post("/api/public/search")
def public_search(payload: PublicSearchRequest, request: Request) -> dict[str, Any]:
    _enterprise_context(request, action="public.search")
    try:
        return ENGINE.search_public_products(
            query=payload.query.strip(),
            source_id=payload.source_id,
            limit=payload.limit,
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/public/import")
@app.post("/api/mcp/import")
def public_import(payload: PublicImportRequest, request: Request) -> dict[str, Any]:
    started = time.perf_counter()
    context = _enterprise_context(request, admin=True, action="public.import")
    try:
        result = ENGINE.start_public_import_job(
            query=payload.query.strip(),
            source_id=payload.source_id,
            limit=payload.limit,
        )
        ENGINE.record_enterprise_event(
            "public.import",
            "ok",
            context,
            {
                "source_id": payload.source_id,
                "query": payload.query.strip(),
                "job_id": result["job_id"],
            },
            latency_ms=(time.perf_counter() - started) * 1000,
        )
        return result
    except Exception as exc:  # noqa: BLE001
        ENGINE.record_enterprise_event(
            "public.import",
            "error",
            context,
            {"source_id": payload.source_id, "query": payload.query.strip(), "error": str(exc)},
            latency_ms=(time.perf_counter() - started) * 1000,
        )
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/insights")
def insights(request: Request, product_id: str) -> dict[str, Any]:
    _enterprise_context(request, action="insights")
    return ENGINE.product_insights(product_id)


@app.get("/api/graph")
def graph(request: Request, product_id: str | None = None) -> dict[str, Any]:
    _enterprise_context(request, action="graph")
    return ENGINE.graph(product_id)


@app.get("/api/session")
def session(request: Request, session_id: str) -> dict[str, Any]:
    _enterprise_context(request, action="session")
    return ENGINE.session(session_id)


@app.get("/api/eval")
def eval_report(request: Request) -> dict[str, Any]:
    _enterprise_context(request, action="eval")
    return ENGINE.rag_report()


@app.post("/api/chat", response_model=ChatResponse)
def chat(payload: ChatRequest, request: Request) -> dict[str, Any]:
    started = time.perf_counter()
    context = _enterprise_context(request, action="chat")
    if not payload.message.strip():
        raise HTTPException(status_code=400, detail="message is required")
    result = ENGINE.ask(
        payload.message.strip(),
        product_id=payload.product_id,
        session_id=payload.session_id,
        order_id=payload.order_id,
    )
    ENGINE.record_enterprise_event(
        "chat",
        "ok",
        context,
        {
            "intent": result["intent"]["intent"],
            "agent": result["agent"]["name"],
            "source_count": len(result["sources"]),
            "session_id": result["session_id"],
            "trace_id": result.get("supervisor", {}).get("trace", {}).get("trace_id"),
        },
        latency_ms=(time.perf_counter() - started) * 1000,
    )
    return result


@app.post("/api/chat/stream")
def chat_stream(payload: ChatRequest, request: Request) -> StreamingResponse:
    started = time.perf_counter()
    context = _enterprise_context(request, action="chat.stream")
    if not payload.message.strip():
        raise HTTPException(status_code=400, detail="message is required")
    result = ENGINE.ask(
        payload.message.strip(),
        product_id=payload.product_id,
        session_id=payload.session_id,
        order_id=payload.order_id,
    )
    ENGINE.record_enterprise_event(
        "chat.stream",
        "ok",
        context,
        {
            "intent": result["intent"]["intent"],
            "agent": result["agent"]["name"],
            "source_count": len(result["sources"]),
            "session_id": result["session_id"],
            "trace_id": result.get("supervisor", {}).get("trace", {}).get("trace_id"),
        },
        latency_ms=(time.perf_counter() - started) * 1000,
    )
    return StreamingResponse(_stream_result(result), media_type="text/event-stream")


@app.post("/api/ingest/rebuild")
def ingest_rebuild(request: Request) -> dict[str, Any]:
    started = time.perf_counter()
    context = _enterprise_context(request, admin=True, action="ingest.rebuild")
    result = ENGINE.start_rebuild_job()
    ENGINE.record_enterprise_event(
        "ingest.rebuild",
        "ok",
        context,
        {"job_id": result["job_id"]},
        latency_ms=(time.perf_counter() - started) * 1000,
    )
    return result


@app.post("/api/knowledge/import")
def knowledge_import(payload: KnowledgeImportRequest, request: Request) -> dict[str, Any]:
    started = time.perf_counter()
    context = _enterprise_context(request, admin=True, action="knowledge.import")
    try:
        result = ENGINE.start_knowledge_import_job(
            title=payload.title,
            content=payload.content,
            source=payload.source,
            content_type=payload.content_type,
            product_id=payload.product_id,
        )
        ENGINE.record_enterprise_event(
            "knowledge.import",
            "ok",
            context,
            {
                "title": result["title"],
                "job_id": result["job_id"],
            },
            latency_ms=(time.perf_counter() - started) * 1000,
        )
        return result
    except ValueError as exc:
        ENGINE.record_enterprise_event(
            "knowledge.import",
            "error",
            context,
            {"title": payload.title, "error": str(exc)},
            latency_ms=(time.perf_counter() - started) * 1000,
        )
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/analyze")
def analyze(payload: AnalyzeRequest, request: Request) -> dict[str, Any]:
    _enterprise_context(request, action="analyze")
    if not payload.text.strip():
        raise HTTPException(status_code=400, detail="text is required")
    return ENGINE.analyze(payload.text.strip(), payload.rating)


@app.post("/api/recommend")
def recommend(payload: RecommendRequest, request: Request) -> dict[str, Any]:
    _enterprise_context(request, action="recommend")
    if not payload.query.strip():
        raise HTTPException(status_code=400, detail="query is required")
    return ENGINE.recommend(payload.query.strip())


@app.get("/api/jobs")
def jobs(request: Request, limit: int = 80) -> dict[str, Any]:
    context = _enterprise_context(request, action="jobs.read")
    ENGINE.record_enterprise_event("jobs.read", "ok", context, {"limit": limit})
    return ENGINE.list_jobs(limit=limit)


@app.get("/api/jobs/{job_id}")
def job_detail(job_id: str, request: Request) -> dict[str, Any]:
    context = _enterprise_context(request, action="jobs.read")
    job = ENGINE.get_job(job_id)
    ENGINE.record_enterprise_event(
        "jobs.read",
        "ok" if job else "not_found",
        context,
        {"job_id": job_id},
    )
    if not job:
        raise HTTPException(status_code=404, detail="job not found")
    return job


def _stream_result(result: dict[str, Any]) -> Iterator[str]:
    meta = {
        key: result[key]
        for key in ("session_id", "intent", "agent", "sources", "metrics", "llm", "supervisor")
        if key in result
    }
    yield _sse_event("meta", meta)
    for step in result.get("agent", {}).get("steps", []):
        yield _sse_event("step", step)
        time.sleep(0.04)
    yield _sse_event("sources", result.get("sources", []))
    answer = result["answer"]
    for index in range(0, len(answer), 18):
        yield _sse_event("token", {"text": answer[index : index + 18]})
        time.sleep(0.01)
    yield _sse_event("metrics", result.get("metrics", {}))
    yield _sse_event("done", result)


def _enterprise_context(
    request: Request, admin: bool = False, action: str | None = None
) -> EnterpriseContext:
    request_id = getattr(request.state, "request_id", "")
    try:
        context = ENGINE.authorize_enterprise(
            dict(request.headers),
            admin=admin,
            action=action,
            request_id=request_id,
        )
        if action:
            ENGINE.enforce_rate_limit(context, action)
        return context
    except AuthError as exc:
        ENGINE.record_enterprise_event(
            action or "auth",
            "error",
            metadata={"error": exc.message, "path": request.url.path},
            request_id=request_id,
        )
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    except RateLimitError as exc:
        ENGINE.record_enterprise_event(
            action or "rate_limit",
            "error",
            context,
            {"error": exc.message, "path": request.url.path},
            request_id=request_id,
        )
        raise HTTPException(status_code=429, detail=exc.message) from exc


def _sse_event(event: str, payload: object) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _is_document_navigation(request: Request) -> bool:
    fetch_dest = request.headers.get("sec-fetch-dest", "")
    accept = request.headers.get("accept", "")
    return fetch_dest == "document" or "text/html" in accept


def _request_id(request: Request) -> str:
    return getattr(request.state, "request_id", "")


def _action_for_request(request: Request) -> str:
    path = request.url.path
    if path.startswith("/api/ops/metrics"):
        return "ops.metrics"
    if path.startswith("/api/ops/traces"):
        return "ops.traces"
    if path.startswith("/api/admin/rbac"):
        return "admin.rbac"
    if path.startswith("/api/admin/audit"):
        return "admin.audit"
    if path.startswith("/api/jobs"):
        return "jobs.read"
    return f"{request.method.lower()} {path}"


def _error_payload(
    error: str,
    detail: str,
    request_id: str,
    action: str,
    status_code: int,
) -> dict[str, Any]:
    return {
        "error": error,
        "detail": detail,
        "request_id": request_id,
        "action": action,
        "status_code": status_code,
    }


app.mount("/", StaticFiles(directory=SETTINGS.app_dir, html=True), name="app")
