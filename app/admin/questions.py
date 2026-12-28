"""Question management rules for admins."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from pydantic import ValidationError

from app import activity
from app.admin.errors import AdminConflict, AdminInvalidInput, AdminResourceNotFound
from app.admin.rounds import get_round
from app.admin.schemas import QuestionCreate, QuestionUpdate
from app.db import ConditionFailedError
from app.db.models import Question, RoundStatus
from app.db.repository import DomainsRepository, QuestionsRepository, RoundsRepository


def require_subdomain(code: str, domains: DomainsRepository) -> None:
    """Raise ``AdminResourceNotFound`` unless the subdomain is in the catalog."""
    if all(subdomain.code != code for subdomain in domains.get_subdomains()):
        raise AdminResourceNotFound("subdomain_not_found")


def _build_question(**fields: Any) -> Question:
    """Build a question, reporting broken MCQ or timing rules as invalid input."""
    try:
        return Question(**fields)
    except ValidationError as exc:
        raise AdminInvalidInput(exc.errors()[0]["msg"]) from exc


def list_questions(
    cycle: int,
    round_number: int | None,
    subdomain_code: str | None,
    rounds: RoundsRepository,
    questions: QuestionsRepository,
    domains: DomainsRepository,
) -> list[Question]:
    """List the cycle's questions, optionally for one round and/or subdomain."""
    numbers = (
        [round_number]
        if round_number is not None
        else [round_.number for round_ in rounds.get_rounds(cycle)]
    )
    codes = (
        [subdomain_code]
        if subdomain_code is not None
        else sorted({subdomain.code for subdomain in domains.get_subdomains()})
    )
    found: list[Question] = []
    for number in numbers:
        for code in codes:
            pool = questions.get_questions_for_subdomain(cycle, number, code)
            found.extend(sorted(pool, key=lambda question: question.created_at))
    return found


def get_question(
    cycle: int,
    round_number: int,
    subdomain_code: str,
    question_id: str,
    questions: QuestionsRepository,
) -> Question:
    """Return a question, raising ``AdminResourceNotFound`` if it is missing."""
    question = questions.get_question(cycle, round_number, subdomain_code, question_id)
    if question is None:
        raise AdminResourceNotFound("question_not_found")
    return question


def create_question(
    cycle: int,
    payload: QuestionCreate,
    rounds: RoundsRepository,
    questions: QuestionsRepository,
    domains: DomainsRepository,
) -> Question:
    """Create a question with a generated ID in an existing round and subdomain."""
    get_round(cycle, payload.round, rounds)
    require_subdomain(payload.subdomain, domains)
    now = datetime.now(timezone.utc)
    question = _build_question(
        id=uuid4().hex,
        cycle=cycle,
        round_number=payload.round,
        subdomain_code=payload.subdomain,
        created_at=now,
        last_modified_at=now,
        **payload.model_dump(exclude={"round", "subdomain"}),
    )
    activity.record("questions", "question_added", question.id, cycle=cycle,
                    number=payload.round, subdomain=payload.subdomain,
                    after=question.model_dump(mode="json", include={"type", "timed", "time_seconds"}))
    return questions.create_question(question)


def update_question(
    cycle: int,
    round_number: int,
    subdomain_code: str,
    question_id: str,
    payload: QuestionUpdate,
    questions: QuestionsRepository,
) -> Question:
    """Replace a question's content; its round and subdomain stay the same."""
    current = get_question(cycle, round_number, subdomain_code, question_id, questions)
    question = _build_question(
        id=current.id,
        cycle=cycle,
        round_number=round_number,
        subdomain_code=subdomain_code,
        created_at=current.created_at,
        last_modified_at=current.last_modified_at,
        **payload.model_dump(),
    )
    try:
        # Never copy question bodies, options or the answer key to the audit trail.
        visible = {"type", "timed", "time_seconds"}
        fields = [k for k in ("question", "options", "correct") if getattr(current, k) != getattr(question, k)]
        activity.record(
            "questions", "question_updated", question_id, cycle=cycle, number=round_number,
            subdomain=subdomain_code, before=current.model_dump(mode="json", include=visible),
            after=question.model_dump(mode="json", include=visible),
            **({"fields": fields} if fields else {}),
        )
        return questions.update_question(question)
    except ConditionFailedError as exc:
        raise AdminResourceNotFound("question_not_found") from exc


def delete_question(
    cycle: int,
    round_number: int,
    subdomain_code: str,
    question_id: str,
    rounds: RoundsRepository,
    questions: QuestionsRepository,
) -> None:
    """Delete a question while its round is a draft.

    Later than that, the question may already be assigned to an attempt.
    """
    if get_round(cycle, round_number, rounds).status is not RoundStatus.DRAFT:
        raise AdminConflict("round_not_draft")
    try:
        activity.record("questions", "question_deleted", question_id, cycle=cycle,
                        number=round_number, subdomain=subdomain_code)
        questions.delete_question(cycle, round_number, subdomain_code, question_id)
    except ConditionFailedError as exc:
        raise AdminResourceNotFound("question_not_found") from exc
