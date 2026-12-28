"""Admin controls for the enrollment cycle and portal availability."""

from datetime import datetime

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel

from app.admin.errors import http_errors
from app.admin.flags import FlagUpdate, update_flags
from app.auth.dependencies import read_or_god
from app.config import Settings, get_settings
from app.db.models.app_flags import AppFlags
from app.db.repository import ConfigRepository, ResponsesRepository, ResultsRepository, RoundsRepository
from app.dependencies import get_config_repository, get_responses_repository, get_results_repository, get_rounds_repository

router = APIRouter(
    prefix="/admin",
    tags=["admin-flags"],
    dependencies=[Depends(read_or_god)],
)


class FlagSnapshot(BaseModel):
    """The effective settings. Timestamps are absent until the first write."""

    current_cycle: int
    published_rounds: str
    quiz_grace_seconds: int
    enrollment_open: bool
    domain_selection_enabled: bool
    created_at: datetime | None = None
    last_modified_at: datetime | None = None


@router.get("/flags", response_model=FlagSnapshot, summary="Read enrollment flags")
def read_flags_endpoint(
    settings: Settings = Depends(get_settings),
    config: ConfigRepository = Depends(get_config_repository),
) -> FlagSnapshot:
    """Read the saved flags or the active defaults without initializing storage."""
    with http_errors():
        stored = config.get_app_flags()
        return FlagSnapshot.model_validate(stored or settings, from_attributes=True)


@router.put("/flags", response_model=AppFlags, summary="Update enrollment flags")
def update_flags_endpoint(
    payload: FlagUpdate,
    if_match: str | None = Header(default=None, description="Last saved timestamp, or initial before the first save"),
    settings: Settings = Depends(get_settings),
    config: ConfigRepository = Depends(get_config_repository),
    rounds: RoundsRepository = Depends(get_rounds_repository),
    results: ResultsRepository = Depends(get_results_repository),
    responses: ResponsesRepository = Depends(get_responses_repository),
) -> AppFlags:
    """Persist the supplied flags and return the complete configuration.

    Publish only closed rounds with scored, finalized results. Supply a list or
    comma-separated string. Changing cycle clears the previous publication list.
    """
    with http_errors():
        return update_flags(payload, settings, config, rounds, results, if_match, responses)
