from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
from threading import Lock, Thread
from typing import Any
from uuid import uuid4


class JobManager:
    def __init__(self, data_plane: Any | None = None) -> None:
        self.data_plane = data_plane
        self._jobs: dict[str, dict[str, Any]] = {}
        self._lock = Lock()

    def create(
        self,
        kind: str,
        title: str,
        runner: Callable[[dict[str, Any]], dict[str, Any]],
        knowledge_version: str = "",
    ) -> dict[str, Any]:
        now = _now()
        job = {
            "job_id": f"job-{uuid4().hex[:12]}",
            "kind": kind,
            "title": title,
            "status": "pending",
            "knowledge_version": knowledge_version,
            "error": "",
            "result": {},
            "created_at": now,
            "updated_at": now,
        }
        self._save(job)
        thread = Thread(target=self._run, args=(job["job_id"], runner), daemon=True)
        thread.start()
        return dict(job)

    def list(self, limit: int = 80) -> dict[str, Any]:
        jobs: dict[str, dict[str, Any]] = {}
        if self.data_plane:
            for job in self.data_plane.list_jobs(limit=limit):
                jobs[str(job.get("job_id"))] = job
        with self._lock:
            for job_id, job in self._jobs.items():
                jobs[job_id] = dict(job)
        ordered = sorted(jobs.values(), key=lambda item: item.get("updated_at", ""), reverse=True)
        limited = ordered[: max(1, min(limit, 300))]
        return {"count": len(limited), "jobs": limited}

    def get(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            if job_id in self._jobs:
                return dict(self._jobs[job_id])
        if self.data_plane:
            return self.data_plane.get_job(job_id)
        return None

    def _run(self, job_id: str, runner: Callable[[dict[str, Any]], dict[str, Any]]) -> None:
        job = self.get(job_id)
        if not job:
            return
        job["status"] = "running"
        job["updated_at"] = _now()
        self._save(job)
        try:
            result = runner(dict(job))
            job["status"] = "success"
            job["result"] = result or {}
            job["error"] = ""
        except Exception as exc:  # noqa: BLE001
            job["status"] = "failed"
            job["error"] = str(exc)[:500]
        job["updated_at"] = _now()
        self._save(job)

    def _save(self, job: dict[str, Any]) -> None:
        with self._lock:
            self._jobs[job["job_id"]] = dict(job)
        if self.data_plane:
            self.data_plane.record_job(dict(job))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()
