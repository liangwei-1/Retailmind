from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from threading import Lock
from typing import Any
from uuid import uuid4


@dataclass
class ConversationMessage:
    role: str
    content: str
    created_at: str
    metadata: dict[str, Any] = field(default_factory=dict)


class ConversationStore:
    def __init__(self, max_messages: int = 24, data_plane: Any | None = None) -> None:
        self.max_messages = max_messages
        self.data_plane = data_plane
        self._sessions: dict[str, list[ConversationMessage]] = defaultdict(list)
        self._lock = Lock()

    def ensure_session(self, session_id: str | None = None) -> str:
        if session_id:
            with self._lock:
                self._sessions.setdefault(session_id, [])
            return session_id
        session_id = uuid4().hex
        with self._lock:
            self._sessions[session_id] = []
        return session_id

    def append(
        self,
        session_id: str,
        role: str,
        content: str,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        message = ConversationMessage(
            role=role,
            content=content,
            created_at=datetime.now(timezone.utc).isoformat(),
            metadata=metadata or {},
        )
        with self._lock:
            history = self._sessions.setdefault(session_id, [])
            history.append(message)
            if len(history) > self.max_messages:
                del history[: len(history) - self.max_messages]
        if self.data_plane:
            self.data_plane.record_conversation_message(
                session_id=session_id,
                role=role,
                content=content,
                created_at=message.created_at,
                metadata=message.metadata,
            )

    def history(self, session_id: str, limit: int = 8) -> list[dict[str, Any]]:
        with self._lock:
            messages = list(self._sessions.get(session_id, []))[-limit:]
        if not messages and self.data_plane:
            persisted = self.data_plane.fetch_conversation_history(
                session_id,
                limit=max(limit, self.max_messages),
            )
            messages = [
                ConversationMessage(
                    role=str(item.get("role") or ""),
                    content=str(item.get("content") or ""),
                    created_at=str(item.get("created_at") or ""),
                    metadata=item.get("metadata") or {},
                )
                for item in persisted
            ]
            with self._lock:
                self._sessions[session_id] = messages[-self.max_messages :]
            messages = messages[-limit:]
        return [
            {
                "role": message.role,
                "content": message.content,
                "created_at": message.created_at,
                "metadata": message.metadata,
            }
            for message in messages
        ]

    def summary(self, session_id: str) -> dict[str, Any]:
        history = self.history(session_id, limit=self.max_messages)
        return {
            "session_id": session_id,
            "message_count": len(history),
            "history": history,
        }
