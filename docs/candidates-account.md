# Candidates and Account API

Send a Firebase ID token in the `Authorization: Bearer <token>` header. All data routes require a listed admin. The server selects the current enrollment cycle.

## Access

Both roles can read portal data, manage questions under the existing round rules and view their own account. The `admin` role can also record the first score in Evaluation. The `god` role is required for every other portal data change, including student management, application decisions, quiz resets, score corrections, bulk grading, cutoffs, publishing, flags and recruitment setup. Both can log out. A denied action returns `403 permission_denied` and leaves the session active.

The first super admin must be assigned in the database. Set the string attribute `role` to `god` on the trusted, preloaded admin item with `PK=ADMIN#<firebase_uid>` and `SK=PROFILE`. Missing or unrecognized roles resolve to `admin`. The server reloads the profile for each request. See [admin provisioning](admin-provisioning.md) for legacy accounts.

The **Admins** page at `/admins` and its API require `god`. **Account** only shows the signed-in user's information.

- `GET /admin/admins` lists admin profiles.
- `POST /admin/admins` accepts only `name` and `email`. A successful response returns 201 with the new profile. Its `id` is the Firebase UID. New profiles always start with the `admin` role. Duplicate or disabled accounts return 409. Disallowed email domains return 422.
- `PUT /admin/admins/{admin_id}/role` accepts `role` (`admin` or `god`) and the target's `last_modified_at` from the list. Self-changes and stale edits return 409. The transaction checks the acting super admin and the target revision together, then records the new role, timestamp and `role_changed_by`.

## Dashboard round participation

Both admin roles can see **Round participation** while a round is active. Opening the quiz or task creates an attempt and counts even if the student never submits. The dashboard checks every minute while visible. Clicking the timestamp checks for the latest count and respects the same cache. **Counted at** shows when the API calculated the totals.

`GET /admin/counts/quiz-starts` counts students with a saved quiz attempt in the current cycle's active round, even before they submit an answer. Each student counts once per parent domain and once overall. A student who starts Web Development, Competitive Coding and UI/UX contributes one to Technical, one to Design and one to the overall total. Reset attempts stop counting until restarted.

The endpoint returns `cycle`, `round_number`, `counted_at`, `total` and `by_domain` keyed by domain code. The dashboard shows zero for domains absent from the counts and hides the panel when `round_number` is null.

Each API worker shares one aggregate snapshot across admins for 60 seconds. Requests still check permissions, the cycle and the active round. A cache miss queries GSI1 for the cycle's applications and checks attempt keys in eventually consistent batches of up to 100. A successful reset clears the serving worker's snapshot. Other workers expire their own snapshots. New starts and resets can take a cache interval plus the next dashboard check to appear.

## Candidates

| Screen or action | Request | Behavior |
| --- | --- | --- |
| Candidate directory | `GET /admin/candidates` | One row per student with matching applications. Grouping happens before pagination. |
| Export contacts | `GET /admin/candidates/export` | Super admins only. Use `selection=accepted` for final decisions or `selection=qualified&round=1` for a closed, published round. Qualified previews and downloads return HTTP 409 (`round_not_published`) while results are unpublished. |
| Candidate profile | `GET /admin/candidates/{user_id}` | Returns the profile and all applications for this cycle. A preloaded student may have an empty list. |
| All student profiles | `GET /admin/users` | Includes preloaded students across cycles. Supports exact `reg_no` and `email` filters. |
| Manage a student | `POST /admin/user` and `GET`, `PUT`, or `DELETE /admin/user/{id}` | Create with `name`, `reg_no`, and `email`; `mobile_no` is optional. Students without a mobile number supply one during onboarding. A student who has applied in any cycle cannot be deleted. |
| Application list | `GET /admin/applications` | One row per application. |
| Application detail | `GET /admin/applications/{application_id}` | Profile, domain, attempts, and round results. |
| Final decision | `PUT /admin/applications/{application_id}` | Send `status` and the last seen `expected_status` to detect concurrent decisions. |

**Candidates → Applicants → Export CSV** covers the current recruitment cycle across all pages. The export uses its own optional `domain` and `subdomain` filters. Set `preview=true` to see unique student and row counts and the number of missing profiles skipped. A student selected in two subdomains has two rows. Rows are grouped by subdomain and sorted by student name within each group. Missing mobile numbers are left blank. Keep downloaded files private because they contain contact details.

Lists accept `q`, `page` (starting at 1), and `page_size` (default 25, maximum 100). Candidate and application lists also accept `domain`, `subdomain`, and `status` (`in_progress`, `accepted`, or `rejected`). A candidate row contains `cycle`, `user_id`, `user`, and only the matching `applications`. The profile can be null for a legacy application with no remaining user record.

## Response evaluation

1. Load `GET /admin/applications/responses/round/{round_id}?scored=false` for submitted applications awaiting a score. Optional filters include `subdomain`, `user_id`, and `q`. Omit `scored` for all submissions. A score of zero counts as scored.
2. Open `GET /admin/applications/{application_id}/responses/round/{round_id}`. Use the returned `id` and `user_id` together. Check `attempt`, `responses`, `result`, `round_status`, `published`, `can_score`, `stale`, and `evaluation_available_at`. A removed question appears as `question: null`.
3. When `can_score` is true, admins use `POST /admin/applications/{application_id}/responses/round/{round_id}/score`. The round must be active or closed and unpublished, and the latest answer must be at least 30 minutes old. Send `{"user_id":"u1","written_score":3.5}` for mixed attempts, before or after MCQ grading. When MCQs have not been graded, the saved result has `mcq_pending: true` and its score represents written marks only; it is not a final total. Grade MCQs adds the MCQ marks once. For written-only work, use `{"user_id":"u1","score":8.5}`. MCQ-only attempts are scored using Grade MCQs. A changed answer makes an earlier evaluation stale and returns it to the unscored queue.
4. Super admins may record or change a score with `POST /admin/results/round/{round_id}/application/{application_id}` and apply cutoffs in Results. Qualification is separate from the final application decision. A duplicate application ID with different owners returns `409 ambiguous_application_id` on review or scoring.

For a confirmed retake, `DELETE /admin/applications/{application_id}/responses/round/1` clears the attempt, assigned questions, answers and any automatic MCQ score during active, unpublished Round 1, provided it has no manual score.

## Automatic MCQ scoring

Each distinct assigned MCQ earns 1 for the exact correct option key and 0 for a wrong or missing response. The review includes `mcq_grade` with earned marks, possible marks and the number of written questions. Attempts with missing questions or no known assignment need manual review.

Use Grade MCQs, or `POST /admin/round/{round_id}/grade-mcqs`, while the round is active or closed. Closing the round does not start grading. Submissions with a change in the last 30 minutes are skipped; the response reports `grading_skipped`. Mixed attempts remain in the unscored queue until both components are complete. When `grading_in_progress` is true, score changes, cutoffs, publication and status changes are blocked until grading is retried. Stale or incomplete results cannot be used for cutoffs or publication.

The cooldown reduces the chance of reviewing an incomplete attempt, but students can still change answers afterward. The admin service detects changed answers when it reads them; it does not lock the separate student backend against concurrent writes.

## Account

Use `POST /admin/login` after Google sign-in and `GET /admin/me` on session restore. Render the profile only when `status` is `registered` and `user` is present. Login can return `not_listed` with HTTP 200. Protected routes return 403 for unlisted users.

On logout, cancel pending requests, send `POST /admin/logout` with the current token and no body, then clear the local Firebase session and cached candidate data even if the request fails. A successful response is 204. Subsequent admin requests from that sign-in receive `401 session_ended`. If the call fails, server-side logout is unconfirmed.

The API stores a logout marker keyed by the verified UID and [Firebase sign-in time](https://firebase.google.com/docs/reference/admin/node/firebase-admin.auth.decodedidtoken#decodedidtokenauthtime). The marker survives token refresh and contains no bearer token. Two sign-ins for the same UID in the same second share a marker. Other sign-ins and student access remain independent.
