from __future__ import annotations

from collections import Counter, defaultdict, deque
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hmac
import os
import time
from typing import Any, Mapping


class AuthError(Exception):
    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


class RateLimitError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class EnterpriseContext:
    tenant_id: str
    user_id: str
    role: str
    authenticated: bool
    auth_mode: str
    request_id: str = ""


@dataclass(frozen=True)
class AuditEvent:
    id: int
    timestamp: str
    request_id: str
    tenant_id: str
    user_id: str
    role: str
    action: str
    permission: str
    status: str
    latency_ms: float | None
    metadata: dict[str, Any]


class SlidingWindowRateLimiter:
    def __init__(self, limit_per_minute: int) -> None:
        self.limit_per_minute = max(0, limit_per_minute)
        self._events: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        if self.limit_per_minute <= 0:
            return True
        now = time.time()
        bucket = self._events[key]
        while bucket and now - bucket[0] > 60:
            bucket.popleft()
        if len(bucket) >= self.limit_per_minute:
            return False
        bucket.append(now)
        return True


class EnterpriseControlPlane:
    ROLE_PERMISSIONS: dict[str, set[str]] = {
        "admin": {"*"},
        "operator": {
            "health:read",
            "dashboard:read",
            "product:read",
            "knowledge:read",
            "business:read",
            "ticket:read",
            "tool:read",
            "session:read",
            "chat:write",
            "recommend:write",
            "analyze:write",
            "eval:read",
            "graph:read",
            "insight:read",
            "public:read",
            "ops:read",
        },
        "viewer": {
            "health:read",
            "dashboard:read",
            "product:read",
            "knowledge:read",
            "business:read",
            "eval:read",
            "graph:read",
            "insight:read",
            "public:read",
        },
        "service": {
            "health:read",
            "product:read",
            "knowledge:read",
            "business:read",
            "ticket:read",
            "tool:read",
            "session:read",
            "chat:write",
            "public:read",
        },
    }

    ACTION_PERMISSIONS: dict[str, str] = {
        "dashboard": "dashboard:read",
        "products": "product:read",
        "health": "health:read",
        "knowledge": "knowledge:read",
        "admin.config": "admin:read",
        "admin.usage": "admin:read",
        "admin.audit": "audit:read",
        "admin.rbac": "admin:read",
        "ops.metrics": "ops:read",
        "ops.traces": "ops:read",
        "public.sources": "public:read",
        "public.search": "public:read",
        "public.import": "public:write",
        "tools": "tool:read",
        "tools.logs": "tool:read",
        "business": "business:read",
        "tickets": "ticket:read",
        "session": "session:read",
        "session.trace": "session:read",
        "eval": "eval:read",
        "insights": "insight:read",
        "graph": "graph:read",
        "chat": "chat:write",
        "chat.stream": "chat:write",
        "ingest.rebuild": "ingest:write",
        "knowledge.import": "knowledge:write",
        "analyze": "analyze:write",
        "recommend": "recommend:write",
        "jobs.read": "ops:read",
        "jobs.create": "knowledge:write",
    }

    def __init__(self, data_plane: Any | None = None) -> None:
        self.data_plane = data_plane
        self.default_tenant = os.environ.get("RETAILMIND_DEFAULT_TENANT", "demo").strip() or "demo"
        self.audit_retention = self._int_env("RETAILMIND_AUDIT_RETENTION", 200)
        self.rate_limit_per_minute = self._int_env("RETAILMIND_RATE_LIMIT_PER_MINUTE", 120)
        self.require_auth = self._bool_env("RETAILMIND_REQUIRE_AUTH", False)
        self.api_keys = self._parse_api_keys(os.environ.get("RETAILMIND_API_KEYS", ""))
        if self.api_keys:
            self.require_auth = True
            self.auth_mode = "api-key"
        elif self.require_auth:
            self.auth_mode = "misconfigured"
        else:
            self.auth_mode = "dev-open"

        self.policy = {
            "pii_redaction": self._bool_env("RETAILMIND_PII_REDACTION", True),
            "source_required": self._bool_env("RETAILMIND_SOURCE_REQUIRED", True),
            "offline_fallback": self._bool_env("RETAILMIND_OFFLINE_FALLBACK", True),
            "public_data_import": self._bool_env("RETAILMIND_PUBLIC_DATA_IMPORT", True),
        }
        self._audit_log: deque[AuditEvent] = deque(maxlen=self.audit_retention)
        self._trace_log: deque[dict[str, Any]] = deque(maxlen=self.audit_retention)
        self._event_id = 0
        self._action_counts: Counter[str] = Counter()
        self._tenant_counts: Counter[str] = Counter()
        self._status_counts: Counter[str] = Counter()
        self._latency_totals: Counter[str] = Counter()
        self._latency_counts: Counter[str] = Counter()
        self._latency_samples: dict[str, deque[float]] = defaultdict(lambda: deque(maxlen=200))
        self._rate_limiter = SlidingWindowRateLimiter(self.rate_limit_per_minute)

    def authorize(
        self,
        headers: Mapping[str, str] | None = None,
        admin: bool = False,
        action: str | None = None,
        request_id: str = "",
    ) -> EnterpriseContext:
        normalized = self._normalize_headers(headers or {})
        api_key = self._extract_api_key(normalized)
        tenant_id = normalized.get("x-tenant-id") or normalized.get("x-retailmind-tenant") or self.default_tenant
        user_id = normalized.get("x-user-id") or normalized.get("x-retailmind-user") or "anonymous"

        role = "viewer"
        authenticated = False
        if self.auth_mode == "dev-open":
            role = self._normalize_role(normalized.get("x-retailmind-role", "admin"))
        elif self.auth_mode == "misconfigured":
            raise AuthError(503, "auth is required but RETAILMIND_API_KEYS is empty")
        else:
            role = self._role_for_key(api_key)
            authenticated = bool(role)
            if not authenticated:
                raise AuthError(401, "valid API key required")
            user_id = normalized.get("x-user-id") or normalized.get("x-retailmind-user") or "api-user"

        if admin and role != "admin":
            raise AuthError(403, "admin role required")

        permission = self.permission_for_action(action or ("admin" if admin else ""))
        if permission and not self.has_permission(role, permission):
            raise AuthError(403, f"permission denied: {permission}")

        return EnterpriseContext(
            tenant_id=tenant_id,
            user_id=user_id,
            role=role,
            authenticated=authenticated,
            auth_mode=self.auth_mode,
            request_id=request_id,
        )

    def enforce_rate_limit(self, context: EnterpriseContext, action: str) -> None:
        key = f"{context.tenant_id}:{context.user_id}:{action}"
        if not self._rate_limiter.allow(key):
            raise RateLimitError("rate limit exceeded")

    def record(
        self,
        action: str,
        status: str,
        context: EnterpriseContext | None = None,
        metadata: Mapping[str, Any] | None = None,
        latency_ms: float | None = None,
        request_id: str = "",
    ) -> None:
        context = context or EnterpriseContext(
            tenant_id=self.default_tenant,
            user_id="system",
            role="system",
            authenticated=False,
            auth_mode=self.auth_mode,
            request_id=request_id,
        )
        self._event_id += 1
        payload = self._safe_metadata(metadata or {})
        rounded_latency = round(float(latency_ms), 2) if latency_ms is not None else None
        if rounded_latency is not None:
            self._latency_totals[action] += rounded_latency
            self._latency_counts[action] += 1
            self._latency_samples[action].append(rounded_latency)
        permission = self.permission_for_action(action)
        event = AuditEvent(
            id=self._event_id,
            timestamp=datetime.now(timezone.utc).isoformat(),
            request_id=context.request_id or request_id,
            tenant_id=context.tenant_id,
            user_id=context.user_id,
            role=context.role,
            action=action,
            permission=permission,
            status=status,
            latency_ms=rounded_latency,
            metadata=payload,
        )
        self._audit_log.append(event)
        self._trace_log.append(asdict(event))
        self._action_counts[action] += 1
        self._tenant_counts[context.tenant_id] += 1
        self._status_counts[status] += 1
        if self.data_plane:
            self.data_plane.record_audit_event(asdict(event))

    def config_report(self) -> dict[str, Any]:
        return {
            "auth": {
                "mode": self.auth_mode,
                "required": self.require_auth,
                "api_key_count": len(self.api_keys),
                "tenant_header": "X-Tenant-Id",
                "user_header": "X-User-Id",
                "api_key_header": "X-RetailMind-Api-Key",
                "role_header": "X-RetailMind-Role",
            },
            "tenant": {
                "default": self.default_tenant,
                "active_count": len(self._tenant_counts) or 1,
                "active": self._tenant_list(),
            },
            "rbac": self.rbac_report(),
            "policy": self.policy,
            "limits": {
                "rate_limit_per_minute": self.rate_limit_per_minute,
                "audit_retention": self.audit_retention,
            },
        }

    def usage_report(self) -> dict[str, Any]:
        metrics = self.metrics_report()
        return {
            "total_events": metrics["total_events"],
            "actions": dict(self._action_counts),
            "tenants": dict(self._tenant_counts),
            "statuses": dict(self._status_counts),
            "latency_ms": metrics["latency_ms"],
            "rate_limit_per_minute": self.rate_limit_per_minute,
        }

    def audit_report(
        self,
        limit: int = 50,
        tenant_id: str | None = None,
        user_id: str | None = None,
        action: str | None = None,
        status: str | None = None,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        limit = max(1, min(limit, self.audit_retention))
        persisted = []
        if self.data_plane:
            persisted = self.data_plane.list_audit_events(
                limit=limit,
                tenant_id=tenant_id,
                user_id=user_id,
                action=action,
                status=status,
                session_id=session_id,
            )
        events = persisted or [asdict(event) for event in reversed(list(self._audit_log))]
        filtered = [
            event
            for event in events
            if self._event_matches(event, tenant_id, user_id, action, status, session_id)
        ][:limit]
        return {
            "retention": self.audit_retention,
            "count": len(filtered),
            "events": filtered,
        }

    def metrics_report(self) -> dict[str, Any]:
        total = sum(self._status_counts.values())
        errors = sum(count for status, count in self._status_counts.items() if status != "ok")
        return {
            "total_events": total,
            "error_events": errors,
            "error_rate": round(errors / total, 4) if total else 0.0,
            "actions": dict(self._action_counts),
            "tenants": dict(self._tenant_counts),
            "statuses": dict(self._status_counts),
            "latency_ms": {
                "avg": self._latency_report(),
                "p95": self._latency_percentile_report(0.95),
            },
            "slow_requests": self._slow_requests(),
            "recent_errors": self._recent_errors(),
        }

    def trace_report(
        self,
        limit: int = 50,
        request_id: str | None = None,
        session_id: str | None = None,
        trace_id: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        audit = self.audit_report(limit=max(limit, 100), status=status, session_id=session_id)
        traces = []
        for event in audit["events"]:
            metadata = event.get("metadata") or {}
            if request_id and event.get("request_id") != request_id:
                continue
            if trace_id and metadata.get("trace_id") != trace_id:
                continue
            traces.append(event)
            if len(traces) >= limit:
                break
        return {"count": len(traces), "traces": traces}

    def rbac_report(self) -> dict[str, Any]:
        return {
            "roles": {
                role: sorted(permissions)
                for role, permissions in self.ROLE_PERMISSIONS.items()
            },
            "action_permissions": dict(sorted(self.ACTION_PERMISSIONS.items())),
            "api_key_roles": dict(Counter(self.api_keys.values())),
        }

    def permission_for_action(self, action: str | None) -> str:
        if not action:
            return ""
        return self.ACTION_PERMISSIONS.get(action, "admin:read")

    def has_permission(self, role: str, permission: str) -> bool:
        permissions = self.ROLE_PERMISSIONS.get(role, set())
        return "*" in permissions or permission in permissions

    def _role_for_key(self, candidate: str | None) -> str:
        if not candidate:
            return ""
        for key, role in self.api_keys.items():
            if hmac.compare_digest(candidate, key):
                return role
        return ""

    def _tenant_list(self) -> list[dict[str, Any]]:
        if not self._tenant_counts:
            return [{"tenant_id": self.default_tenant, "events": 0}]
        return [
            {"tenant_id": tenant_id, "events": count}
            for tenant_id, count in self._tenant_counts.most_common(8)
        ]

    def _latency_report(self) -> dict[str, float]:
        report: dict[str, float] = {}
        for action, total in self._latency_totals.items():
            count = self._latency_counts[action] or 1
            report[action] = round(total / count, 2)
        return report

    def _latency_percentile_report(self, percentile: float) -> dict[str, float]:
        report: dict[str, float] = {}
        for action, samples in self._latency_samples.items():
            values = sorted(samples)
            if not values:
                continue
            index = min(len(values) - 1, int(round((len(values) - 1) * percentile)))
            report[action] = round(values[index], 2)
        return report

    def _slow_requests(self) -> list[dict[str, Any]]:
        events = sorted(
            (asdict(event) for event in self._audit_log if event.latency_ms is not None),
            key=lambda item: float(item.get("latency_ms") or 0),
            reverse=True,
        )
        return events[:8]

    def _recent_errors(self) -> list[dict[str, Any]]:
        return [
            asdict(event)
            for event in reversed(self._audit_log)
            if event.status != "ok"
        ][:8]

    @staticmethod
    def _event_matches(
        event: Mapping[str, Any],
        tenant_id: str | None,
        user_id: str | None,
        action: str | None,
        status: str | None,
        session_id: str | None,
    ) -> bool:
        metadata = event.get("metadata") or {}
        return (
            (not tenant_id or event.get("tenant_id") == tenant_id)
            and (not user_id or event.get("user_id") == user_id)
            and (not action or event.get("action") == action)
            and (not status or event.get("status") == status)
            and (not session_id or metadata.get("session_id") == session_id)
        )

    @staticmethod
    def _normalize_headers(headers: Mapping[str, str]) -> dict[str, str]:
        return {str(key).lower(): str(value).strip() for key, value in headers.items()}

    @staticmethod
    def _extract_api_key(headers: Mapping[str, str]) -> str | None:
        explicit = headers.get("x-retailmind-api-key")
        if explicit:
            return explicit
        authorization = headers.get("authorization", "")
        if authorization.lower().startswith("bearer "):
            return authorization[7:].strip()
        return None

    @classmethod
    def _normalize_role(cls, raw_role: str) -> str:
        role = raw_role.strip().lower() or "viewer"
        return role if role in cls.ROLE_PERMISSIONS else "viewer"

    @classmethod
    def _parse_api_keys(cls, raw_value: str) -> dict[str, str]:
        parsed: dict[str, str] = {}
        for item in raw_value.split(","):
            token = item.strip()
            if not token:
                continue
            if ":" in token:
                key, role = token.split(":", 1)
                parsed[key.strip()] = cls._normalize_role(role)
            else:
                parsed[token] = "admin"
        return parsed

    @staticmethod
    def _safe_metadata(metadata: Mapping[str, Any]) -> dict[str, Any]:
        safe: dict[str, Any] = {}
        for key, value in metadata.items():
            if key.lower() in {"api_key", "authorization", "password", "token"}:
                safe[key] = "***"
            elif isinstance(value, (str, int, float, bool)) or value is None:
                safe[key] = value if not isinstance(value, str) else value[:240]
            elif isinstance(value, list):
                safe[key] = value[:8]
            elif isinstance(value, dict):
                safe[key] = {str(k): str(v)[:120] for k, v in list(value.items())[:8]}
            else:
                safe[key] = str(value)[:240]
        return safe

    @staticmethod
    def _bool_env(name: str, default: bool) -> bool:
        raw_value = os.environ.get(name)
        if raw_value is None:
            return default
        return raw_value.strip().lower() in {"1", "true", "yes", "on"}

    @staticmethod
    def _int_env(name: str, default: int) -> int:
        try:
            return int(os.environ.get(name, str(default)))
        except ValueError:
            return default
