# Seed student users

Install the Python dependencies in `requirements.txt`, and configure `.env` or environment variables as for the backend: `FIREBASE_PROJECT_ID`, Firebase credentials (`FIREBASE_CREDENTIALS_JSON`, `GOOGLE_APPLICATION_CREDENTIALS`, or application default credentials), `DYNAMODB_TABLE_NAME`, `AWS_REGION`, and AWS credentials or an AWS profile. Environment variables take precedence over `.env`.

From the repository root, validate the default `output_final.csv` without connecting to Firebase or DynamoDB:

```sh
python3 -m devtools.seed_users
```

Run the import after reviewing the validation output:

```sh
python3 -m devtools.seed_users --apply
```

An alternative CSV path can be supplied before `--apply`. The CSV must contain `name`, `reg_no`, and `email` columns. Invalid rows are reported by CSV line number and skipped; correct those values and rerun. The command exits nonzero if any rows are invalid or encounter an import error. Existing profiles with matching email or registration number are skipped. An enabled Firebase account with a verified email and no linked profile is reused, and the result identifies the reconciled row. Disabled, unverified, or already linked accounts require manual review.

The script uses the backend batch import service and user repository. Each successful row creates or reuses a Firebase account and creates a DynamoDB profile with `PK=USER#<firebase_uid>`, `SK=PROFILE`, `firebase_uid`, name, email, registration number, timestamps, Firebase lookup index attributes, and uniqueness reservations. Username and mobile number are omitted until onboarding. A failure can leave a partially completed import; review the output and reconcile any incomplete Firebase account before retrying. A database transport failure may leave the write outcome unknown, so check both services before making changes.
