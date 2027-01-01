# NKChain repeatable demonstration runbook

This is the primary, UI-first walkthrough for the current interactive-only
NKChain client. Use the Rich terminal dashboard for registration, sign-in,
customer workflows and administrator workflows. Use PowerShell only to
prepare the disposable environment, start the API/client and run automated
tests. Use PostgreSQL read-only queries to verify persisted financial evidence.

This demonstrates an internal ledger system with controlled demo data. It does
not simulate an external bank deposit, broadcast to a public blockchain or move
real funds.

## 1. Safety and prerequisites

- Use a fresh, disposable PostgreSQL database, for example `nkchain_demo`.
- Keep `DATABASE_URL` pointed at that demo database.
- Keep `TEST_DATABASE_URL` pointed at a different, dedicated test database.
- Configure a stable `JWT_SECRET_KEY` of at least 32 characters.
- Use the administrator funding menu only against the intended demo environment; it creates real ledger rows in the selected database.
- Run all commands from the repository root in the activated virtual environment.

Create the empty `nkchain_demo` database using pgAdmin or your normal local
PostgreSQL administration method. Configure the repository's private `.env`
file with the database URLs and JWT secret. Do not commit `.env`.

Install dependencies and initialize the database:

```powershell
cd C:\nkchain
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pip install -e .
python -m scripts.setup_fresh_environment
```

The setup utility checks the Python version, required environment variables,
PostgreSQL URLs, test-database separation, JWT secret and repository migration
head. It only accepts `nkchain_demo` or names beginning with
`nkchain_demo_`, verifies the actual PostgreSQL database identity, and asks
you to type the target name before continuing.

If the target has no user tables in any non-system schema, the utility runs
`alembic upgrade head` and verifies all expected public tables and the single
current migration head. If
the schema is already complete at the current head, it performs read-only
verification and makes no changes. If the database is partially initialized,
has an unexpected schema, or is not a demo database, it stops without running
migrations. It never creates, drops, truncates or resets a database. Create the
empty database first using pgAdmin or your normal PostgreSQL administration
method. Do not use `Base.metadata.create_all()` to prepare the demo schema.

## 2. Provision the first administrator and start the application

The first human identity on a fresh demo database must be the initial verified
administrator. Provision it through the trusted local operator utility, never
through public registration. First apply the schema migrations, then run the
utility after the demo database and environment variables are configured:

```powershell
alembic upgrade head
python -m scripts.provision_admin
```

Enter an administrator username and a password of at least 12 characters
when prompted. Remember these credentials for the UI sign-in. The script
creates the first human user as a verified ADMIN. Until that verified
administrator exists, both public customer-registration endpoints return
HTTP 403; this is enforced by FastAPI, not merely hidden in the CLI.

Start the FastAPI backend in terminal A:

```powershell
uvicorn app.main:app --reload
```

Wait until the server is ready. The application lifespan initializes the
reserved `EXTERNAL_FUNDING` system account after migrations have created the
schema.

Start the interactive terminal client in terminal B:

```powershell
python -m client.main
```

You can also launch the installed entry point with `nkchain`. Do not pass
arguments: the supported client is interactive-only.

## 3. Register the demo customers through the UI

At the **Welcome to NKChain** menu:

1. Select **Create account** and register `demo_alice` with a strong demo
   password and a private recovery phrase. Registration is now enabled because
   the initial administrator was provisioned in section 2.
2. Return to the welcome menu and repeat **Create account** for `demo_bob`.
3. Select **Sign in** and log in using the administrator credentials created
   in section 2 of the runbook.

The **Create account** submenu intentionally offers no administrator option. Public registration always creates an unverified customer and the backend keeps it disabled until the initial verified administrator has been provisioned by the trusted operator utility. This is not a self-service or public registration path.

The **Account recovery** submenu is reserved for account-recovery actions:
**Submit password recovery request** and **Check recovery request status**. These remain
available without an active session so a locked-out user can recover access.

Registration is intentionally separate from verification. A new customer
cannot perform financial operations until an administrator verifies them.

## 4. Verify Alice and Bob as administrator

From the administrator dashboard:

1. Open **User administration**.
2. Choose **Change user verification status**.
3. Enter Alice's user ID and confirm that she should be verified.
4. Repeat for Bob's user ID.
5. Return to the dashboard.

Use **User administration → View registered users** to confirm the identities and IDs.
The verification changes create administrative audit events.

## 5. Create customer accounts and register the demo asset

Create each customer's account using that customer's own session:

1. Sign out from the administrator dashboard.
2. Sign in as `demo_alice`.
3. Open **Accounts → Create account** and confirm.
4. Open **Accounts → View my accounts** and record Alice's account ID.
5. Sign out, sign in as `demo_bob`, and create Bob's account in the same way.
6. Record Bob's account ID, then sign out.
7. Sign in again as the administrator.
8. Open **Asset administration → Register new asset**.
9. Register:
   - Symbol: `ADMINTEST`
   - Asset name: `NKChain Demo Asset`
   - Decimal places: `2`
10. Confirm registration, then use **Asset registry** to show the active asset.

On a truly fresh database, the startup-created system account is normally
account 1, Alice's first account is 2 and Bob's first account is 3. Treat the
IDs shown by the UI as authoritative; do not assume these values if the
database has been reused.

## 6. Fund Alice's opening balance through the administrator UI

Funding is now an administrator-only interactive operation; the old
fixed-ID funding helper is no longer part of the demonstration workflow.

While signed in as the verified administrator:

1. Open **System funding** from the administrator dashboard.
2. Review the displayed eligible customer accounts and identify Alice by username.
3. Enter Alice's customer account ID from that list.
4. Enter asset symbol `ADMINTEST`.
5. Enter amount `100.00`.
6. Enter unique reference `DEMO-FUNDING-001`.
7. Review the funding summary. Confirm the target account, asset, amount,
   reference and `EXTERNAL_FUNDING` source.
8. Confirm the operation.

Expected result: a completed funding transaction with a transaction ID.
Before signing out, open **Administrative audit log** and show the
`ACCOUNT_FUNDED` event with the administrator actor, account, asset, amount,
reference and transaction ID. Then sign out as administrator, sign in as
Alice, open **Balances**, and confirm that her balance is 100.00 `ADMINTEST`.
Continue with section 7 while Alice is signed in.

Funding is an internal ledger operation: Alice receives a debit and
`EXTERNAL_FUNDING` receives the equal credit. It does not represent a real
bank deposit, blockchain transfer or external custody-provider event.
Submitting the exact same account, asset, amount and reference again returns
the existing funding transaction. Reusing that reference with a changed
amount or target account is rejected with HTTP 409. To repeat the full walkthrough with the same expected balances, recreate the
disposable demo database. A new reference on the existing database creates an
additional funding event and increases the balance again; never delete or
rewrite ledger entries to reset balances.

## 7. Demonstrate authentication and account ownership

1. If you are not already signed in as Alice from the funding step, sign in
   now and show her verified customer dashboard.
2. Open **Profile and security** to show the authenticated identity and
   available permissions.
3. Open **Accounts → View my accounts** and show Alice's account.
4. Open **Accounts → View account details** and enter Bob's account ID.
5. Confirm that the API denies access (the client displays the error rather
   than exposing Bob's account).
6. Sign out and sign in as Bob. Show that Bob can view his own account but
   cannot view Alice's account.
7. Optionally, sign out and attempt a login with an incorrect password to
   show that authentication is rejected.

Explain that the client is only an API consumer. Account IDs supplied through
the UI do not grant access: FastAPI checks the authenticated user and account
ownership on every protected request.

## 8. Demonstrate a transfer and inspect the ledger

Sign in as Alice and open **Transfers → Make a transfer**.

Enter:

- Sender account: Alice's account ID
- Recipient account: Bob's account ID
- Asset: `ADMINTEST`
- Amount: `30.00`
- Reference: `DEMO-TRANSFER-001`

Review the transfer preview carefully and confirm submission.

Expected result: a completed transaction. Then open
**Transfers → Inspect transaction and ledger postings**, enter
`DEMO-TRANSFER-001`, and inspect the two postings:

- Alice: credit 30.00 (her balance decreases).
- Bob: debit 30.00 (his balance increases).

Use **Balances** to show Alice at 70.00 and Bob at 30.00. Under NKChain's
accounting convention, balance is debits minus credits. The transaction
header and its postings are committed together by the API.

## 9. Demonstrate idempotency in the UI

While signed in as Alice, open **Transfers → Make a transfer** again.

1. Enter the exact same sender, recipient, asset, amount and reference
   `DEMO-TRANSFER-001`.
2. Confirm the submission.
3. Inspect the result and show that it returns the original transaction ID.
4. Initiate another transfer with the same reference but change the amount
   to `31.00`.
5. Show the conflict returned by the API.

The identical retry must not create another posting pair or move another
30.00. Reusing a reference with a different normalized request is rejected.
For a real client timeout, retry with the original reference and unchanged
payload rather than generating a new reference.

## 10. Demonstrate concurrent transaction protection

The interactive client is useful for sequential workflows, but two menu
submissions are not a reliable way to demonstrate a simultaneous race. Run
the dedicated tests against the isolated `TEST_DATABASE_URL`, not the live
demo database:

```powershell
python -m pytest -v tests/test_ledger.py::test_concurrent_transfers_cannot_overspend_same_account
python -m pytest -v tests/test_transfers.py::test_concurrent_transfer_retries_with_same_reference_return_same_transaction
python -m pytest -v tests/test_transfers.py::test_concurrent_transfer_reuse_with_different_payload_is_rejected
```

The overspending test starts with 100 units and races two transfers of 80
from the same sender. Exactly one should complete; the other should fail the
post-lock balance check. The sender finishes with 20, never -60.

The retry tests use independent database sessions. Identical payloads sharing
a reference resolve to one transaction; different payloads produce one
accepted operation and one conflict.

Explain the two PostgreSQL controls:

- A transaction-scoped advisory lock serializes requests sharing an
  idempotency reference.
- Ordered account row locks serialize spend checks for overlapping accounts.
  Locks are acquired by ascending account ID to reduce deadlock risk.

These tests exercise the service/database boundary directly. They are not a
full external HTTP load test.

## 11. Demonstrate a compensating reversal and audit trail

Keep Bob's received 30.00 untouched so the reversal can remove it without
making his customer balance negative.

1. Sign in as the verified administrator.
2. Open **Transaction reversals**.
3. Enter the original transfer transaction ID shown in the transfer result
   or transaction inspection.
4. Enter the unique reversal reference `DEMO-REVERSAL-001`.
5. Review the reversal details and confirm.
6. Open **Administrative audit log** and show the
   `TRANSACTION_REVERSED` event.
7. Sign in as Alice and Bob separately and inspect their balances and the
   original/reversal transaction postings.

Expected balances:

| Account | Before transfer | After transfer | After reversal |
|---|---:|---:|---:|
| Alice | 100.00 | 70.00 | 100.00 |
| Bob | 0.00 | 30.00 | 0.00 |

The reversal is a new transaction linked to the original by
`reversal_of_id`. It swaps the original debit and credit postings; it does
not edit or delete the original ledger entries. The reversal and its
administrator audit event commit in one database transaction.

Retrying with the same reversal reference demonstrates idempotent recovery.
Trying a different reference for the already-reversed original demonstrates
that a second independent reversal is rejected.

## 12. Close with the engineering story

Finish the live walkthrough by showing:

1. Registration and login are separate from administrator verification.
2. FastAPI, not the terminal UI, enforces identity, verification, role and
   account ownership.
3. Customer balances are derived from immutable double-entry postings.
4. Transfer retries are safe because references are bound to request
   fingerprints.
5. PostgreSQL locks protect duplicate requests and concurrent spend checks.
6. Reversals preserve financial history and are attributable through a
   separate audit trail.

For a concise source-code tour, open
`app/core/security.py`, `app/api/accounts.py`, `app/api/transfers.py`,
`app/services/transfer_service.py`, `app/services/ledger_service.py`,
`app/models/ledger/transaction.py` and
`app/models/ledger/entry.py`.

## 13. Evidence checklist

- [ ] Alice and Bob register through the welcome menu.
- [ ] The administrator verifies both users through User administration.
- [ ] Each customer creates and lists their own account through the UI.
- [ ] The administrator registers the active demo asset through the UI.
- [ ] Alice's controlled opening balance is funded through the administrator
      UI using the documented unique reference.
- [ ] A customer cannot view another customer's account.
- [ ] A transfer creates two balanced postings.
- [ ] An identical retry returns the same transaction ID.
- [ ] Reusing a reference with a changed payload is rejected.
- [ ] Concurrent 80-unit spends against a 100-unit balance cannot both pass.
- [ ] A reversal creates swapped postings and preserves the original.
- [ ] A second independent reversal is rejected.
- [ ] The reversal audit event identifies the administrator and transaction.

## 14. PostgreSQL verification queries

Run these read-only queries using `psql` against the disposable demo
database. They verify persisted ledger evidence independently of the API
response. Replace the IDs if your database is not a freshly initialized demo.

### 14.1 Account balances derived from ledger entries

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

### 14.2 Verify each transaction balances per asset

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
WHERE tx.reference IN ('DEMO-FUNDING-001',
                       'DEMO-TRANSFER-001',
                       'DEMO-REVERSAL-001')
GROUP BY tx.id, tx.reference, asset.symbol
ORDER BY tx.id, asset.symbol;
```

Expected: `is_balanced = true` for every returned transaction/asset pair.
Never sum different assets together when checking double-entry equality.

### 14.3 Verify reversal lineage and audit attribution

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
transaction ID. The funding event should also appear as `ACCOUNT_FUNDED`:

```sql
SELECT actor.username AS administrator,
       audit.action,
       audit.target_id AS customer_account_id,
       audit.details,
       audit.created_at
FROM audit_logs AS audit
JOIN users AS actor ON actor.id = audit.actor_user_id
WHERE audit.action = 'ACCOUNT_FUNDED'
  AND audit.details->>'reference' = 'DEMO-FUNDING-001'
ORDER BY audit.created_at DESC;
```

Expected: one row identifying the administrator, Alice's account, asset,
amount, funding reference and transaction ID.

### 14.4 Verify the append-only trigger exists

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


## 15. Demonstrate password recovery and authentication controls

Use a disposable database and test users only. Do not use real passwords or recovery phrases in screenshots, terminal recordings or interview demonstrations.

1. Register a customer and create a long, unique recovery phrase (at least 10 characters). Explain that PostgreSQL stores only its password-hash representation.
2. Sign out, open **Account recovery** from the welcome menu, and choose **Submit password recovery request**.
3. Submit the username and correct phrase. Show the request ID and explain that the private receipt is returned only to the requester.
4. Sign in as a verified administrator in a separate terminal. Open Password recovery requests. Show that the administrator sees the request ID, username, status and timestamps—but no recovery phrase, receipt, password or reset token.
5. Approve the request. Return to the requester terminal and poll the status. The system delivers the latest one-time reset token to that requester only; polling again rotates it if the previous response was lost.
6. Complete the password change within five minutes. Sign in with the new password and show that the old JWT no longer works.
7. Demonstrate the 30-minute per-user request cooldown and three-per-rolling-24-hour cap using automated tests, not by waiting during a live demo.
8. Run the lockout test: four consecutive incorrect passwords cause a 30-minute login lock. A correct password is still rejected during the lock. After the lock expires, login succeeds.
9. Run the test named test_locked_recipient_can_receive_transfer to show that login lockout does not prevent an otherwise valid incoming transfer.

Relevant tests: python -m pytest -v tests/test_password_recovery.py and python -m pytest -v tests/test_transfers.py::test_locked_recipient_can_receive_transfer.

The IP-level login/recovery limits use PostgreSQL-backed fixed 15-minute windows, so counters are shared by multiple API workers. When deploying behind a reverse proxy, configure trusted proxy handling correctly; otherwise requests may be grouped under the proxy's address. Production deployments should also apply edge-level request limits and monitor lockout/recovery audit events.
