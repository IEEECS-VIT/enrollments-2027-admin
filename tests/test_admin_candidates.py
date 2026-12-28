"""Current-cycle candidate grouping, filters and access controls."""

import csv
import io
from unittest.mock import patch

import test_admin_endpoints as fixtures
from app.api.admin_candidates import router
from app.api.admin_flags import router as flags_router
from app.auth.dependencies import get_token_claims
from app.db import DatabaseError
from app.db.models import Application, ApplicationStatus, RoundResult, User
from app.db.repository import ApplicationsRepository, ResultsRepository, UsersRepository
from test_dynamodb_integration import local_database

ROOT = "/admin/candidates"
DETAIL = f"{ROOT}/u1"
EXPORT = f"{ROOT}/export"
STAMPS = {"created_at": fixtures.NOW, "last_modified_at": fixtures.NOW}


class CandidateFixture(fixtures.AdminEndpointsTestCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(self.client.close)
        self.app.include_router(router)
        self.app.include_router(flags_router)
        self.users = UsersRepository(self.db)
        self.apps = ApplicationsRepository(self.db)
        self.users.update_user("u1", {"name": "Asha Kumar", "mobile_no": "9876543210"})
        self.apps.create_application(Application(
            id="old", user_id="u1", cycle=2026, domain_code="TECH", subdomain_code="CC",
            **STAMPS,
        ))

    def page(self, **params):
        return self.check(self.client.get(ROOT, params=params), 200)

    def contacts(self, selection="accepted", **params):
        response = self.client.get(EXPORT, params={"selection": selection, **params})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("no-store", response.headers["cache-control"])
        self.assertIn("text/csv", response.headers["content-type"])
        self.assertIn("attachment", response.headers["content-disposition"])
        return list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))

    def check_accepted_export(self):
        for uid, code in (("u1", "WEB"), ("u1", "CC"), ("u2", "CC")):
            self.apps.update_application_status(uid, 2027, f"{uid}-{code}", ApplicationStatus.ACCEPTED)
        self.apps.update_application_status("u1", 2026, "old", ApplicationStatus.ACCEPTED)
        self.users.update_user("u2", {"name": 'Mira, "M"'})
        preview = self.client.get(EXPORT, params={"selection": "accepted", "preview": True})
        self.assertEqual(preview.json(), {"students": 2, "rows": 3, "missing_profiles": 0})
        header, first, second, third = self.contacts(page_size=1)
        self.assertEqual(header, ["Name", "Registration No.", "Email", "Mobile", "Domain", "Subdomain"])
        self.assertEqual(first, ["Asha Kumar", "25BCE2340", "u1@vitstudent.ac.in", "9876543210", "Tech", "CC"])
        self.assertEqual(second, ['Mira, "M"', "25BCE2341", "u2@vitstudent.ac.in", "", "Tech", "CC"])
        self.assertEqual(third, [*first[:-1], "WEB"])
        self.assertEqual(self.contacts(domain="TECH", subdomain="WEB"), [header, third])
        self.assertEqual(self.contacts(domain="OTHER"), [header])

    def check_directory(self):
        page = self.page(page_size=1)
        self.assertEqual((page["total"], page["total_pages"]), (3, 3))
        first, = page["items"]
        self.assertEqual((first["user_id"], first["cycle"]), ("u1", 2027))
        self.assertEqual(first["user"]["name"], "Asha Kumar")
        self.assertNotIn("firebase_uid", str(page))
        self.assertEqual([a["id"] for a in first["applications"]], ["u1-CC", "u1-WEB"])
        self.assertEqual(self.check(self.client.get(DETAIL), 200), first)
        self.assertEqual(self.page(page_size=1, page=2)["items"][0]["user_id"], "u2")
        self.assertEqual(self.page(page_size=1, page=4)["items"], [])
        self.apps.update_application_status("u1", 2027, "u1-CC", ApplicationStatus.ACCEPTED)
        self.assertEqual(self.page(status="accepted", subdomain="WEB")["total"], 0)
        for query in (
            {"domain": "TECH", "subdomain": "CC", "status": "accepted", "q": "asha"},
            {"q": "u1-cc"},
            {"status": "accepted"},
        ):
            row, = self.page(**query)["items"]
            self.assertEqual([a["id"] for a in row["applications"]], ["u1-CC"])
        self.check(self.client.put("/admin/flags", json={"current_cycle": 2026}), 200)
        past, = self.page()["items"]
        self.assertEqual([a["id"] for a in past["applications"]], ["old"])
        self.assertEqual(self.check(self.client.get(DETAIL), 200), past)


class CandidateTests(CandidateFixture):
    def test_accepted_contacts(self):
        self.check_accepted_export()

    def test_missing_profile_and_formula_escape(self):
        for uid in ("u1", "u2"):
            self.apps.update_application_status(uid, 2027, f"{uid}-CC", ApplicationStatus.ACCEPTED)
        self.db.delete_item("USER#u2", "PROFILE")
        self.users.update_user("u1", {"name": "=1+1"})
        self.assertEqual(self.contacts()[1][0], "'=1+1")
        self.assertEqual(self.client.get(EXPORT + "?selection=accepted&preview=true").json(),
                         {"students": 1, "rows": 1, "missing_profiles": 1})

    def test_qualified_preview_and_download_recheck_publication(self):
        self.closed_round()
        self.closed_round(2)
        ResultsRepository(self.db).create_result(RoundResult(
            cycle=2027, round_number=1, application_id="u1-WEB",
            score=7, status="qualified", **STAMPS,
        ), "u1")
        params = {"selection": "qualified", "round": 1}
        for preview in (True, False):
            response = self.client.get(EXPORT, params={**params, "preview": preview})
            self.check(response, 409, "round_not_published")
            self.assertNotIn("content-disposition", response.headers)

        self.check(self.client.put("/admin/flags", json={"published_rounds": [1]}), 200)
        preview = self.client.get(EXPORT, params={**params, "preview": True})
        self.assertEqual(self.check(preview, 200)["rows"], 1)
        other = self.client.get(EXPORT, params={**params, "round": 2})
        self.check(other, 409, "round_not_published")

        self.check(self.client.put("/admin/flags", json={"published_rounds": []}), 200)
        self.check(self.client.get(EXPORT, params=params), 409, "round_not_published")

    def test_qualified_uses_round_results_independently_of_final_decision(self):
        self.closed_round()
        self.apps.update_application_status("u2", 2027, "u2-CC", ApplicationStatus.ACCEPTED)
        repo = ResultsRepository(self.db)
        for app, number, status in (("u1-WEB", 1, "qualified"), ("u1-CC", 1, "qualified"),
                                    ("u2-CC", 1, "disqualified"), ("u3-CC", 1, "disqualified"),
                                    ("u2-CC", 2, "qualified")):
            repo.create_result(RoundResult(cycle=2027, round_number=number, application_id=app,
                                           score=7, status=status, **STAMPS), app.split("-")[0])
        self.check(self.client.put("/admin/flags", json={"published_rounds": [1]}), 200)
        rows = self.contacts("qualified", round=1)[1:]
        self.assertEqual([(r[0], r[-1]) for r in rows], [("Asha Kumar", "CC"), ("Asha Kumar", "WEB")])
        self.assertEqual(self.contacts("qualified", round=1, subdomain="WEB")[1:], rows[1:])
        self.assertEqual(self.contacts()[1][0], "u2")

    def test_export_validation_and_god_only_access(self):
        for query in ("selection=qualified", "selection=qualified&round=0",
                      "selection=accepted&round=1", "selection=rejected", ""):
            self.assertEqual(self.client.get(EXPORT + "?" + query).status_code, 422)
        self.db.update_item("ADMIN#admin1", "PROFILE", {"role": "admin"})
        for preview in (True, False):
            response = self.client.get(EXPORT, params={"selection": "accepted", "preview": preview})
            self.check(response, 403, "permission_denied")

    def test_group_before_pagination_and_filter_the_same_application(self):
        self.check_directory()

    def test_search_profiles_and_batch_reads(self):
        for query in (" ASHA ", "25bce2340", "u1@VITSTUDENT", "987654"):
            row, = self.page(q=query)["items"]
            self.assertEqual(len(row["applications"]), 2)
        with patch.object(self.db, "batch_get", wraps=self.db.batch_get) as batch:
            self.page(page_size=2)
            batch.assert_called_once()

    def test_preloaded_and_missing_profiles(self):
        self.users.create_user(User(
            id="preload", name="New Student", email="new@vitstudent.ac.in",
            reg_no="25BCE9876", **STAMPS,
        ))
        self.assertEqual(self.page(q="New Student")["total"], 0)
        profile = self.check(self.client.get(f"{ROOT}/preload"), 200)
        self.assertEqual(profile["applications"], [])
        self.assertEqual(profile["user"]["name"], "New Student")
        self.db.delete_item("USER#u1", "PROFILE")
        orphan, = self.page(q="u1")["items"]
        self.assertIsNone(orphan["user"])
        self.assertEqual(len(orphan["applications"]), 2)
        self.assertEqual(self.check(self.client.get(DETAIL), 200), orphan)
        self.check(self.client.get(f"{ROOT}/missing"), 404, "user_not_found")

    def test_validation_and_unavailable_database(self):
        for query in ("page=0", "page_size=101", "status=pending", "subdomain=", "domain=%20"):
            self.check(self.client.get(f"{ROOT}?{query}"), 422)
        self.check(self.client.get(f"{ROOT}/%20"), 422)
        with patch.object(self.db, "batch_get", side_effect=DatabaseError("private")):
            self.check(self.client.get(ROOT), 503, "database_unavailable")

    def test_requires_admin_for_both_endpoints(self):
        self.uid = "u1"
        for path in (ROOT, DETAIL):
            self.check(self.client.get(path), 403, "not_listed")
        del self.app.dependency_overrides[get_token_claims]
        for path in (ROOT, DETAIL):
            self.check(self.client.get(path), 401, "missing_token")


class CandidateDynamoTests(CandidateFixture):
    def setUp(self):
        db = self.enterContext(local_database())
        with patch.object(fixtures, "ConditionalDatabase", return_value=db):
            super().setUp()

    def test_candidate_directory_with_dynamodb_local(self):
        self.check_directory()

    def test_contact_export_with_dynamodb_local(self):
        self.check_accepted_export()
