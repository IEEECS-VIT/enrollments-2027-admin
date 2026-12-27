"""Admin access to preloaded student profiles."""

from __future__ import annotations

from datetime import datetime, timezone
import logging
from typing import Annotated
from firebase_admin import auth as firebase_auth
from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
    model_validator,
)

from app.db import ConditionFailedError, Database, DatabaseError
from app import activity
from app.db.models import User
from app.db.repository import ApplicationsRepository, UsersRepository

from .errors import AdminConflict, AdminResourceNotFound
from .pagination import PageParams, matches, paginate

logger = logging.getLogger(__name__)


def _uppercase(value: object) -> object:
    return value.strip().upper() if isinstance(value, str) else value


Registration = Annotated[
    str, Field(pattern=r"^[0-9]{2}[A-Z]{3}[0-9]{4}$"), BeforeValidator(_uppercase)
]
Name = Annotated[str, Field(min_length=1, max_length=255)]
Mobile = Annotated[str, Field(pattern=r"^(?:\+91)?[0-9]{10}$")]


class _Payload(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    @field_validator("name", "email", check_fields=False)
    @classmethod
    def reject_reserved_prefix(cls, value: str | None) -> str | None:
        if value is not None and value.startswith(Database.DATETIME_PREFIX):
            raise ValueError("Reserved storage prefix")
        return value


class UserCreate(_Payload):
    name: Name
    reg_no: Registration
    email: EmailStr
    mobile_no: Mobile | None = None


class UserBatchItem(_Payload):
    """A single row from a CSV import: name, registration number and email."""
    name: Name
    reg_no: Registration
    email: EmailStr


class BatchResult(BaseModel):
    """Outcome for one imported row."""
    row: int
    name: str
    reg_no: str
    email: str
    status: str  # "created" | "skipped" | "error"
    user_id: str | None = None
    firebase_uid: str | None = None
    reconciled: bool = False
    error: str | None = None


class BatchImportResult(BaseModel):
    created: int
    skipped: int
    errors: int
    results: list[BatchResult]


class UserUpdate(_Payload):
    """Only supplied fields change. A supplied value cannot be null."""

    name: Name | None = None
    reg_no: Registration | None = None
    email: EmailStr | None = None
    mobile_no: Mobile | None = None

    @model_validator(mode="after")
    def validate_changes(self) -> UserUpdate:
        if not self.model_fields_set:
            raise ValueError("Supply at least one profile field")
        if any(getattr(self, key) is None for key in self.model_fields_set):
            raise ValueError("Profile fields cannot be null")
        return self


class UserOut(BaseModel):
    """Public profile fields, including any username selected on first login."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    reg_no: str
    email: EmailStr
    mobile_no: str | None
    username: str | None
    created_at: datetime
    last_modified_at: datetime


def list_users(
    users: UsersRepository,
    params: PageParams,
    reg_no: str | None,
    email: str | None,
) -> dict:
    profiles = [
        user
        for user in users.get_users()
        if (reg_no is None or user.reg_no == reg_no)
        and (email is None or user.email.casefold() == email.casefold())
        and matches(
            params.q, user.id, user.name, user.reg_no, user.email, user.mobile_no, user.username
        )
    ]
    profiles.sort(key=lambda user: (user.reg_no, user.id))
    return paginate(profiles, params)


def get_user(user_id: str, users: UsersRepository) -> User:
    user = users.get_user(user_id)
    if user is None:
        raise AdminResourceNotFound("user_not_found")
    return user


def _check_unique(user: User, users: UsersRepository) -> None:
    # Profiles imported before identity reservations were introduced have no lock.
    email = user.email.casefold()
    for user_id, reg_no, existing_email in users.get_identities():
        if user_id != user.id and (reg_no == user.reg_no or existing_email == email):
            raise AdminConflict("user_already_exists")


def _firebase_account(email: str, name: str, users: UsersRepository):
    """Create an account or reuse a verified, enabled, unlinked account."""
    try:
        return firebase_auth.create_user(email=email, display_name=name), True
    except firebase_auth.EmailAlreadyExistsError:
        account = firebase_auth.get_user_by_email(email)
        if not account.email_verified or account.disabled:
            raise AdminConflict("firebase_account_requires_review")
        if users.db.get_item(users._pk(account.uid), users.PROFILE_SK, consistent_read=True):
            raise AdminConflict("firebase_account_requires_review")
        if users.has_firebase_profile(account.uid):
            raise AdminConflict("firebase_account_requires_review")
        return account, False


def _cleanup_new_account(uid: str) -> bool:
    try:
        firebase_auth.delete_user(uid)
        return True
    except Exception:
        logger.exception("Failed to clean up newly created Firebase account %s", uid)
        return False


def create_user(payload: UserCreate, users: UsersRepository) -> User:
    """Create or reconcile a Firebase account, then write its DynamoDB profile.

    The DynamoDB ``id`` is the Firebase ``uid``, so ``USER#<id>`` keys match the
    sign-in identity. The Firebase ``uid`` is also stored as ``firebase_uid`` on
    the profile and the repository writes the ``FIREBASE#<firebase_uid>`` GSI5
    lookup key.
    """
    now = datetime.now(timezone.utc)

    # Check legacy profiles before making any Firebase changes.
    if any(reg == payload.reg_no or email == payload.email.casefold()
           for _, reg, email in users.get_identities()):
        raise AdminConflict("user_already_exists")
    firebase_user, created_account = _firebase_account(str(payload.email), payload.name, users)

    user = User(
        id=firebase_user.uid,
        created_at=now,
        last_modified_at=now,
        firebase_uid=firebase_user.uid,
        **payload.model_dump(),
    )
    try:
        activity.record("students", "student_added", user.id)
        users.create_user(user, reserve_identity=True)
    except ConditionFailedError as exc:
        if created_account and not _cleanup_new_account(firebase_user.uid):
            raise AdminConflict("firebase_cleanup_requires_review") from exc
        raise AdminConflict("user_create_conflict") from exc
    except DatabaseError:
        # A transport failure can occur after the transaction commits. Never
        # delete the account when the outcome of the profile write is unknown.
        logger.exception("Profile write outcome unknown for Firebase account %s", firebase_user.uid)
        raise
    return user


def batch_create_users(items: list[UserBatchItem], users: UsersRepository) -> BatchImportResult:
    """Create multiple student profiles from CSV import rows.

    Each row creates or reconciles a Firebase Authentication account, then writes a DynamoDB
    ``User`` profile bound to that Firebase UID. Profiles are created without a
    mobile number, so the student must complete onboarding (choose a username
    and mobile number) on first login before accessing student routes.

    Returns a per-row summary so the caller can report which rows succeeded
    and which were skipped or errored.
    """
    now = datetime.now(timezone.utc)
    results: list[BatchResult] = []
    created = skipped = errors = 0

    # Preload existing profiles once so we can reject duplicates without a
    # per-row database scan.
    identities = users.get_identities()
    existing = {email for _, _, email in identities if email}
    existing_reg = {reg_no for _, reg_no, _ in identities if reg_no}

    for index, item in enumerate(items, start=1):
        email_key = item.email.casefold()
        result = BatchResult(
            row=index, name=item.name, reg_no=item.reg_no, email=item.email, status="error"
        )

        if email_key in existing:
            result.status = "skipped"
            result.error = "Email already registered"
            skipped += 1
            results.append(result)
            continue
        if item.reg_no in existing_reg:
            result.status = "skipped"
            result.error = "Registration number already registered"
            skipped += 1
            results.append(result)
            continue

        try:
            firebase_user, created_account = _firebase_account(str(item.email), item.name, users)
        except AdminConflict:
            result.status = "error"
            result.error = "Existing Firebase account requires manual review"
            errors += 1
            results.append(result)
            continue
        except DatabaseError:
            result.error = "Database lookup failed; retry or review before importing"
            errors += 1
            results.append(result)
            continue
        except Exception as exc:  # firebase_admin may raise various transport errors
            result.status = "error"
            result.error = f"Firebase account creation failed: {exc}"
            errors += 1
            results.append(result)
            continue

        user = User(
            id=firebase_user.uid,
            created_at=now,
            last_modified_at=now,
            firebase_uid=firebase_user.uid,
            **item.model_dump(),
        )
        try:
            users.create_user(user, reserve_identity=True)
        except ConditionFailedError:
            result.status = "error"
            result.error = "Profile write conflict; retry or review existing reservations"
            if created_account and not _cleanup_new_account(firebase_user.uid):
                result.error += "; Firebase cleanup failed, manual review required"
            errors += 1
            results.append(result)
            continue
        except DatabaseError:
            logger.exception("Profile write outcome unknown for Firebase account %s", firebase_user.uid)
            result.error = "Profile write outcome unknown; review Firebase and DynamoDB before retrying"
            errors += 1
            results.append(result)
            continue

        existing.add(email_key)
        existing_reg.add(item.reg_no)
        result.status = "created"
        result.user_id = user.id
        result.firebase_uid = firebase_user.uid
        result.reconciled = not created_account
        created += 1
        results.append(result)

    activity.record("students", "students_imported", "CSV import", created=created, skipped=skipped,
                    errors=errors, status="partial" if errors else "success")
    return BatchImportResult(created=created, skipped=skipped, errors=errors, results=results)


def update_user(user_id: str, payload: UserUpdate, users: UsersRepository) -> User:
    current = get_user(user_id, users)
    updated = current.model_copy(update=payload.model_dump(exclude_unset=True))
    updated.last_modified_at = datetime.now(timezone.utc)
    if current.reg_no != updated.reg_no or current.email.casefold() != updated.email.casefold():
        _check_unique(updated, users)
    try:
        fields = sorted(k for k in payload.model_fields_set if getattr(current, k) != getattr(updated, k))
        if fields:
            activity.record("students", "student_updated", user_id, fields=fields)
        users.update_profile(current, updated)
    except ConditionFailedError as exc:
        raise AdminConflict("user_update_conflict") from exc
    return updated


def delete_user(
    user_id: str, users: UsersRepository, applications: ApplicationsRepository
) -> None:
    # Read the revision first so a new application racing the check prevents deletion.
    user, revision = users.get_user_with_revision(user_id)
    if user is None:
        raise AdminResourceNotFound("user_not_found")
    if applications.has_applications_for_user(user_id):
        raise AdminConflict("user_has_applications")
    try:
        activity.record("students", "student_deleted", user_id)
        users.delete_profile(user, revision)
    except ConditionFailedError as exc:
        raise AdminConflict("user_delete_conflict") from exc
