from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.db.models import Job, utcnow


@dataclass
class JobState:

    id: str
    kind: str
    label: str
    movie_id: int | None = None
    state: str = "queued"
    stage: str = "en file d'attente"
    completed_units: int = 0
    total_units: int = 0
    fingerprints: int = 0
    frames_decoded: int = 0
    pids: set[int] = field(default_factory=set)
    created_at: datetime = field(default_factory=utcnow)
    started_at: datetime | None = None
    finished_at: datetime | None = None
    error: str | None = None
    cancel_requested: bool = False
    force: bool = False
    search_id: str | None = None
    details: dict[str, Any] = field(default_factory=dict)
    done: threading.Event = field(default_factory=threading.Event, repr=False)

    @property
    def progress(self) -> float:
        if self.total_units:
            return self.completed_units / self.total_units
        return 1.0 if self.state == "completed" else 0.0

    def to_dict(self) -> dict:
        end = self.finished_at or utcnow()
        return {
            "id": self.id, "kind": self.kind, "label": self.label, "movie_id": self.movie_id, "state": self.state,
            "stage": self.stage, "completed_units": self.completed_units, "total_units": self.total_units,
            "progress": round(self.progress, 4), "fingerprints": self.fingerprints,
            "frames_decoded": self.frames_decoded, "workers_used": len(self.pids), "worker_pids": sorted(self.pids),
            "created_at": self.created_at.isoformat() + "Z",
            "started_at": self.started_at.isoformat() + "Z" if self.started_at else None,
            "finished_at": self.finished_at.isoformat() + "Z" if self.finished_at else None,
            "elapsed_ms": int((end - self.started_at).total_seconds() * 1000) if self.started_at else None,
            "error": self.error, "cancel_requested": self.cancel_requested, "search_id": self.search_id,
            "details": dict(self.details),
        }


def job_row_to_dict(row: Job) -> dict:
    pids = json.loads(row.worker_pids or "[]")
    elapsed = None
    if row.started_at:
        elapsed = int(((row.finished_at or utcnow()) - row.started_at).total_seconds() * 1000)
    details = json.loads(row.details_json or "{}")
    return {
        "id": row.id, "kind": row.kind, "label": row.label, "movie_id": row.movie_id, "state": row.state,
        "stage": row.stage, "completed_units": row.completed_units, "total_units": row.total_units,
        "progress": round(row.completed_units / row.total_units, 4) if row.total_units else
        (1.0 if row.state == "completed" else 0.0),
        "fingerprints": row.fingerprints_count, "frames_decoded": row.frames_decoded,
        "workers_used": len(pids), "worker_pids": pids,
        "created_at": row.created_at.isoformat() + "Z",
        "started_at": row.started_at.isoformat() + "Z" if row.started_at else None,
        "finished_at": row.finished_at.isoformat() + "Z" if row.finished_at else None,
        "elapsed_ms": elapsed, "error": row.error, "cancel_requested": False,
        "search_id": details.get("search_id"), "details": details,
    }
