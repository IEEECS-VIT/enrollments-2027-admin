from __future__ import annotations

import unittest
from datetime import datetime, timezone

from fastapi import HTTPException

from app.api.config import get_config
from app.api.health import health
from app.api.health import HealthResponse
from app.config import Settings
from app.db import DatabaseError
from app.db.models import Domain, Round, RoundStatus, Subdomain

NOW = datetime.now(timezone.utc)


class FakeDomainsRepository:
    def get_catalog(self):
        return (
            (Domain(code="TECH", name="Technology", created_at=NOW, last_modified_at=NOW),),
            (Subdomain(
                domain_code="TECH",
                code="WEB",
                name="Web Development",
                created_at=NOW,
                last_modified_at=NOW,
            ),),
        )


class FakeRoundsRepository:
    def get_active_round(self, cycle: int):
        return Round(
            cycle=cycle,
            number=1,
            status=RoundStatus.ACTIVE,
            created_at=NOW,
            last_modified_at=NOW,
        )


class FakeDatabase:
    def __init__(self, failure: bool = False):
        self.failure = failure

    def check_connection(self):
        if self.failure:
            raise DatabaseError("unavailable")


def run_immediate_coroutine(coroutine):
    """Run endpoint coroutine functions that contain no internal awaits."""
    try:
        coroutine.send(None)
    except StopIteration as completed:
        return completed.value
    raise AssertionError("Endpoint unexpectedly suspended")


class ConfigHealthApiTests(unittest.TestCase):
    def test_config_returns_settings_catalog_and_active_round(self):
        response = get_config(
            settings=Settings(
                current_cycle=2027,
                enrollment_open=True,
                domain_selection_enabled=True,
            ),
            domains_repository=FakeDomainsRepository(),
            rounds_repository=FakeRoundsRepository(),
        )

        self.assertEqual(response.current_cycle, 2027)
        self.assertEqual(response.ongoing_cycle, 2027)
        self.assertTrue(response.flags.enrollment_open)
        self.assertTrue(response.flags.domain_selection_enabled)
        self.assertEqual(response.domains[0].code, "TECH")
        self.assertEqual(response.domains[0].subdomains[0].code, "WEB")
        self.assertEqual(response.active_round.number, 1)

    def test_health_returns_ok_when_database_is_available(self):
        response = run_immediate_coroutine(health(database=FakeDatabase()))

        self.assertEqual(response, HealthResponse(status="ok", database="ok"))

    def test_health_returns_503_when_database_is_unavailable(self):
        with self.assertRaises(HTTPException) as raised:
            run_immediate_coroutine(health(database=FakeDatabase(failure=True)))

        self.assertEqual(raised.exception.status_code, 503)
        self.assertEqual(raised.exception.detail, "database_unavailable")


if __name__ == "__main__":
    unittest.main()
