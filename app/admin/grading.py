"""Score the questions assigned to an attempt. Never expose the key to students."""

from datetime import datetime, timedelta, timezone
import hashlib
import json

from pydantic import BaseModel

from app import activity
from app.admin.applications import unique_applications
from app.config import Settings
from app.db.models import Question, QuestionType, Response, ResultStatus, Round, RoundResult
from app.db.repository import (
    ApplicationsRepository, AttemptsRepository, QuestionsRepository,
    ResponsesRepository, ResultsRepository, RoundsRepository,
)


class McqGrade(BaseModel):
    earned: int
    possible: int
    written_questions: int


def answer_revision(answers: list[Response]) -> str:
    """Identify the answer set observed by a reviewer or grading run."""
    data = [(a.id, a.response, a.last_modified_at.isoformat()) for a in sorted(answers, key=lambda a: a.id)]
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def evaluation_available_at(answers: list[Response]) -> datetime | None:
    return max(a.last_modified_at for a in answers) + timedelta(minutes=30) if answers else None


def result_is_stale(result: RoundResult, answers: list[Response]) -> bool:
    if result.answer_revision is not None:
        return result.answer_revision != answer_revision(answers)
    # Cutoffs may update last_modified_at without reviewing answers.
    return any(answer.last_modified_at > result.created_at for answer in answers)


def calculate_grade(
    assigned: list[str], pool: dict[str, Question], answers: list[Response],
) -> McqGrade | None:
    """Missing questions or unknown assignments need a human review."""
    ids = set(assigned)
    if not ids or not ids.issubset(pool):
        return None
    mcqs = [pool[key] for key in ids if pool[key].type is QuestionType.MCQ]
    if not mcqs:
        return None
    submitted = {answer.id: answer.response for answer in answers}
    return McqGrade(
        earned=sum(submitted.get(question.id) == question.correct for question in mcqs),
        possible=len(mcqs),
        written_questions=len(ids) - len(mcqs),
    )


def grade_round(
    settings: Settings, record: Round, rounds: RoundsRepository,
    applications: ApplicationsRepository, attempts: AttemptsRepository,
    questions: QuestionsRepository, responses: ResponsesRepository, results: ResultsRepository,
) -> tuple[Round, int]:
    """Grade eligible submissions in retryable batches, keeping valid manual totals."""
    cycle, number = record.cycle, record.number
    skipped = graded = 0
    assignments = attempts.round_assignments(cycle, number)
    if assignments:
        owners = unique_applications(applications.get_applications_by_cycle(cycle), set(assignments))
        existing = {r.application_id: r for r in results.get_latest_results_for_round(cycle, number)}
        pools = {}
        ids = list(owners)
        for start in range(0, len(ids), 50):
            pending = []
            batch = {key: assignments[key] for key in ids[start:start + 50]}
            for key, assigned in batch.items():
                answers = responses.get_responses_from_application(cycle, number, key, consistent_read=True)
                previous = existing.get(key)
                app = owners[key]
                code = app.subdomain_code
                if code not in pools:
                    pools[code] = {q.id: q for q in questions.get_questions_for_subdomain(cycle, number, code)}
                grade = calculate_grade(assigned, pools[code], answers)
                if not grade:
                    continue
                available = evaluation_available_at(answers)
                if available is None:
                    continue
                if available > datetime.now(timezone.utc):
                    skipped += 1
                    continue
                stale = previous is not None and result_is_stale(previous, answers)
                if previous and previous.mcq_score is None and not previous.mcq_pending and not stale:
                    continue  # Keep a valid manual override.
                written = previous.written_score if previous and not stale else None
                if not grade.written_questions and written is not None:
                    continue  # Do not discard a human review if the question type changed.
                written_pending = bool(grade.written_questions and written is None)
                if (previous and not stale and previous.mcq_score == grade.earned
                        and previous.written_pending == written_pending):
                    continue  # Preserve cutoff decisions on a retry.
                now = datetime.now(timezone.utc)
                result = RoundResult(
                    cycle=cycle, round_number=number, application_id=key,
                    score=grade.earned + (written or 0), mcq_score=grade.earned,
                    written_score=written, status=ResultStatus.PENDING,
                    written_pending=written_pending,
                    answer_revision=answer_revision(answers),
                    created_at=previous.created_at if previous else now, last_modified_at=now,
                )
                pending.append(results.score_write(result, app.user_id, previous))
            if pending:
                results.save_grades(record, pending)
                graded += len(pending)
    activity.record(
        "evaluation", "mcqs_graded", f"Round {number}", cycle=cycle, number=number,
        graded=graded, skipped=skipped, unchanged=len(assignments) - graded - skipped,
        status="partial" if skipped else "success",
    )
    return rounds.save_review(record, settings.published_rounds), skipped
