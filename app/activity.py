"""Request-scoped, append-only admin events. Only pass approved fields to record()."""

from __future__ import annotations

import calendar
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
import logging
import re
from uuid import uuid4, uuid5, NAMESPACE_URL

from app.db import Database

logger = logging.getLogger(__name__)


@dataclass
class Activity:
    actor_id: str
    actor: str
    role: str
    event: dict | None = None
    committed: bool = False


# FastAPI copies the context to synchronous handlers. Mutate the request's
# Activity object, never the shared database client or the current admin.
current: ContextVar[Activity | None] = ContextVar("admin_activity", default=None)


def safe_text(value: str) -> str:
    if "@" in value or re.fullmatch(r"\+?[\d ()-]{10,18}", value):
        return "[redacted]"
    return value[:120]


def record(
    module: str, action: str, target: str, *,
    cycle: int | None = None, number: int | None = None, subdomain: str | None = None,
    before: dict | None = None, after: dict | None = None, status: str = "success",
    **details,
) -> None:
    """Record one event per request. Bulk actions must supply a single summary."""
    activity = current.get()
    if not activity:
        return
    old, new = before or {}, after or {}
    changed = {k for k in old.keys() | new.keys() if old.get(k) != new.get(k)}
    if before is not None and after is not None and not changed and not details:
        return
    # The failure handler explicitly clears a pending success before recording a failure.
    if activity.event is not None or activity.committed:
        logger.warning(
            "Ignored a second admin activity event in one request (first event %s)",
            "committed" if activity.committed else "pending",
        )
        return
    activity.event = {
        "module": module, "action": action, "target": safe_text(target), "status": status,
        "cycle": cycle, "round_number": number,
        "subdomain": safe_text(subdomain) if subdomain else None,
        "before": {k: v for k, v in old.items() if k in changed},
        "after": {k: v for k, v in new.items() if k in changed},
        "details": details,
    }


def item(activity: Activity) -> dict:
    now = datetime.now(timezone.utc)
    event = activity.event
    assert event
    # Collapse repeated failures by actor and operation within a UTC minute.
    # Never save submitted values, exception bodies or raw URLs on failures.
    if event["status"] in ("failed", "denied"):
        now = now.replace(second=0, microsecond=0)
        suffix = uuid5(NAMESPACE_URL, f"{activity.actor_id}/{event['action']}/{event['status']}").hex
    else:
        suffix = uuid4().hex
    expires = now.replace(year=now.year + 1, day=min(now.day, calendar.monthrange(now.year + 1, now.month)[1]))
    identifier = f"{now:%Y%m%dT%H%M%S%fZ}-{suffix}"
    return {
        "PK": f"ACTIVITY#{now:%Y%m}", "SK": f"EVENT#{identifier}",
        "id": identifier, "created_at": now.isoformat(),
        "audit_expires_at": int(expires.timestamp()),
        "actor_id": safe_text(activity.actor_id), "actor": safe_text(activity.actor),
        "role": activity.role, **event,
    }


def commit(db: Database, writes: list[dict]) -> None:
    """Include a prepared event in the same transaction as the mutation."""
    activity = current.get()
    if not activity or not activity.event or activity.committed or len(writes) >= 100:
        # A full transaction (e.g. a reset of 96 responses) has no free slot.
        # Its pending event is written at request completion instead.
        db.transact_write(writes)
        return
    db.transact_write([*writes, {"Put": {
        "Item": item(activity), "ConditionExpression": "attribute_not_exists(PK)",
    }}])
    activity.committed = True
