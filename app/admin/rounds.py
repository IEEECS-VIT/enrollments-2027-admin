"""Round management rules for admins."""

from __future__ import annotations

from datetime import datetime, timezone

from app import activity
from app.admin.errors import AdminConflict, AdminResourceNotFound
from app.config import Settings
from app.db import ConditionFailedError
from app.db.models import Round, RoundStatus
from app.db.repository import DomainsRepository, QuestionsRepository, RoundsRepository, RoundQuestionConfigRepository

# A round that has left draft may hold applicant activity, so it never returns.
_ALLOWED_TRANSITIONS = {
    RoundStatus.DRAFT: {RoundStatus.ACTIVE},
    RoundStatus.ACTIVE: {RoundStatus.CLOSED},
    RoundStatus.CLOSED: {RoundStatus.ACTIVE},
}


def get_round(cycle: int, number: int, rounds: RoundsRepository) -> Round:
    """Return a round, raising ``AdminResourceNotFound`` if it is missing."""
    round_ = rounds.get_round(cycle, number)
    if round_ is None:
        raise AdminResourceNotFound("round_not_found")
    return round_


def create_round(cycle: int, number: int, rounds: RoundsRepository) -> Round:
    """Create a round as a draft."""
    now = datetime.now(timezone.utc)
    try:
        activity.record("rounds", "round_created", f"Round {number}", cycle=cycle, number=number,
                        after={"status": "draft"})
        return rounds.create_round(
            Round(cycle=cycle, number=number, created_at=now, last_modified_at=now)
        )
    except ConditionFailedError as exc:
        raise AdminConflict("round_already_exists") from exc


def update_round_status(
    settings: Settings, number: int, status: RoundStatus, rounds: RoundsRepository,
    *, grade_mcqs: bool = False,
) -> Round:
    """Move a round through draft -> active -> closed, or reopen a closed round.

    Check legacy active rounds here. The transaction also reserves the active
    slot so simultaneous requests for different rounds cannot both succeed.
    """
    cycle = settings.current_cycle
    round_ = get_round(cycle, number, rounds)
    if grade_mcqs and (round_.status is RoundStatus.DRAFT or status is not round_.status):
        raise AdminConflict("round_not_reviewable")
    if round_.grading_in_progress and status is not round_.status:
        raise AdminConflict("grading_in_progress")
    if round_.status is status:
        if grade_mcqs:
            if number in settings.published_round_list:
                raise AdminConflict("round_published")
            if round_.cutoff_in_progress:
                raise AdminConflict("cutoff_in_progress")
            return rounds.save_review(round_, settings.published_rounds, grading=True)
        return round_
    if status not in _ALLOWED_TRANSITIONS[round_.status]:
        raise AdminConflict("invalid_status_transition")
    if number in settings.published_round_list:
        raise AdminConflict("round_published")
    if round_.cutoff_in_progress:
        raise AdminConflict(f"Finish or retry the {round_.cutoff_in_progress} cutoff first.")
    if status is RoundStatus.ACTIVE and any(
        other.status is RoundStatus.ACTIVE for other in rounds.get_rounds(cycle)
    ):
        raise AdminConflict("another_round_active")

    try:
        activity.record("rounds", "round_status_changed", f"Round {number}", cycle=cycle, number=number,
                        before={"status": round_.status.value}, after={"status": status.value})
        return rounds.save_review(
            round_, settings.published_rounds, status=status,
        )
    except ConditionFailedError as exc:
        raise AdminConflict("round_changed") from exc


def delete_round(
    cycle: int,
    number: int,
    rounds: RoundsRepository,
    questions: QuestionsRepository,
    domains: DomainsRepository,
    configs: RoundQuestionConfigRepository,
) -> None:
    """Delete a draft round that has no questions."""
    round_ = get_round(cycle, number, rounds)
    if round_.status is not RoundStatus.DRAFT:
        raise AdminConflict("round_not_draft")
    for code in {subdomain.code for subdomain in domains.get_subdomains()}:
        if questions.get_questions_for_subdomain(cycle, number, code):
            raise AdminConflict("round_has_questions")
    if configs.get_configs_for_round(cycle, number):
        raise AdminConflict("round_has_configurations")
    try:
        activity.record("rounds", "round_deleted", f"Round {number}", cycle=cycle, number=number,
                        before={"status": round_.status.value})
        rounds.delete_round(cycle, number, round_.last_modified_at)
    except ConditionFailedError as exc:
        raise AdminConflict("round_not_draft") from exc
