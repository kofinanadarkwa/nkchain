# NKChain engineering interview walkthrough

This guide is a presentation companion to the implementation and the
[repeatable demo runbook](demo-runbook.md). Use the demo database only.
NKChain demonstrates an internal, database-backed ledger; it is not a
production payment network, custody service or public-chain integration.

## 1. The 60-second project explanation

> NKChain is a multi-asset cryptocurrency ledger and settlement backend
> with a Rich interactive terminal client. I focused on the engineering
> problems that make financial systems difficult: preserving accounting
> correctness, preventing duplicate movements when requests are retried,
> protecting balances when transactions run concurrently, and enforcing
> authorization at the backend.
>
> The client communicates with a FastAPI service through a shared HTTPX
> adapter. The backend coordinates domain services and PostgreSQL. Balances
> are derived from double-entry ledger postings rather than mutable balance
> fields. Transfers use request fingerprints and PostgreSQL locks; reversals
> create compensating entries and an attributable administrator audit event.

Use this framing rather than describing NKChain as a blockchain node,
exchange, wallet-custody product or live payment rail.

## 2. Architecture: who owns what?

| Component | Responsibility | Why the boundary exists |
|---|---|---|
| Rich CLI (`client/`) | Interactive presentation and user workflows | Keeps terminal concerns out of financial rules. |
| HTTPX adapter (`client/api_client.py`) | Base URL, bearer token, timeouts, JSON and transport/API errors | Centralizes HTTP behavior and keeps UI code consistent. |
| FastAPI routers (`app/api/`) | Request identity, authorization, ownership, schemas, HTTP errors and commit/rollback | Makes the server the security and transaction boundary. |
| Pydantic schemas (`app/schemas/`) | Validate incoming data and shape responses | Prevents malformed input and accidental exposure of ORM fields. |
| Domain services (`app/services/`) | Account, asset, transfer, ledger and user rules | Makes business rules reusable and testable without the CLI. |
| SQLAlchemy models (`app/models/`) | Persistence mapping and relational constraints | Gives the application a typed model of persisted state. |
| PostgreSQL | Durable records, constraints, triggers and transactional locks | Enforces critical integrity properties under concurrent access. |
| Alembic (`migrations/`) | Explicit schema evolution | Separates schema changes from application startup. |

The request path is:

`Rich CLI → HTTPX → FastAPI router → domain service → SQLAlchemy → PostgreSQL`

The response returns through the same path. The CLI may hide operations the
current permission list does not allow, but that is only a usability feature.
A caller can invoke HTTP endpoints directly, so FastAPI repeats all protected
checks.

### Why the API owns commit and rollback

A service may need to create a transaction header, several ledger entries and
an audit event. If each service committed independently, a later failure
could leave a partial financial operation. Services therefore flush to obtain
database IDs and run constraints, but leave commit/rollback to the API
orchestrator. The API can commit the related writes as one unit.

## 3. Ledger model and financial invariants

NKChain uses one explicit account-balance convention:

`balance(account, asset) = SUM(debits) - SUM(credits)`

- A debit increases the account balance.
- A credit decreases the account balance.
- Every ledger entry has non-negative values and exactly one positive side.
- Every transaction balances separately for every asset it contains.
- Amounts use Python `Decimal` and PostgreSQL `NUMERIC(38,18)`.
- Asset metadata controls the permitted precision for new transfers/funding.
- Balances are aggregated from ledger entries; an account does not maintain a
  second mutable balance value.
- Posted ledger entries are protected against UPDATE and DELETE by a
  PostgreSQL trigger.

For a transfer of 30 ADMINTEST from Alice to Bob:

| Account | Debit | Credit | Balance effect |
|---|---:|---:|---:|
| Alice | 0.00 | 30.00 | -30.00 |
| Bob | 30.00 | 0.00 | +30.00 |
| **Transaction totals** | **30.00** | **30.00** | **Balanced** |

Do not net unlike assets. A transaction containing two assets must balance
each asset independently.

### Why double-entry instead of a mutable balance column?

A mutable balance duplicates information already represented by postings.
If a transfer updates one balance but fails before updating the other, the
system can become inconsistent. A ledger records the movements that explain
the balance and permits reconciliation by recomputing it. The trade-off is
that balance reads require aggregation; the account/asset index supports
those lookups.

### Asset deactivation and reversals

Deactivation blocks new customer transfers and funding for that asset, while
retaining its metadata and historical balances. A compensating reversal is
allowed to reuse the original transaction's registered asset and postings,
even if that asset is now inactive. Otherwise, deactivation could prevent
correction of an existing financial event.

### Administrator identity versus system funding account

The administrator and `EXTERNAL_FUNDING` are separate entities with different
responsibilities. The administrator is a human `User` identity with the
verified ADMIN role. `EXTERNAL_FUNDING` is an NKChain-owned SYSTEM ledger
account with no user owner (`user_id = NULL`); it is not a login, service-user
or administrator wallet.

A verified administrator is allowed to initiate the funding workflow, but
that permission does not make the administrator the owner of, or a direct
operator of, the system account. The API accepts the customer USER account
as the target. The ledger service resolves `EXTERNAL_FUNDING` internally and
uses it as the counter-account. The ledger entries identify the customer and
system accounts; the `ACCOUNT_FUNDED` audit event identifies the human actor
through `actor_user_id`. This separation answers two different questions:
which accounts did the money move between, and which administrator requested
the operation?

The administrator funding menu is a controlled internal ledger operation,
not a simulated external deposit. A verified administrator submits a
customer account ID, active asset, positive Decimal amount and stable
reference. The funding service fingerprints the account/asset/amount and
takes a PostgreSQL advisory lock for the reference. The ledger service posts
a debit to the customer and an equal credit to `EXTERNAL_FUNDING`. The API
commits those entries with an `ACCOUNT_FUNDED` audit event. An identical
retry returns the original transaction; changed-payload reuse returns a
conflict. The UI only displays this operation to administrators, but the API
is the actual security boundary.

## 4. Transfer lifecycle

A customer transfer follows this sequence:

1. FastAPI authenticates the bearer token and loads the current user.
2. The verified-customer dependency rejects unverified users.
3. The API verifies that the sender account belongs to the caller and is a
   USER account.
4. `transfer_service` normalizes the request and hashes the sender,
   receiver, uppercased asset symbol and normalized amount.
5. PostgreSQL acquires a transaction-scoped advisory lock derived from the
   idempotency reference.
6. The service checks whether the reference already exists. Same fingerprint
   returns the existing transaction; a different fingerprint is rejected.
7. `ledger_service` validates the active asset, amount and precision.
8. It locks sender and receiver account rows in ascending account-ID order.
9. It derives the sender balance from ledger entries after the locks and
   rejects insufficient funds.
10. It creates a completed transaction header and the two balanced postings.
11. It flushes and checks per-asset debit/credit equality.
12. FastAPI commits the transaction and postings together.

A public transfer requires a caller-retained reference. The service supports
a generated reference for internal callers, but a client cannot safely retry
a generated key it never received.

## 5. Idempotency and concurrency: two different problems

These controls solve related but distinct races.

### Same-reference idempotency

A client may time out after the server commits but before the response arrives.
It must retry the same logical request with the same reference.

The transfer service hashes a canonical payload. The advisory lock serializes
requests with the same reference before the existing row is queried. The
unique transaction-reference constraint is a final database safeguard.

- Same reference + same normalized payload: return the original transaction.
- Same reference + changed payload: reject with HTTP 409.
- New reference: a new financial instruction, subject to balance checks.

A PostgreSQL advisory-lock key is derived from a hash of the reference.
A theoretical hash collision can serialize unrelated requests, reducing
parallelism, but does not make them the same financial request: the stored
reference and fingerprint are still compared.

### Concurrent spending

Two different transfers can each look affordable if they both read the
same starting balance before either posts. The ledger service therefore
locks both account rows with `SELECT ... FOR UPDATE`, ordered by ascending
account ID, before reading the sender's balance.

For a sender with 100 units, two concurrent requests to spend 80 must not both
succeed. One obtains the relevant lock and posts; the other waits, then reads
the committed balance of 20 and fails.

The deterministic lock order reduces deadlock risk when transfers overlap.
The lock protects the account rows; the ledger remains the balance source of
truth.

### Why there are two lock types

| Mechanism | Protects | Scope |
|---|---|---|
| Transaction-scoped advisory lock | Duplicate requests using the same idempotency reference | One logical request key |
| Ordered account row locks | Competing spend checks against shared accounts | The accounts participating in a financial operation |

Neither lock replaces the unique constraints or the ledger's balance checks.

## 6. PostgreSQL and data-model decisions

- **PostgreSQL rather than an in-memory store:** the ledger needs durable
  transactions, relational constraints, row-level locks and transaction-scoped
  advisory locks.
- **NUMERIC(38,18) plus Decimal:** avoids binary floating-point rounding in
  monetary arithmetic. Asset-specific precision is validated before posting.
- **Foreign keys and check constraints:** enforce valid references, USER versus
  SYSTEM account shape, non-negative ledger amounts and exactly-one-sided
  entries.
- **Unique transaction reference:** prevents duplicate transaction identity.
- **Unique nullable reversal_of_id:** permits at most one reversal per
  original transaction.
- **Database-enforced ledger immutability:** PostgreSQL rejects UPDATE and
  DELETE on transaction headers and ledger entries, and rejects TRUNCATE on
  both ledger tables. Corrections are new compensating transactions.
- **Deferred constraint triggers:** validate the final transaction state at
  commit, requiring completed transactions to contain entries and each asset
  to balance independently. This protects the ledger even if a caller bypasses
  the API and service-layer balance check.
- **Immutable idempotency metadata:** transfer and funding request fingerprints
  are inserted with the transaction header, so no later header UPDATE is
  needed.
- **Migration preflight:** revision 0009 checks historical transactions before
  installing the new guards and stops if existing records need reconciliation.
- **Indexes:** support account/asset balance aggregation and common lookup
  paths.
- **Alembic:** applies explicit schema revisions. Application startup only
  initializes the required EXTERNAL_FUNDING system account after migrations
  have created the schema.

### Trade-offs to acknowledge

Ledger-derived balances provide traceability and avoid a separately mutable
balance becoming inconsistent, but aggregation can become expensive at high
volume. A larger system might introduce carefully maintained balance
projections or snapshots, while retaining the ledger as the source of truth
and reconciling projections against it. That is a future scaling option, not
a feature to claim as already implemented.

PostgreSQL row locks provide straightforward correctness for this project's
single-database model. A distributed multi-region ledger would require a
broader coordination and partitioning design; NKChain does not claim to solve
that problem.

## 7. Security model

- Passwords are hashed through the configured `pwdlib` password-hashing
  implementation; plaintext passwords are not persisted.
- The API issues signed HS256 JWT access tokens with a 30-minute expiry,
  subject, unique `jti` and `token_version`.
- Every authenticated request validates the signature and expiry, checks
  server-side token revocation, loads the current user row and compares the
  token version.
- Current database role and verification state—not the role snapshot in the
  token—determine authorization.
- Logout stores the token `jti` in `revoked_tokens`.
- Password provisioning increments `token_version`, invalidating older
  tokens for that user.
- Verified customers can access customer operations. Verified administrators
  are additionally required for privileged operations.
- Account ownership and transaction-participant visibility are enforced by
  API queries, not by trusting IDs supplied by the CLI.
- Administrative actions such as verification changes, credential
  provisioning, asset lifecycle changes, customer funding and reversals create
  audit records.

### Initial administrator bootstrap

On a fresh deployment, the first human identity is provisioned by a trusted
server operator, not through public signup. After the database schema is
migrated, the operator runs `python -m scripts.provision_admin`; only after a
verified ADMIN exists do the public customer-registration routes accept
requests. Both `/auth/register` and the legacy `/users/` endpoint enforce this
condition in FastAPI and return HTTP 403 before bootstrap. This is an
important example of making deployment order a backend-enforced security rule
rather than relying on the interactive CLI to hide a menu option. The separate
`EXTERNAL_FUNDING` SYSTEM ledger account is initialized by application startup
and is not a human user or the initial administrator.

The CLI stores interactive bearer tokens through the operating-system credential
credential manager. This reduces casual exposure in local files, but does not
replace server-side authorization.

### Security limitations worth stating honestly

The implementation demonstrates password hashing, bearer-token validation,
revocation, token-version invalidation and role/ownership enforcement. Do not
claim multi-factor authentication, hardware-backed signing keys, rate
limiting, a formal threat model or a production secrets-management service
unless those are separately implemented and verified.

## 8. Reversals and auditability

A reversal is not an UPDATE or DELETE of the original transaction. The
ledger service:

1. Locks the original transaction row.
2. Returns the existing reversal for the same reversal reference, or rejects
   a different reference if the original has already been reversed.
3. Requires the original to be completed and to contain ledger entries.
4. Locks all affected accounts in ascending account-ID order.
5. Checks that customer balances will not become negative when the reversal
   removes funds.
6. Creates a new transaction linked through `reversal_of_id`.
7. Swaps every original entry's debit and credit values.
8. Verifies that the reversal balances per asset.

The API then adds a `TRANSACTION_REVERSED` audit event and commits both the
reversal and audit record together. The ledger answers “what monetary movement
occurred?” The audit trail answers “which administrator performed the
privileged reversal, against which transaction?”

## 9. Repeatable interview demonstration

Follow [demo-runbook.md](demo-runbook.md) against a disposable PostgreSQL
database. The key checkpoints are:

1. Bad credentials return 401; unverified users cannot perform financial
   operations.
2. Alice cannot read Bob's account even when she knows its ID.
3. An administrator funds Alice through the System funding menu; the
   customer/system postings balance and an ACCOUNT_FUNDED audit event is recorded.
4. A 30-unit transfer creates equal debit and credit postings.
5. An identical retry returns the same transaction ID; a changed payload
   using the same reference returns 409.
6. Two concurrent 80-unit spends against 100 cannot both complete.
7. An administrator reversal creates swapped postings, preserves the
   original transaction and records one audit event.
8. SQL queries confirm the resulting balances and per-asset equality.

The concurrency tests use independent database sessions and a barrier to
create overlapping service operations. They demonstrate database locking,
not a full external HTTP load test. A sequential retry in the CLI is not
evidence of a concurrent race.

## 10. Suggested 7-minute interview structure

| Time | What to show | What to explain |
|---|---|---|
| 0:00–0:45 | Project overview and architecture diagram | Problem, scope and layer boundaries |
| 0:45–1:45 | Login and account ownership | Current DB identity, verification and server-side ownership |
| 1:45–2:45 | Admin funding and customer transfer | System counterparty, audit attribution and debit-minus-credit postings |
| 2:45–3:30 | Identical and changed-payload retries | Fingerprint, advisory lock and unique reference |
| 3:30–4:30 | Concurrent-spend test | Ordered row locks and stale-balance race |
| 4:30–5:30 | Reversal and audit event | Compensating entries, balance guard and audit separation |
| 5:30–7:00 | Source-code tour and trade-offs | PostgreSQL choices, tests, migration discipline and limitations |

## 11. Source-code tour

Open these files in this order:

1. `client/main.py` and `client/api_client.py` — presentation and HTTP
   boundary.
2. `app/core/security.py` and `app/api/auth.py` — token validation and
   current identity.
3. `app/api/accounts.py` — ownership checks.
4. `app/api/admin.py` — verified-admin account discovery, funding and audit.
5. `app/services/funding_service.py` — funding fingerprint and advisory lock.
6. `app/api/transfers.py` — participant checks and transaction boundary.
7. `app/services/transfer_service.py` — transfer request fingerprint and
   advisory lock.
8. `app/services/ledger_service.py` — balances, account locks, postings and
   reversals.
9. `app/models/ledger/entry.py` and
   `app/models/ledger/transaction.py` — persistence constraints and
   transaction identity.
10. `migrations/versions/` — schema evolution and append-only protection.
11. `tests/test_funding.py`, `tests/test_ledger.py` and
    `tests/test_transfers.py` — funding, concurrency, idempotency and reversal
    evidence.

## 12. Closing statement

> The main design decision was to make financial correctness a backend and
> database responsibility. The terminal is only a client. The ledger is the
> source of truth. Idempotency protects retries, row locks protect concurrent
> spending, and reversals preserve the original accounting history. I chose
> explicit transaction ownership so the financial postings and their related
> audit records commit atomically.


## Password recovery, lockout and rate limiting

NKChain uses a phrase-verified, administrator-approved recovery workflow rather than email reset. At registration, the user confirms a private recovery phrase; only a slow hash is persisted. The backend verifies the phrase before creating a request. A verified administrator sees request metadata and may approve or reject, but never receives the phrase, private receipt, password or reset token.

The requester polls with a random receipt whose hash is stored in PostgreSQL. After approval, each receipt-authenticated poll rotates the random reset token, stores only its SHA-256 hash and delivers the latest token with a five-minute expiry; only the latest token is valid. Token consumption, password-hash replacement, token-version increment and lockout clearing are atomic. This invalidates all previously issued sessions.

The user-level recovery controls are one request every 30 minutes and three requests in a rolling 24 hours. Five incorrect phrase attempts trigger a 30-minute phrase-verification cooldown. Login locks for 30 minutes after four consecutive incorrect passwords. Persistent PostgreSQL fixed-window counters additionally limit login and recovery-status polling to 10 requests per client IP per 15 minutes, and registration, recovery submission, phrase enrollment and password-reset attempts to five requests per client IP per 15 minutes.

A useful design point is that account lockout is deliberately not a ledger-account freeze. It is checked only during login. Incoming transfers remain valid for an otherwise eligible locked recipient; the account's ability to receive value is not coupled to its ability to authenticate.

Trade-offs to discuss:
- Phrase recovery avoids email delivery and external identity-provider dependencies, but losing both password and phrase requires a separate verified operational recovery path.
- A 30-minute login lockout is simple and visible, but can be abused to deny login to a known username. IP throttling, phrase-attempt throttling, monitoring and later MFA are complementary controls.
- Fixed-window IP throttles are persisted in PostgreSQL so multiple API workers share counters. A production deployment still needs trusted proxy configuration and edge-level rate limiting.
- The five-minute token starts when the requester retrieves it, not when an administrator approves. This preserves the full recovery window even if the requester is away when approval occurs.

## Why maker-checker approval is not implemented yet

NKChain currently supports administrator-controlled internal funding. I
deliberately kept the initial authorisation model role-based rather than
introducing a more complex permission and approval framework.

However, I recognise that in a production settlement platform, allowing one
administrator to independently initiate financial operations could create an
unacceptable concentration of authority.

I would extend the design with fine-grained permissions and maker-checker
approval. The important requirement would be that the approval workflow
itself preserves transaction atomicity, prevents self-approval and guarantees
that an approved funding request can only execute once.

I prioritised establishing the underlying ledger correctness, idempotency,
concurrency protection and auditability first.

This is a deliberate scope and sequencing decision, not a claim that
maker-checker controls are already implemented. The current funding workflow
requires a verified administrator and records the actor in the audit log, but
does not require a second administrator to approve the operation.
