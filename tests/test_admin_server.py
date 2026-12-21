"""The production admin API must not serve student routes."""

import unittest

from fastapi.testclient import TestClient

from app.admin_server import app
from app.main import create_app


class AdminServerRoutesTest(unittest.TestCase):
    def setUp(self):
        self.paths = set(app.openapi()["paths"])

    def test_only_admin_config_and_health_routes_are_served(self):
        others = {path for path in self.paths if not path.startswith("/admin/")}
        self.assertEqual(others, {"/config", "/health"})

    def test_student_routes_are_left_out(self):
        student = set(create_app().openapi()["paths"]) - self.paths
        self.assertIn("/application", student)
        self.assertIn("/dashboard", student)
        client = TestClient(app)
        for method, path in (("get", "/application"), ("post", "/application"), ("get", "/dashboard")):
            with self.subTest(path=path, method=method):
                self.assertEqual(getattr(client, method)(path).status_code, 404)

    def test_admin_routes_used_by_the_portal_are_served(self):
        for path in ("/admin/login", "/admin/me", "/admin/flags", "/admin/domains", "/config"):
            with self.subTest(path=path):
                self.assertIn(path, self.paths)


if __name__ == "__main__":
    unittest.main()
