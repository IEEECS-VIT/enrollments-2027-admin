"""Seed student accounts from a CSV using the backend's batch import logic."""

from __future__ import annotations

import argparse
import csv
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from pydantic import ValidationError

from app.admin.users import UserBatchItem, batch_create_users
from app.auth.firebase import init_firebase
from app.db import Database
from app.db.repository import UsersRepository

ROOT = Path(__file__).resolve().parent.parent


def read_rows(path: Path) -> tuple[list[tuple[int, UserBatchItem]], int]:
    """Validate every row using the same schema as the batch import endpoint."""
    valid = []
    invalid = 0
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        required = {"name", "reg_no", "email"}
        if not reader.fieldnames or not required.issubset(reader.fieldnames):
            raise ValueError("CSV must have name, reg_no and email columns")
        for row in reader:
            line = reader.line_num
            try:
                item = UserBatchItem(**{key: row.get(key) or "" for key in required})
            except ValidationError as exc:
                fields = ", ".join(sorted({str(error["loc"][0]) for error in exc.errors()}))
                print(f"Row {line}: invalid {fields}", file=sys.stderr)
                invalid += 1
                continue
            valid.append((line, item))
    return valid, invalid


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", nargs="?", type=Path, default=ROOT / "output_final.csv")
    parser.add_argument("--apply", action="store_true", help="Create Firebase users and DynamoDB profiles")
    args = parser.parse_args(argv)

    try:
        rows, invalid = read_rows(args.csv)
        print(f"CSV: {len(rows)} valid, {invalid} invalid")
        if not args.apply:
            print("Dry run: no accounts or profiles created. Use --apply to seed valid rows.")
            return int(bool(invalid))
        if not rows:
            print("No valid rows to seed.", file=sys.stderr)
            return 1

        # Settings loads Firebase configuration from .env; boto3 reads os.environ.
        load_dotenv(ROOT / ".env", override=False)
        if not os.getenv("DYNAMODB_TABLE_NAME"):
            raise ValueError("DYNAMODB_TABLE_NAME is not set")
        init_firebase()
        db = Database()
        db.check_connection()
        result = batch_create_users([item for _, item in rows], UsersRepository(db))
        for outcome in result.results:
            if outcome.status != "created":
                print(f"Row {rows[outcome.row - 1][0]}: {outcome.status}: {outcome.error}")
            elif outcome.reconciled:
                print(f"Row {rows[outcome.row - 1][0]}: created profile for existing Firebase account")
        print(f"Created: {result.created}; skipped: {result.skipped}; errors: {result.errors}; invalid: {invalid}")
        return int(bool(invalid or result.errors))
    except (OSError, ValueError) as exc:
        print(f"Seed failed: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"Seed stopped: {exc}. Check Firebase and DynamoDB for an incomplete row before retrying.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
