# NKChain

NKChain is a Python-based cryptocurrency settlement engine built around a double-entry ledger. It provides an API for managing users, wallets, and transfers, with a focus on financial integrity, transaction consistency, and reliable payment processing.

## Current Status

**Part 1: Double-Entry Core and Settlement Engine**

The internal ledger and settlement core has been implemented.

### Core Features

- **Double-Entry Accounting:** Transfers generate corresponding debit and credit entries.
- **Ledger as the Source of Truth:** Wallet balances are calculated from ledger entries rather than treated as the authoritative financial record.
- **Balance Validation:** Transfers are checked against available balances to prevent overspending.
- **Concurrency Protection:** PostgreSQL row-level locking helps prevent conflicting transfers from spending the same funds concurrently.
- **Idempotency:** Caller-supplied references and request fingerprints make exact retries safe and reject key reuse with changed payloads.
- **Authentication and Authorization:** Bearer tokens identify callers; account ownership is checked server-side.
- **Asset Registry:** Only verified administrators can register, activate, or deactivate assets.
- **Append-only Ledger:** PostgreSQL prevents updates and deletes to posted ledger entries.
- **Transaction Lifecycle:** Transactions use `PENDING`, `COMPLETED`, and `FAILED`; reversals are separate linked compensating transactions rather than edits to posted entries.
- **Automated Testing:** Pytest tests cover ledger balance equality, rollback behaviour, insufficient funds, idempotency, and API integration.

## Architecture

NKChain separates API handling, financial business logic, and persistent data storage.

- **API Layer:** FastAPI endpoints handle requests involving users, wallets, and transfers.
- **Ledger Service:** Contains the core transfer-processing and accounting logic.
- **Database Layer:** PostgreSQL stores application records and ledger entries.
- **Ledger-Based Balance Calculation:** Account balances are derived from recorded ledger activity.


## Requirements

- Python 3.14
- FastAPI
- SQLAlchemy
- PostgreSQL
- Pytest
- PgAdmin4
- Uvicorn

## Backend Setup

Clone the repository:

```bash
git clone https://github.com/kofinanadarkwa/nkchain.git
cd nkchain
```

Create and activate a virtual environment.

**Windows (PowerShell):**

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
```

**macOS / Linux:**

```bash
python3 -m venv .venv
source .venv/bin/activate
```

Install dependencies:

```bash
pip install -r requirements.txt
```

Configure the environment:

```powershell
# Windows
copy .env.example .env
```

```bash
# macOS / Linux
cp .env.example .env
```

### Database migrations and authentication

Set `DATABASE_URL` and a unique `JWT_SECRET_KEY` of at least 32 characters in `.env`. Never commit `.env` or share its values.

Run migrations from the `nkchain/` project directory:

```bash
alembic upgrade head
```

The migration is additive and preserves existing users, accounts, assets, transactions, and ledger entries. Existing users receive no password automatically because the previous schema did not collect credentials.

Provision the first verified administrator locally:

```bash
python -m scripts.provision_admin
```

The command prompts for a username and password. Administrator elevation is deliberately not exposed as a public HTTP operation. For an existing non-admin customer, use `python -m scripts.set_user_password` to provision a password without changing their role or verification state.

Users register through `POST /users/` and obtain a bearer token through `POST /auth/token`. Authenticated requests must send `Authorization: Bearer <access_token>`.

Asset listing is public. Registering, activating, and deactivating assets requires a verified `ADMIN` account. Customer account and transfer endpoints require authentication and enforce account ownership on the server.

Start the server only after migrations succeed:

```bash
uvicorn app.main:app --reload
```



Verify that the uvicorn server works:
```bash
Open your browser:
- API: http://127.0.0.1:8000
- Interactive API documentation: http://127.0.0.1:8000/docs
- Health check: http://127.0.0.1:8000/health
```

To stop the uvicorn server:
```bash
Ctrl + C
```

Update `.env` with your PostgreSQL connection details.

## Client Setup

Open a separate terminal in the `nkchain/` project directory and activate the same virtual environment as the backend.

```powershell
python -m client.main
```

The terminal client asks the user to register or log in before showing account operations. It uses the authenticated profile to hide administrator operations from ordinary customers. The backend independently enforces all permissions, so changing the terminal UI cannot grant additional access.

For asset administration, sign in with a verified administrator account. Transfer references are generated before submission when left blank; keep the reference if the same transfer must be retried.

Complete any required database initialization or migrations before running the application.

## Running Tests

Create a separate PostgreSQL database named `nkchain_test` and set `TEST_DATABASE_URL` in `.env`. The test connection guard rejects a test URL that points to the configured application database because the fixtures drop and recreate test tables.

```bash
python -m pytest -v
```

## Project Goal

NKChain is a learning and portfolio project exploring the engineering principles behind cryptocurrency settlement systems, including double-entry accounting, transaction consistency, concurrency control, and idempotent processing.
