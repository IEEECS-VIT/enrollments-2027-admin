# Run the admin API locally

The `feature/frontend` branch contains both FastAPI and the portal. Run the backend commands in separate terminals from the repository root. Use an active Python virtual environment with `python -m pip install -r requirements.txt`, Docker and Node 22.12+ or 24.

## 1. Start DynamoDB Local

For an existing container, run `docker start enrollment-admin-local-db`. On the first setup, create it with the following command.

```sh
docker run --detach --name enrollment-admin-local-db --publish 127.0.0.1:18000:8000 --volume enrollment-admin-local-data:/home/dynamodblocal/data --user root amazon/dynamodb-local:3.3.2 -jar DynamoDBLocal.jar -sharedDb -dbPath ./data
```

The named volume keeps the development data across restarts.

## 2. Start Firebase Auth Emulator

```sh
npx --yes firebase-tools@15 emulators:start --only auth --project demo-enrollments-2027 --config devtools/firebase.json
```

Wait for the emulator on 127.0.0.1 port 9099 before starting the API.

## 3. Run FastAPI

```sh
python -m devtools.local_api
```

The launcher provisions two test identities in the emulator and adds missing profiles to the loopback DynamoDB table. The initial roles are `admin` for `local-admin` and `god` for `local-god`. Restarts preserve role changes. Student data is seeded only when creating `enrollments-admin-local`. If you restart the auth emulator, restart the API to restore the test identities. Open [health](http://127.0.0.1:8000/health) and [API docs](http://127.0.0.1:8000/docs). Use fictional data only.

In the [frontend directory](../frontend/README.md), run `npm ci` once and start the portal with `npm run dev:local`. Open [the portal](http://localhost:8080) and choose **Sign in as local admin** or **Sign in as local super admin**. To stop the stack, use Ctrl+C in the server terminals and run `docker stop enrollment-admin-local-db`.

## Check the backend

PowerShell with the local database running can exercise the repository tests against temporary tables.

```powershell
$env:DYNAMODB_TEST_ENDPOINT_URL = "http://127.0.0.1:18000"
python -m unittest discover -s tests
python -m unittest devtools.test_admin_api
```

For the optional browser integration suite, follow the frontend README. It creates its own table and API instance and a synthetic student identity in the local emulator. It verifies student application selection, result visibility and round access before and after publication. No deployment credentials are needed.

## Live environments

Assign the first super admin directly on a preloaded profile as described in [Account access](candidates-account.md#access). All other profiles default to regular admin access.

Deploy `app.admin_server:app` (for example `uvicorn app.admin_server:app --host 0.0.0.0 --port $PORT`) with the server environment configured as shown in `.env.example`. It serves the admin routes, `/config` and `/health` only; students use the main enrollments backend. Deploy the portal from `frontend/`; its `vercel.json` sends every path to `index.html` so links such as `/candidates` load on refresh. Keep `FIREBASE_AUTH_EMULATOR_HOST` unset. Use the same Firebase project as the web app. The preloaded admin must have an allowed email domain and an ID equal to the exact Firebase Authentication UID. Keep server credentials out of frontend files. Set `CORS_ORIGINS` to the actual portal origin. Leave `DYNAMODB_ENDPOINT_URL` unset when using AWS DynamoDB. See [admin provisioning](admin-provisioning.md) for legacy accounts.

The student endpoints expect completed onboarding. Preloading a profile via `POST /admin/user` does not link the student's Firebase UID. The student registration system must store the UID and its GSI5 lookup keys, username and mobile number.
