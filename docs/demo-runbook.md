# NKChain repeatable demonstration runbook

This walkthrough demonstrates the current implementation on `main`. It is
intended for a local engineering demo using a disposable PostgreSQL database.
It does not simulate a real deposit, broadcast to a public blockchain or move
real funds.

## 1. Safety and prerequisites

- Use a fresh database dedicated to this demo (for example, `nkchain_demo`).
- Keep `DATABASE_URL` pointed at that demo database for the API and local
  operator scripts. Keep `TEST_DATABASE_URL` pointed at a different,
  dedicated test database.
- Configure a stable `JWT_SECRET_KEY` of at least 32 characters.
- Never run the demo funding helper against production or a valuable database.
- Run commands from the repository root in the activated virtual environment.

Install and prepare the schema:

```powershell
python -m pip install -r requirements.txt
python -m pip install -e .
alembic upgrade head
```

Provision the first verified administrator through the trusted local operator
utility. This is intentionally not a public self-service privilege escalation:

```powershell
python scripts/provision_admin.py
```

Start the API in terminal A:

```powershell
uvicorn app.main:app --reload
```

The application lifespan initializes the `EXTERNAL_FUNDING` system account.
Do not use `Base.metadata.create_all()` to prepare the demo schema.

## 2. Create the demo identities and accounts

In terminal B, start the interactive-only CLI:

```powershell
python -m client.main
```

1. Register two customers: `demo_alice` and `demo_bob`.
2. Sign in as the provisioned administrator.
3. Open User administration and mark both customers verified.
4. Sign out. Sign in as `demo_alice` and create her first account.
5. Sign out. Sign in as `demo_bob` and create his first account.
6. Sign back in as the administrator and register an active asset:
   symbol `ADMINTEST`, name `NKChain Demo Asset`, decimal places `2`.

On a fresh database, the startup-created system account is account 1. If
Alice creates the first customer account and Bob creates the second, their
account IDs will be 2 and 3 respectively. Confirm the IDs in the CLI before
continuing; do not assume these IDs on a database that is not fresh.

## 3. Seed a controlled opening balance

The repository's `funding_smoke_test.py` is deliberately fixed to account ID
2, asset `ADMINTEST`, amount 100 and reference `FUNDING-SMOKE-001`. It checks
that the reference has not already been used, then calls the internal
`fund_account()` service and commits the ledger transaction.

Only after confirming that this is the disposable demo database, Alice's
account is ID 2, and `ADMINTEST` is active, run:

```powershell
python funding_smoke_test.py
```

The funding is an internal ledger bootstrap operation. It is not evidence of
an external bank, blockchain or stablecoin deposit. The fixed reference makes
the helper refuse a second funding attempt. To repeat the full walkthrough,
reset and recreate the disposable demo database rather than bypassing that
duplicate-reference safeguard.

## 4. Demonstrate authentication and ownership

1. Sign in as Alice. Show the authenticated profile and the customer menu.
2. In Accounts, list Alice's accounts and record her account ID.
3. Attempt to view Bob's account ID. The API should return a not-found
   response; the CLI menu is not the security boundary.
4. Sign out and sign in as Bob. Show that Bob can view his own account but
   cannot inspect Alice's account.
5. As an optional negative check, sign in with an incorrect password and
   show that the API rejects authentication.

Explain that the API resolves the bearer token to the current database user.
The caller cannot choose an owner by changing an account ID or request body.
The operating-system credential manager stores the interactive CLI token;
the API still rechecks authorization on every protected request.

## 5. Demonstrate a transfer and ledger evidence

Sign in as Alice and initiate a transfer:

- Sender account: Alice's account (expected ID 2 on a fresh demo database)
- Receiver account: Bob's account (expected ID 3)
- Asset: `ADMINTEST`
- Amount: `30.00`
- Reference: `DEMO-TRANSFER-001`

Inspect the transaction by its reference and show the two postings:

- Alice: credit 30.00 (her balance decreases).
- Bob: debit 30.00 (his balance increases).

Under NKChain's convention, balance is debits minus credits. The transaction
must balance independently for the asset, and the API commits its header and
entries together.

## 6. Demonstrate idempotency

While signed in as Alice, submit the exact same transfer again with
`DEMO-TRANSFER-001`, the same sender, receiver, asset and amount.

Expected result: the API returns the original transaction ID. It must not
create another pair of postings or move another 30.00.

Then reuse `DEMO-TRANSFER-001` with a changed amount such as `31.00`.

Expected result: HTTP 409 idempotency conflict. The reference is bound to the
normalized request fingerprint; a key is not permission to submit a different
financial instruction.

For a real client timeout, the retry must use the original reference and the
same payload. Do not generate a new reference just because the response was
lost.

## 7. Demonstrate concurrent transaction protection

Run these tests against the isolated `TEST_DATABASE_URL`, not the live demo
session. They create their own fixtures and use independent database
sessions:

```powershell
python -m pytest -v tests/test_ledger.py::test_concurrent_transfers_cannot_overspend_same_account
python -m pytest -v tests/test_transfers.py::test_concurrent_transfer_retries_with_same_reference_return_same_transaction
python -m pytest -v tests/test_transfers.py::test_concurrent_transfer_reuse_with_different_payload_is_rejected
```

The overspending test starts with 100 units and races two transfers of 80
from the same sender. Exactly one should complete; the other should fail the
post-lock balance check. The sender should finish with 20, never -60.

The retry tests race service invocations in separate database sessions using
the same reference. Identical payloads must resolve to one transaction;
different payloads must produce one accepted operation and one conflict.
These concurrency tests exercise the service/database boundary directly;
the separate API tests cover HTTP request/response behavior.

Explain the two distinct PostgreSQL controls:

- A transaction-scoped advisory lock serializes requests sharing an
  idempotency reference.
- Ordered account row locks serialize spend checks for overlapping accounts.
  Locks are acquired by ascending account ID to reduce deadlock risk.

The tests demonstrate database-backed concurrency behavior; do not present
a sequential CLI retry as proof of a concurrent race.

## 8. Demonstrate a compensating reversal

Keep Bob's received 30.00 untouched so the reversal can remove it without
creating a negative customer balance.

1. Sign in as the verified administrator.
2. Open Transaction reversal.
3. Enter the original transfer transaction ID.
4. Use reversal reference `DEMO-REVERSAL-001` and confirm.
5. Open the administrative audit log and show the
   `TRANSACTION_REVERSED` event.
6. Sign in as Alice and Bob separately to inspect the original and reversal
   postings and their current balances.

Expected final balances:

| Account | Before transfer | After transfer | After reversal |
|---|---:|---:|---:|
| Alice | 100.00 | 70.00 | 100.00 |
| Bob | 0.00 | 30.00 | 0.00 |

The reversal is a new transaction linked by `reversal_of_id`. It swaps the
original debit and credit values; it does not edit or delete the original
ledger entries. The reversal and its administrator audit event commit in
one database transaction.

Retry the reversal with the same reference to demonstrate idempotent recovery.
Try a different reference for the already-reversed transaction to demonstrate
that a second independent reversal is rejected.

## 9. Close with the engineering story

The walkthrough should finish by showing:

1. Identity is authenticated by a signed, expiring token and checked against
   current database state.
2. Ownership and role checks live in FastAPI, not in the CLI.
3. Financial balances are derived from immutable double-entry postings.
4. Transfer retries are safe because the reference is fingerprint-bound.
5. PostgreSQL locks protect both duplicate requests and spend checks.
6. Reversals preserve history and are attributable through a separate audit
   trail.

For a concise code tour, open `app/core/security.py`,
`app/api/accounts.py`, `app/api/transfers.py`,
`app/services/transfer_service.py`, `app/services/ledger_service.py`,
`app/models/ledger/transaction.py` and
`app/models/ledger/entry.py`.

## 10. Evidence checklist

- [ ] A bad login is rejected.
- [ ] An unverified customer cannot perform customer financial operations.
- [ ] A customer cannot view another customer's account.
- [ ] A transfer creates two balanced postings.
- [ ] An identical retry returns the same transaction ID.
- [ ] Reusing a reference with a changed payload returns a conflict.
- [ ] Concurrent 80-unit spends against a 100-unit balance cannot both pass.
- [ ] Concurrent same-reference retries create one transaction.
- [ ] A reversal creates swapped postings and preserves the original.
- [ ] A second reversal is rejected.
- [ ] The reversal audit event identifies the administrator and transaction.


## 11. API-driven demonstration: exact requests

The interactive CLI is the intended user experience, but the same controls
can be demonstrated directly through HTTP. This section uses PowerShell's
`Invoke-RestMethod` and the same disposable database prepared above. Direct
HTTP calls are useful in interviews because they make the API's enforcement
visible without relying on client-side menu behavior.

Set the API base URL:

```powershell
$base = "http://127.0.0.1:8000"
```

### 11.1 Register customers and verify them

Register two users. Use passwords that satisfy the 12-character minimum:

```powershell
$alice = Invoke-RestMethod -Method Post -Uri "$base/auth/register" `
  -ContentType "application/json" `
  -Body (@{ username = "demo_alice"; password = "DemoAlice-Password-2026!" } | ConvertTo-Json)

$bob = Invoke-RestMethod -Method Post -Uri "$base/auth/register" `
  -ContentType "application/json" `
  -Body (@{ username = "demo_bob"; password = "DemoBob-Password-2026!" } | ConvertTo-Json)
```

Expected: HTTP 201 for each; each response contains `id`, `username` and
`is_verified: false`.

Sign in as the administrator provisioned by `scripts/provision_admin.py`.
Replace the placeholder with the actual local administrator credentials:

```powershell
$admin = Invoke-RestMethod -Method Post -Uri "$base/auth/login" `
  -ContentType "application/json" `
  -Body (@{ username = "<admin-username>"; password = "<admin-password>" } | ConvertTo-Json)
$adminHeaders = @{ Authorization = "Bearer $($admin.access_token)" }
```

Before verification, sign in as Alice and show that authentication alone
does not grant customer-operation access:

```powershell
$pendingLogin = Invoke-RestMethod -Method Post -Uri "$base/auth/login" `
  -ContentType "application/json" `
  -Body (@{ username = "demo_alice"; password = "DemoAlice-Password-2026!" } | ConvertTo-Json)
$pendingHeaders = @{ Authorization = "Bearer $($pendingLogin.access_token)" }
Invoke-RestMethod -Method Get -Uri "$base/auth/me" -Headers $pendingHeaders
try {
  Invoke-RestMethod -Method Get -Uri "$base/accounts/" -Headers $pendingHeaders
  throw "Verification check failed: unverified user accessed accounts."
} catch {
  if ($_.Exception.Response.StatusCode.value__ -ne 403) { throw }
  "Expected 403: account operations require verification."
}
```

A bad password should return HTTP 401 with `Invalid username or password`.

Verify both customers:

```powershell
Invoke-RestMethod -Method Patch -Uri "$base/users/$($alice.id)/verification" `
  -Headers $adminHeaders -ContentType "application/json" `
  -Body (@{ is_verified = $true } | ConvertTo-Json)

Invoke-RestMethod -Method Patch -Uri "$base/users/$($bob.id)/verification" `
  -Headers $adminHeaders -ContentType "application/json" `
  -Body (@{ is_verified = $true } | ConvertTo-Json)
```

Expected: HTTP 200 and `is_verified: true` for both. These changes also
create `USER_VERIFICATION_CHANGED` audit events.

### 11.2 Create accounts and register the demo asset

Sign in as Alice and create her account. Repeat for Bob:

```powershell
$aliceLogin = Invoke-RestMethod -Method Post -Uri "$base/auth/login" `
  -ContentType "application/json" `
  -Body (@{ username = "demo_alice"; password = "DemoAlice-Password-2026!" } | ConvertTo-Json)
$aliceHeaders = @{ Authorization = "Bearer $($aliceLogin.access_token)" }
$aliceAccount = Invoke-RestMethod -Method Post -Uri "$base/accounts/" `
  -Headers $aliceHeaders -ContentType "application/json" -Body "{}"

$bobLogin = Invoke-RestMethod -Method Post -Uri "$base/auth/login" `
  -ContentType "application/json" `
  -Body (@{ username = "demo_bob"; password = "DemoBob-Password-2026!" } | ConvertTo-Json)
$bobHeaders = @{ Authorization = "Bearer $($bobLogin.access_token)" }
$bobAccount = Invoke-RestMethod -Method Post -Uri "$base/accounts/" `
  -Headers $bobHeaders -ContentType "application/json" -Body "{}"

$asset = Invoke-RestMethod -Method Post -Uri "$base/assets/" `
  -Headers $adminHeaders -ContentType "application/json" `
  -Body (@{ symbol = "ADMINTEST"; name = "NKChain Demo Asset"; decimal_places = 2 } | ConvertTo-Json)
```

Expected: HTTP 201 for account creation and asset registration. Save the
returned account IDs; do not hardcode them in subsequent requests. The asset
response should show `symbol: ADMINTEST`, `decimal_places: 2` and
`is_active: true`.

The checked-in `funding_smoke_test.py` is intentionally fixed to account ID
2, asset `ADMINTEST`, amount 100 and reference `FUNDING-SMOKE-001`.
Therefore, use the fresh-database CLI/API sequence above only when Alice is
confirmed to be account 2. If account IDs differ, do not run that helper;
reset the disposable database and repeat the controlled setup rather than
editing the helper's safeguards during a live walkthrough.

### 11.3 Ownership check and transfer

The customer token must not read another customer's account:

```powershell
try {
  Invoke-RestMethod -Method Get -Uri "$base/accounts/$($bobAccount.id)" `
    -Headers $aliceHeaders
  throw "Ownership check failed: Alice read Bob's account."
} catch {
  if ($_.Exception.Response.StatusCode.value__ -ne 404) { throw }
  "Expected 404: Alice cannot read Bob's account."
}
```

Alice submits the transfer:

```powershell
$transferBody = @{
  sender_account_id = $aliceAccount.id
  receiver_account_id = $bobAccount.id
  asset = "ADMINTEST"
  amount = "30.00"
  reference = "DEMO-TRANSFER-001"
} | ConvertTo-Json

$transfer = Invoke-RestMethod -Method Post -Uri "$base/transfers/" `
  -Headers $aliceHeaders -ContentType "application/json" -Body $transferBody
$transfer
```

Expected: HTTP 200, `status: COMPLETED`, the supplied reference and a
`transaction_id`. The API response schema is
`{ transaction_id, reference, status, reversal_of_id }`.

Inspect the participant-visible transaction:

```powershell
Invoke-RestMethod -Method Get -Uri "$base/transfers/DEMO-TRANSFER-001" `
  -Headers $aliceHeaders
```

Expected: two `ADMINTEST` postings. Alice's account has credit 30.00;
Bob's account has debit 30.00. Decimal values are serialized as strings.

### 11.4 Idempotency checks

Repeat the identical request, retaining the exact reference and payload:

```powershell
$retry = Invoke-RestMethod -Method Post -Uri "$base/transfers/" `
  -Headers $aliceHeaders -ContentType "application/json" -Body $transferBody
if ($retry.transaction_id -ne $transfer.transaction_id) {
  throw "Idempotency check failed: transaction ID changed."
}
```

Expected: HTTP 200 and the same `transaction_id`; no second posting pair.

Change only the amount while retaining the reference:

```powershell
$changedBody = @{
  sender_account_id = $aliceAccount.id
  receiver_account_id = $bobAccount.id
  asset = "ADMINTEST"
  amount = "31.00"
  reference = "DEMO-TRANSFER-001"
} | ConvertTo-Json

try {
  Invoke-RestMethod -Method Post -Uri "$base/transfers/" `
    -Headers $aliceHeaders -ContentType "application/json" -Body $changedBody
  throw "Idempotency check failed: changed payload was accepted."
} catch {
  if ($_.Exception.Response.StatusCode.value__ -ne 409) { throw }
  "Expected 409: reference is bound to the original request fingerprint."
}
```

### 11.5 Reversal

Use the administrator token to reverse the original transaction:

```powershell
$reversal = Invoke-RestMethod -Method Post `
  -Uri "$base/transfers/$($transfer.transaction_id)/reverse" `
  -Headers $adminHeaders -ContentType "application/json" `
  -Body (@{ reference = "DEMO-REVERSAL-001" } | ConvertTo-Json)
$reversal
```

Expected: HTTP 200, `status: COMPLETED`, and
`reversal_of_id` equal to the original `transaction_id`. The API also
writes one `TRANSACTION_REVERSED` audit event in the same commit. Repeating
the same reversal reference returns the existing reversal; a different
reference for the same original transaction returns HTTP 409.

## 12. PostgreSQL verification queries

Run these read-only queries using `psql` against the disposable demo
database. They verify persisted ledger evidence independently of the API
response. Replace the IDs if your database is not a freshly initialized demo.

### 12.1 Account balances derived from ledger entries

```sql
SELECT a.id AS account_id,
       u.username,
       asset.symbol,
       COALESCE(SUM(entry.debit), 0) AS total_debits,
       COALESCE(SUM(entry.credit), 0) AS total_credits,
       COALESCE(SUM(entry.debit), 0) - COALESCE(SUM(entry.credit), 0) AS balance
FROM accounts AS a
JOIN users AS u ON u.id = a.user_id
JOIN ledger_entries AS entry ON entry.account_id = a.id
JOIN assets AS asset ON asset.id = entry.asset_id
WHERE a.id IN (2, 3)
GROUP BY a.id, u.username, asset.symbol
ORDER BY a.id, asset.symbol;
```

Expected after the reversal: Alice has 100.00 ADMINTEST and Bob has 0.00.
The balance is an aggregate of ledger entries, not a stored account field.

### 12.2 Verify each transaction balances per asset

```sql
SELECT tx.id,
       tx.reference,
       asset.symbol,
       SUM(entry.debit) AS total_debits,
       SUM(entry.credit) AS total_credits,
       SUM(entry.debit) = SUM(entry.credit) AS is_balanced
FROM ledger_transactions AS tx
JOIN ledger_entries AS entry ON entry.transaction_id = tx.id
JOIN assets AS asset ON asset.id = entry.asset_id
WHERE tx.reference IN ('FUNDING-SMOKE-001',
                       'DEMO-TRANSFER-001',
                       'DEMO-REVERSAL-001')
GROUP BY tx.id, tx.reference, asset.symbol
ORDER BY tx.id, asset.symbol;
```

Expected: `is_balanced = true` for every returned transaction/asset pair.
Never sum different assets together when checking double-entry equality.

### 12.3 Verify reversal lineage and audit attribution

```sql
SELECT original.id AS original_id,
       original.reference AS original_reference,
       reversal.id AS reversal_id,
       reversal.reference AS reversal_reference,
       reversal.reversal_of_id
FROM ledger_transactions AS original
JOIN ledger_transactions AS reversal
  ON reversal.reversal_of_id = original.id
WHERE original.reference = 'DEMO-TRANSFER-001';

SELECT actor.username AS administrator,
       audit.action,
       audit.target_type,
       audit.target_id,
       audit.details,
       audit.created_at
FROM audit_logs AS audit
JOIN users AS actor ON actor.id = audit.actor_user_id
WHERE audit.action = 'TRANSACTION_REVERSED'
  AND audit.target_id = (
      SELECT id::text
      FROM ledger_transactions
      WHERE reference = 'DEMO-TRANSFER-001'
  )
ORDER BY audit.created_at DESC;
```

Expected: one reversal row linked to the original transaction and one
`TRANSACTION_REVERSED` event identifying the administrator and reversal
transaction ID.

### 12.4 Verify the append-only trigger exists

```sql
SELECT trigger_name, event_manipulation, action_timing
FROM information_schema.triggers
WHERE event_object_table = 'ledger_entries'
  AND trigger_name = 'trg_ledger_entries_append_only'
ORDER BY event_manipulation;
```

Expected: trigger metadata for UPDATE and DELETE. Do not test this by
mutating valuable data; the automated migration/integrity tests exercise
the protection in an isolated database.
