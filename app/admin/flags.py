"""Validation and request-local settings for the enrollment flags."""

from __future__ import annotations

import re
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app import activity
from app.admin.errors import AdminConflict, AdminResourceNotFound
from app.admin.grading import result_is_stale
from app.config import Settings
from app.db import ConditionFailedError
from app.db.models import ResultStatus, RoundStatus
from app.db.models.app_flags import AppFlags
from app.db.repository import ConfigRepository, ResponsesRepository, ResultsRepository, RoundsRepository

RoundNumber = Annotated[int, Field(ge=1, le=99)]


class FlagUpdate(BaseModel):
    """Omit a flag to leave it unchanged. Use [] or an empty string to unpublish all rounds."""

    model_config = ConfigDict(extra="forbid", strict=True, json_schema_extra={"minProperties": 1})

    current_cycle: int | None = Field(default=None, ge=1000, le=9999)
    published_rounds: str | list[RoundNumber] | None = None
    quiz_grace_seconds: int | None = Field(default=None, ge=0, le=2_147_483_647)
    enrollment_open: bool | None = None
    domain_selection_enabled: bool | None = None

    @field_validator("published_rounds")
    @classmethod
    def normalize_rounds(cls, value: str | list[int] | None) -> str | None:
        if value is None:
            return None
        if isinstance(value, str):
            if not value.strip():
                return ""
            parts = [part.strip() for part in value.split(",")]
            if any(not re.fullmatch(r"[0-9]{1,2}", part) or int(part) == 0 for part in parts):
                raise ValueError("Round numbers must be between 1 and 99")
            value = [int(part) for part in parts]
        return ",".join(map(str, dict.fromkeys(value)))

    @model_validator(mode="after")
    def require_changes(self) -> FlagUpdate:
        if not self.model_fields_set or any(getattr(self, name) is None for name in self.model_fields_set):
            raise ValueError("Provide at least one flag and omit unchanged flags instead of sending null")
        return self


def with_app_flags(settings: Settings, flags: AppFlags | None) -> Settings:
    """Create a consistent snapshot for the request without mutating the cached defaults."""
    if flags is None:
        return settings
    return settings.model_copy(update=flags.model_dump(include=set(FlagUpdate.model_fields)))


def update_flags(
    payload: FlagUpdate,
    settings: Settings,
    config: ConfigRepository,
    rounds: RoundsRepository,
    results: ResultsRepository,
    if_match: str | None,
    responses: ResponsesRepository,
) -> AppFlags:
    defaults = settings.model_dump(include=set(FlagUpdate.model_fields))
    changes = payload.model_dump(exclude_unset=True)
    stored = config.get_app_flags()
    if if_match is None and changes.keys().isdisjoint({"published_rounds", "current_cycle"}):
        # Keep the repository's partial update and concurrent initialization semantics.
        previous = with_app_flags(settings, stored)
        saved = config.patch_app_flags(changes, defaults)
        activity.record("settings", "settings_updated", "Enrollment settings", cycle=saved.current_cycle,
                        before={k: getattr(previous, k) for k in changes}, after=changes)
        return saved

    if if_match is not None:
        version = stored.model_dump(mode="json")["last_modified_at"] if stored else "initial"
        if if_match.strip('"') != version:
            raise AdminConflict("flags_changed")

    current = with_app_flags(settings, stored)
    if changes.get("current_cycle", current.current_cycle) != current.current_cycle:
        if changes.get("published_rounds"):
            raise AdminConflict("change_cycle_before_publishing")
        # Round numbers are local to a cycle. Never publish the same numbers in the new year.
        changes["published_rounds"] = ""

    checks = []
    for value in changes.get("published_rounds", "").split(","):
        if not value:
            continue
        number = int(value)
        record = rounds.get_round(current.current_cycle, number)
        if record is None:
            raise AdminResourceNotFound("round_not_found")
        if record.status != RoundStatus.CLOSED:
            raise AdminConflict("round_not_closed")
        if record.grading_in_progress:
            raise AdminConflict("grading_in_progress")
        if record.cutoff_in_progress:
            raise AdminConflict(f"Complete the {record.cutoff_in_progress} cutoff before publishing.")
        scores = results.get_latest_results_for_round(current.current_cycle, number)
        if not scores:
            raise AdminConflict("round_has_no_results")
        for score in scores:
            answers = responses.get_responses_from_application(current.current_cycle, number, score.application_id, consistent_read=True)
            if score.written_pending or score.mcq_pending or result_is_stale(score, answers):
                raise AdminConflict("stale_or_incomplete_results")
        if any(score.status == ResultStatus.PENDING for score in scores):
            raise AdminConflict("round_has_pending_results")
        # One check per round, regardless of the number of applicants.
        checks.append(rounds.check_revision(record))

    try:
        next_settings = current.model_copy(update=changes)
        was = set(current.published_round_list)
        now = set(next_settings.published_round_list)
        affected = sorted(was ^ now)
        action = "settings_updated"
        if affected and current.current_cycle == next_settings.current_cycle:
            action = "publication_changed" if was - now and now - was else (
                "results_published" if now - was else "results_unpublished"
            )
        activity.record(
            "settings", action, "Enrollment settings", cycle=current.current_cycle,
            number=affected[0] if len(affected) == 1 else None,
            before={k: getattr(current, k) for k in changes}, after=changes,
            **({"rounds": affected} if affected else {}),
        )
        return config.save_checked_flags(stored, defaults, changes, checks)
    except ConditionFailedError as exc:
        raise AdminConflict("flags_changed") from exc
