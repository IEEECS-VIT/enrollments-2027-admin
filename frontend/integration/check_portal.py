"""Run from the repository root with the Firebase and DynamoDB emulators up."""

from datetime import datetime, timedelta
import os
from pathlib import Path
import subprocess
import sys
from threading import Thread
from time import sleep

from unittest.mock import patch

import uvicorn


class SubmissionClock(datetime):
    """The disposable portal fixture needs submissions older than the grading cooldown."""

    @classmethod
    def now(cls, tz=None):
        return datetime.now(tz) - timedelta(minutes=31)


def main() -> None:
    backend = Path.cwd()
    frontend = Path(__file__).resolve().parents[1]
    if not (backend / "devtools/local_api.py").is_file():
        raise SystemExit("Run this check from the backend root containing devtools/local_api.py.")

    sys.path[:0] = [str(backend), str(backend / "tests")]
    from devtools.local_api import configure, prepare_auth, seed

    configure()
    os.environ["DYNAMODB_TEST_ENDPOINT_URL"] = "http://127.0.0.1:18000"
    prepare_auth()
    prepare_auth("local-god", "god@example.com", "Local Super Admin")
    prepare_auth("local-student-112", "student112@example.com", "Rohan Kapoor")

    from app.admin.participation import ParticipationCache
    from app.dependencies import get_database
    from app.db.repository import QuestionsRepository, RoundQuestionConfigRepository
    from app.main import create_app
    from test_dynamodb_integration import local_database

    with local_database() as db, patch("app.db.repository.responses_repository.datetime", SubmissionClock):
        if get_database().table_name != db.table_name:
            raise RuntimeError("The API must use the disposable test table.")
        seed(db, student_uid="local-student-112")
        # Exercise mixed grading with an actual student attempt in the disposable table.
        questions = QuestionsRepository(db)
        mcq = questions.get_question(2027, 1, "WEB", "WEB-1")
        questions.create_question(mcq.model_copy(update={"round_number": 2, "id": "WEB-2-mcq"}))
        configs = RoundQuestionConfigRepository(db)
        mix = configs.get_config(2027, 2, "WEB")
        configs.update_config(mix.model_copy(update={"mcq_count": 1}))
        app = create_app()
        # Exercise snapshot expiry during the student flow without waiting a full minute.
        app.state.participation = ParticipationCache(ttl_seconds=1)
        routes = {
            (method.upper(), path)
            for path, operations in app.openapi()["paths"].items()
            for method in operations
        }
        verified = set()

        @app.middleware("http")
        async def record_routes(request, call_next):
            response = await call_next(request)
            route = request.scope.get("route")
            if route and 200 <= response.status_code < 300:
                verified.add((request.method, route.path))
            return response

        server = uvicorn.Server(uvicorn.Config(
            app, host="127.0.0.1", port=8001, log_level="warning",
            loop="asyncio:SelectorEventLoop",
        ))
        thread = Thread(target=server.run, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started or not thread.is_alive():
                    break
                sleep(0.1)
            if not server.started:
                raise RuntimeError("Could not start the isolated API on port 8001.")
            subprocess.run(
                ["node", "integration/connected.mjs"],
                cwd=frontend, check=True, timeout=150,
                env={**os.environ, "VITE_DATA_MODE": "local", "VITE_LOCAL_API_PORT": "8001"},
            )
            if routes - verified:
                raise AssertionError(f"Missing successful responses for {sorted(routes - verified)}")
            print(f"Verified all {len(routes)} API operations.")
        finally:
            server.should_exit = True
            thread.join(timeout=10)


if __name__ == "__main__":
    main()
