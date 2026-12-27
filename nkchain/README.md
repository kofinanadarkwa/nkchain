# NKChain

NKChain is a multi-asset cryptocurrency ledger and settlement backend with a hybrid terminal client. The backend is authoritative for identity, authorization, account ownership, asset rules, transaction execution and ledger balances.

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

The terminal never imports backend services or connects directly to PostgreSQL. Hiding an operation from the menu is only a usability measure; every permission is checked again by the API.

## Financial integrity retained

- Double-entry ledger is the source of truth for balances.
- Account balances are derived from debit and credit entries.
- PostgreSQL row locks protect spend checks from concurrent overspending.
- Transfer references and request fingerprints make exact retries safe.
- Each asset balances independently within a transaction.
- Posted ledger entries are append-only; corrections use linked compensating reversals.
- Database commits remain at the API boundary so transaction records and ledger entries commit atomically.

## Requirements

- Python 3.14+
- PostgreSQL
- Packages in `requirements.txt`

## Upgrade an existing database

This branch extends the previous security and ledger-hardening release. It does not replace the existing PostgreSQL database.

1. Back up the existing NKChain database.
2. Keep `DATABASE_URL` pointed at that same database.
3. Set a stable random `JWT_SECRET_KEY` of at least 32 characters.
4. Set `TEST_DATABASE_URL` to a separate database named `nkchain_test`. Tests must never use the production/application database.
5. Install dependencies and apply the additive migrations:

```bash
python -m pip install -r requirements.txt
python -m pip install -e .
alembic upgrade head
```

The migrations preserve existing users, accounts, assets, transactions and ledger entries. They add only the missing authentication, reversal, audit and token-revocation schema. Application startup does not run `create_all()` or silently alter the schema.

Existing users created before password authentication have no password hash. Provision credentials and the first verified administrator using the local scripts:

```bash
python -m scripts.provision_admin
python -m scripts.set_user_password
```

The admin provisioning script grants the initial administrator role locally; there is no public endpoint that allows an unauthenticated caller to elevate themselves. Existing users remain unverified until an administrator explicitly verifies them.

## Environment

Copy `.env.example` to `.env`. Keep secrets out of source control. Generate a signing secret with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Set `JWT_SECRET_KEY` to the generated value. Keep it stable because changing it invalidates active sessions. Configure `NKCHAIN_API_URL` only if the API is not running at `http://127.0.0.1:8000`.

## Start the backend

From the `nkchain/` project directory:

```bash
uvicorn app.main:app --reload
```

API documentation: `http://127.0.0.1:8000/docs`

## Hybrid terminal

Install the project dependencies and the editable package (which registers the nkchain console command), then run:

```bash
python -m client.main
```

Running without arguments opens the interactive dashboard. New visitors see registration, sign-in and help. Signed-in users see only modules permitted by the backend. Unverified users see their verification state and profile/session actions until an administrator approves them.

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

# Machine-readable output for automation
nkchain --output json system version
nkchain --output json accounts list
```

Transfer references should be retained. If a network timeout makes the outcome uncertain, query the original reference or retry the exact same request with that same reference. Do not generate a new reference for a retry.

The CLI stores bearer tokens in the operating-system credential manager through `keyring`. Headless automation may inject `NKCHAIN_ACCESS_TOKEN` through its environment. Logout revokes the current token server-side and clears the local session.

## Tests

Use the dedicated test database configured by `TEST_DATABASE_URL`:

```bash
python -m pytest -v
```

The test fixtures recreate test tables. Never point `TEST_DATABASE_URL` at the live NKChain database.
