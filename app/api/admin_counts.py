"""Aggregate profile totals and active round participation for the admin dashboard."""

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.admin.applications import unique_applications
from app.admin.errors import http_errors
from app.auth.dependencies import get_current_admin
from app.config import Settings
from app.db import DatabaseError
from app.db.repository import AdminsRepository, ApplicationsRepository, AttemptsRepository, RoundsRepository
from app.dependencies import (
    get_admins_repository, get_applications_repository, get_attempts_repository,
    get_rounds_repository, get_runtime_settings,
)

router = APIRouter(
    prefix="/admin",
    tags=["admin-counts"],
    dependencies=[Depends(get_current_admin)],
)


class ProfileCounts(BaseModel):
    students: int
    admins: int


class QuizStarts(BaseModel):
    cycle: int
    round_number: int | None
    total: int
    by_domain: dict[str, int]


@router.get("/counts", response_model=ProfileCounts, summary="Count student and admin profiles")
def profile_counts(admins: AdminsRepository = Depends(get_admins_repository)):
    """Return global profile totals, independent of the current enrollment cycle."""
    try:
        return admins.profile_counts()
    except DatabaseError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "database_unavailable") from exc


@router.get("/counts/quiz-starts", summary="Count unique students who started the active round")
def quiz_starts(
    settings: Settings = Depends(get_runtime_settings),
    rounds: RoundsRepository = Depends(get_rounds_repository),
    applications: ApplicationsRepository = Depends(get_applications_repository),
    attempts: AttemptsRepository = Depends(get_attempts_repository),
) -> QuizStarts:
    """Count each student once per parent domain and once overall, even before their first answer."""
    with http_errors():
        cycle = settings.current_cycle
        active = rounds.get_active_round(cycle)
        if active is None:
            return QuizStarts(cycle=cycle, round_number=None, total=0, by_domain={})
        records = applications.get_applications_by_cycle(cycle)
        started = attempts.started_applications(cycle, active.number, {app.id for app in records})
        students: set[str] = set()
        domains: dict[str, set[str]] = {}
        for app in unique_applications(records, started).values():
            students.add(app.user_id)
            domains.setdefault(app.domain_code, set()).add(app.user_id)
        return QuizStarts(
            cycle=cycle, round_number=active.number, total=len(students),
            by_domain={code: len(ids) for code, ids in domains.items()},
        )
