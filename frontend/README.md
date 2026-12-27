# IEEE-CS enrollment admin

A React and TypeScript portal for the dashboard, recruitment setup, candidates, evaluation, results, enrollment settings and the signed-in admin account.

## Run with the local API

Use Node 22.12+ or 24. Run `npm ci` once in this directory. The `feature/frontend` branch includes the full FastAPI backend at the repository root.

1. Start DynamoDB Local, Firebase Auth Emulator and FastAPI using the [local setup guide](../docs/local-development.md). Check [API health](http://127.0.0.1:8000/health).
2. Run `npm run dev:local` in this directory. Open [localhost:8080](http://localhost:8080) and choose **Sign in as local admin** or **Sign in as local super admin**. The **Local API** badge indicates the development environment.
3. A new local database has six fictional students, seven applications and two admin accounts. Changes, including role changes, persist in DynamoDB Local across browsers and restarts. Use fictional details only. No cloud credentials are needed.

With no environment file, `npm run dev` uses the local API and `npm run build` targets live mode. Use `npm run dev:demo` for the standalone demo. Demo edits stay in this browser. Click **Demo mode** to reset the samples.

## Roles

The API returns the registered account's role on sign-in and session restore. Live sign-in uses Google. The two local sign-in buttons select separate emulator identities. The standalone demo opens as a super admin.

| Section | Admin | Super admin (`god`) |
| --- | --- | --- |
| Dashboard, domains, rounds, settings | View | Manage setup and publication |
| Round configuration | View, create, edit and remove in draft rounds | Same |
| Question bank | View, add, edit and delete subject to round rules | Same |
| Candidates | View profiles, applications and answers | Also manage students, decisions and quiz resets |
| Evaluation | Enter the first score for a submitted, unscored application in a closed, unpublished round | Also correct scores and run bulk grading |
| Results | View and filter | Also record or change scores and apply cutoffs |
| [Activity logs](../docs/activity-logs.md) | No access | View, filter and inspect changes at `/logs` |
| Account | View own account and sign out | Also manage other existing admins' roles |

For deployment, update the backend first. Assign the first super admin in DynamoDB by setting the string attribute `role` to `god` on a trusted existing admin profile (`PK=ADMIN#<firebase_uid>`, `SK=PROFILE`). Missing roles default to `admin`. Super admins can open **Admins** at `/admins` to add admins and manage roles. Role changes apply to the next API request. The portal rechecks access on focus, on permission denial and every minute while visible. See [admin provisioning](../docs/admin-provisioning.md) for setup and legacy accounts.

## Candidates and Account

Open `/candidates` to start in **Evaluation**. Filter submitted answers by round or subdomain and select **Unscored** to work through the queue. A score of zero counts as scored. Admins save through `POST /admin/applications/{application_id}/responses/round/{round_id}/score`. Only a super admin can reset an active, unpublished Round 1 attempt without a score.

**All students** includes preloaded profiles across cycles. **Applicants** groups current-cycle applications by student. A super admin can open a profile and choose an application to confirm its final decision. Existing bookmarks to `/candidates/applications` still work.

**Add student** preloads a profile. Student access requires the student onboarding system to link the Firebase UID and complete the username and mobile number. The admin portal does not provision a student sign-in.

In demo mode, search for Aarav Mehta to compare two applications. Open Round 01 in Evaluation to score sample submissions. Use fictional profile details because demo edits persist in local storage.

### MCQ scoring

Each correct assigned MCQ earns 1 mark. Incorrect and skipped answers earn 0. Closing a round automatically scores MCQ-only attempts, including attempts with no responses. Check Results for the full list. Evaluation lists submitted answers.

For an older closed round, a super admin can use **Candidates → Evaluation → Grade MCQs**. This applies to the entire round and preserves manual totals. Mixed attempts show the MCQ subtotal. Enter only the **Written marks** in the review panel. The server adds the MCQ marks once. For written-only attempts, enter a total score. Super admins apply cutoffs after scoring and publish separately in Settings.

See [Candidates and Account](../docs/candidates-account.md) for role permissions and API routes. The Account page at `/profile` shows the signed-in admin. Logout calls `POST /admin/logout` before Firebase sign-out and clears cached data. The login screen reports if server logout could not be confirmed.

## Results and Settings

Results uses `GET /admin/results/round/{round_id}`, `GET /admin/results/round/{round_id}/user/{user_id}`, `POST /admin/results/round/{round_id}/application/{application_id}` and `POST /admin/results/round/{round_id}/apply-cutoff`. Score recording and cutoffs require a closed round. A new or changed score is pending until the next cutoff. Resubmitting the same score preserves the decision.

The leaderboard shows the current applicant name alongside the user and application IDs. It ranks scores in descending order. Each subdomain qualifies scores at or above its own cutoff. Older decisions without a saved threshold display “Cutoff not recorded”.

Settings loads all five controls from the authenticated `GET /admin/flags`. It sends changes to `PUT /admin/flags` with the last saved timestamp in `If-Match` (or `initial` before the first write), then reloads the saved values. A stale edit returns 409. Switching cycles clears publication and preserves the old scores.

Publish a closed round after at least one score exists and every recorded score has a final cutoff decision. An interrupted cutoff must be retried for that subdomain. Unpublish before correcting scores, rerunning cutoffs or reopening the round. While unpublished, access to the next round is blocked and active timers continue.

For a fresh demo, apply cutoffs in Round 01 for WEB and AIML. Then publish Round 01 in Settings, confirm and check its status on the dashboard. Demo changes stay in the browser.

Run `npm test -- tests/results-settings.spec.ts tests/api-connections.spec.ts` from this directory to exercise the demo flows and mocked HTTP requests. Run `npm run build` to check TypeScript and build the portal.

## Connect to a live FastAPI deployment

1. Copy `.env.example` in this directory to `.env.local`. Set `VITE_DATA_MODE=live`, the API base URL and the Firebase web app settings. Use the same Firebase project as the API. Keep service account credentials and AWS keys on the server.
2. Enable Google sign-in for the web app. The API checks the email domain and admin membership. Both sign-in and session restore require a registered admin response.
3. Use an existing API or run the full backend below. Restart Vite after environment changes. Live mode sends writes to the configured backend. There is no fallback to demo data on an API failure.

### Run FastAPI with your own Firebase and DynamoDB settings

Run FastAPI from the repository root and Vite from `frontend/`. The optional `devtools.admin_api:app` entry point serves the same admin permissions and omits student routes.

In the backend checkout, install the Python requirements and configure `.env` with `FIREBASE_PROJECT_ID`, an appropriate Firebase credential source, `DYNAMODB_TABLE_NAME`, `AWS_REGION` and an AWS credential source. Set `CORS_ORIGINS` to the UI origin (default http://localhost:8080). Use a development table.

```sh
python -m uvicorn app.main:app --env-file .env --port 8000
```

Verify that `/docs` lists `GET /admin/counts` as well as both `GET` and `PUT` on `/admin/flags`. Before the first save, the API uses the backend environment defaults.

## Data and checks

- The dashboard reads enrollment status from `/config` and setup counts from the domain, round and question lists. Students and Admins count all profiles, including preloaded accounts, across cycles. The authenticated `GET /admin/counts` endpoint scans the table once per request. The UI treats these totals as fresh for five minutes. Refresh fetches them immediately.
- Questions use round, subdomain code and ID together. Use distinct subdomain codes across the catalog. A subdomain with linked applications or questions in any cycle cannot be deleted.
- `npm run build` checks TypeScript and builds into `dist/`. Configure the static host to return `index.html` on browser routes. Set live mode before building a live deployment. Rollup uses its WebAssembly package to support Windows machines that block the native bundler.
- `npm test` starts a dedicated demo server on port 8081. Playwright uses installed Chrome by default. Set `BROWSER_CHANNEL=msedge` to use Edge.
- For a connected check, start the two emulators. From the repository root run `python frontend/integration/check_portal.py` using the backend virtual environment. It uses ports 8001 and 8082 and a disposable table. It checks all operations in the API schema, including both admin roles, writes, reloads, logout and result visibility for a linked test student. It leaves the regular local table unchanged.

## Round configuration

Under **Recruitment setup → Round configuration**, admins can set MCQ and subjective counts per round and subdomain for the current cycle. Only draft rounds can be changed. The page shows available questions and warns when the pool is too small; zero for both counts prevents an attempt from starting. Existing attempts retain their assigned questions. Without a configuration the selection uses the existing defaults. Remove configurations before deleting a draft round. Both regular admins and super admins can manage these counts; admin accounts are not currently scoped to individual domains.
