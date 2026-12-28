"""Admin-only candidate directory grouped by student."""

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel

from app import activity
from app.admin import candidates as service
from app.admin.candidate_export import Selection, contacts_csv, selected_contacts
from app.admin.candidates import Candidate
from app.admin.errors import http_errors
from app.admin.pagination import CodeFilter, Identifier, Page, PageParams
from app.auth.dependencies import get_current_admin, require_god
from app.config import Settings
from app.db.models import ApplicationStatus
from app.db.repository import (
    ApplicationsRepository, DomainsRepository, ResultsRepository,
    RoundsRepository, UsersRepository,
)
from app.dependencies import (
    get_applications_repository,
    get_domains_repository,
    get_results_repository,
    get_rounds_repository,
    get_runtime_settings,
    get_users_repository,
)

router = APIRouter(
    prefix="/admin/candidates",
    tags=["admin-candidates"],
    dependencies=[Depends(get_current_admin)],
)


@router.get("", response_model=Page[Candidate], summary="List current candidates by student")
def list_candidates(
    domain: CodeFilter = None,
    subdomain: CodeFilter = None,
    status: ApplicationStatus | None = None,
    params: PageParams = Depends(),
    settings: Settings = Depends(get_runtime_settings),
    applications: ApplicationsRepository = Depends(get_applications_repository),
    users: UsersRepository = Depends(get_users_repository),
) -> dict:
    """Return one row per student with matching applications, ordered by user ID.

    Search includes profile details. Filters apply to each application before
    grouping, so the total counts students and each row contains only matches.
    """
    with http_errors():
        return service.list_candidates(
            settings.current_cycle, params, applications, users, domain, subdomain, status
        )


class ExportPreview(BaseModel):
    students: int
    rows: int
    missing_profiles: int


@router.get(
    "/export", dependencies=[Depends(require_god)], response_model=ExportPreview,
    responses={200: {"content": {"text/csv": {"schema": {"type": "string"}}}}},
)
def export_candidates(
    response: Response,
    selection: Selection,
    round_number: int | None = Query(None, alias="round", ge=1),
    domain: CodeFilter = None,
    subdomain: CodeFilter = None,
    preview: bool = False,
    settings: Settings = Depends(get_runtime_settings),
    applications: ApplicationsRepository = Depends(get_applications_repository),
    results: ResultsRepository = Depends(get_results_repository),
    rounds: RoundsRepository = Depends(get_rounds_repository),
    users: UsersRepository = Depends(get_users_repository),
    domains: DomainsRepository = Depends(get_domains_repository),
):
    """Preview or download contacts. Qualified exports require a published round."""
    with http_errors():
        cycle = settings.current_cycle
        tracks, profiles = selected_contacts(
            settings, selection, round_number, domain, subdomain, applications, results, rounds, users
        )
        response.headers["Cache-Control"] = "private, no-store"
        if preview:
            return ExportPreview(
                students=len(profiles),
                rows=sum(uid in profiles for _, _, uid in tracks),
                missing_profiles=len({uid for _, _, uid in tracks if uid not in profiles}),
            )
        activity.record(
            "exports", "contacts_exported", selection, cycle=cycle, number=round_number,
            subdomain=subdomain, domain=activity.safe_text(domain) if domain else "All",
            students=len(profiles), rows=sum(uid in profiles for _, _, uid in tracks),
            missing_profiles=len({uid for _, _, uid in tracks if uid not in profiles}),
        )
        suffix = f"-round-{round_number}" if round_number else ""
        return Response(
            contacts_csv(tracks, profiles, domains), media_type="text/csv",
            headers={
                "Cache-Control": "private, no-store",
                "Content-Disposition": f'attachment; filename="students-{cycle}-{selection}{suffix}.csv"',
            },
        )


@router.get(
    "/{user_id}",
    response_model=Candidate,
    summary="Review a candidate's profile and applications",
)
def get_candidate(
    user_id: Identifier,
    settings: Settings = Depends(get_runtime_settings),
    applications: ApplicationsRepository = Depends(get_applications_repository),
    users: UsersRepository = Depends(get_users_repository),
) -> Candidate:
    """Include all applications in the current cycle, even if the profile is missing.

    Preloaded students who have yet to apply have an empty applications list.
    """
    with http_errors():
        return service.get_candidate(settings.current_cycle, user_id, applications, users)
