# NKChain

NKChain is a multi-asset cryptocurrency ledger and settlement backend with a hybrid terminal client. It demonstrates financial-system engineering concerns: double-entry accounting, atomic posting, idempotent request handling, concurrency control, authorization, auditability, schema evolution and operational safety.

The FastAPI backend is authoritative for identity, authorization, account ownership, asset rules, transaction execution and balances. The CLI is an API consumer, not a trusted security boundary.

## Current capabilities

- Password hashing, JWT sessions, server-side token revocation and per-user token-version invalidation.
- Customer and system accounts with database-enforced ownership rules.
- A database-backed Asset Registry with symbol normalization, precision and activation state.
- Double-entry ledger postings and ledger-derived per-asset balances.
- Transfer idempotency bound to a normalized request fingerprint.
- PostgreSQL advisory locks for same-reference retries and ordered row locks for spend checks.
- Append-only ledger protection and linked compensating reversals.
- Administrator verification, asset management, password provisioning and audit logs.
- Rich interactive dashboard and Typer direct commands sharing one HTTPX adapter.
- Alembic migrations, isolated PostgreSQL tests and legacy-schema migration verification.

## Architecture

    Rich interactive dashboard ─┐
                                ├── HTTPX adapter ── FastAPI API ── Services ── PostgreSQL
    Typer direct commands ──────┘                     │
                                                      ├── Authentication / authorization
                                                      ├── Accounts / assets / users / admin
                                                      └── Transfer / ledger / reversal

The client never imports backend services or connects directly to PostgreSQL. API routers own HTTP concerns and commit/rollback boundaries. Services own reusable business rules and flush changes without committing. This keeps a transaction header, its postings and any associated audit event atomic.

## Financial and security invariants

- Balance = SUM(debits) - SUM(credits), independently per account and asset.
- Debit increases an account balance; credit decreases it.
- Every completed transaction balances debits and credits separately for each asset.
- Each ledger entry has exactly one positive side: debit or credit.
- Posted ledger entries are append-only; corrections use compensating postings.
- New postings require an active registered asset and respect configured precision.
- Customer transfers only involve USER accounts.
- Account rows are locked in ascending ID order before spend checks.
- A transfer reference is bound to a normalized request fingerprint.
- The API independently enforces identity, verification, role and ownership.
- Password provisioning increments token_version, invalidating older JWTs.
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
- NKCHAIN_ACCESS_TOKEN: optional headless CLI bearer token.

Generate a secret with:

    python -c "import secrets; print(secrets.token_urlsafe(48))"

Keep .env private. Keep the JWT secret stable across restarts; rotating it invalidates active sessions.

## Database setup and startup

NKChain uses Alembic for schema management. Application startup does not use create_all() to mutate a live database.

For a new, empty database, configure DATABASE_URL and run:

    alembic upgrade head
    uvicorn app.main:app --reload

The FastAPI lifespan initializes the reserved EXTERNAL_FUNDING system account after the schema exists.

API reference: http://127.0.0.1:8000/docs
Health endpoint: http://127.0.0.1:8000/health

For an existing database, read docs/database-migration-runbook.md, take a recoverable backup and rehearse against a restored copy. The migration chain is not a guarantee that every historical schema can be converted automatically.

## Hybrid terminal client

Running without a command opens the interactive dashboard:

    python -m client.main
    nkchain

New visitors can register, sign in or view information. Unverified users receive a restricted account-status experience. Verified customers see customer operations; verified administrators receive additional administrative modules. The backend remains authoritative even when a CLI command is hidden.

Direct commands support automation:

    nkchain auth register
    nkchain auth login
    nkchain auth status
    nkchain auth logout

    nkchain accounts create
    nkchain accounts list
    nkchain accounts get ACCOUNT_ID
    nkchain balances get ACCOUNT_ID

    nkchain transfers create --sender SENDER_ID --receiver RECEIVER_ID --asset USDT --amount 25.00 --reference stable-payment-reference
    nkchain transfers get stable-payment-reference
    nkchain transfers inspect stable-payment-reference
    nkchain transfers list

    nkchain assets list
    nkchain assets get USDT

    nkchain admin assets register SYMBOL NAME --decimals 8
    nkchain admin assets activate SYMBOL
    nkchain admin assets deactivate SYMBOL
    nkchain admin users list
    nkchain admin users verify USER_ID --verified
    nkchain admin users set-password USER_ID
    nkchain admin audit-logs
    nkchain admin reverse-transaction TRANSACTION_ID --reference reversal-reference

    nkchain system health
    nkchain system version
    nkchain --output json system version

Retain transfer references. If a request times out and its outcome is uncertain, query or retry using the same reference and same payload. Do not generate a new reference for a retry.

Interactive sessions store bearer tokens through the operating-system credential manager using keyring. Headless automation may inject NKCHAIN_ACCESS_TOKEN. Logout revokes the token on the server and clears local credentials.

## Tests

Tests use TEST_DATABASE_URL, which must point to a dedicated nkchain_test database and must not be the application database.

    python -m pytest -v

The suite covers backend behavior, security and permissions, ledger and transfer rules, CLI behavior and HTTP client contracts. The legacy migration verification script is separate and requires a dedicated empty database whose name ends with nkchain_legacy_test.

## Documentation map

- docs/NKCHAIN_MANUAL.md — setup, architecture, workflows, API behavior, security, accounting and operations.
- docs/README.md — documentation index.
- docs/database-migration-runbook.md — backup, rehearsal, upgrade, validation and recovery.
- docs/database-setup.txt — PostgreSQL configuration reminder.
- NKChain Directory and File Reference.txt — file responsibilities and rationale.
- NKChain_Directory_Structure.txt — current tracked layout.
- Invariants.txt — financial and security rules.
- File and Folder structure/ — textual companion notes for architecture diagrams.

The images in Diagram images/ are intentionally unchanged in this update. Their diagrams can be refreshed separately.
