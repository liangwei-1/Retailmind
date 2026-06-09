from __future__ import annotations

from dataclasses import asdict, dataclass
from time import perf_counter
from typing import Any
from uuid import uuid4


@dataclass
class TraceSpan:
    name: str
    status: str
    duration_ms: float
    attributes: dict[str, Any]


class TraceSession:
    def __init__(self, session_id: str, user_id: str = "anonymous") -> None:
        self.trace_id = uuid4().hex[:16]
        self.session_id = session_id
        self.user_id = user_id
        self.spans: list[TraceSpan] = []

    def record(self, name: str, started_at: float, status: str = "ok", **attributes: Any) -> None:
        self.spans.append(
            TraceSpan(
                name=name,
                status=status,
                duration_ms=round((perf_counter() - started_at) * 1000, 2),
                attributes=self._safe_attributes(attributes),
            )
        )

    def snapshot(self) -> dict[str, Any]:
        total_ms = round(sum(span.duration_ms for span in self.spans), 2)
        return {
            "trace_id": self.trace_id,
            "session_id": self.session_id,
            "user_id": self.user_id,
            "total_ms": total_ms,
            "spans": [asdict(span) for span in self.spans],
        }

    @staticmethod
    def _safe_attributes(attributes: dict[str, Any]) -> dict[str, Any]:
        safe: dict[str, Any] = {}
        for key, value in attributes.items():
            if isinstance(value, (str, int, float, bool)) or value is None:
                safe[key] = value
            elif isinstance(value, list):
                safe[key] = value[:8]
            elif isinstance(value, dict):
                safe[key] = {str(k): str(v)[:120] for k, v in list(value.items())[:8]}
            else:
                safe[key] = str(value)[:120]
        return safe
