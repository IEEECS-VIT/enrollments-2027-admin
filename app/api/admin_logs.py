"""Read-only activity history and the lifetime of an authenticated admin action."""

from datetime import date, datetime, time, timedelta, timezone
import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel

from app import activity
from app.auth.dependencies import get_current_admin, require_god
from app.db import ConditionFailedError, Database, DatabaseError
from app.db.models import Admin
from app.dependencies import get_database

router = APIRouter(prefix="/admin/logs", tags=["admin-logs"], dependencies=[Depends(require_god)])
logger = logging.getLogger(__name__)
IST = timezone(timedelta(hours=5, minutes=30))
ID_PATTERN = r"^[0-9]{8}T[0-9]{12}Z-[0-9a-f]{32}$"


async def track_admin_action(
    request: Request, actor: Admin = Depends(get_current_admin), db: Database = Depends(get_database),
):
    """Wrap admin endpoints only, after identity verification and before role checks."""
    audit = activity.Activity(actor.id, actor.name, actor.role)
    token = activity.current.set(audit)
    try:
        yield
    except Exception as exc:
        code = exc.status_code if isinstance(exc, HTTPException) else (
            422 if isinstance(exc, RequestValidationError) else 500
        )
        audit.event = None
        if not audit.committed and (code == 403 or request.method != "GET" or code >= 500):
            route = request.scope["route"]
            activity.record(
                "access" if code == 403 else "operations",
                route.name.removesuffix("_endpoint"), request.method + " " + route.path,
                status="denied" if code == 403 else "failed", http_status=code,
            )
            await _append(db, audit)
        raise
    else:
        if audit.event and not audit.committed:
            await _append(db, audit)
    finally:
        activity.current.reset(token)


async def _append(db: Database, audit: activity.Activity) -> None:
    try:
        await run_in_threadpool(db.put_item, activity.item(audit), overwrite=False)
    except ConditionFailedError:
        pass  # Repeated denied/failed operation in the same minute.
    except DatabaseError:
        # Never invite a retry of an already completed non-transactional operation.
        logger.error("Could not persist admin activity for %s", audit.event["action"])


class Entry(BaseModel):
    id: str
    actor_id: str
    actor: str
    role: str
    module: str
    action: str
    target: str
    status: str
    created_at: datetime
    cycle: int | None
    round_number: int | None
    subdomain: str | None
    before: dict
    after: dict
    details: dict


class History(BaseModel):
    items: list[Entry]
    next_cursor: str | None = None


def _boundary(day: date) -> datetime:
    return datetime.combine(day, time.min, IST).astimezone(timezone.utc)


@router.get("")
def list_logs(
    response: Response,
    db: Annotated[Database, Depends(get_database)],
    admin: str = Query("", max_length=120),
    module: str = Query("", max_length=50),
    action: str = Query("", max_length=80),
    status: Literal["success", "failed", "denied", "partial"] | None = None,
    cycle: int | None = Query(None, ge=1000, le=9999),
    round_number: int | None = Query(None, alias="round", ge=1, le=99),
    subdomain: str = Query("", max_length=120),
    start: date | None = None, end: date | None = None,
    cursor: str | None = Query(None, pattern=ID_PATTERN),
    limit: int = Query(25, ge=1, le=25),
) -> History:
    """Newest first, inclusive IST dates. Bound work even for sparse filters."""
    response.headers["Cache-Control"] = "private, no-store"
    if start and end and start > end:
        raise HTTPException(422, "Choose an end date on or after the start date.")
    now = datetime.now(timezone.utc)
    lower = now - timedelta(days=367)
    if start and start > lower.astimezone(IST).date():
        lower = _boundary(start)
    upper = now
    if end and end < now.astimezone(IST).date():
        if end < lower.astimezone(IST).date():
            return History(items=[])
        upper = _boundary(end + timedelta(days=1)) - timedelta(microseconds=1)
    if cursor:
        try:
            resume = datetime.strptime(cursor[:22], "%Y%m%dT%H%M%S%fZ").replace(tzinfo=timezone.utc)
        except ValueError as exc:
            raise HTTPException(422, "Invalid log cursor.") from exc
        upper = min(upper, resume)
    if lower > upper:
        return History(items=[])

    def matches(row: dict) -> bool:
        return (
            row["audit_expires_at"] > now.timestamp()
            and (not admin or admin.strip().casefold() in (row["actor"] + " " + row["actor_id"]).casefold())
            and (not module or module == row["module"])
            and (not action or action.strip().lower() in row["action"])
            and (not status or status == row["status"])
            and (not cycle or cycle == row["cycle"])
            and (not round_number or round_number == row["round_number"]
                 or round_number in row["details"].get("rounds", []))
            and (not subdomain or subdomain.strip().casefold() == (row["subdomain"] or "").casefold())
        )

    bounds = (f"EVENT#{lower:%Y%m%dT%H%M%S%fZ}", f"EVENT#{upper:%Y%m%dT%H%M%S%fZ}~")
    month = upper.date().replace(day=1)
    entries = []
    budget = 250
    while month >= lower.date().replace(day=1):
        pk = f"ACTIVITY#{month:%Y%m}"
        key = None
        if cursor and cursor.startswith(month.strftime("%Y%m")):
            key = {"PK": pk, "SK": "EVENT#" + cursor}
        while True:
            rows, key = db.query_page(
                pk, sk_between=bounds, scan_forward=False, consistent_read=True,
                exclusive_start_key=key, limit=min(50, budget),
            )
            for row in rows:
                budget -= 1
                if matches(row):
                    if len(entries) == limit:
                        return History(items=entries, next_cursor=entries[-1].id)
                    entries.append(Entry.model_validate(row))
                if not budget:
                    return History(items=entries, next_cursor=row["id"])
            if not key:
                break
        month = (month - timedelta(days=1)).replace(day=1)
    return History(items=entries)


@router.get("/{id}")
def get_log(id: Annotated[str, Path(pattern=ID_PATTERN)], response: Response, db: Database = Depends(get_database)) -> Entry:
    response.headers["Cache-Control"] = "private, no-store"
    row = db.get_item("ACTIVITY#" + id[:6], "EVENT#" + id, consistent_read=True)
    if not row or row["audit_expires_at"] <= datetime.now(timezone.utc).timestamp():
        raise HTTPException(404, "Activity entry unavailable.")
    return Entry.model_validate(row)
