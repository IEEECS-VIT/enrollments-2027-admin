"""Start the full API on loopback with Firebase Auth Emulator and DynamoDB Local.

Run from the backend root with python -m devtools.local_api.
This module never runs in the deployed application.
"""

import os
from datetime import datetime, timezone

import uvicorn
from firebase_admin import auth

from app.db import Database
from app.db.models import (
    Admin, Application, Domain, Question, Response, Round, RoundAttempt,
    RoundResult, Subdomain, User,
)
from app.db.models.round_config import RoundQuestionConfig
from app.db.repository import (
    AdminsRepository, ApplicationsRepository, AttemptsRepository,
    DomainsRepository, QuestionsRepository, ResponsesRepository,
    ResultsRepository, RoundQuestionConfigRepository, RoundsRepository, UsersRepository,
)

PROJECT = "demo-enrollments-2027"
TABLE = "enrollments-admin-local"
ADMIN_ID = "local-admin"
EMAIL = "admin@example.com"
GOD_ID = "local-god"
GOD_EMAIL = "god@example.com"


def configure() -> None:
    # Set process-local values before importing the FastAPI application.
    os.environ.update(
        APP_ENV="local", FIREBASE_PROJECT_ID=PROJECT,
        FIREBASE_AUTH_EMULATOR_HOST="127.0.0.1:9099",
        FIREBASE_CREDENTIALS_JSON="", GOOGLE_APPLICATION_CREDENTIALS="",
        ALLOWED_EMAIL_DOMAINS="example.com", CURRENT_CYCLE="2027",
        ENROLLMENT_OPEN="true", DOMAIN_SELECTION_ENABLED="true", PUBLISHED_ROUNDS="",
        CORS_ORIGINS="http://localhost:8080,http://127.0.0.1:8080,http://localhost:8082",
        DYNAMODB_ENDPOINT_URL="http://127.0.0.1:18000", DYNAMODB_TABLE_NAME=TABLE,
        AWS_ACCESS_KEY_ID="localtest", AWS_SECRET_ACCESS_KEY="localtest", AWS_REGION="us-east-1",
    )


def prepare_auth(uid: str = ADMIN_ID, email: str = EMAIL, name: str = "Local Admin") -> None:
    from app.auth.firebase import init_firebase

    if os.environ.get("FIREBASE_AUTH_EMULATOR_HOST") != "127.0.0.1:9099":
        raise RuntimeError("Start the local Firebase emulator first.")
    if init_firebase().project_id != PROJECT:
        raise RuntimeError("Expected the local demo project.")
    try:
        auth.get_user(uid)
    except auth.UserNotFoundError:
        account = auth.ImportUserRecord(
            uid=uid, email=email, display_name=name, email_verified=True,
            provider_data=[auth.UserProvider(uid=uid, provider_id="google.com", email=email)],
        )
        if auth.import_users([account]).failure_count:
            raise RuntimeError("Could not create the local emulator account.")


def create_table(db: Database) -> bool:
    if db.table.meta.client.meta.endpoint_url != "http://127.0.0.1:18000" or db.table_name != TABLE:
        raise RuntimeError("Local setup can only create the development table.")
    try:
        db.table.load()
        return False
    except db.table.meta.client.exceptions.ResourceNotFoundException:
        pass

    def keys(prefix):
        return [
            {"AttributeName": prefix + "PK", "KeyType": "HASH"},
            {"AttributeName": prefix + "SK", "KeyType": "RANGE"},
        ]

    indexes = [f"GSI{i}" for i in range(1, 6)]
    table = db.resource.create_table(
        TableName=TABLE, KeySchema=keys(""), BillingMode="PAY_PER_REQUEST",
        AttributeDefinitions=[
            {"AttributeName": prefix + key, "AttributeType": "S"}
            for prefix in ["", *indexes] for key in ("PK", "SK")
        ],
        GlobalSecondaryIndexes=[
            {"IndexName": name, "KeySchema": keys(name), "Projection": {"ProjectionType": "ALL"}}
            for name in indexes
        ],
    )
    table.wait_until_exists()
    return True


def prepare_local_admins(db: Database) -> None:
    """Create only missing test profiles. Never reset a role changed in the portal."""
    if db.table.meta.client.meta.endpoint_url != "http://127.0.0.1:18000":
        raise RuntimeError("Local test roles require DynamoDB Local.")
    admins = AdminsRepository(db)
    now = datetime.now(timezone.utc)
    for uid, email, name, role in [
        (ADMIN_ID, EMAIL, "Local Admin", "admin"),
        (GOD_ID, GOD_EMAIL, "Local Super Admin", "god"),
    ]:
        if admins.get_admin(uid) is None:
            admins.create_admin(Admin(id=uid, email=email, name=name, role=role, created_at=now, last_modified_at=now))


def seed(db: Database, *, student_uid: str | None = None) -> None:
    """Populate only a new local table with synthetic applications and quiz data."""
    if os.environ.get("FIREBASE_AUTH_EMULATOR_HOST") != "127.0.0.1:9099":
        raise RuntimeError("Local fixtures require the Firebase Auth Emulator.")
    if db.table.meta.client.meta.endpoint_url != "http://127.0.0.1:18000":
        raise RuntimeError("Local fixtures require DynamoDB Local.")
    now = datetime.now(timezone.utc)
    stamps = dict(created_at=now, last_modified_at=now)
    prepare_local_admins(db)
    catalog = DomainsRepository(db)
    for code, name in [("TECH", "Technical"), ("DESIGN", "Design"), ("MGMT", "Management")]:
        catalog.create_domain(Domain(code=code, name=name, **stamps))
    for number, status in [(1, "closed"), (2, "active"), (3, "draft")]:
        RoundsRepository(db).create_round(Round(number=number, cycle=2027, status=status, **stamps))
    tracks = [
        ("TECH", "WEB", "Web Development", "Which status means a resource is missing?", "404", "200"),
        ("TECH", "CC", "Competitive Coding", "Which structure is FIFO?", "Queue", "Stack"),
        ("TECH", "APP", "App Development", "Which language does Flutter use?", "Dart", "Swift"),
        ("TECH", "AIML", "AI & ML", "Which task predicts a continuous value?", "Regression", "Clustering"),
        ("DESIGN", "UIUX", "UI/UX Design", "What does a wireframe describe?", "Layout", "Audio"),
        ("DESIGN", "VIDEO", "Video Editing", "What does FPS measure?", "Frame rate", "Bit depth"),
        ("MGMT", "EVENTS", "Events", "Which document sets event timings?", "Run sheet", "Invoice"),
        ("MGMT", "PNM", "Publicity and Marketing", "Which metric counts unique viewers?", "Reach", "Clicks"),
    ]
    for parent, code, name, prompt, answer, other in tracks:
        catalog.create_subdomain(Subdomain(domain_code=parent, code=code, name=name, **stamps))
        for number, text in enumerate([
            prompt, f"Describe a project in {name}.", f"How would you mentor a beginner in {name}?"
        ], 1):
            base = dict(cycle=2027, round_number=number, subdomain_code=code, **stamps)
            mcq = number == 1
            QuestionsRepository(db).create_question(Question(
                id=f"{code}-{number}", question=text, type="mcq" if mcq else "subjective",
                options={"a": answer, "b": other} if mcq else None, correct="a" if mcq else None, **base,
            ))
            RoundQuestionConfigRepository(db).create_config(RoundQuestionConfig(
                mcq_count=int(mcq), subjective_count=int(not mcq), **base,
            ))
    applications = ApplicationsRepository(db)
    for n, name, code, score, cutoff in [
        (104, "Aarav Mehta", "WEB", 86, 80), (108, "Ananya Iyer", "CC", 79, 70),
        (112, "Rohan Kapoor", "WEB", 72, 80), (117, "Meera Nair", "CC", 61, 70),
        (121, "Kabir Shah", "AIML", 54, None), (125, "Diya Rao", "WEB", None, None),
        (126, None, "CC", None, None),
    ]:
        owner = f"STU-{n}" if name else "STU-104"
        if name:
            email = f"student{n}@example.com"
            try:
                firebase_user = auth.create_user(
                    email=email,
                    display_name=name,
                )
            except auth.EmailAlreadyExistsError:
                firebase_user = auth.get_user_by_email(email)
            UsersRepository(db).create_user(User(
                id=owner, name=name, reg_no=f"25BCE{n:04d}", email=email, **stamps,
                firebase_uid=firebase_user.uid,
                username="student112" if n == 112 else None,
                mobile_no="9876543211" if n == 112 else None,
            ))
        app_id = f"APP-{n}"
        applications.create_application(Application(
            id=app_id, cycle=2027, user_id=owner, domain_code="TECH", subdomain_code=code, **stamps,
        ))
        for number in ([1, 2] if n in (104, 108) else [1]):
            key = dict(application_id=app_id, cycle=2027, round_number=number, **stamps)
            question = f"{code}-{number}"
            AttemptsRepository(db).create_attempt(RoundAttempt(
                question_ids=[question], started_at=now, **key,
            ))
            ResponsesRepository(db, applications).create_response(Response(
                id=question, response="a" if number == 1 else "I built a campus event tracker.", **key,
            ))
        if score is not None:
            decision = "pending" if cutoff is None else "qualified" if score >= cutoff else "disqualified"
            ResultsRepository(db).create_result(RoundResult(
                application_id=app_id, cycle=2027, round_number=1, score=score,
                cutoff=cutoff, status=decision, **stamps,
            ), user_id=owner)


def main() -> None:
    configure()
    prepare_auth()
    prepare_auth(GOD_ID, GOD_EMAIL, "Local Super Admin")
    db = Database()
    if create_table(db):
        seed(db)
    else:
        prepare_local_admins(db)
    # On Windows the proactor transport reports a connection reset on browser reload.
    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, loop="asyncio:SelectorEventLoop")


if __name__ == "__main__":
    main()
