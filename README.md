# NKChain

NKChain is a multi-asset cryptocurrency ledger and settlement backend with a Rich interactive terminal client. It demonstrates financial-system engineering concerns: double-entry accounting, atomic posting, idempotent request handling, concurrency control, authorization, auditability, schema evolution and operational safety.

The FastAPI backend is authoritative for identity, authorization, account ownership, asset rules, transaction execution and balances. The CLI is an API consumer, not a trusted security boundary.

## Current capabilities

- Password hashing, JWT sessions, server-side token revocation and per-user token-version invalidation.
- Customer and system accounts with database-enforced ownership rules.
- A database-backed Asset Registry with symbol normalization, precision and activation state.
- Double-entry ledger postings and ledger-derived per-asset balances.
- Transfer idempotency bound to a normalized request fingerprint and URL-safe references; historical slash-bearing references remain retrievable.
- PostgreSQL advisory locks for same-reference retries and ordered row locks for spend checks.
- CLI persistence of unresolved transfer/funding requests in the OS credential manager, preserving the exact payload and idempotency reference across restarts.
- PostgreSQL-enforced ledger immutability, per-asset balancing and linked compensating reversals.
- Administrator verification, asset management, system funding through `EXTERNAL_FUNDING`, approved password recovery and audit logs.
- Rich interactive terminal dashboard using one shared HTTPX API adapter.
- Alembic migrations, isolated PostgreSQL tests and legacy-schema migration verification.

## Architecture

    Rich interactive terminal ── HTTPX adapter ── FastAPI API ── Services ── PostgreSQL
                                                        │
                                                        ├── Authentication / authorization
                                                        ├── Accounts / assets / users / admin
                                                        └── Transfer / ledger / reversal

The client never imports backend services or connects directly to PostgreSQL. API routers own HTTP concerns and commit/rollback boundaries. Services own reusable business rules and flush changes without committing. This keeps a transaction header, its postings and any associated audit event atomic.

Administrator identity is separate from ledger ownership: a verified administrator may initiate the controlled funding workflow, but does not own or log into the reserved `EXTERNAL_FUNDING` SYSTEM account. The API authorizes the human actor; the ledger service resolves the system account internally as the counter-account; the audit event records the administrator separately from the ledger postings.

## Financial and security invariants

- Balance = SUM(debits) - SUM(credits), independently per account and asset.
- Debit increases an account balance; credit decreases it.
- Every completed transaction balances debits and credits separately for each asset.
- Each ledger entry has exactly one positive side: debit or credit.
- Ledger entries and transaction headers are immutable after insertion; PostgreSQL rejects UPDATE, DELETE and TRUNCATE operations on ledger history.
- Deferred PostgreSQL constraint triggers require completed transactions to contain entries and enforce debit/credit equality independently for every asset.
- New customer transfer and funding postings require an active registered asset and respect configured precision; reversals can compensate historical postings even after an asset is deactivated.
- Customer transfers only involve USER accounts.
- Account rows are locked in ascending ID order before spend checks.
- A transfer reference is bound to a normalized request fingerprint.
- The API independently enforces identity, verification, role and ownership.
- Trusted local operator credential maintenance and completed password recovery increment token_version, clear the affected user's authentication-throttle buckets and legacy lockout counters, and invalidate older JWTs. Operator credential changes are written to the administrative audit log.
- Authentication failures use escalating action/username/source-IP delays (0, 2, 5, 15, 30, 60, 120, then 300 seconds maximum), rather than account-wide lockouts. Successful checks clear the matching bucket; separate source IPs have independent buckets.
- Administrative audit records are separate from financial ledger entries.

See Invariants.txt and docs/NKCHAIN_MANUAL.md for the detailed design.

## Requirements

- Python 3.14+
- PostgreSQL
- Dependencies listed in requirements.txt

## Local setup

Run commands from the repository root.

    python -m venv .venv
    .venv\Scripts\Activate.ps1
    python -m pip install -r requirements.txt
    python -m pip install -e .
    Copy-Item .env.example .env

Configure .env with:
- DATABASE_URL: application PostgreSQL database.
- TEST_DATABASE_URL: a separate database dedicated to tests.
- JWT_SECRET_KEY: stable random signing secret of at least 32 characters.
- NKCHAIN_API_URL: optional CLI API base URL; defaults to http://127.0.0.1:8000.
- NKCHAIN_TIMEOUT: optional HTTP timeout; defaults to 10 seconds.
- DB_POOL_SIZE, DB_MAX_OVERFLOW, DB_POOL_TIMEOUT and DB_POOL_RECYCLE_SECONDS: validated SQLAlchemy application-pool controls; defaults are 10, 10, 10 seconds and 1800 seconds respectively.
- DB_STATEMENT_TIMEOUT_MS and DB_LOCK_TIMEOUT_MS: PostgreSQL statement and lock-wait ceilings; defaults are 8000 ms and 3000 ms. Both are below the default 10-second CLI HTTP timeout. PostgreSQL timeout errors abort the transaction; the request dependency rolls it back. No automatic database retry is performed.

Generate a secret with:

    python -c "import secrets; print(secrets.token_urlsafe(48))"

Keep .env private. Keep the JWT secret stable across restarts; rotating it invalidates active sessions. Pool settings apply independently to each API worker process. Budget connections using `worker_count × (DB_POOL_SIZE + DB_MAX_OVERFLOW)`, plus migrations, tests and other database clients. Set `DB_POOL_RECYCLE_SECONDS=-1` to disable age-based recycling.

## Database setup and startup

NKChain uses Alembic for schema management. Application startup does not use create_all() to mutate a live database.

For a new, empty database, configure DATABASE_URL and run these steps in order:

    alembic upgrade head
    python -m scripts.provision_admin
    uvicorn app.main:app --reload

The trusted operator provisions the initial verified administrator after migrations and before public customer registration is enabled. Both public registration endpoints reject customer creation until that administrator exists. If the requested username already belongs to an account, the provisioning script explains that it will replace credentials and grant ADMIN privileges, then requires the operator to type 'yes' before proceeding. The FastAPI lifespan initializes the reserved EXTERNAL_FUNDING system account after the schema exists.

API reference: http://127.0.0.1:8000/docs
Health endpoint: http://127.0.0.1:8000/health

For an existing database, read docs/database-migration-runbook.md, take a recoverable backup and rehearse against a restored copy. The migration chain is not a guarantee that every historical schema can be converted automatically.

## Interactive terminal client

NKChain exposes one guided Rich dashboard. Start it with:

    python -m client.main
    nkchain

New visitors can choose **Create account**, which opens a submenu containing only **Create a normal user account** and **Back to welcome menu**, or sign in directly. Customer registration is unavailable until a trusted server operator has provisioned the initial verified administrator with `python -m scripts.provision_admin` after database configuration and migrations. The backend enforces this bootstrap gate on both public registration endpoints, so bypassing the CLI does not bypass the setup order. Once enabled, public self-registration always creates an unverified customer; it never grants an administrator role. The welcome menu also provides an **Account recovery** submenu for submitting a password-recovery request and checking its status; both actions remain available without an active session. Unverified customers receive a restricted pending-verification menu. Verified customers and administrators see permission-filtered dashboards with different operational access. The dashboard uses the shared HTTPX adapter, while FastAPI remains authoritative for identity, authorization, ownership and financial rules.

The client does not expose direct command groups or a headless environment-token mode. Interactive bearer tokens are stored through the operating-system credential manager using keyring. Logout revokes the token on the server and clears the local credential. If an authenticated request returns HTTP 401, the CLI clears the expired/invalid session and returns to the welcome menu for sign-in. A network or service failure does not prove the token is invalid, so the CLI preserves the saved credential and reports the connection problem. API and OS credential-manager failures are translated into readable terminal messages; an unavailable credential store is not silently treated as an absent session or recovery receipt.

## Tests

Tests use TEST_DATABASE_URL, which must point to a dedicated nkchain_test database and must not be the application database.

    python -m pytest -v

The suite covers backend behavior, security and permissions, ledger and transfer rules, interactive CLI behavior and HTTP client contracts. The legacy migration verification script is separate and requires a dedicated empty database whose name ends with nkchain_legacy_test.

## Documentation map

- docs/NKCHAIN_MANUAL.md — setup, architecture, workflows, API behavior, security, accounting and operations.
- docs/demo-runbook.md — UI-first end-to-end demonstration, including administrator system funding, concurrency tests and PostgreSQL verification.
- docs/interview-walkthrough.md — architecture, financial invariants, security, PostgreSQL decisions, concurrency controls, trade-offs and a timed engineering presentation.
- docs/README.md — documentation index.
- docs/database-migration-runbook.md — backup, rehearsal, upgrade, validation and recovery.
- docs/security-hardening.md — request-boundary controls, rate limits, CLI output safety, monitoring and deployment hardening.
- docs/database-setup.txt — PostgreSQL configuration reminder.
- NKChain Directory and File Reference.txt — file responsibilities and rationale.
- NKChain_Directory_Structure.txt — current tracked layout.
- Invariants.txt — financial and security rules.
- File and Folder structure/ — textual companion notes for architecture diagrams.
- docs/architecture.md — current editable Mermaid system and interactive-flow diagrams.

The editable diagrams in docs/architecture.md describe the current interactive-only architecture. Existing JPEGs in Diagram images/ are retained as historical visual references.


## Password recovery and authentication protection

New registrations must create and confirm a private recovery phrase of at least 10 characters. Existing users can enroll or replace one from Profile and security after confirming their current password; this increments token_version and signs out their existing sessions. NKChain stores only a slow password hash of that phrase. Prefer a long, unique multi-word phrase and never share it with an administrator or include it in support messages.

A recovery request is accepted only after the backend verifies the phrase. The requester receives a private random receipt; the administrator sees only the username, request ID, creation/expiry times and pending status. A verified administrator can approve or reject the request but cannot view the recovery phrase, receipt, password or reset token.

Pending requests expire 24 hours after submission. Once approved, the approval expires 15 minutes after the administrator's decision. After approval, the requester polls using the private receipt in the JSON body of a POST status request (never in the URL query string); each poll rotates the outstanding random reset token, and only the latest token hash is valid. A reset token expires five minutes after delivery and can be consumed once. The CLI stores the receipt in the OS credential manager where available, so polling can resume after restarting the client. Changing a password or recovery phrase cancels every other open recovery request and invalidates outstanding reset tokens. The password change consumes its own token atomically and increments the user's token version, invalidating existing sessions.

Recovery throttles:
- One request per user every 30 minutes.
- At most three requests per user in a rolling 24-hour period.
- Login, recovery-phrase verification and recovery-phrase changes use escalating username-and-source-IP delays; no account-wide login lockout is imposed.
- Registration, recovery submissions, recovery-phrase enrollment and password-reset attempts are limited to five per client IP per fixed 15-minute window. Login and recovery-status polling are limited to 10 per client IP per fixed 15-minute window. IP keys are stored as hashes in PostgreSQL.

A login lockout prevents authentication; it does not freeze the customer's ledger account. A locked customer can still receive eligible transfers. Existing authenticated sessions are not blocked merely because the user has a login lockout; a completed password reset invalidates all old sessions.

Administrators no longer have a password-provisioning API or CLI action. The initial verified administrator is provisioned out-of-band by a trusted deployment operator using `python -m scripts.provision_admin`; the script prompts for the username and password and writes the privileged user directly through a trusted database session. Existing usernames require explicit interactive confirmation before their password, role or verification state can be changed. Both this action and `python -m scripts.set_user_password` clear all throttle buckets for the affected username, reset legacy lockout counters, invalidate prior sessions and write an audit event. Because these are out-of-band operator actions, audit rows use `actor_user_id = NULL` and `actor_source = TRUSTED_LOCAL_OPERATOR` rather than falsely attributing the change to the affected user. The local deployment-operator scripts remain out-of-band break-glass tools and must be restricted to trusted server operators. The reset phrase and one-time reset token are never displayed in the administrator workflow.

Apply the new migrations with alembic upgrade head. The recovery request receipt is shown only to the requester and should be kept private. If the token response is lost, poll again with the same private receipt to rotate and retrieve a fresh token. If the receipt itself is lost, a new request must be submitted after the cooldown.
