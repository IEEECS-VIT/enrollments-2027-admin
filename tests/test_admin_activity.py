"""Test the actual router dependency chain, including failed and denied writes."""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import activity
from app.auth.dependencies import get_token_claims
from app.db import ConditionFailedError
from app.main import create_app
import test_admin_endpoints as fixtures
from test_dynamodb_integration import local_database

LOGS = "/admin/logs"
EXPORT = "/admin/candidates/export?selection=accepted"
SCORE = "/admin/results/round/1/application/u1-CC"


class ActivityFixture(fixtures.AdminEndpointsTestCase):
    def setUp(self):
        super().setUp()
        self.client.close()
        app = create_app(include_student_routes=False)
        app.dependency_overrides.update(self.app.dependency_overrides)
        self.app = app
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def page(self, **filters):
        return self.check(self.client.get(LOGS, params=filters), 200)

    def check_activity(self):
        self.closed_round()
        for score in (0, 8.5, 8.5):
            self.check(self.client.post(SCORE, json={"user_id": "u1", "score": score}), 200)
        self.assertEqual(len(self.page(module="evaluation")["items"]), 2)
        first = self.page(admin="admIN", subdomain="cc", round=1, cycle=2027, limit=1)
        event, = first["items"]
        self.assertEqual(event["action"], "score_updated")
        self.assertEqual(event["before"], {"score": 0})
        self.assertEqual(event["after"], {"score": 8.5})
        self.assertEqual(event["actor_id"], "admin1")
        self.assertEqual(self.check(self.client.get(f"{LOGS}/{event['id']}"), 200), event)
        more = self.page(subdomain="CC", limit=1, cursor=first["next_cursor"])
        self.assertEqual(more["items"][0]["action"], "score_recorded")
        self.assertIsNone(more["next_cursor"])
        self.check(self.client.post("/admin/results/round/1/apply-cutoff",
                                    json={"subdomain": "CC", "cutoff": 5}), 200)
        cutoff, = self.page(action="cutoff_applied")["items"]
        self.assertEqual(cutoff["details"]["qualified"], 1)
        self.check(self.client.put("/admin/flags", json={"published_rounds": [1]}), 200)
        self.assertEqual(len(self.page(round=1, action="results_published")["items"]), 1)
        self.check(self.client.put("/admin/flags", json={"published_rounds": []}), 200)
        self.assertEqual(len(self.page(round=1, action="results_unpublished")["items"]), 1)


class ActivityTests(ActivityFixture):
    def setUp(self):
        super().setUp()

        def query_page(pk, *, limit, exclusive_start_key, **kwargs):
            rows = self.db.query(pk, **kwargs)
            if exclusive_start_key:
                rows = [r for r in rows if r["SK"] < exclusive_start_key["SK"]]
            key = {"PK": pk, "SK": rows[limit - 1]["SK"]} if len(rows) > limit else None
            return rows[:limit], key

        self.db.query_page = query_page

    def test_score_history_and_publication(self):
        self.check_activity()

    def test_duplicate_record_keeps_first_event_before_and_after_commit(self):
        audit = activity.Activity("admin1", "Admin", "god")
        token = activity.current.set(audit)
        self.addCleanup(activity.current.reset, token)
        activity.record("students", "student_updated", "u1", fields=["name"])
        first = audit.event

        for stage in ("pending", "committed"):
            if stage == "committed":
                activity.commit(self.db, [])
                self.assertTrue(audit.committed)
            with self.subTest(stage=stage):
                with self.assertLogs("app.activity", "WARNING") as warnings:
                    activity.record("students", "student_deleted", "u2", reason="private detail")
                self.assertIs(audit.event, first)
                self.assertEqual(len(warnings.records), 1)
                self.assertIn(stage, warnings.output[0])
                self.assertNotIn("private detail", warnings.output[0])
                self.assertNotIn("u2", warnings.output[0])

        event, = self.page()["items"]
        self.assertEqual(event["action"], "student_updated")

    def test_no_reads_auth_previews_or_student_contacts(self):
        self.client.post("/admin/login")
        self.client.get("/admin/domains")
        self.client.get(EXPORT + "&preview=true")
        self.assertEqual(self.page()["items"], [])
        self.check(self.client.put("/admin/applications/u1-CC", json={"status": "accepted"}), 200)
        self.check(self.client.put("/admin/applications/u1-CC", json={"status": "accepted"}), 200)
        self.assertEqual(self.client.get(EXPORT).status_code, 200)
        rows = self.page()["items"]
        self.assertEqual([r["action"] for r in rows], ["contacts_exported", "decision_changed"])
        self.assertEqual(rows[0]["details"]["rows"], 1)
        self.assertNotIn("vitstudent", str(rows))
        self.assertNotIn("25BCE", str(rows))
        self.client.post("/admin/logout")
        self.assertEqual(sum(pk.startswith("ACTIVITY#") for pk, _ in self.db.items), 2)
        del self.app.dependency_overrides[get_token_claims]
        self.check(self.client.get(LOGS), 401)
        self.check(self.client.post("/admin/login"), 401)
        self.assertEqual(sum(pk.startswith("ACTIVITY#") for pk, _ in self.db.items), 2)

    def test_regular_admin_can_write_questions_but_cannot_view_or_modify_history(self):
        self.check(self.client.post("/admin/round/1"), 201)
        event = self.page()["items"][0]
        detail = f"{LOGS}/{event['id']}"
        self.db.update_item("ADMIN#admin1", "PROFILE", {"role": "admin"})
        self.check(self.client.get(LOGS), 403)
        self.check(self.client.get(detail), 403)
        self.check(self.client.post("/admin/round/2"), 403)
        question = {**fixtures.MCQ, "round": 1, "subdomain": "CC"}
        self.check(self.client.post("/admin/question", json=question), 201)
        self.db.update_item("ADMIN#admin1", "PROFILE", {"role": "god"})
        rows = self.page()["items"]
        self.assertEqual(len([r for r in rows if r["status"] == "denied"]), 3)
        self.assertEqual(rows[0]["role"], "admin")
        self.assertNotIn("LIFO", str(rows))
        self.assertNotIn(question["question"], str(rows))
        for method in ("PUT", "POST", "DELETE", "PATCH"):
            self.assertEqual(self.client.request(method, detail).status_code, 405)

    def test_ist_dates_and_cursor_cross_month_boundary(self):
        # 18:30 UTC starts the next calendar day in India.
        boundary = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        day = (boundary - timedelta(days=1)).replace(day=1)
        with patch("app.activity.datetime") as clock:
            for number, delta in enumerate((-331, -330, 1), start=1):
                clock.now.return_value = day + timedelta(minutes=delta)
                self.check(self.client.post(f"/admin/round/{number}"), 201)
        filters = {"start": day.date(), "end": day.date(), "limit": 1}
        first = self.page(**filters)
        self.assertEqual(first["items"][0]["round_number"], 3)
        second = self.page(**filters, cursor=first["next_cursor"])
        self.assertEqual(second["items"][0]["round_number"], 2)
        self.assertIsNone(second["next_cursor"])
        self.assertEqual(self.client.get(LOGS).headers["cache-control"], "private, no-store")

    def test_sparse_filter_work_is_bounded_and_resumable(self):
        actor = activity.Activity("admin1", "Admin", "god", event={
            "module": "questions", "action": "question_added", "target": "sample",
            "status": "success", "before": {}, "after": {}, "details": {},
            "round_number": 1, "subdomain": "WEB", "cycle": 2027,
        })
        for _ in range(251):
            self.db.put_item(activity.item(actor), overwrite=False)
        oldest = min(self.db.items[k]["id"] for k in self.db.items if k[0].startswith("ACTIVITY#"))
        self.db.items[("ACTIVITY#" + oldest[:6], "EVENT#" + oldest)]["subdomain"] = "CC"
        first = self.page(subdomain="CC")
        self.assertEqual(first["items"], [])
        self.assertTrue(first["next_cursor"])
        second = self.page(subdomain="CC", cursor=first["next_cursor"])
        self.assertEqual(second["items"][0]["id"], oldest)
        self.assertIsNone(second["next_cursor"])

    def test_bulk_import_and_configuration_are_compact(self):
        csv = "name,reg_no,email\nFirst,25BCE9876,first@example.com\nSecond,25BCE9877,second@example.com"
        data = self.check(self.client.post("/admin/users/batch-import", files={
            "file": ("students.csv", csv, "text/csv"),
        }), 201)
        entry, = self.page(module="students")["items"]
        self.assertEqual(entry["details"]["created"], data["created"])
        self.assertNotIn("@example.com", str(entry))
        self.assertNotIn("25BCE", str(entry))
        self.check(self.client.post("/admin/round/1"), 201)
        path = "/admin/round/1/configurations/WEB"
        payload = {"mcq_count": 2, "subjective_count": 1}
        first = self.check(self.client.post(path, json=payload), 201)
        second = self.check(self.client.put(path, json={
            **payload, "mcq_count": 5, "last_modified_at": first["last_modified_at"],
        }), 200)
        self.check(self.client.request("DELETE", path, json={"last_modified_at": second["last_modified_at"]}), 204)
        deleted, changed, added = self.page(module="configuration")["items"]
        self.assertEqual(added["after"], payload)
        self.assertEqual(changed["before"], {"mcq_count": 2})
        self.assertEqual(changed["after"], {"mcq_count": 5})
        self.assertEqual(deleted["before"]["mcq_count"], 5)

    def test_atomic_score_and_expired_rows(self):
        self.closed_round()
        real = self.db.transact_write

        def fail_if_audited(actions):
            if any(a.get("Put", {}).get("Item", {}).get("PK", "").startswith("ACTIVITY#") for a in actions):
                raise ConditionFailedError("simulated conflict")
            real(actions)

        with patch.object(self.db, "transact_write", side_effect=fail_if_audited):
            self.check(self.client.post(SCORE, json={"user_id": "u1", "score": 4}), 409)
        self.assertEqual(self.page(action="score_recorded")["items"], [])
        self.assertEqual(self.check(self.client.get("/admin/results/round/1"), 200), [])
        failure, = self.page(status="failed")["items"]
        self.assertEqual(failure["details"]["http_status"], 409)
        key = ("ACTIVITY#" + failure["id"][:6], "EVENT#" + failure["id"])
        self.assertGreater(self.db.items[key]["audit_expires_at"], (datetime.now(timezone.utc) + timedelta(days=364)).timestamp())
        self.db.items[key]["audit_expires_at"] = 1
        self.assertEqual(self.page(status="failed")["items"], [])
        self.check(self.client.get(LOGS + "/" + failure["id"]), 404)
        self.check(self.client.get(LOGS + "?cursor=bad"), 422)
        self.check(self.client.get(LOGS + "?start=2027-01-02&end=2027-01-01"), 422)


class DynamoActivityTests(ActivityFixture):
    def setUp(self):
        db = self.enterContext(local_database())
        with patch.object(fixtures, "ConditionalDatabase", return_value=db):
            super().setUp()

    def test_activity_with_local_table(self):
        self.check_activity()
