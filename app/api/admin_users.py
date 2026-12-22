"""Profile management for recruitment administrators."""

from __future__ import annotations

import csv
import io
from fastapi import APIRouter, Depends, File, UploadFile, status
from pydantic import EmailStr

from app.admin import users as service
from app.admin.errors import http_errors
from app.admin.pagination import Identifier, Page, PageParams
from app.admin.users import (
    BatchImportResult, Registration, UserBatchItem, UserCreate, UserOut, UserUpdate,
)
from app.auth.dependencies import read_or_god
from app.db.models import User
from app.db.repository import ApplicationsRepository, UsersRepository
from app.dependencies import get_applications_repository, get_users_repository

router = APIRouter(
    prefix="/admin",
    tags=["admin-users"],
    dependencies=[Depends(read_or_god)],
)


@router.get("/users", response_model=Page[UserOut], summary="List student profiles")
def list_users_endpoint(
    reg_no: Registration | None = None,
    email: EmailStr | None = None,
    params: PageParams = Depends(),
    users: UsersRepository = Depends(get_users_repository),
) -> dict:
    """Search all profiles and filter by exact registration number or email."""
    with http_errors():
        return service.list_users(users, params, reg_no, email)


@router.post(
    "/user",
    response_model=UserOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a student profile",
)
def create_user_endpoint(
    payload: UserCreate, users: UsersRepository = Depends(get_users_repository)
) -> User:
    """Preload a student. The registration number and email must each be unique."""
    with http_errors():
        return service.create_user(payload, users)


@router.post(
    "/users/batch-import",
    response_model=BatchImportResult,
    status_code=status.HTTP_201_CREATED,
    summary="Import students from a CSV file",
)
def batch_import_users_endpoint(
    file: UploadFile = File(...),
    users: UsersRepository = Depends(get_users_repository),
) -> BatchImportResult:
    """Bulk-create student profiles from a CSV file.

    The CSV must have columns ``name``, ``reg_no`` and ``email``. Each row
    creates or reuses a verified Firebase account and creates a linked DynamoDB profile.
    Profiles are created without a mobile number; the student completes
    onboarding (username + mobile) on first login.
    """
    with http_errors():
        raw = file.file.read()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("latin-1")
        reader = csv.DictReader(io.StringIO(text))
        items = []
        for row in reader:
            items.append(UserBatchItem(
                name=(row.get("name") or "").strip(),
                reg_no=(row.get("reg_no") or "").strip(),
                email=(row.get("email") or "").strip(),
            ))
        return service.batch_create_users(items, users)


@router.get("/user/{id}", response_model=UserOut, summary="Get a student profile")
def get_user_endpoint(
    id: Identifier, users: UsersRepository = Depends(get_users_repository)
) -> User:
    with http_errors():
        return service.get_user(id, users)


@router.put("/user/{id}", response_model=UserOut, summary="Update a student profile")
def update_user_endpoint(
    id: Identifier, payload: UserUpdate, users: UsersRepository = Depends(get_users_repository)
) -> User:
    """Update the supplied profile fields while preserving sign-in details."""
    with http_errors():
        return service.update_user(id, payload, users)


@router.delete(
    "/user/{id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a student profile"
)
def delete_user_endpoint(
    id: Identifier,
    users: UsersRepository = Depends(get_users_repository),
    applications: ApplicationsRepository = Depends(get_applications_repository),
) -> None:
    """Return 409 if the student has applied in any cycle."""
    with http_errors():
        service.delete_user(id, users, applications)
