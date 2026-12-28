"""Repository layer for admin profile persistence in DynamoDB."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from boto3.dynamodb.conditions import Attr

from app import activity
from ..db import Database
from ..models import Admin
from ..models.admin import AdminRole
from .users_repository import UsersRepository


class AdminsRepository:
    """Repository for managing ``Admin`` records in DynamoDB.

    Uses the single-table item layout:
        - ``PK``: ``ADMIN#<firebase_uid>``
        - ``SK``: ``PROFILE``

    Attributes:
        db: Shared ``Database`` wrapper instance provided via dependency injection.
    """

    PK_PREFIX = "ADMIN#"
    PROFILE_SK = "PROFILE"

    def __init__(self, db: Database) -> None:
        """Initialize the repository with a ``Database`` dependency.

        Args:
            db: Shared DynamoDB ``Database`` instance.
        """
        self.db = db

    def _pk(self, admin_id: str) -> str:
        """Build the DynamoDB partition key for an admin ID."""
        return f"{self.PK_PREFIX}{admin_id}"

    @staticmethod
    def _logout_key(uid: str, auth_time: int) -> tuple[str, str]:
        """Scope sign-out to one Firebase identity and sign-in time."""
        return f"ADMIN_SESSION#{uid}", f"LOGOUT#{auth_time}"

    def sign_out(self, uid: str, auth_time: int) -> None:
        """Keep the marker across token refreshes without storing credentials."""
        pk, sk = self._logout_key(uid, auth_time)
        self.db.put_item({self.db.PK: pk, self.db.SK: sk})

    def is_signed_out(self, uid: str, auth_time: int) -> bool:
        """Read the marker consistently so logout takes effect immediately."""
        pk, sk = self._logout_key(uid, auth_time)
        return bool(self.db.query(pk, sk_eq=sk, consistent_read=True))

    def profile_counts(self) -> dict[str, int]:
        """Count all student and admin profiles, including preloaded accounts.

        The UID indexes omit unlinked accounts. Read only profile keys in one
        scan so applications and other records never inflate the totals.
        """
        profiles = self.db.scan(
            filter_condition=Attr(self.db.SK).eq(self.PROFILE_SK),
            projection=(self.db.PK,),
        )
        totals = {"students": 0, "admins": 0}
        for profile in profiles:
            key = profile[self.db.PK]
            if key.startswith(UsersRepository.PK_PREFIX):
                totals["students"] += 1
            elif key.startswith(self.PK_PREFIX):
                totals["admins"] += 1
        return totals

    def profile_item(self, admin: Admin) -> dict[str, Any]:
        """Convert an ``Admin`` model into a DynamoDB item dictionary."""
        if not admin.id or admin.firebase_uid not in (None, admin.id):
            raise ValueError("Admin ID must be the Firebase UID")
        return {
            self.db.PK: self._pk(admin.id),
            self.db.SK: self.PROFILE_SK,
            "name": admin.name,
            "email": str(admin.email),
            "role": admin.role,
            "firebase_uid": admin.id,
            "created_at": admin.created_at,
            "last_modified_at": admin.last_modified_at,
        }

    def _from_item(self, item: dict[str, Any]) -> Admin:
        """Convert a raw DynamoDB item dictionary into a validated ``Admin`` model.

        Args:
            item: Raw dictionary returned by ``Database`` operations.

        Returns:
            Admin: Validated ``Admin`` instance.

        Raises:
            ValueError: If the item's ``PK`` does not match ``ADMIN#<id>`` or
                attribute validation fails.
        """
        pk = item[self.db.PK]
        if not isinstance(pk, str) or not pk.startswith(self.PK_PREFIX):
            raise ValueError(f"Invalid admin PK format: {pk!r}")

        return Admin(
            id=pk.removeprefix(self.PK_PREFIX),
            name=item["name"],
            email=item["email"],
            role="god" if item.get("role") == "god" else "admin",
            firebase_uid=item.get("firebase_uid"),
            created_at=item["created_at"],
            last_modified_at=item["last_modified_at"],
        )

    def create_admin(self, admin: Admin) -> Admin:
        """Persist a new admin profile without overwriting an existing admin.

        Set ``admin.id`` to the exact Firebase Authentication UID.

        Args:
            admin: Validated ``Admin`` model to insert.

        Returns:
            Admin: The persisted ``Admin`` model.

        Raises:
            ConditionFailedError: If a profile with the same ``admin.id`` already exists.
            DatabaseError: If the DynamoDB ``PutItem`` operation fails.
        """
        now = datetime.now(timezone.utc)
        admin.created_at = now
        admin.last_modified_at = now

        item = self.profile_item(admin)
        self.db.put_item(item, overwrite=False)
        admin.firebase_uid = admin.id
        return admin

    def get_admin(self, admin_id: str) -> Admin | None:
        """Retrieve an admin profile by admin ID (Access Pattern AAP1).

        Args:
            admin_id: Unique admin identifier (without the ``ADMIN#`` prefix).

        Returns:
            Admin | None: The matching ``Admin`` model, or ``None`` if not found.

        Raises:
            DatabaseError: If the DynamoDB ``GetItem`` operation fails.
            ValueError: If the stored item has an invalid format.
        """
        # Read current privileges on every request.
        item = self.db.get_item(self._pk(admin_id), self.PROFILE_SK, consistent_read=True)
        return self._from_item(item) if item is not None else None

    def list_admins(self) -> list[Admin]:
        rows = self.db.scan(
            filter_condition=Attr(self.db.PK).begins_with(self.PK_PREFIX)
            & Attr(self.db.SK).eq(self.PROFILE_SK),
            consistent_read=True,
        )
        return sorted(map(self._from_item, rows), key=lambda admin: (admin.name.casefold(), admin.id))

    def _require_god(self, actor: Admin) -> dict[str, Any]:
        return {"ConditionCheck": {
            "Key": {"PK": self._pk(actor.id), "SK": self.PROFILE_SK},
            "ConditionExpression": "#role = :god",
            "ExpressionAttributeNames": {"#role": "role"},
            "ExpressionAttributeValues": {":god": "god"},
        }}

    def add_admin(self, actor: Admin, uid: str, name: str, email: str) -> Admin:
        """Grant only the normal role, without overwriting any existing profile."""
        now = datetime.now(timezone.utc)
        admin = Admin(id=uid, firebase_uid=uid, name=name, email=email, role="admin",
                      created_at=now, last_modified_at=now)
        activity.commit(self.db, [
            self._require_god(actor),
            {"Put": {
                "Item": {**self.profile_item(admin), "created_by": actor.id},
                "ConditionExpression": "attribute_not_exists(PK)",
            }},
        ])
        return admin

    def change_role(self, actor: Admin, target: Admin, role: AdminRole) -> Admin:
        """Recheck the acting god and target revision together to prevent mutual demotions."""
        now = datetime.now(timezone.utc)
        activity.commit(self.db, [
            self._require_god(actor),
            {"Update": {
                "Key": {"PK": self._pk(target.id), "SK": self.PROFILE_SK},
                "ConditionExpression": "last_modified_at = :revision",
                "UpdateExpression": "SET #role = :new, last_modified_at = :now, role_changed_by = :actor",
                "ExpressionAttributeNames": {"#role": "role"},
                "ExpressionAttributeValues": {
                    ":revision": target.last_modified_at, ":new": role, ":now": now, ":actor": actor.id,
                },
            }},
        ])
        return target.model_copy(update={"role": role, "last_modified_at": now})

    def update_admin(self, admin_id: str, updates: dict[str, Any]) -> Admin:
        """Update fields on an existing pre-loaded admin profile."""
        if "firebase_uid" in updates and updates["firebase_uid"] != admin_id:
            raise ValueError("Changing a Firebase UID requires moving the profile")
        updates["last_modified_at"] = datetime.now(timezone.utc)
        self.db.update_item(
            self._pk(admin_id),
            self.PROFILE_SK,
            updates,
            must_exist=True,
        )
        return self.get_admin(admin_id)
