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

The retry tests race requests using the same reference. Identical payloads
must resolve to one transaction; different payloads must produce one
accepted request and one conflict.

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
