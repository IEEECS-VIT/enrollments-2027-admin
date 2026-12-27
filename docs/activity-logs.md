# Admin activity logs

Open **Portal → Activity logs** at `/logs` with a super admin account. Both the route and the API require the `god` role. Entries are read-only, including for super admins. History starts when the backend is deployed. Existing per-application decision history remains available in its original DynamoDB items.

## Reading activity

- `GET /admin/logs` returns `items` in reverse chronological order and a nullable `next_cursor`. Pass that value as `cursor` with the same filters to continue. The default and maximum page size is 25.
- Filter by `admin` (name or ID), `module`, `action`, `status`, `cycle`, `round`, `subdomain`, `start` and `end`. Dates are inclusive calendar days in IST using YYYY-MM-DD. Global events such as role changes have no recruitment cycle.
- `GET /admin/logs/{id}` returns the event with before and after fields, action details and the actor's role at the time of the event.
- The table uses monthly UTC partition keys `ACTIVITY#YYYYMM` and time-ordered `EVENT#<id>` sort keys. No new table or index is needed. A request examines at most 250 entries with key-range queries. A selective filter can return a short or empty page with a cursor. Use the older-activity control to continue.

## What is recorded

The API derives the actor from the authenticated admin. It records changes to roles, domains, rounds, question counts, questions, student records, decisions, scores, quiz attempts, cutoffs, settings and publication. Bulk grading, cutoffs, student imports and CSV downloads produce one summary per operation. A CSV event means the server prepared a download. It does not establish that a file was saved or sent.

Ordinary reads, CSV previews, authentication events and unchanged edits are excluded. Failed writes and access denials use a route template and HTTP status. Repeated failures for the same actor, operation and outcome are grouped by UTC minute. The log stores student identifiers and changed field names without student contact values, answers, question bodies, uploaded files, tokens or raw request bodies.

Each request records at most one event. If a handler calls `record()` twice for distinct changes, the first event is preserved and the server logs a warning without request data. Combine related changes in one summary. If a write fails before commit, the failure handler replaces the pending success with a failure event.

Score writes, decisions, role changes and other existing transactions include their event when a transaction slot is available. The existing grading and cutoff batches write a summary at completion. Single writes, exports, imports and transactions using all 100 slots append separately. If such an append fails, the server reports the failure in its operational log. A completed business action is not replayed. This history does not cover changes made directly in Firebase or DynamoDB.

## Production rollout checklist

### Before releasing to `prod`

- [ ] Check **DynamoDB → Tables → production table → Additional settings → Time to Live**. Record the current TTL status and attribute.
- [ ] If TTL is off, confirm that `audit_expires_at` is reserved for activity expiry and enable [DynamoDB TTL](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/time-to-live-ttl-how-to.html) on that attribute. If it is already enabled on `audit_expires_at`, leave it in place.
- [ ] If TTL uses a different attribute, preserve the existing policy. Coordinate with the table owner and adapt the activity writer to use the existing TTL attribute for cleanup before rollout.

The API hides events after 12 months. Each event carries its expiry in Unix seconds in `audit_expires_at`. Physical deletion is asynchronous and requires a matching TTL configuration.

### During and after deployment

Render and Vercel both deploy from `prod` and can finish in either order. If Render finishes first, the older portal has no Activity logs page. If Vercel finishes first, the page may return HTTP 404 until the new API is live. The old API can still allow qualified exports during that window.

- [ ] Confirm both deployments are live on the intended `prod` commit before using qualified exports. Refresh the portal or select **Retry** on Activity logs.
- [ ] As a super admin, check that `GET /admin/logs` returns 200 and inspect the next recorded action. Confirm a regular admin has no menu entry and gets 403 from the API.
- [ ] For a closed, unpublished round, verify the qualified export preview is blocked and the download button stays disabled. Avoid downloading student contacts for this check.

Demo mode keeps a limited history of sample changes in the browser. Use the connected local environment to verify permissions, failed operations and actual DynamoDB storage.
