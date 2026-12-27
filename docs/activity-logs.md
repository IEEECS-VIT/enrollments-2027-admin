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

Score writes, decisions, role changes and other existing transactions include their event when a transaction slot is available. The existing grading and cutoff batches write a summary at completion. Single writes, exports, imports and transactions using all 100 slots append separately. If such an append fails, the server reports the failure in its operational log. A completed business action is not replayed. This history does not cover changes made directly in Firebase or DynamoDB.

## Deployment

Deploy the backend before the portal. The API hides events at their 12-month anniversary. Each event carries a numeric Unix timestamp in `audit_expires_at`. To reclaim storage, check the table's existing TTL configuration before enabling [DynamoDB TTL](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/TTL.html) on that attribute. If the table already uses another TTL attribute, coordinate use of that existing attribute before deployment. Do not replace an existing retention policy. DynamoDB removes expired items asynchronously.

Demo mode keeps a limited history of sample changes in the browser. Use the connected local environment to verify permissions, failed operations and actual DynamoDB storage.
