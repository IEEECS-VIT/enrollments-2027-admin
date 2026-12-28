"""Provision administrators and manage their roles."""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app import activity
from app.admin.errors import AdminConflict, AdminInvalidInput, AdminResourceNotFound, http_errors
from app.admin.pagination import Identifier
from app.auth.dependencies import require_god
from app.auth.firebase import FirebaseError, get_or_create_admin_identity
from app.auth.schemas import AdminOut
from app.config import Settings, get_settings
from app.db import ConditionFailedError
from app.db.models import Admin
from app.db.models.admin import AdminRole
from app.db.repository import AdminsRepository
from app.dependencies import get_admins_repository

router = APIRouter(prefix="/admin/admins", tags=["admin-roles"], dependencies=[Depends(require_god)])


class AdminCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=100)
    email: EmailStr


class RoleChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: AdminRole
    last_modified_at: datetime


@router.get("", response_model=list[AdminOut])
def list_admins(admins: AdminsRepository = Depends(get_admins_repository)):
    return admins.list_admins()


@router.post("", status_code=201, response_model=AdminOut)
def add_admin(
    payload: AdminCreate,
    actor: Admin = Depends(require_god),
    admins: AdminsRepository = Depends(get_admins_repository),
    settings: Settings = Depends(get_settings),
):
    """Only a god can grant admin access. The client cannot supply a UID or role."""
    with http_errors():
        email = payload.email.lower()
        if email.rsplit("@", 1)[-1] not in settings.allowed_email_domain_list:
            raise AdminInvalidInput("admin_domain_not_allowed")
        if any(profile.email.casefold() == email.casefold() for profile in admins.list_admins()):
            raise AdminConflict("admin_already_exists")
        try:
            account = get_or_create_admin_identity(email, payload.name)
        except FirebaseError as exc:
            raise HTTPException(503, detail="admin_firebase_unavailable") from exc
        if account.disabled:
            raise AdminConflict("admin_account_disabled")
        uid = account.uid
        if not account.email or account.email.casefold() != email.casefold():
            raise AdminConflict("admin_identity_mismatch")
        if not uid or uid.strip() != uid or "#" in uid or "/" in uid:
            raise AdminConflict("admin_identity_mismatch")
        if uid == actor.id:
            raise AdminConflict("admin_already_exists")
        try:
            activity.record("admins", "admin_added", uid, after={"role": "admin"})
            return admins.add_admin(actor, uid, payload.name, email)
        except ConditionFailedError as exc:
            if admins.get_admin(uid):
                raise AdminConflict("admin_already_exists") from exc
            current = admins.get_admin(actor.id)
            if not current or current.role != "god":
                raise HTTPException(403, detail="permission_denied") from exc
            raise


@router.put("/{admin_id}/role", response_model=AdminOut)
def update_role(
    admin_id: Identifier,
    payload: RoleChange,
    actor: Admin = Depends(require_god),
    admins: AdminsRepository = Depends(get_admins_repository),
):
    """A god can promote or demote another account, never their own."""
    with http_errors():
        if actor.id == admin_id:
            raise AdminConflict("cannot_change_own_role")
        target = admins.get_admin(admin_id)
        if not target:
            raise AdminResourceNotFound("admin_not_found")
        if target.last_modified_at != payload.last_modified_at:
            raise AdminConflict("admin_role_changed")
        if target.role == payload.role:
            return target
        try:
            activity.record("admins", "role_changed", target.id,
                            before={"role": target.role}, after={"role": payload.role})
            return admins.change_role(actor, target, payload.role)
        except ConditionFailedError as exc:
            raise AdminConflict("admin_role_changed") from exc
