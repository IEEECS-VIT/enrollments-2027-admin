"""Service-level checks for explicit grading and active-round evaluation."""

from datetime import datetime, timedelta, timezone
from unittest import TestCase
from unittest.mock import patch

from app.admin.errors import AdminConflict
from app.admin.flags import FlagUpdate, update_flags
from app.admin.grading import evaluation_available_at, grade_round
from app.admin.pagination import PageParams
from app.admin.responses import evaluation_detail, list_responses
from app.admin.results import apply_cutoff, post_result
from app.admin.rounds import update_round_status
from app.admin.schemas import CutoffRequest, ResultWrite
from app.db import DatabaseError
from app.db.models import Domain, Question, RoundAttempt, RoundResult, RoundStatus, Subdomain
from app.db.repository import ConfigRepository, DomainsRepository, ResultsRepository
from app.rounds.schemas import RespondRequest
from app.rounds.service import submit_response, update_response
from test_round_endpoints import NOW, RoundFixture


class LiveEvaluationTests(RoundFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.user = self.users.get_user("u1")
        self.addCleanup(self.client.close)

    def assign(self, ids):
        now = datetime.now(timezone.utc)
        self.attempts.create_attempt(RoundAttempt(
            cycle=2027, round_number=1, application_id="app-1", question_ids=ids,
            started_at=now, created_at=now, last_modified_at=now,
        ))

    def answer(self, key, value):
        return submit_response(
            self.user, "app-1", 1, RespondRequest(question_id=key, response=value),
            self.settings, self.apps, self.rounds, self.questions, self.attempts,
            self.responses, self.results,
        )

    def age_answer(self, round_number, key, minutes=31):
        self.db.update_item(self.responses._pk(2027, round_number, "app-1"),
                            self.responses._sk(key),
                            {"last_modified_at": datetime.now(timezone.utc) - timedelta(minutes=minutes)})

    def grade(self, number=1):
        current = self.rounds.get_round(2027, number)
        review = update_round_status(self.settings, number, current.status, self.rounds, grade_mcqs=True)
        return grade_round(self.settings, review, self.rounds, self.apps, self.attempts,
                           self.questions, self.responses, self.results)

    def score(self, number, payload):
        return post_result(self.settings, number, "app-1", payload, self.rounds, self.apps,
                           self.results, self.users, self.attempts, self.questions, self.responses,
                           initial_only=True)

    def detail(self, number=1):
        return evaluation_detail(self.settings, "app-1", number, self.apps, self.rounds,
                                 self.users, self.attempts, self.questions, self.responses, self.results)

    def test_explicit_grading_skips_recent_answers_and_keeps_round_active(self):
        self.assign(["q001", "q002"])
        self.answer("q001", "a")
        self.assertIsNone(self.results.get_result(2027, 1, "app-1"))
        review, skipped = self.grade()
        self.assertEqual((review.status, skipped), (RoundStatus.ACTIVE, 1))
        self.assertIsNone(self.results.get_result(2027, 1, "app-1"))
        self.age_answer(1, "q001")
        review, skipped = self.grade()
        self.assertEqual(skipped, 0)
        self.assertEqual(self.results.get_result(2027, 1, "app-1").mcq_score, 1)
        self.assertEqual(review.status, RoundStatus.ACTIVE)

    def test_written_marks_can_be_saved_before_mcqs_and_later_combined(self):
        self.questions.create_question(Question(
            cycle=2027, round_number=1, subdomain_code="CC", id="essay", type="subjective",
            question="Explain", created_at=NOW, last_modified_at=NOW,
        ))
        self.assign(["q001", "essay"])
        self.answer("q001", "a")
        with self.assertRaisesRegex(AdminConflict, "evaluation_cooldown"):
            self.score(1, ResultWrite(user_id="u1", written_score=4))
        self.age_answer(1, "q001")
        self.assertTrue(self.detail().can_score)
        saved = self.score(1, ResultWrite(user_id="u1", written_score=4))
        self.assertEqual((saved.score, saved.written_score, saved.mcq_score, saved.mcq_pending), (4, 4, None, True))
        with self.assertRaisesRegex(AdminConflict, "score_already_recorded"):
            self.score(1, ResultWrite(user_id="u1", written_score=5))
        queue = list_responses(2027, 1, None, None, False, PageParams(), self.apps, self.rounds,
                               self.users, self.questions, self.responses, self.results)
        self.assertTrue(queue["items"][0].result.mcq_pending)
        self.grade()
        result = self.results.get_result(2027, 1, "app-1")
        self.assertEqual((result.score, result.written_score, result.mcq_score, result.mcq_pending), (5, 4, 1, False))
        self.grade()
        self.assertEqual(self.results.get_result(2027, 1, "app-1").score, 5)
        self.answer("essay", "My answer")
        detail = self.detail()
        self.assertTrue(detail.stale)
        self.assertIsNone(detail.result)
        self.assertFalse(detail.can_score)
        queue = list_responses(2027, 1, None, None, False, PageParams(), self.apps, self.rounds,
                               self.users, self.questions, self.responses, self.results)
        self.assertEqual([item.id for item in queue["items"]], ["app-1"])

    def test_ungraded_mcqs_block_cutoffs_and_publication(self):
        self.questions.create_question(Question(
            cycle=2027, round_number=1, subdomain_code="CC", id="essay", type="subjective",
            question="Explain", created_at=NOW, last_modified_at=NOW,
        ))
        self.assign(["q001", "essay"])
        self.answer("essay", "My answer")
        self.age_answer(1, "essay")
        self.score(1, ResultWrite(user_id="u1", written_score=0))
        update_round_status(self.settings, 1, RoundStatus.CLOSED, self.rounds)
        domains = DomainsRepository(self.db)
        domains.create_domain(Domain(code="TECH", name="Technical", created_at=NOW, last_modified_at=NOW))
        domains.create_subdomain(Subdomain(domain_code="TECH", code="CC", name="Coding", created_at=NOW, last_modified_at=NOW))
        with self.assertRaisesRegex(AdminConflict, "stale_or_incomplete_results"):
            apply_cutoff(self.settings, 1, CutoffRequest(subdomain="CC", cutoff=1), self.rounds,
                         domains, self.apps, self.results, self.responses)
        with self.assertRaisesRegex(AdminConflict, "stale_or_incomplete_results"):
            update_flags(FlagUpdate(published_rounds=[1]), self.settings, ConfigRepository(self.db),
                         self.rounds, self.results, None, self.responses)
        self.grade()
        result = self.results.get_result(2027, 1, "app-1")
        self.assertEqual((result.score, result.written_score, result.mcq_score, result.mcq_pending), (0, 0, 0, False))

    def test_changed_answer_invalidates_written_marks_before_mcq_grading(self):
        self.questions.create_question(Question(
            cycle=2027, round_number=1, subdomain_code="CC", id="essay", type="subjective",
            question="Explain", created_at=NOW, last_modified_at=NOW,
        ))
        self.assign(["q001", "essay"])
        self.answer("essay", "My answer")
        self.age_answer(1, "essay")
        self.score(1, ResultWrite(user_id="u1", written_score=4))
        self.answer("q001", "a")
        self.assertTrue(self.detail().stale)
        self.age_answer(1, "q001")
        self.grade()
        result = self.results.get_result(2027, 1, "app-1")
        self.assertEqual((result.mcq_score, result.written_score, result.written_pending), (1, None, True))
        self.assertEqual(self.score(1, ResultWrite(user_id="u1", written_score=6)).score, 7)

    def test_editing_round_two_returns_score_to_unscored_queue(self):
        first = self.rounds.get_round(2027, 1)
        first.status = RoundStatus.CLOSED
        self.rounds.update_round(first)
        second = self.rounds.get_round(2027, 2)
        second.status = RoundStatus.ACTIVE
        self.rounds.update_round(second)
        self.settings.published_rounds = "1"
        self.results.create_result(RoundResult(
            cycle=2027, round_number=1, application_id="app-1", score=1,
            status="qualified", created_at=NOW, last_modified_at=NOW,
        ), "u1")
        args = (self.user, "app-1", 2)
        repos = (self.settings, self.apps, self.rounds, self.questions,
                 self.attempts, self.responses, self.results)
        submit_response(*args, RespondRequest(question_id="proj-1", response="First"), *repos)
        self.age_answer(2, "proj-1")
        self.score(2, ResultWrite(user_id="u1", score=4))
        update_response(*args, RespondRequest(question_id="proj-1", response="Updated"), *repos)
        self.assertTrue(self.detail(2).stale)
        queue = list_responses(2027, 2, None, None, False, PageParams(), self.apps, self.rounds,
                               self.users, self.questions, self.responses, self.results)
        self.assertEqual([item.id for item in queue["items"]], ["app-1"])
        self.age_answer(2, "proj-1")
        self.assertEqual(self.score(2, ResultWrite(user_id="u1", score=6)).score, 6)

    def test_failed_grading_blocks_publication_until_retry(self):
        self.assign(["q001"])
        self.answer("q001", "a")
        self.age_answer(1, "q001")
        update_round_status(self.settings, 1, RoundStatus.CLOSED, self.rounds)
        review = update_round_status(self.settings, 1, RoundStatus.CLOSED, self.rounds, grade_mcqs=True)
        with patch.object(ResultsRepository, "save_grades", side_effect=DatabaseError("offline")):
            with self.assertRaises(DatabaseError):
                grade_round(self.settings, review, self.rounds, self.apps, self.attempts,
                            self.questions, self.responses, self.results)
        self.assertTrue(self.rounds.get_round(2027, 1).grading_in_progress)
        with self.assertRaisesRegex(AdminConflict, "grading_in_progress"):
            update_flags(FlagUpdate(published_rounds=[1]), self.settings, ConfigRepository(self.db),
                         self.rounds, self.results, None, self.responses)
        review, skipped = self.grade()
        self.assertFalse(review.grading_in_progress)
        self.assertEqual(skipped, 0)
        self.assertEqual(self.results.get_result(2027, 1, "app-1").mcq_score, 1)

    def test_exact_cooldown_boundary(self):
        self.assign(["q001"])
        self.answer("q001", "a")
        answer = self.responses.get_response(2027, 1, "app-1", "q001")
        self.assertEqual(evaluation_available_at([answer]) - answer.last_modified_at, timedelta(minutes=30))

    def test_stale_score_blocks_cutoff_and_publication(self):
        self.assign(["q001", "q002"])
        self.answer("q001", "a")
        self.age_answer(1, "q001")
        self.grade()
        self.answer("q002", "b")
        result = self.results.get_result(2027, 1, "app-1")
        result.status = "qualified"
        self.results.update_result(result, "u1")
        update_round_status(self.settings, 1, RoundStatus.CLOSED, self.rounds)
        domains = DomainsRepository(self.db)
        domains.create_domain(Domain(code="TECH", name="Technical", created_at=NOW, last_modified_at=NOW))
        domains.create_subdomain(Subdomain(domain_code="TECH", code="CC", name="Coding", created_at=NOW, last_modified_at=NOW))
        with self.assertRaisesRegex(AdminConflict, "stale_or_incomplete_results"):
            apply_cutoff(self.settings, 1, CutoffRequest(subdomain="CC", cutoff=1), self.rounds,
                         domains, self.apps, self.results, self.responses)
        with self.assertRaisesRegex(AdminConflict, "stale_or_incomplete_results"):
            update_flags(FlagUpdate(published_rounds=[1]), self.settings, ConfigRepository(self.db),
                         self.rounds, self.results, None, self.responses)
