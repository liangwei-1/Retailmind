from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlsplit, urlunsplit


try:  # Optional enterprise storage dependency.
    from sqlalchemy import Boolean, Column, Float, Integer, MetaData, String, Table, Text, create_engine, select
    from sqlalchemy.exc import SQLAlchemyError
except ImportError:  # pragma: no cover - dependency may be intentionally absent in local demo mode.
    Boolean = Column = Float = Integer = MetaData = String = Table = Text = create_engine = select = None  # type: ignore[assignment]

    class SQLAlchemyError(Exception):
        pass


try:  # Optional runtime cache dependency.
    from redis import Redis
    from redis.exceptions import RedisError
except ImportError:  # pragma: no cover
    Redis = None  # type: ignore[assignment]

    class RedisError(Exception):
        pass


class RuntimeDataPlane:
    """Optional MySQL persistence and Redis cache for enterprise-style runtime data."""

    def __init__(self, database_url: str = "", redis_url: str = "") -> None:
        self.database_url = database_url.strip()
        self.redis_url = redis_url.strip()
        self._engine: Any = None
        self._metadata: Any = None
        self._tables: dict[str, Any] = {}
        self._redis: Any = None
        self._database_error = ""
        self._redis_error = ""
        self._connect_database()
        self._connect_redis()

    @property
    def database_enabled(self) -> bool:
        return self._engine is not None

    @property
    def redis_enabled(self) -> bool:
        return self._redis is not None

    def status(self) -> dict[str, Any]:
        self._ensure_connections()
        return {
            "mysql": {
                "configured": bool(self.database_url),
                "enabled": self.database_enabled,
                "status": "connected" if self.database_enabled else ("disabled" if not self.database_url else "unavailable"),
                "url": _safe_url(self.database_url),
                "error": self._database_error,
            },
            "redis": {
                "configured": bool(self.redis_url),
                "enabled": self.redis_enabled,
                "status": "connected" if self.redis_enabled else ("disabled" if not self.redis_url else "unavailable"),
                "url": _safe_url(self.redis_url),
                "error": self._redis_error,
            },
        }

    def record_conversation_message(
        self,
        session_id: str,
        role: str,
        content: str,
        created_at: str,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        self._ensure_connections()
        payload = {
            "session_id": session_id,
            "role": role,
            "content": content,
            "created_at": created_at,
            "metadata": metadata or {},
        }
        self._redis_append_json(f"retailmind:session:{session_id}:messages", payload, max_len=80, ttl=86400)
        table = self._tables.get("conversation_messages")
        if table is None:
            return
        self._execute_insert(
            table,
            {
                "session_id": session_id,
                "role": role,
                "content": content,
                "metadata_json": _json_dumps(metadata or {}),
                "created_at": created_at,
            },
        )

    def fetch_conversation_history(self, session_id: str, limit: int = 24) -> list[dict[str, Any]]:
        self._ensure_connections()
        limit = max(1, min(limit, 120))
        cached = self._redis_list_json(f"retailmind:session:{session_id}:messages", limit)
        if cached:
            return cached[-limit:]
        table = self._tables.get("conversation_messages")
        if table is None:
            return []
        try:
            stmt = (
                select(table)
                .where(table.c.session_id == session_id)
                .order_by(table.c.id.desc())
                .limit(limit)
            )
            with self._engine.connect() as connection:
                rows = list(connection.execute(stmt).mappings())
            return [
                {
                    "role": row["role"],
                    "content": row["content"],
                    "created_at": row["created_at"],
                    "metadata": _json_loads(row["metadata_json"]),
                }
                for row in reversed(rows)
            ]
        except SQLAlchemyError as exc:
            self._database_error = str(exc)[:240]
            return []

    def record_tool_log(self, entry: dict[str, Any]) -> None:
        self._ensure_connections()
        self._redis_append_json("retailmind:tool_logs", entry, max_len=300, ttl=86400)
        table = self._tables.get("tool_call_logs")
        if table is None:
            return
        self._execute_insert(
            table,
            {
                "log_id": int(entry.get("id") or 0),
                "timestamp": str(entry.get("timestamp") or ""),
                "session_id": str(entry.get("session_id") or ""),
                "intent": str(entry.get("intent") or ""),
                "agent": str(entry.get("agent") or ""),
                "trace_id": str(entry.get("trace_id") or ""),
                "tool": str(entry.get("tool") or ""),
                "status": str(entry.get("status") or ""),
                "input_json": _json_dumps(entry.get("input") or {}),
                "output_json": _json_dumps(entry.get("output") or {}),
            },
        )

    def list_tool_logs(self, limit: int = 80, session_id: str | None = None) -> list[dict[str, Any]]:
        self._ensure_connections()
        limit = max(1, min(limit, 300))
        table = self._tables.get("tool_call_logs")
        if table is not None:
            try:
                stmt = select(table).order_by(table.c.id.desc()).limit(limit if not session_id else 300)
                if session_id:
                    stmt = stmt.where(table.c.session_id == session_id)
                with self._engine.connect() as connection:
                    rows = list(connection.execute(stmt).mappings())
                return [
                    {
                        "id": row["log_id"] or row["id"],
                        "timestamp": row["timestamp"],
                        "session_id": row["session_id"],
                        "intent": row["intent"],
                        "agent": row["agent"],
                        "trace_id": row["trace_id"],
                        "tool": row["tool"],
                        "status": row["status"],
                        "input": _json_loads(row["input_json"]),
                        "output": _json_loads(row["output_json"]),
                    }
                    for row in rows[:limit]
                ]
            except SQLAlchemyError as exc:
                self._database_error = str(exc)[:240]
        cached = self._redis_list_json("retailmind:tool_logs", limit if not session_id else 300)
        if session_id:
            cached = [entry for entry in cached if entry.get("session_id") == session_id]
        return list(reversed(cached[-limit:]))

    def record_ticket(self, ticket: dict[str, Any]) -> None:
        self._ensure_connections()
        self._redis_append_json("retailmind:tickets", ticket, max_len=300, ttl=86400)
        table = self._tables.get("tickets")
        if table is None:
            return
        self._execute_insert(
            table,
            {
                "ticket_id": str(ticket.get("ticket_id") or ""),
                "status": str(ticket.get("status") or ""),
                "reason": str(ticket.get("reason") or ""),
                "complaint_type": str(ticket.get("complaint_type") or ""),
                "priority": str(ticket.get("priority") or ""),
                "handoff_required": bool(ticket.get("handoff_required")),
                "session_id": str(ticket.get("session_id") or ""),
                "product_id": str(ticket.get("product_id") or ""),
                "query": str(ticket.get("query") or ""),
                "payload_json": _json_dumps(ticket),
                "created_at": str(ticket.get("created_at") or ""),
                "updated_at": str(ticket.get("updated_at") or ""),
            },
        )

    def list_tickets(self, limit: int = 200) -> list[dict[str, Any]]:
        self._ensure_connections()
        limit = max(1, min(limit, 300))
        table = self._tables.get("tickets")
        if table is not None:
            try:
                stmt = select(table).order_by(table.c.id.desc()).limit(limit)
                with self._engine.connect() as connection:
                    rows = list(connection.execute(stmt).mappings())
                return [_json_loads(row["payload_json"]) for row in rows]
            except SQLAlchemyError as exc:
                self._database_error = str(exc)[:240]
        cached = self._redis_list_json("retailmind:tickets", limit)
        return list(reversed(cached[-limit:]))

    def record_runtime_documents(self, documents: list[dict[str, Any]]) -> None:
        self._ensure_connections()
        table = self._tables.get("knowledge_documents")
        if table is None:
            return
        for document in documents:
            self._execute_insert(
                table,
                {
                    "document_id": str(document.get("id") or ""),
                    "title": str(document.get("title") or ""),
                    "source": str(document.get("source") or ""),
                    "product_id": str(document.get("product_id") or ""),
                    "content_type": str((document.get("metadata") or {}).get("content_type") or "text"),
                    "text": str(document.get("text") or ""),
                    "metadata_json": _json_dumps(document.get("metadata") or {}),
                    "created_at": str((document.get("metadata") or {}).get("created_at") or ""),
                },
            )

    def record_audit_event(self, event: dict[str, Any]) -> None:
        self._ensure_connections()
        self._redis_append_json("retailmind:audit_events", event, max_len=500, ttl=86400)
        table = self._tables.get("audit_events")
        if table is None:
            return
        self._execute_insert(
            table,
            {
                "audit_id": int(event.get("id") or 0),
                "timestamp": str(event.get("timestamp") or ""),
                "request_id": str(event.get("request_id") or ""),
                "tenant_id": str(event.get("tenant_id") or ""),
                "user_id": str(event.get("user_id") or ""),
                "role": str(event.get("role") or ""),
                "action": str(event.get("action") or ""),
                "permission": str(event.get("permission") or ""),
                "status": str(event.get("status") or ""),
                "latency_ms": float(event.get("latency_ms") or 0.0),
                "metadata_json": _json_dumps(event.get("metadata") or {}),
            },
        )

    def list_audit_events(
        self,
        limit: int = 50,
        tenant_id: str | None = None,
        user_id: str | None = None,
        action: str | None = None,
        status: str | None = None,
        session_id: str | None = None,
    ) -> list[dict[str, Any]]:
        self._ensure_connections()
        limit = max(1, min(limit, 500))
        table = self._tables.get("audit_events")
        if table is not None:
            try:
                stmt = select(table).order_by(table.c.id.desc()).limit(max(limit, 200) if session_id else limit)
                if tenant_id:
                    stmt = stmt.where(table.c.tenant_id == tenant_id)
                if user_id:
                    stmt = stmt.where(table.c.user_id == user_id)
                if action:
                    stmt = stmt.where(table.c.action == action)
                if status:
                    stmt = stmt.where(table.c.status == status)
                with self._engine.connect() as connection:
                    rows = list(connection.execute(stmt).mappings())
                events = [self._audit_row(row) for row in rows]
                if session_id:
                    events = [
                        event
                        for event in events
                        if (event.get("metadata") or {}).get("session_id") == session_id
                    ]
                return events[:limit]
            except SQLAlchemyError as exc:
                self._database_error = str(exc)[:240]
        cached = self._redis_list_json("retailmind:audit_events", limit if not session_id else 500)
        events = list(reversed(cached))
        return [
            event
            for event in events
            if (
                (not tenant_id or event.get("tenant_id") == tenant_id)
                and (not user_id or event.get("user_id") == user_id)
                and (not action or event.get("action") == action)
                and (not status or event.get("status") == status)
                and (not session_id or (event.get("metadata") or {}).get("session_id") == session_id)
            )
        ][:limit]

    def record_job(self, job: dict[str, Any]) -> None:
        self._ensure_connections()
        self._redis_append_json("retailmind:jobs", job, max_len=300, ttl=86400)
        table = self._tables.get("jobs")
        if table is None:
            return
        self._execute_insert(
            table,
            {
                "job_id": str(job.get("job_id") or ""),
                "kind": str(job.get("kind") or ""),
                "status": str(job.get("status") or ""),
                "title": str(job.get("title") or ""),
                "knowledge_version": str(job.get("knowledge_version") or ""),
                "error": str(job.get("error") or ""),
                "result_json": _json_dumps(job.get("result") or {}),
                "created_at": str(job.get("created_at") or ""),
                "updated_at": str(job.get("updated_at") or ""),
            },
        )

    def list_jobs(self, limit: int = 80) -> list[dict[str, Any]]:
        self._ensure_connections()
        limit = max(1, min(limit, 300))
        table = self._tables.get("jobs")
        if table is not None:
            try:
                stmt = select(table).order_by(table.c.id.desc()).limit(500)
                with self._engine.connect() as connection:
                    rows = list(connection.execute(stmt).mappings())
                return self._collapse_jobs([self._job_row(row) for row in rows])[:limit]
            except SQLAlchemyError as exc:
                self._database_error = str(exc)[:240]
        return self._collapse_jobs(list(reversed(self._redis_list_json("retailmind:jobs", 500))))[:limit]

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        for job in self.list_jobs(limit=300):
            if job.get("job_id") == job_id:
                return job
        return None

    def record_knowledge_version(self, version: dict[str, Any]) -> None:
        self._ensure_connections()
        self._redis_append_json("retailmind:knowledge_versions", version, max_len=120, ttl=86400)
        table = self._tables.get("knowledge_versions")
        if table is None:
            return
        self._execute_insert(
            table,
            {
                "version_id": str(version.get("version_id") or ""),
                "source": str(version.get("source") or ""),
                "title": str(version.get("title") or ""),
                "job_id": str(version.get("job_id") or ""),
                "document_count": int(version.get("document_count") or 0),
                "created_at": str(version.get("created_at") or ""),
                "metadata_json": _json_dumps(version.get("metadata") or {}),
            },
        )

    def list_knowledge_versions(self, limit: int = 20) -> list[dict[str, Any]]:
        self._ensure_connections()
        limit = max(1, min(limit, 120))
        table = self._tables.get("knowledge_versions")
        if table is not None:
            try:
                stmt = select(table).order_by(table.c.id.desc()).limit(limit)
                with self._engine.connect() as connection:
                    rows = list(connection.execute(stmt).mappings())
                return [
                    {
                        "version_id": row["version_id"],
                        "source": row["source"],
                        "title": row["title"],
                        "job_id": row["job_id"],
                        "document_count": row["document_count"],
                        "created_at": row["created_at"],
                        "metadata": _json_loads(row["metadata_json"]),
                    }
                    for row in rows
                ]
            except SQLAlchemyError as exc:
                self._database_error = str(exc)[:240]
        return list(reversed(self._redis_list_json("retailmind:knowledge_versions", limit)))

    def list_runtime_documents(self) -> list[dict[str, Any]]:
        self._ensure_connections()
        table = self._tables.get("knowledge_documents")
        if table is None:
            return []
        try:
            stmt = select(table).order_by(table.c.id.asc())
            with self._engine.connect() as connection:
                rows = list(connection.execute(stmt).mappings())
            return [
                {
                    "id": row["document_id"],
                    "title": row["title"],
                    "source": row["source"],
                    "product_id": row["product_id"],
                    "text": row["text"],
                    "metadata": _json_loads(row["metadata_json"]),
                }
                for row in rows
            ]
        except SQLAlchemyError as exc:
            self._database_error = str(exc)[:240]
            return []

    def _connect_database(self) -> None:
        if not self.database_url:
            return
        if create_engine is None:
            self._database_error = "sqlalchemy/pymysql is not installed"
            return
        try:
            self._metadata = MetaData()
            self._tables = self._define_tables(self._metadata)
            self._engine = create_engine(self.database_url, pool_pre_ping=True, future=True)
            self._metadata.create_all(self._engine)
            self._database_error = ""
        except Exception as exc:  # noqa: BLE001
            self._engine = None
            self._tables = {}
            self._database_error = str(exc)[:240]

    def _connect_redis(self) -> None:
        if not self.redis_url:
            return
        if Redis is None:
            self._redis_error = "redis package is not installed"
            return
        try:
            self._redis = Redis.from_url(self.redis_url, decode_responses=True)
            self._redis.ping()
            self._redis_error = ""
        except RedisError as exc:
            self._redis = None
            self._redis_error = str(exc)[:240]

    def _ensure_connections(self) -> None:
        if self.database_url and self._engine is None and "not installed" not in self._database_error:
            self._connect_database()
        if self.redis_url and self._redis is None and "not installed" not in self._redis_error:
            self._connect_redis()

    def _execute_insert(self, table: Any, values: dict[str, Any]) -> None:
        if not self._engine:
            return
        try:
            with self._engine.begin() as connection:
                connection.execute(table.insert().values(**values))
        except SQLAlchemyError as exc:
            self._database_error = str(exc)[:240]

    def _redis_append_json(self, key: str, payload: dict[str, Any], max_len: int, ttl: int) -> None:
        if not self._redis:
            return
        try:
            self._redis.rpush(key, _json_dumps(payload))
            self._redis.ltrim(key, -max_len, -1)
            self._redis.expire(key, ttl)
        except RedisError as exc:
            self._redis_error = str(exc)[:240]

    def _redis_list_json(self, key: str, limit: int) -> list[dict[str, Any]]:
        if not self._redis:
            return []
        try:
            raw_items = self._redis.lrange(key, -limit, -1)
            return [_json_loads(item) for item in raw_items]
        except RedisError as exc:
            self._redis_error = str(exc)[:240]
            return []

    @staticmethod
    def _define_tables(metadata: Any) -> dict[str, Any]:
        return {
            "conversation_messages": Table(
                "conversation_messages",
                metadata,
                Column("id", Integer, primary_key=True, autoincrement=True),
                Column("session_id", String(128), index=True, nullable=False),
                Column("role", String(32), nullable=False),
                Column("content", Text, nullable=False),
                Column("metadata_json", Text, nullable=False),
                Column("created_at", String(48), index=True, nullable=False),
            ),
            "tool_call_logs": Table(
                "tool_call_logs",
                metadata,
                Column("id", Integer, primary_key=True, autoincrement=True),
                Column("log_id", Integer, nullable=False),
                Column("timestamp", String(48), index=True, nullable=False),
                Column("session_id", String(128), index=True, nullable=False),
                Column("intent", String(64), nullable=False),
                Column("agent", String(128), nullable=False),
                Column("trace_id", String(128), nullable=False),
                Column("tool", String(128), index=True, nullable=False),
                Column("status", String(64), index=True, nullable=False),
                Column("input_json", Text, nullable=False),
                Column("output_json", Text, nullable=False),
            ),
            "tickets": Table(
                "tickets",
                metadata,
                Column("id", Integer, primary_key=True, autoincrement=True),
                Column("ticket_id", String(64), index=True, nullable=False),
                Column("status", String(64), index=True, nullable=False),
                Column("reason", String(160), nullable=False),
                Column("complaint_type", String(80), index=True, nullable=False),
                Column("priority", String(32), index=True, nullable=False),
                Column("handoff_required", Boolean, nullable=False),
                Column("session_id", String(128), index=True, nullable=False),
                Column("product_id", String(128), nullable=False),
                Column("query", Text, nullable=False),
                Column("payload_json", Text, nullable=False),
                Column("created_at", String(48), index=True, nullable=False),
                Column("updated_at", String(48), nullable=False),
            ),
            "knowledge_documents": Table(
                "knowledge_documents",
                metadata,
                Column("id", Integer, primary_key=True, autoincrement=True),
                Column("document_id", String(128), index=True, nullable=False),
                Column("title", String(240), nullable=False),
                Column("source", String(160), index=True, nullable=False),
                Column("product_id", String(128), index=True, nullable=False),
                Column("content_type", String(32), nullable=False),
                Column("text", Text, nullable=False),
                Column("metadata_json", Text, nullable=False),
                Column("created_at", String(48), index=True, nullable=False),
            ),
            "audit_events": Table(
                "audit_events",
                metadata,
                Column("id", Integer, primary_key=True, autoincrement=True),
                Column("audit_id", Integer, nullable=False),
                Column("timestamp", String(48), index=True, nullable=False),
                Column("request_id", String(128), index=True, nullable=False),
                Column("tenant_id", String(128), index=True, nullable=False),
                Column("user_id", String(128), index=True, nullable=False),
                Column("role", String(32), nullable=False),
                Column("action", String(128), index=True, nullable=False),
                Column("permission", String(128), index=True, nullable=False),
                Column("status", String(64), index=True, nullable=False),
                Column("latency_ms", Float, nullable=False),
                Column("metadata_json", Text, nullable=False),
            ),
            "jobs": Table(
                "jobs",
                metadata,
                Column("id", Integer, primary_key=True, autoincrement=True),
                Column("job_id", String(128), index=True, nullable=False),
                Column("kind", String(80), index=True, nullable=False),
                Column("status", String(32), index=True, nullable=False),
                Column("title", String(240), nullable=False),
                Column("knowledge_version", String(128), index=True, nullable=False),
                Column("error", Text, nullable=False),
                Column("result_json", Text, nullable=False),
                Column("created_at", String(48), index=True, nullable=False),
                Column("updated_at", String(48), index=True, nullable=False),
            ),
            "knowledge_versions": Table(
                "knowledge_versions",
                metadata,
                Column("id", Integer, primary_key=True, autoincrement=True),
                Column("version_id", String(128), index=True, nullable=False),
                Column("source", String(160), index=True, nullable=False),
                Column("title", String(240), nullable=False),
                Column("job_id", String(128), index=True, nullable=False),
                Column("document_count", Integer, nullable=False),
                Column("created_at", String(48), index=True, nullable=False),
                Column("metadata_json", Text, nullable=False),
            ),
        }

    @staticmethod
    def _audit_row(row: Any) -> dict[str, Any]:
        metadata = _json_loads(row["metadata_json"])
        return {
            "id": row["audit_id"] or row["id"],
            "timestamp": row["timestamp"],
            "request_id": row["request_id"],
            "tenant_id": row["tenant_id"],
            "user_id": row["user_id"],
            "role": row["role"],
            "action": row["action"],
            "permission": row["permission"],
            "status": row["status"],
            "latency_ms": row["latency_ms"],
            "metadata": metadata,
        }

    @staticmethod
    def _job_row(row: Any) -> dict[str, Any]:
        return {
            "job_id": row["job_id"],
            "kind": row["kind"],
            "status": row["status"],
            "title": row["title"],
            "knowledge_version": row["knowledge_version"],
            "error": row["error"],
            "result": _json_loads(row["result_json"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    @staticmethod
    def _collapse_jobs(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        latest: dict[str, dict[str, Any]] = {}
        for row in rows:
            job_id = str(row.get("job_id") or "")
            if job_id and job_id not in latest:
                latest[job_id] = row
        return list(latest.values())


def _json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _json_loads(value: Any) -> Any:
    if not value:
        return {}
    if isinstance(value, dict):
        return value
    try:
        return json.loads(str(value))
    except json.JSONDecodeError:
        return {}


def _safe_url(url: str) -> str:
    if not url:
        return ""
    try:
        parts = urlsplit(url)
    except ValueError:
        return "***"
    netloc = parts.netloc
    if "@" in netloc:
        userinfo, hostinfo = netloc.rsplit("@", 1)
        username = userinfo.split(":", 1)[0]
        netloc = f"{username}:***@{hostinfo}"
    return urlunsplit((parts.scheme, netloc, parts.path, "", ""))
