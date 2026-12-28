# NKChain

NKChain is a multi-asset cryptocurrency ledger and settlement platform with a hybrid terminal client. The FastAPI backend is authoritative for identity, authorization, account ownership, asset rules, transaction execution and ledger balances.

## Architecture

```text
Interactive Rich dashboard ─┐
                             ├── Shared HTTPX adapter ── FastAPI
Typer direct commands ───────┘                            │
                                                          ├── Authentication / permissions
                                                          ├── Accounts and asset registry
                                                          ├── Transfer / ledger services
                                                          ├── Administrative audit trail
                                                          └── PostgreSQL
```

The terminal never imports backend services or connects directly to PostgreSQL. Hiding an operation from the menu improves usability only; the API independently enforces every permission.

## Financial integrity

- The double-entry ledger is the source of truth for balances.
- Account balances are derived from debit and credit entries, independently per asset.
- PostgreSQL row locks protect spend checks from concurrent overspending.
- Transfer references and request fingerprints make exact retries safe.
- Posted ledger entries are append-only; corrections use linked compensating reversals.
- Database commits remain at the API boundary so transaction records and ledger entries commit atomically.

## Requirements

- Python 3.14+
- PostgreSQL
- Dependencies listed in `requirements.txt`

## Project setup

Run all commands from the repository root.

```powershell
# Create and activate a virtual environment
python -m venv .venv
.venv\Scripts\Activate.ps1

# Install dependencies and the editable CLI package
python -m pip install -r requirements.txt
python -m pip install -e .

# Create local environment configuration
Copy-Item .env.example .env
```

Configure `.env` with your PostgreSQL connection details, a stable `JWT_SECRET_KEY` of at least 32 characters, and a separate `TEST_DATABASE_URL` pointing to a dedicated test database. Never commit `.env` or share its secrets.

Generate a signing secret with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Keep the signing secret stable because changing it invalidates active sessions.

## Database initialization

NKChain uses Alembic for explicit schema management. Application startup does not run `create_all()` or silently alter the database.

For a **new, empty database**, first ensure `DATABASE_URL` points to that database, then run:

```bash
alembic upgrade head
```

The application lifespan initializes the `EXTERNAL_FUNDING` system account after the schema exists. Start the backend only after migrations have completed:

```bash
uvicorn app.main:app --reload
```

API documentation: `http://127.0.0.1:8000/docs`

Health check: `http://127.0.0.1:8000/health`

> The initial schema migration is designed to create the current schema on a fresh database. Do not assume it converts every historical wallet-based database layout. Back up and review legacy schemas separately before applying migrations to them.

## Hybrid terminal

The editable installation registers the `nkchain` console command. Running without arguments opens the interactive dashboard:

```bash
python -m client.main
```

New visitors see registration, sign-in and help. Signed-in users see modules permitted by the backend. Unverified users see their verification state and profile/session actions until an administrator approves them.

The same workflows are available as direct commands for scripting:

```bash
nkchain auth register
nkchain auth login
nkchain auth status
nkchain auth logout

nkchain accounts create
nkchain accounts list
nkchain accounts get ACCOUNT_ID

nkchain balances get ACCOUNT_ID

nkchain transfers create --sender SENDER_ID --receiver RECEIVER_ID \
  --asset USDT --amount 25.00 --reference stable-payment-reference
nkchain transfers get stable-payment-reference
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

# Machine-readable output
nkchain --output json system version
nkchain --output json accounts list
```

Retain transfer references. If a network timeout makes an outcome uncertain, query the original reference or retry the exact same request with that reference. Do not generate a new reference for a retry.

The CLI stores bearer tokens in the operating-system credential manager through `keyring`. Headless automation may inject `NKCHAIN_ACCESS_TOKEN` through its environment. Logout revokes the current token server-side and clears the local session.

## Tests

Tests use the dedicated database configured by `TEST_DATABASE_URL`. It must never point to the application database.

```bash
python -m pytest -v
```
