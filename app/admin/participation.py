"""One active-round snapshot per API worker, shared by authenticated admins."""

from datetime import datetime, timezone
from threading import Lock
from time import monotonic

from pydantic import BaseModel

from app.admin.applications import unique_applications
from app.db.repository import ApplicationsRepository, AttemptsRepository


class QuizStarts(BaseModel):
    cycle: int
    round_number: int | None
    total: int
    by_domain: dict[str, int]
    counted_at: datetime | None = None


class ParticipationCache:
    def __init__(self, ttl_seconds: int = 60):
        self._ttl = ttl_seconds
        self._lock = Lock()
        self._snapshot: QuizStarts | None = None
        self._expires = 0.0

    def clear(self) -> None:
        with self._lock:
            self._snapshot = None

    def get(
        self, cycle: int, number: int, applications: ApplicationsRepository, attempts: AttemptsRepository,
    ) -> QuizStarts:
        # Hold the lock through a miss so concurrent dashboards share the same batch read.
        with self._lock:
            previous = self._snapshot
            if (previous and previous.cycle == cycle and previous.round_number == number
                    and monotonic() < self._expires):
                return previous

            records = applications.get_applications_by_cycle(cycle)
            started = attempts.started_applications(cycle, number, {app.id for app in records})
            students: set[str] = set()
            domains: dict[str, set[str]] = {}
            for app in unique_applications(records, started).values():
                students.add(app.user_id)
                domains.setdefault(app.domain_code, set()).add(app.user_id)
            self._snapshot = QuizStarts(
                cycle=cycle, round_number=number, total=len(students),
                by_domain={code: len(ids) for code, ids in domains.items()},
                counted_at=datetime.now(timezone.utc),
            )
            self._expires = monotonic() + self._ttl
            return self._snapshot
