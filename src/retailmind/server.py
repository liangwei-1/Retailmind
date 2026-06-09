from __future__ import annotations

import argparse
import json
import mimetypes
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

from .config import get_settings
from .engine import RetailMindEngine
from .enterprise import AuthError, EnterpriseContext, RateLimitError


ENGINE = RetailMindEngine()
SETTINGS = get_settings()


class RetailMindHandler(BaseHTTPRequestHandler):
    server_version = "RetailMind/0.1"

    def do_GET(self) -> None:
        self._start_request()
        parsed = urlparse(self.path)
        if parsed.path == "/api/products":
            if self._enterprise_context(action="products") is None:
                return
            self._json(ENGINE.list_products())
            return
        if parsed.path == "/api/dashboard":
            if self._enterprise_context(action="dashboard") is None:
                return
            self._json(ENGINE.dashboard())
            return
        if parsed.path == "/api/health":
            if self._enterprise_context(action="health") is None:
                return
            self._json(ENGINE.health())
            return
        if parsed.path == "/api/knowledge":
            if self._enterprise_context(action="knowledge") is None:
                return
            self._json(ENGINE.knowledge_base())
            return
        if parsed.path == "/api/admin/config":
            context = self._enterprise_context(admin=True, action="admin.config")
            if context is None:
                return
            ENGINE.record_enterprise_event("admin.config", "ok", context)
            self._json(ENGINE.enterprise_config())
            return
        if parsed.path == "/api/admin/usage":
            context = self._enterprise_context(admin=True, action="admin.usage")
            if context is None:
                return
            ENGINE.record_enterprise_event("admin.usage", "ok", context)
            self._json(ENGINE.enterprise_usage())
            return
        if parsed.path == "/api/admin/audit":
            query = parse_qs(parsed.query)
            limit = int(query.get("limit", ["50"])[0] or 50)
            context = self._enterprise_context(admin=True, action="admin.audit")
            if context is None:
                return
            ENGINE.record_enterprise_event("admin.audit", "ok", context, {"limit": limit})
            self._json(
                ENGINE.enterprise_audit_filtered(
                    limit=limit,
                    tenant_id=query.get("tenant_id", [None])[0],
                    user_id=query.get("user_id", [None])[0],
                    action=query.get("action", [None])[0],
                    status=query.get("status", [None])[0],
                    session_id=query.get("session_id", [None])[0],
                )
            )
            return
        if parsed.path == "/api/admin/rbac":
            context = self._enterprise_context(admin=True, action="admin.rbac")
            if context is None:
                return
            ENGINE.record_enterprise_event("admin.rbac", "ok", context)
            self._json(ENGINE.enterprise_rbac())
            return
        if parsed.path == "/api/ops/metrics":
            context = self._enterprise_context(action="ops.metrics")
            if context is None:
                return
            ENGINE.record_enterprise_event("ops.metrics", "ok", context)
            self._json(ENGINE.ops_metrics())
            return
        if parsed.path == "/api/ops/traces":
            query = parse_qs(parsed.query)
            context = self._enterprise_context(action="ops.traces")
            if context is None:
                return
            limit = int(query.get("limit", ["50"])[0] or 50)
            ENGINE.record_enterprise_event("ops.traces", "ok", context, {"limit": limit})
            self._json(
                ENGINE.ops_traces(
                    limit=limit,
                    request_id=query.get("request_id", [None])[0],
                    session_id=query.get("session_id", [None])[0],
                    trace_id=query.get("trace_id", [None])[0],
                    status=query.get("status", [None])[0],
                )
            )
            return
        if parsed.path == "/api/jobs":
            query = parse_qs(parsed.query)
            context = self._enterprise_context(action="jobs.read")
            if context is None:
                return
            limit = int(query.get("limit", ["80"])[0] or 80)
            ENGINE.record_enterprise_event("jobs.read", "ok", context, {"limit": limit})
            self._json(ENGINE.list_jobs(limit=limit))
            return
        if parsed.path.startswith("/api/jobs/"):
            context = self._enterprise_context(action="jobs.read")
            if context is None:
                return
            job_id = parsed.path.rsplit("/", 1)[-1]
            job = ENGINE.get_job(job_id)
            ENGINE.record_enterprise_event("jobs.read", "ok" if job else "not_found", context, {"job_id": job_id})
            if not job:
                self._json(self._error_payload("http_error", "job not found", "jobs.read", HTTPStatus.NOT_FOUND), HTTPStatus.NOT_FOUND)
                return
            self._json(job)
            return
        if parsed.path in {"/api/public/sources", "/api/mcp/sources"}:
            if self._enterprise_context(action="public.sources") is None:
                return
            self._json(ENGINE.public_sources())
            return
        if parsed.path == "/api/tools":
            if self._enterprise_context(action="tools") is None:
                return
            self._json(ENGINE.tool_catalog())
            return
        if parsed.path == "/api/tools/logs":
            if self._enterprise_context(action="tools.logs") is None:
                return
            query = parse_qs(parsed.query)
            limit = int(query.get("limit", ["80"])[0] or 80)
            session_id = query.get("session_id", [None])[0]
            self._json(ENGINE.tool_logs(limit=limit, session_id=session_id or None))
            return
        if parsed.path == "/api/business":
            if self._enterprise_context(action="business") is None:
                return
            self._json(ENGINE.business_systems())
            return
        if parsed.path == "/api/tickets":
            if self._enterprise_context(action="tickets") is None:
                return
            self._json(ENGINE.tickets())
            return
        if parsed.path == "/api/session":
            if self._enterprise_context(action="session") is None:
                return
            query = parse_qs(parsed.query)
            session_id = query.get("session_id", [""])[0]
            if not session_id:
                self._json(
                    self._error_payload("http_error", "session_id is required", "session", HTTPStatus.BAD_REQUEST),
                    HTTPStatus.BAD_REQUEST,
                )
                return
            self._json(ENGINE.session(session_id))
            return
        if parsed.path == "/api/session/trace":
            if self._enterprise_context(action="session.trace") is None:
                return
            query = parse_qs(parsed.query)
            session_id = query.get("session_id", [""])[0]
            if not session_id:
                self._json({"error": "session_id is required"}, HTTPStatus.BAD_REQUEST)
                return
            self._json(ENGINE.session_trace(session_id))
            return
        if parsed.path == "/api/eval":
            if self._enterprise_context(action="eval") is None:
                return
            self._json(ENGINE.rag_report())
            return
        if parsed.path == "/api/insights":
            if self._enterprise_context(action="insights") is None:
                return
            query = parse_qs(parsed.query)
            product_id = query.get("product_id", [""])[0]
            self._json(ENGINE.product_insights(product_id))
            return
        if parsed.path == "/api/graph":
            if self._enterprise_context(action="graph") is None:
                return
            query = parse_qs(parsed.query)
            product_id = query.get("product_id", [None])[0]
            self._json(ENGINE.graph(product_id or None))
            return
        self._static(parsed.path)

    def do_POST(self) -> None:
        self._start_request()
        parsed = urlparse(self.path)
        body = self._read_json()
        if parsed.path == "/api/chat":
            started = time.perf_counter()
            context = self._enterprise_context(action="chat")
            if context is None:
                return
            message = str(body.get("message", "")).strip()
            product_id = str(body.get("product_id") or "").strip() or None
            session_id = str(body.get("session_id") or "").strip() or None
            order_id = str(body.get("order_id") or "").strip() or None
            if not message:
                self._json(
                    self._error_payload("http_error", "message is required", "chat", HTTPStatus.BAD_REQUEST),
                    HTTPStatus.BAD_REQUEST,
                )
                return
            result = ENGINE.ask(message, product_id, session_id=session_id, order_id=order_id)
            ENGINE.record_enterprise_event(
                "chat",
                "ok",
                context,
                {
                    "intent": result["intent"]["intent"],
                    "agent": result["agent"]["name"],
                    "source_count": len(result["sources"]),
                    "session_id": result["session_id"],
                },
                latency_ms=(time.perf_counter() - started) * 1000,
            )
            self._json(result)
            return
        if parsed.path == "/api/chat/stream":
            started = time.perf_counter()
            context = self._enterprise_context(action="chat.stream")
            if context is None:
                return
            message = str(body.get("message", "")).strip()
            product_id = str(body.get("product_id") or "").strip() or None
            session_id = str(body.get("session_id") or "").strip() or None
            order_id = str(body.get("order_id") or "").strip() or None
            if not message:
                self._json(
                    self._error_payload("http_error", "message is required", "chat.stream", HTTPStatus.BAD_REQUEST),
                    HTTPStatus.BAD_REQUEST,
                )
                return
            result = ENGINE.ask(message, product_id, session_id=session_id, order_id=order_id)
            ENGINE.record_enterprise_event(
                "chat.stream",
                "ok",
                context,
                {
                    "intent": result["intent"]["intent"],
                    "agent": result["agent"]["name"],
                    "source_count": len(result["sources"]),
                    "session_id": result["session_id"],
                },
                latency_ms=(time.perf_counter() - started) * 1000,
            )
            self._sse_chat(result)
            return
        if parsed.path == "/api/analyze":
            if self._enterprise_context(action="analyze") is None:
                return
            text = str(body.get("text", "")).strip()
            rating = body.get("rating")
            if not text:
                self._json(
                    self._error_payload("http_error", "text is required", "analyze", HTTPStatus.BAD_REQUEST),
                    HTTPStatus.BAD_REQUEST,
                )
                return
            self._json(ENGINE.analyze(text, int(rating) if rating else None))
            return
        if parsed.path == "/api/recommend":
            if self._enterprise_context(action="recommend") is None:
                return
            query = str(body.get("query", "")).strip()
            if not query:
                self._json(
                    self._error_payload("http_error", "query is required", "recommend", HTTPStatus.BAD_REQUEST),
                    HTTPStatus.BAD_REQUEST,
                )
                return
            self._json(ENGINE.recommend(query))
            return
        if parsed.path == "/api/ingest/rebuild":
            started = time.perf_counter()
            context = self._enterprise_context(admin=True, action="ingest.rebuild")
            if context is None:
                return
            result = ENGINE.start_rebuild_job()
            ENGINE.record_enterprise_event(
                "ingest.rebuild",
                "ok",
                context,
                {"job_id": result["job_id"]},
                latency_ms=(time.perf_counter() - started) * 1000,
            )
            self._json(result)
            return
        if parsed.path == "/api/knowledge/import":
            started = time.perf_counter()
            context = self._enterprise_context(admin=True, action="knowledge.import")
            if context is None:
                return
            title = str(body.get("title", "")).strip()
            content = str(body.get("content", "")).strip()
            source = str(body.get("source") or "外部知识").strip()
            content_type = str(body.get("content_type") or "text").strip()
            product_id = str(body.get("product_id") or "").strip() or None
            if not title or not content:
                self._json(
                    self._error_payload(
                        "http_error",
                        "title and content are required",
                        "knowledge.import",
                        HTTPStatus.BAD_REQUEST,
                    ),
                    HTTPStatus.BAD_REQUEST,
                )
                return
            try:
                result = ENGINE.start_knowledge_import_job(
                    title=title,
                    content=content,
                    source=source,
                    content_type=content_type,
                    product_id=product_id,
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
                self._json(result)
            except ValueError as exc:
                ENGINE.record_enterprise_event(
                    "knowledge.import",
                    "error",
                    context,
                    {"title": title, "error": str(exc)},
                    latency_ms=(time.perf_counter() - started) * 1000,
                )
                self._json(
                    self._error_payload("http_error", str(exc), "knowledge.import", HTTPStatus.BAD_REQUEST),
                    HTTPStatus.BAD_REQUEST,
                )
            return
        if parsed.path == "/api/public/search":
            query = str(body.get("query", "")).strip()
            source_id = str(body.get("source_id") or "open_food_facts").strip()
            limit = int(body.get("limit") or 8)
            if not query:
                self._json(
                    self._error_payload("http_error", "query is required", "public.search", HTTPStatus.BAD_REQUEST),
                    HTTPStatus.BAD_REQUEST,
                )
                return
            try:
                if self._enterprise_context(action="public.search") is None:
                    return
                self._json(ENGINE.search_public_products(query, source_id=source_id, limit=limit))
            except Exception as exc:  # noqa: BLE001
                self._json(
                    self._error_payload("http_error", str(exc), "public.search", HTTPStatus.BAD_GATEWAY),
                    HTTPStatus.BAD_GATEWAY,
                )
            return
        if parsed.path in {"/api/public/import", "/api/mcp/import"}:
            started = time.perf_counter()
            context = self._enterprise_context(admin=True, action="public.import")
            if context is None:
                return
            query = str(body.get("query", "")).strip()
            source_id = str(body.get("source_id") or "open_food_facts").strip()
            limit = int(body.get("limit") or 6)
            if not query:
                self._json(
                    self._error_payload("http_error", "query is required", "public.import", HTTPStatus.BAD_REQUEST),
                    HTTPStatus.BAD_REQUEST,
                )
                return
            try:
                result = ENGINE.start_public_import_job(query, source_id=source_id, limit=limit)
                ENGINE.record_enterprise_event(
                    "public.import",
                    "ok",
                    context,
                    {
                        "source_id": source_id,
                        "query": query,
                        "job_id": result["job_id"],
                    },
                    latency_ms=(time.perf_counter() - started) * 1000,
                )
                self._json(result)
            except Exception as exc:  # noqa: BLE001
                ENGINE.record_enterprise_event(
                    "public.import",
                    "error",
                    context,
                    {"source_id": source_id, "query": query, "error": str(exc)},
                    latency_ms=(time.perf_counter() - started) * 1000,
                )
                self._json(
                    self._error_payload("http_error", str(exc), "public.import", HTTPStatus.BAD_GATEWAY),
                    HTTPStatus.BAD_GATEWAY,
                )
            return
        self._json(
            self._error_payload("http_error", "not found", "unknown", HTTPStatus.NOT_FOUND),
            HTTPStatus.NOT_FOUND,
        )

    def log_message(self, format: str, *args: object) -> None:
        print(f"{self.address_string()} - {format % args}")

    def _read_json(self) -> dict[str, object]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        raw = self.rfile.read(length).decode("utf-8")
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}

    def _json(self, payload: object, status: HTTPStatus = HTTPStatus.OK) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("X-Request-Id", getattr(self, "request_id", ""))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _enterprise_context(
        self, admin: bool = False, action: str | None = None
    ) -> EnterpriseContext | None:
        try:
            context = ENGINE.authorize_enterprise(
                dict(self.headers.items()),
                admin=admin,
                action=action,
                request_id=getattr(self, "request_id", ""),
            )
            if action:
                ENGINE.enforce_rate_limit(context, action)
            return context
        except AuthError as exc:
            ENGINE.record_enterprise_event(
                action or "auth",
                "error",
                metadata={"error": exc.message, "path": self.path},
                request_id=getattr(self, "request_id", ""),
            )
            self._json(
                self._error_payload("http_error", exc.message, action or "auth", HTTPStatus(exc.status_code)),
                HTTPStatus(exc.status_code),
            )
        except RateLimitError as exc:
            ENGINE.record_enterprise_event(
                action or "rate_limit",
                "error",
                context,
                {"error": exc.message, "path": self.path},
                request_id=getattr(self, "request_id", ""),
            )
            self._json(
                self._error_payload("http_error", exc.message, action or "rate_limit", HTTPStatus.TOO_MANY_REQUESTS),
                HTTPStatus.TOO_MANY_REQUESTS,
            )
        return None

    def _sse_chat(self, result: dict[str, object]) -> None:
        answer = str(result.get("answer", ""))
        meta = {
            key: result[key]
            for key in ("session_id", "intent", "agent", "sources", "metrics", "llm", "supervisor")
            if key in result
        }
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.send_header("X-Request-Id", getattr(self, "request_id", ""))
        self.end_headers()
        self._sse_event("meta", meta)
        for step in result.get("agent", {}).get("steps", []):
            self._sse_event("step", step)
            time.sleep(0.04)
        self._sse_event("sources", result.get("sources", []))
        for index in range(0, len(answer), 18):
            self._sse_event("token", {"text": answer[index : index + 18]})
            time.sleep(0.01)
        self._sse_event("metrics", result.get("metrics", {}))
        self._sse_event("done", result)

    def _sse_event(self, event: str, payload: object) -> None:
        data = json.dumps(payload, ensure_ascii=False)
        packet = f"event: {event}\ndata: {data}\n\n".encode("utf-8")
        self.wfile.write(packet)
        self.wfile.flush()

    def _static(self, request_path: str) -> None:
        if request_path in {"/customer.js", "/customer.css"} and self._is_document_navigation():
            self.send_response(HTTPStatus.TEMPORARY_REDIRECT)
            self.send_header("Location", "/")
            self.end_headers()
            return

        if request_path in {"", "/"}:
            customer_path = SETTINGS.app_dir / "customer.html"
            file_path = customer_path if customer_path.exists() else SETTINGS.app_dir / "index.html"
        elif request_path in {"/admin", "/admin/"}:
            file_path = SETTINGS.app_dir / "admin.html"
        else:
            relative = request_path.lstrip("/")
            if relative.startswith("app/"):
                relative = relative[4:]
            file_path = (SETTINGS.app_dir / relative).resolve()

        try:
            file_path.relative_to(SETTINGS.app_dir)
        except ValueError:
            self.send_error(HTTPStatus.FORBIDDEN)
            return

        if not file_path.exists() or not file_path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND)
            return

        content_type = mimetypes.guess_type(str(file_path))[0] or "application/octet-stream"
        if content_type.startswith("text/") or content_type in {"application/javascript", "text/javascript"}:
            content_type = f"{content_type}; charset=utf-8"
        data = file_path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _is_document_navigation(self) -> bool:
        fetch_dest = self.headers.get("Sec-Fetch-Dest", "")
        accept = self.headers.get("Accept", "")
        return fetch_dest == "document" or "text/html" in accept

    def _start_request(self) -> None:
        self.request_id = self.headers.get("X-Request-Id") or uuid4().hex[:16]

    def _error_payload(
        self,
        error: str,
        detail: str,
        action: str,
        status: HTTPStatus,
    ) -> dict[str, object]:
        return {
            "error": error,
            "detail": detail,
            "request_id": getattr(self, "request_id", ""),
            "action": action,
            "status_code": int(status),
        }


def run(host: str, port: int) -> None:
    server = ThreadingHTTPServer((host, port), RetailMindHandler)
    print(f"RetailMind is running at http://{host}:{port}")
    print("Press Ctrl+C to stop.")
    server.serve_forever()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run RetailMind web app.")
    parser.add_argument("--host", default=SETTINGS.host)
    parser.add_argument("--port", default=SETTINGS.port, type=int)
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    run(args.host, args.port)
