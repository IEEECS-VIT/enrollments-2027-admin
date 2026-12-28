"""Review submitted answers and authorize a Round 1 retake."""

from app import activity
from app.admin.applications import (
    ApplicationSummary,
    application_page,
    require_application,
    unique_applications,
)
from app.admin.errors import AdminConflict, AdminResourceNotFound
from datetime import datetime, timezone

from app.admin.grading import McqGrade, evaluation_available_at, result_is_stale
from app.admin.pagination import PageParams
from app.admin.results import review_blocker
from app.admin.rounds import get_round
from app.admin.schemas import AdminQuestionOut
from app.config import Settings
from app.db import ConditionFailedError
from app.db.models import Question, QuestionType, Response, RoundAttempt, RoundResult, RoundStatus
from app.db.repository import (
    ApplicationsRepository,
    AttemptsRepository,
    QuestionsRepository,
    ResponsesRepository,
    ResultsRepository,
    RoundsRepository,
    UsersRepository,
)


class ReviewedAnswer(Response):
    # Keep the submission visible if its question has since been removed.
    question: AdminQuestionOut | None


class ApplicationAnswers(ApplicationSummary):
    responses: list[ReviewedAnswer]
    result: RoundResult | None
    stale: bool = False
    evaluation_available_at: datetime | None = None


class EvaluationDetail(ApplicationAnswers):
    mcq_grade: McqGrade | None
    round_number: int
    round_status: RoundStatus
    published: bool
    can_score: bool
    attempt: RoundAttempt | None
    mcq_grading_required: bool = False
    written_questions: int = 0
    mcq_possible: int = 0


def _review_answers(answers: list[Response], pool: dict[str, Question]) -> list[ReviewedAnswer]:
    return [
        ReviewedAnswer(**answer.model_dump(), question=pool.get(answer.id))
        for answer in sorted(answers, key=lambda r: (r.created_at, r.id))
    ]


def evaluation_detail(
    settings: Settings,
    application_id: str,
    round_id: int,
    applications: ApplicationsRepository,
    rounds: RoundsRepository,
    users: UsersRepository,
    attempts: AttemptsRepository,
    questions: QuestionsRepository,
    responses: ResponsesRepository,
    results: ResultsRepository,
) -> EvaluationDetail:
    """Open exactly one application, including attempts with no submitted answers."""
    cycle = settings.current_cycle
    record = require_application(cycle, application_id, applications)
    review = get_round(cycle, round_id, rounds)
    answers = responses.get_responses_from_application(
        cycle, round_id, application_id, consistent_read=True
    )
    attempt = attempts.get_attempt(cycle, round_id, application_id)
    pool = {
        q.id: q for q in questions.get_questions_for_subdomain(
            cycle, round_id, record.subdomain_code
        )
    } if answers or attempt else {}
    result = results.get_result(cycle, round_id, application_id)
    stale = bool(result and result_is_stale(result, answers))
    available = evaluation_available_at(answers)
    assigned = [pool[qid] for qid in attempt.question_ids if qid in pool] if attempt else []
    mcq_count = sum(q.type is QuestionType.MCQ for q in assigned)
    written_count = len(assigned) - mcq_count
    missing_mcq_grade = bool(mcq_count and not written_count and (not result or stale))
    grade = McqGrade(earned=result.mcq_score, possible=mcq_count,
                     written_questions=len(assigned) - mcq_count) if mcq_count and result and not stale and result.mcq_score is not None else None
    return EvaluationDetail(
        **record.model_dump(),
        user=users.get_user(record.user_id),
        round_number=round_id,
        round_status=review.status,
        published=round_id in settings.published_round_list,
        can_score=review_blocker(settings, review) is None and not missing_mcq_grade and (available is None or available <= datetime.now(timezone.utc)),
        attempt=attempt,
        mcq_grade=grade,
        responses=_review_answers(answers, pool),
        result=None if stale else result,
        stale=stale,
        evaluation_available_at=available,
        mcq_grading_required=missing_mcq_grade,
        written_questions=written_count,
        mcq_possible=mcq_count,
    )


def list_responses(
    cycle: int,
    round_id: int,
    user_id: str | None,
    subdomain: str | None,
    scored: bool | None,
    params: PageParams,
    applications: ApplicationsRepository,
    rounds: RoundsRepository,
    users: UsersRepository,
    questions: QuestionsRepository,
    responses: ResponsesRepository,
    results: ResultsRepository,
) -> dict:
    """Paginate applications with submissions, keeping each answer set intact."""
    get_round(cycle, round_id, rounds)
    records = applications.get_applications_by_cycle(cycle)
    selected_ids = {
        app.id for app in records
        if (user_id is None or app.user_id == user_id)
        and (subdomain is None or app.subdomain_code == subdomain)
    }
    if not selected_ids:
        return application_page([], params, users, status=None)
    response_ids = None
    if user_id:
        # A student's few application partitions can be queried without a table scan.
        grouped = {
            app_id: responses.get_responses_from_application(
                cycle, round_id, app_id, consistent_read=True
            )
            for app_id in selected_ids
        }
        submitted_ids = {app_id for app_id, answers in grouped.items() if answers}
    else:
        response_ids = responses.get_round_response_ids(cycle, round_id)
        submitted_ids = selected_ids.intersection(response_ids)
    submitted = unique_applications(records, submitted_ids)
    # A score of zero counts as reviewed, even before its cutoff is applied.
    scores = {
        result.application_id: result
        for result in results.get_latest_results_for_round(cycle, round_id)
        if result.application_id in submitted
    } if submitted else {}
    if response_ids is not None:
        grouped = responses.get_response_page(
            cycle, round_id, {app_id: response_ids[app_id] for app_id in scores}
        ) if scores else {}
    stale_ids = {app_id for app_id, result in scores.items() if result_is_stale(result, grouped[app_id])}
    scored_ids = {app_id for app_id, result in scores.items() if app_id not in stale_ids and not result.written_pending and not result.mcq_pending}
    queue = [
        app for app in submitted.values()
        if scored is None or (app.id in scored_ids) == scored
    ]
    page = application_page(queue, params, users, status=None)

    if response_ids is not None:
        missing = {app.id: response_ids[app.id] for app in page["items"] if app.id not in grouped}
        if missing:
            grouped.update(responses.get_response_page(cycle, round_id, missing))

    # Fetch the question pool only once per visible subdomain.
    pools = {
        code: {q.id: q for q in questions.get_questions_for_subdomain(cycle, round_id, code)}
        for code in {record.subdomain_code for record in page["items"]}
    }
    page["items"] = [
        ApplicationAnswers(
            **record.model_dump(),
            responses=_review_answers(grouped[record.id], pools[record.subdomain_code]),
            result=None if record.id in stale_ids else scores.get(record.id),
            stale=record.id in stale_ids,
            evaluation_available_at=evaluation_available_at(grouped[record.id]),
        )
        for record in page["items"]
    ]
    return page


def reset_quiz(
    application_id: str,
    round_id: int,
    settings: Settings,
    applications: ApplicationsRepository,
    rounds: RoundsRepository,
    attempts: AttemptsRepository,
    results: ResultsRepository,
    responses: ResponsesRepository,
) -> None:
    cycle = settings.current_cycle
    if round_id != 1:
        raise AdminConflict("reset_only_allowed_in_round_1")
    application = require_application(cycle, application_id, applications)
    if get_round(cycle, round_id, rounds).status != RoundStatus.ACTIVE:
        raise AdminConflict("round_not_active")
    if round_id in settings.published_round_list:
        raise AdminConflict("round_published")
    result = results.get_result(cycle, round_id, application_id)
    if result is not None and (result.mcq_score is None or result.written_score is not None):
        raise AdminConflict("result_exists")
    attempt = attempts.get_attempt(cycle, round_id, application_id)
    if attempt is None:
        raise AdminResourceNotFound("attempt_not_found")

    # Include every assigned key, even if an answer arrives during this read.
    question_ids = set(attempt.question_ids)
    question_ids.update(
        answer.id for answer in responses.get_responses_from_application(
            cycle, round_id, application_id, consistent_read=True
        )
    )
    # DynamoDB transactions allow 100 operations, four reserved for guards/attempt.
    if len(question_ids) > 96:
        raise AdminConflict("too_many_questions_for_atomic_reset")
    try:
        activity.record("evaluation", "quiz_reset", application_id, cycle=cycle, number=round_id,
                        subdomain=application.subdomain_code, questions=len(question_ids))
        responses.reset_quiz(attempt, question_ids, settings.published_rounds, result)
    except ConditionFailedError as exc:
        raise AdminConflict("quiz_changed") from exc
