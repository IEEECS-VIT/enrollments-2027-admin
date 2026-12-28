"""Persistence for enrollment rounds."""

from __future__ import annotations
from datetime import datetime, timezone
from typing import Any

from boto3.dynamodb.conditions import Attr

from app import activity
from ..db import Database
from ..models import Round, RoundStatus
from .config_repository import ConfigRepository


class RoundsRepository:
    """Repository for managing ``Round`` records in DynamoDB.

    Uses the single-table item layout:
        - ``PK``: ``CYCLE#<cycle>``
        - ``SK``: ``ROUND#<number:02d>``

    Attributes:
        db: Shared ``Database`` wrapper provided via dependency injection.

    Notes:
        This layout supports round discovery by response and result repositories.
        The service layer controls round transitions and prevents concurrent
        activation of multiple rounds. Writes preserve caller-supplied timestamps.
    """

    def __init__(self, db: Database) -> None:
        """Initialize the repository with a shared Database dependency.

        Args:
            db: Shared DynamoDB ``Database`` instance.
        """
        self.db = db

    @staticmethod
    def _pk(cycle: int) -> str:
        """Build the DynamoDB partition key.

        Args:
            cycle: Enrollment cycle year.

        Returns:
            str: Formatted DynamoDB key.
        """
        return f"CYCLE#{cycle}"

    @staticmethod
    def _sk(number: int) -> str:
        """Build the DynamoDB sort key.

        Args:
            number: Round number, starting at 1.

        Returns:
            str: Formatted DynamoDB key.

        Raises:
            ValueError: If number is less than 1.
        """
        if number < 1:
            raise ValueError("round number must be at least 1")
        return f"ROUND#{number:02d}"

    def _to_item(self, round_: Round) -> dict[str, Any]:
        """Convert a validated model into an item dictionary.

        Args:
            round_: Validated round model, including caller-supplied timestamps.

        Returns:
            dict[str, Any]: Item attributes; Database performs DynamoDB value serialization.
        """
        return {
            self.db.PK: self._pk(round_.cycle),
            self.db.SK: self._sk(round_.number),
            "status": round_.status.value,
            "grading_in_progress": round_.grading_in_progress,
            "created_at": round_.created_at,
            "last_modified_at": round_.last_modified_at,
        }

    def _from_item(self, item: dict[str, Any]) -> Round:
        """Convert a stored item into a validated model.

        Args:
            item: Raw item dictionary returned by the Database wrapper.

        Returns:
            Round: Validated model with its stored or supplied timestamps.

        Raises:
            ValueError: If key parsing or model validation fails.
            KeyError: If a stored item is missing a required attribute.
        """
        item = self.db.from_dynamo(item)
        pk, sk = item[self.db.PK], item[self.db.SK]
        if not isinstance(pk, str) or not pk.startswith("CYCLE#"):
            raise ValueError(f"Invalid round PK: {pk!r}")
        if not isinstance(sk, str) or not sk.startswith("ROUND#"):
            raise ValueError(f"Invalid round SK: {sk!r}")
        return Round(
            cycle=int(pk.removeprefix("CYCLE#")),
            number=int(sk.removeprefix("ROUND#")),
            status=item["status"],
            cutoff_in_progress=item.get("cutoff_in_progress"),
            grading_in_progress=item.get("grading_in_progress", False),
            created_at=item["created_at"],
            last_modified_at=item["last_modified_at"],
        )

    def create_round(self, round_: Round) -> Round:
        """Persist a new round without overwriting an existing round.

        Args:
            round_: Validated round model, including caller-supplied timestamps.

        Returns:
            Round: Validated model with its stored or supplied timestamps.

        Raises:
            ConditionFailedError: If the record already exists.
            DatabaseError: If a DynamoDB operation fails.
        """
        round_.created_at = datetime.now(timezone.utc)
        round_.last_modified_at = datetime.now(timezone.utc)

        self.db.put_item(self._to_item(round_), overwrite=False)
        return round_

    def get_round(self, cycle: int, number: int) -> Round | None:
        """Retrieve a single round by cycle and number.

        Args:
            cycle: Enrollment cycle year.
            number: Round number, starting at 1.

        Returns:
            Round | None: Matching model, or None when no record exists.

        Raises:
            DatabaseError: If a DynamoDB operation fails.
            ValueError: If key parsing or model validation fails.
            KeyError: If a stored item is missing a required attribute.
        """
        items = self.db.query(self._pk(cycle), sk_eq=self._sk(number), consistent_read=True)
        return self._from_item(items[0]) if items else None

    def get_rounds(self, cycle: int) -> list[Round]:
        """Retrieve all configured rounds in a cycle (UAP3, AAP5).

        Args:
            cycle: Enrollment cycle year.

        Returns:
            list[Round]: Matching models, or an empty list when none exist.

        Raises:
            DatabaseError: If a DynamoDB operation fails.
            ValueError: If key parsing or model validation fails.
            KeyError: If a stored item is missing a required attribute.
        """
        items = self.db.query(self._pk(cycle), sk_begins_with="ROUND#", consistent_read=True)
        return [self._from_item(item) for item in items]

    def get_active_round(self, cycle: int) -> Round | None:
        """Retrieve the active round in a cycle.

        Args:
            cycle: Enrollment cycle year.

        Returns:
            Round | None: Matching model, or None when no record exists.

        Raises:
            DatabaseError: If a DynamoDB operation fails.
            ValueError: If key parsing or model validation fails.
            KeyError: If a stored item is missing a required attribute.
            ValueError: If more than one round is active in the cycle.

        Notes:
            This lookup detects multiple active rounds but does not enforce
            uniqueness during writes.
        """
        items = self.db.query(
            self._pk(cycle),
            sk_begins_with="ROUND#",
            filter_condition=Attr("status").eq(RoundStatus.ACTIVE.value),
            consistent_read=True,
        )
        if len(items) > 1:
            raise ValueError(f"Cycle {cycle} has multiple active rounds")
        return self._from_item(items[0]) if items else None

    @classmethod
    def check_revision(cls, snapshot: Round) -> dict:
        """Pin validation to the round state observed before reading the results."""
        return {"ConditionCheck": {
            "Key": {"PK": cls._pk(snapshot.cycle), "SK": cls._sk(snapshot.number)},
            "ConditionExpression": "#status = :old AND last_modified_at = :version",
            "ExpressionAttributeNames": {"#status": "status"},
            "ExpressionAttributeValues": {
                ":old": snapshot.status.value, ":version": snapshot.last_modified_at,
            },
        }}

    def save_review(
        self,
        snapshot: Round,
        published_rounds: str,
        *,
        status: RoundStatus | None = None,
        cutoff: str | None = None,
        grading: bool = False,
        score_write: dict | None = None,
    ) -> Round:
        """Serialize score changes, cutoff boundaries and transitions with publication."""
        updated = snapshot.model_copy(update={
            "status": status or snapshot.status,
            "cutoff_in_progress": cutoff,
            "grading_in_progress": grading,
            "last_modified_at": datetime.now(timezone.utc),
        })
        change = self.check_revision(snapshot)["ConditionCheck"]
        change["UpdateExpression"] = (
            "SET #status = :new, last_modified_at = :now, cutoff_in_progress = :cutoff, "
            "grading_in_progress = :grading"
        )
        change["ExpressionAttributeValues"].update({
            ":new": updated.status.value, ":now": updated.last_modified_at, ":cutoff": cutoff,
            ":grading": grading,
        })
        writes = [
            ConfigRepository.check_publication(snapshot.cycle, published_rounds),
            {"Update": change},
        ]
        # Different rounds have different revision keys. Serialise activation on
        # a cycle-wide key outside the ROUND# range in the same transaction.
        slot = {"PK": self._pk(snapshot.cycle), "SK": "ACTIVE_ROUND"}
        if status is RoundStatus.ACTIVE:
            writes.append({"Put": {
                "Item": {**slot, "round_number": snapshot.number},
                "ConditionExpression": "attribute_not_exists(PK)",
            }})
        elif status is RoundStatus.CLOSED:
            writes.append({"Delete": {
                "Key": slot,
                # Rounds activated before this guard was introduced have no slot.
                "ConditionExpression": "attribute_not_exists(PK) OR round_number = :number",
                "ExpressionAttributeValues": {":number": snapshot.number},
            }})
        if score_write is not None:
            writes.append(score_write)
        activity.commit(self.db, writes)
        return updated

    def update_round(self, round_: Round) -> Round:
        """Replace an existing round without creating a missing record.

        Args:
            round_: Validated round model, including caller-supplied timestamps.

        Returns:
            Round: Validated model with its stored or supplied timestamps.

        Raises:
            ConditionFailedError: If the record does not exist.
            DatabaseError: If a DynamoDB operation fails.
        """
        round_.last_modified_at = datetime.now(timezone.utc)

        self.db.put_item(
            self._to_item(round_), condition=Attr(self.db.PK).exists()
        )
        return round_

    def delete_round(self, cycle: int, number: int, version: datetime | None = None) -> None:
        """Delete a round, provided it is still a draft.

        Args:
            cycle: Enrollment cycle year.
            number: Round number, starting at 1.

        Raises:
            ConditionFailedError: If the round is missing or no longer a draft.
            DatabaseError: If a DynamoDB operation fails.
        """
        self.db.delete_item(
            self._pk(cycle),
            self._sk(number),
            condition=Attr("status").eq(RoundStatus.DRAFT.value) & (Attr("last_modified_at").eq(self.db.to_dynamo(version)) if version else Attr("PK").exists()),
        )
