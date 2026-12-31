"""Dashboard profile totals and active round quiz starts."""

import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from boto3.dynamodb.conditions import Attr
from fastapi.testclient import TestClient

from app.auth.dependencies import FirebaseClaims, get_token_claims
from app.config import Settings, get_settings
from app.db import Database, DatabaseError
from app.db.models import Admin, Application, Round, RoundAttempt
from app.db.repository import AdminsRepository, ApplicationsRepository, AttemptsRepository, RoundsRepository
from app.dependencies import get_database
from app.main import create_app
from test_dynamodb_integration import local_database
from test_repositories import MemoryDatabase

QUIZ_STARTS = "/admin/counts/quiz-starts"


class AdminCountsTests(unittest.TestCase):
    def setUp(self):
        self.db = MemoryDatabase()
        now = datetime.now(timezone.utc)
        admin = Admin(
            id="staff", name="Staff", email="staff@vitstudent.ac.in",
            created_at=now, last_modified_at=now,
        )
        AdminsRepository(self.db).create_admin(admin)
        self.app = create_app()
        self.app.dependency_overrides[get_database] = lambda: self.db
        self.app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None, current_cycle=2027)
        self.app.dependency_overrides[get_token_claims] = lambda: FirebaseClaims(
            uid=admin.id, email=admin.email, name=admin.name, picture=None,
            sign_in_provider="google.com",
            auth_time=1700000000,
        )
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)

    def seed_quiz_starts(self, db):
        now = datetime.now(timezone.utc)
        stamps = dict(created_at=now, last_modified_at=now)
        RoundsRepository(db).create_round(Round(cycle=2027, number=2, status="active", **stamps))
        for cycle, uid, domain, sub, number in (
            (2027, "alice", "TECH", "WEB", 2),
            (2027, "alice", "TECH", "CC", 2),
            (2027, "alice", "DESIGN", "UI", 2),
            (2027, "bob", "TECH", "CC", 2),
            (2027, "carol", "DESIGN", "UI", 1),
            (2027, "dan", "TECH", "WEB", None),
            (2026, "eve", "TECH", "WEB", 2),
        ):
            app = ApplicationsRepository(db).create_application(Application(
                id=f"{uid}-{sub}", user_id=uid, cycle=cycle, domain_code=domain,
                subdomain_code=sub, **stamps,
            ))
            if number:
                AttemptsRepository(db).create_attempt(RoundAttempt(
                    cycle=cycle, round_number=number, application_id=app.id,
                    question_ids=["q"], started_at=now, **stamps,
                ))

    def test_quiz_starts_count_students_once_per_domain_and_overall_without_answers(self):
        self.seed_quiz_starts(self.db)
        with patch.object(self.db, "scan", side_effect=AssertionError("unexpected scan")):
            response = self.client.get(QUIZ_STARTS)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {
            "cycle": 2027, "round_number": 2, "total": 2, "by_domain": {"TECH": 2, "DESIGN": 1},
        })
        del self.db.items[("CYCLE#2027#ROUND#02#APPL#bob-CC", "ATTEMPT")]
        self.assertEqual(self.client.get(QUIZ_STARTS).json()["total"], 1)

    def test_quiz_starts_do_not_assign_ambiguous_attempts_to_two_students(self):
        self.seed_quiz_starts(self.db)
        apps = ApplicationsRepository(self.db)
        original = apps.get_application("alice", 2027, "alice-WEB")
        apps.create_application(original.model_copy(update={"user_id": "another"}))
        self.assertEqual(self.client.get(QUIZ_STARTS).status_code, 409)

    def test_no_active_round_skips_attempts_and_query_failure_is_not_zero(self):
        with patch.object(self.db, "batch_get", side_effect=DatabaseError("offline")) as batch:
            self.assertEqual(self.client.get(QUIZ_STARTS).json(), {
                "cycle": 2027, "round_number": None, "total": 0, "by_domain": {},
            })
            batch.assert_not_called()
            self.seed_quiz_starts(self.db)
            self.assertEqual(self.client.get(QUIZ_STARTS).status_code, 503)

    def test_quiz_starts_on_dynamodb_local(self):
        with local_database() as db:
            AdminsRepository(db).create_admin(AdminsRepository(self.db).get_admin("staff"))
            self.seed_quiz_starts(db)
            self.app.dependency_overrides[get_database] = lambda: db
            self.assertEqual(self.client.get(QUIZ_STARTS).json(), {
                "cycle": 2027, "round_number": 2, "total": 2, "by_domain": {"TECH": 2, "DESIGN": 1},
            })
            ids = {f"missing-{n}" for n in range(105)} | {"alice-WEB", "bob-CC"}
            self.assertEqual(AttemptsRepository(db).started_applications(2027, 2, ids), {"alice-WEB", "bob-CC"})

    def test_counts_include_preloaded_profiles_and_ignore_applications(self):
        self.assertEqual(self.client.get("/admin/counts").json(), {"students": 0, "admins": 1})
        for pk, sk in (
            ("USER#first", "PROFILE"),
            ("USER#first", "CYCLE#2027#APPL#one"),
            ("USER#first", "CYCLE#2026#APPL#two"),
            ("USER#second", "PROFILE"),
            ("ADMIN#other", "PROFILE"),
            ("ADMIN#other", "ACTIVITY"),
            ("TEAM#other", "PROFILE"),
        ):
            self.db.put_item({"PK": pk, "SK": sk})
        response = self.client.get("/admin/counts")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {"students": 2, "admins": 2})

    def test_scan_projects_only_keys_and_follows_empty_pages(self):
        with patch("app.db.db.boto3.resource"):
            db = Database()
        first_key = {"PK": "USER#a", "SK": "PROFILE"}
        second_key = {"PK": "APP_FLAGS", "SK": "SELF"}
        db.table.scan.side_effect = [
            {"Items": [{"PK": "USER#a"}], "LastEvaluatedKey": first_key},
            {"Items": [], "LastEvaluatedKey": second_key},
            {"Items": [{"PK": "ADMIN#b"}]},
        ]
        self.assertEqual(AdminsRepository(db).profile_counts(), {"students": 1, "admins": 1})
        calls = db.table.scan.call_args_list
        self.assertEqual(len(calls), 3)
        for call, key in zip(calls, (None, first_key, second_key)):
            self.assertEqual(call.kwargs.get("ExclusiveStartKey"), key)
            self.assertEqual(call.kwargs["FilterExpression"], Attr("SK").eq("PROFILE"))
            self.assertEqual(call.kwargs["ProjectionExpression"], "#field0")
            self.assertEqual(call.kwargs["ExpressionAttributeNames"], {"#field0": "PK"})

    def test_database_failure_does_not_report_zero(self):
        with patch.object(self.db, "scan", side_effect=DatabaseError("offline")):
            response = self.client.get("/admin/counts")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"detail": "database_unavailable"})

    def test_counts_on_dynamodb_local(self):
        with local_database() as db:
            AdminsRepository(db).create_admin(AdminsRepository(self.db).get_admin("staff"))
            for key in ("USER#student", "TEAM#other"):
                db.put_item({"PK": key, "SK": "PROFILE"})
            db.put_item({"PK": "USER#student", "SK": "CYCLE#2027#APPL#test"})
            self.app.dependency_overrides[get_database] = lambda: db
            response = self.client.get("/admin/counts")
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json(), {"students": 1, "admins": 1})
