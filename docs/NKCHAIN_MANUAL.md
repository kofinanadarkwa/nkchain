# NKChain Manual

Purpose: explain how to understand, configure, operate, test and safely evolve NKChain. This manual describes the repository as it exists now. Read [Invariants.txt](../Invariants.txt) alongside it for the financial, security, concurrency and transaction-boundary properties every change must preserve. It does not claim that NKChain broadcasts transactions to a public blockchain or has been deployed as a production payment network.

## 1. System overview

NKChain is a multi-asset ledger and settlement backend with a terminal client. Its core engineering problem is not merely accepting API requests: it is preserving financial correctness when requests are retried, concurrent operations overlap, credentials change and database schemas evolve.

The two runtime surfaces are:

1. A FastAPI backend that owns identity, authorization, account ownership, asset validation, ledger operations and persistence.
2. A Rich interactive terminal client that provides guided customer and administrator workflows.

The client communicates with the backend over HTTP through one HTTPX adapter. It does not import service modules and does not connect directly to PostgreSQL.

## 2. Repository map

- app/api/: HTTP routes, authentication dependencies, ownership checks, response mapping and request-level transaction boundaries.
- app/core/security.py: password hashing, JWT creation/validation, current-user resolution, token revocation and verified-role dependencies.
- app/database/: application connection/session configuration, isolated test connection and system-account initialization.
- app/models/: SQLAlchemy entities and database-level constraints.
- app/schemas/: Pydantic request and response contracts.
- app/services/: reusable user, account, asset, transfer and ledger rules.
- client/: CLI entry point, shared HTTPX adapter, environment configuration and local session storage.
- migrations/: Alembic environment and ordered schema revisions.
- scripts/: trusted local operator utilities and populated-legacy migration verification.
- tests/: backend, API, CLI, security and client-contract tests.
- docs/: this manual and database operations documentation.
- challenges I faced and how I solved them/: historical engineering challenge and resolution notes. Treat them as project history and verify current source before relying on an old workaround.
- File and Folder structure/: text notes accompanying architecture diagrams.
- Diagram images/: architecture images; image refresh is maintained separately.
- screenshots/: captured application/CLI examples.

See the repository-level directory tree and directory/file reference for exhaustive tracked paths.

## 3. Architectural boundaries

### Client

The interactive dashboard calls NKChainClient in client/api_client.py. The adapter centralizes URL construction, bearer-token propagation, timeouts, JSON handling and translation of transport/API failures into APIError. This keeps presentation and HTTP communication in the client while backend behavior remains centralized.

The CLI may fetch permissions and hide unavailable operations. This is a usability feature only. A caller can bypass the CLI and invoke HTTP endpoints directly, so every protected API route enforces authorization independently.

### API

Routers handle HTTP-specific work: parsing validated schemas, resolving the authenticated principal, checking ownership, mapping domain/database failures to HTTP responses and deciding when to commit or roll back.

The API is the transaction boundary. A transfer header and its ledger rows must either all commit or all roll back. A reversal and its audit event are also committed together.

### Schemas

Pydantic schemas define the external contract. They reject malformed values before business operations begin and prevent ORM internals—especially credential hashes—from becoming accidental API output.

### Services

Services contain reusable business rules independently of HTTP. They accept a database session and generally flush changes without committing. This allows an API operation to combine multiple service actions in one atomic transaction and lets tests exercise rules without reproducing HTTP behavior.

### Models and database

SQLAlchemy models describe persisted entities. PostgreSQL constraints provide a final layer of protection when application code is bypassed or concurrent requests race. Alembic owns schema evolution; application startup must not silently create or rewrite a live schema.

## 4. Identity, sessions and permissions

### First-time administrator bootstrap

A fresh deployment starts with an empty human-user table. After PostgreSQL is prepared and `alembic upgrade head` succeeds, a trusted deployment operator runs `python -m scripts.provision_admin` against the intended `DATABASE_URL`. This creates the first human identity as a verified ADMIN. Start the API only after provisioning; its lifespan then initializes the separate `EXTERNAL_FUNDING` SYSTEM ledger account. Customer self-registration remains disabled until a verified administrator exists. Both public registration routes (`POST /auth/register` and the legacy `POST /users/`) enforce this requirement in the backend and return HTTP 403 until a verified ADMIN exists; direct HTTP requests cannot bypass the gate, and the CLI is not the enforcement boundary. Once bootstrapped, registration creates an unverified customer identity and requires a confirmed recovery phrase of at least 10 characters. Public registration never grants administrator privileges. A verified administrator can list users, change verification state, and approve or reject phrase-verified password-recovery requests, but cannot provision customer passwords through the application. The operator utility remains a break-glass tool and must not be exposed through the public CLI or API.

Passwords and recovery phrases are stored only as pwdlib password hashes; plaintext credentials are not persisted. Authentication returns a short-lived signed bearer token. The token includes a subject, role snapshot, unique token identifier (jti), issue/expiry times and the user's token version. Authentication failures are throttled by a keyed combination of action, normalized username and source IP. Consecutive failures introduce increasing delays (0, 2, 5, 15, 30, 60, 120 and then 300 seconds). A successful check clears only that username/IP/action bucket; an attacker cannot globally lock a victim or administrator by guessing their password from another address. Login failures, recovery-phrase failures and current-password checks for recovery-phrase changes use separate buckets. Login responses use the same generic invalid-credentials message for unknown usernames and wrong passwords; recovery submission uses the same generic response for unknown users and incorrect phrases. Unknown-user checks perform a dummy password-hash verification to reduce timing-based enumeration.

For each authenticated request:
1. The token signature and expiry are checked.
2. The token jti is checked against server-side revoked tokens.
3. The subject is resolved to the current user row.
4. Token version is compared with the database value.
5. Routes that expose customer or administrator operations require a verified user; administrator routes additionally require role ADMIN. Profile and permission endpoints remain available to unverified users.

A role claim embedded in a JWT is not sufficient by itself to authorize a request. Current database state controls verification and role checks.

### Token invalidation

A completed password reset increments users.token_version, invalidating tokens issued with the previous version on their next authenticated request and clearing login lockout state. Updating a recovery phrase also increments token_version. Logout inserts the token jti into revoked_tokens, so the session is rejected before natural expiry.

### Permission groups

The permissions endpoint returns the capabilities for the current principal. Unverified accounts receive profile access only. Verified customers receive account, transfer, balance, asset-read and transaction-read capabilities. Verified administrators additionally receive asset mutation, user verification, password-recovery review, system funding, audit-read and reversal capabilities.

Route dependencies are the final authority; a client-side permission list is never an access-control substitute.

## 5. Accounts and assets

NKChain distinguishes USER and SYSTEM accounts. USER accounts have a user_id and no system code. SYSTEM accounts have a reserved code and no customer owner. Database check constraints enforce this shape.

The administrator identity and the system funding account are deliberately separate. The administrator is a human `User` with the ADMIN role; `EXTERNAL_FUNDING` is an NKChain-owned SYSTEM ledger account with `user_id = NULL` and a reserved system code. The administrator is authorized to initiate funding through the API, but does not own the system account, log into it, hold its credentials or directly choose it as a source account. The API accepts a customer USER account as the funding target, and the ledger service resolves `EXTERNAL_FUNDING` internally as the counter-account. The audit record identifies the administrator through `actor_user_id`; the ledger entries identify the financial accounts. This is permission to initiate a controlled operation, not account ownership or unrestricted account access.

Customer account ownership is derived from the authenticated user, not trusted from a client-supplied user_id. The EXTERNAL_FUNDING system account is initialized during application lifespan. Initialization checks for an existing account, rejects a conflicting account type, flushes new state and leaves commit ownership to the caller.

Assets are stored in the Asset Registry. Each record has a normalized unique symbol, name, decimal precision and activation state. Precision is limited to 0–18 decimal places. New customer transfers and funding require an active asset. A compensating reversal is different: it reuses the original transaction's registered asset and entries, so it can still reverse historical activity after that asset has been deactivated. Historical balance reads may still resolve inactive assets so deactivation does not hide financial history.

Amounts use Python Decimal and PostgreSQL NUMERIC(38,18). Binary floating-point should not be used for financial amounts.

## 6. Ledger accounting model

A LedgerTransaction groups one financial event under a unique reference. Its LedgerEntry rows record the account, asset, debit and credit for each posting.

NKChain's convention:

    Balance(account, asset) = SUM(debits) - SUM(credits)
    Debit increases the account balance.
    Credit decreases the account balance.

A transfer of 25 units produces two postings for the same asset:

    Sender:   debit 0,  credit 25  -> balance decreases by 25
    Receiver: debit 25, credit 0   -> balance increases by 25

Total debit equals total credit. Balances and transaction equality are evaluated per asset; unlike assets must never be netted together.

Database constraints ensure each entry has non-negative values and exactly one positive side. The ledger service validates transaction-level balance before the API commit boundary, and PostgreSQL independently enforces it with deferred constraint triggers at transaction commit. Each asset represented in a transaction must balance separately; a completed transaction cannot commit without entries. PostgreSQL also rejects updates or deletes of ledger entries, updates or deletes of transaction headers, and TRUNCATE on either ledger table. Request fingerprints are inserted with the transaction header rather than written in a later update. These controls apply even when a caller bypasses the API and service layer, subject to normal PostgreSQL ownership and superuser privileges.

### Administrator system funding

A verified administrator can inspect eligible USER accounts through `GET /admin/accounts` and initiate customer-account funding through the interactive **System funding** menu. The UI displays account IDs with usernames, then submits a request to `POST /admin/funding`; the API independently requires a verified administrator and accepts only USER accounts. The service routes the operation through the existing `fund_account()` ledger mechanism: the customer receives a debit and the reserved `EXTERNAL_FUNDING` system account receives the matching credit. Both postings balance per asset and commit atomically with an `ACCOUNT_FUNDED` audit event identifying the administrator, customer account, amount, asset, reference and transaction ID.

Funding references are fingerprint-bound to the account, asset and amount and protected by a transaction-scoped PostgreSQL advisory lock. An identical retry returns the original transaction; reusing the reference with a changed payload returns HTTP 409. The interactive CLI saves the exact funding payload and reference in the OS credential manager before sending it. If the response is lost, the System funding menu offers only a retry of that same payload until the outcome is confirmed; it does not generate a replacement reference. New funding requires an active registered asset and valid configured precision. This is an internal ledger funding mechanism, not an external bank, blockchain or custody-provider integration.

## 7. Transfer execution, retries and concurrency

A public transfer request includes sender account, receiver account, asset, amount and a caller-retained reference. New transfer, funding and reversal references must be 1–100 URL-safe ASCII characters: start with a letter or digit and continue with letters, digits, periods, underscores, colons or hyphens. The schemas and financial services enforce the same rule, so bypassing the CLI does not bypass it. The transaction lookup route accepts historical references containing slashes, and the CLI percent-encodes lookup references when constructing the URL.

The transfer service normalizes the business payload and computes a SHA-256 request fingerprint. A PostgreSQL transaction-scoped advisory lock serializes requests sharing the same reference before the existing transaction is checked. This prevents concurrent retries from both observing that no transaction exists.

- First request: validate and post the transfer; persist its fingerprint.
- Retry with the same reference and equivalent normalized payload: return the existing transaction.
- Reuse with a different payload: reject it as an idempotency conflict.
- Lost response/timeout: the interactive CLI has already saved the exact request and reference in the OS credential manager before submission. It marks the result as unresolved and offers a retry of that same payload or a lookup by the original reference. It blocks starting another transfer of that type until the pending operation is resolved. This survives CLI restarts and prevents the UI from silently generating a new reference.

The unique reference constraint remains a final safeguard.

The ledger service locks sender and receiver rows in ascending account-ID order before reading the sender's balance. A consistent lock order reduces deadlock risk when overlapping transfers touch the same accounts. The balance check occurs after acquiring locks so a concurrent committed transfer is reflected.

The service flushes the transaction and entries but does not commit. The API commits the complete operation or rolls it back. This prevents a transaction header without postings or postings without a header.

## 8. Transaction reversalss

A reversal is a new compensating transaction. It does not edit or delete the original entries.

The ledger service validates the reversal reference, locks the original transaction, checks for an existing reversal, requires a completed original transaction, locks affected accounts in deterministic order, checks customer balances and creates new entries by swapping each original debit and credit. It then validates double-entry equality.

A unique constraint on reversal_of_id permits at most one reversal per original transaction. An exact retry with the same reversal reference returns the existing reversal; a different reference is rejected. The API records TRANSACTION_REVERSED in the audit log in the same commit as the reversal postings.

## 9. Administrative audit trail

Administrative actions are recorded in audit_logs, separate from financial ledger entries. Audit rows identify the actor (a human user or a trusted local operator source), action, target and structured details. Out-of-band operator actions that occur before an administrator exists use `actor_user_id = NULL` and `actor_source = TRUSTED_LOCAL_OPERATOR`; they are not attributed to the affected account. This separation matters: an audit event explains who or what execution context changed platform state, while ledger entries explain financial movement.

Audited workflows include asset registration/activation/deactivation, user verification changes, recovery-phrase changes, password-recovery decisions, completed password resets, login lockouts and transaction reversals. Audit-log retrieval is restricted to verified administrators and uses a bounded result limit.

## 10. HTTP API overview

The OpenAPI document is available at /docs when the backend is running.

| Route | Purpose | Access |
|---|---|---|
| GET /health | Liveness response | Public |
| POST /auth/register, POST /users/ | Register a customer with password and confirmed recovery phrase | Public after a verified ADMIN exists; otherwise HTTP 403; rate-limited when enabled |
| POST /auth/login (also POST /auth/token) | Authenticate and issue a bearer token | Public, rate-limited |
| GET /auth/me, GET /auth/permissions | Current identity and permissions | Authenticated |
| POST /auth/logout | Revoke current bearer token | Authenticated |
| POST /auth/recovery-requests | Submit a phrase-verified password-recovery request | Public, rate-limited |
| POST /auth/recovery-requests/{request_id}/status | Check recovery status and retrieve the latest reset token using the receipt in the JSON request body | Private receipt, rate-limited |
| PUT /auth/recovery-phrase | Enroll or replace recovery phrase after current-password confirmation | Authenticated user, rate-limited |
| POST /auth/password-reset | Consume the latest five-minute, single-use reset token | Public, rate-limited |
| GET /users/ | List users | Verified admin |
| PATCH /users/{user_id}/verification | Change user verification status state | Verified admin |
| GET /admin/password-reset-requests | List pending recovery-request metadata | Verified admin |
| POST /admin/password-reset-requests/{request_id}/decision | Approve or reject a recovery request using the approved flag | Verified admin |
| GET/POST /accounts/ | List/create caller's accounts | Verified user |
| GET /accounts/{id} | Read owned account | Verified owner |
| GET /accounts/user/{id} | List caller's accounts by user ID | Verified owner |
| GET /accounts/{id}/balances | Ledger-derived balances | Verified owner |
| GET/POST /assets/, GET /assets/{symbol} | Discover/register assets | Read public; write admin |
| PATCH /assets/{symbol}/status | Change activation | Verified admin |
| PATCH /assets/{symbol}/activate or deactivate | Explicit activation operations | Verified admin |
| GET/POST /transfers/ | List/create transfers | Verified user |
| GET /transfers/{reference} | Participant-visible transaction postings | Verified participant |
| POST /transfers/{id}/reverse | Compensating reversal | Verified admin |
| GET /admin/accounts | List customer USER accounts for funding selection | Verified admin |
| POST /admin/funding | Credit a customer account through EXTERNAL_FUNDING | Verified admin |
| GET /admin/audit-logs | Read audit trail | Verified admin |

Transaction inspection is participant-scoped. Internal system-account identifiers are not exposed in the posting response.

## 11. Interactive terminal client

NKChain exposes one Rich interactive dashboard. Start it from the repository root:

    python -m client.main

After checking API health, the welcome menu presents **Create account**, **Sign in**, **Account recovery**, **About NKChain** and **Exit**. Selecting **Create account** opens a separate submenu with only **Create a normal user account** and **Back to welcome menu**. On a fresh deployment, the backend rejects that registration with HTTP 403 until a trusted operator provisions the initial verified administrator. Once bootstrap is complete, public self-registration creates only an unverified customer; it does not accept a role choice and cannot create an administrator. The **Account recovery** submenu contains **Submit password recovery request**, **Check recovery request status** and **Back to welcome menu**. Both recovery actions remain accessible without an authenticated session. The requester must retain the private recovery receipt to check status later. After sign-in, the dashboard loads the current profile and permissions from the API.

**Unverified customer menu — Account pending verification**

- View my profile
- Refresh verification status
- Browse asset registry
- Sign out

**Verified customer dashboard**

1. Accounts: Create account; View my accounts; View account details.
2. Transfers: Make a transfer; View transaction history; View transaction details and ledger postings.
3. Balances: view ledger-derived balances for a selected customer account.
4. Asset registry: browse registered assets.
P. Profile and security: View profile and permissions; Set or update recovery phrase.
0. Sign out.

**Verified administrator dashboard**

The administrator receives the customer workflows allowed by the permission set, plus these additional modules:

5. Asset administration: Register new asset; Activate asset; Deactivate asset.
6. User administration: View registered users; Change user verification status.
7. System funding: fund a customer account through the EXTERNAL_FUNDING system account.
8. Transaction reversals: post a compensating reversal for a completed transaction.
9. Password recovery requests: review and approve or reject pending requests.
10. Administrative audit log: view recorded administrative events.

When all listed permissions are present, the numbers above are stable. If a permission is absent, that module is omitted and the remaining numeric options are compacted.

Dashboard modules are displayed only when the backend returns the corresponding permission. The CLI's visibility rules are for usability; FastAPI remains the authorization boundary. Administrators cannot view recovery secrets or provision customer passwords.

The dashboard uses one HTTPX adapter. It does not contain business rules, connect to PostgreSQL or grant permissions. Client-side permission filtering improves usability only; FastAPI independently enforces every protected operation.

Bearer tokens for interactive sessions are stored in the operating-system credential manager through keyring. Logout requests server-side token revocation and clears the local credential. If the initial authenticated profile or permissions request returns HTTP 401, the CLI clears the invalid token and returns to the welcome menu so the user can sign in again. If the API cannot be reached or returns a service error, the CLI preserves the saved token and displays a connection error; retry after service is restored. API and OS credential-manager failures are shown as readable terminal messages rather than Python tracebacks. If the credential manager cannot be read, NKChain stops instead of treating an unreadable token or recovery receipt as missing. The client does not support direct command groups, JSON command output or environment-injected headless tokens.

See [architecture.md](architecture.md) for the current system and interactive-flow diagrams. For a repeatable walkthrough of the security and financial controls, follow [demo-runbook.md](demo-runbook.md).

## 12. Database setup and migrations

Configure DATABASE_URL and TEST_DATABASE_URL separately. The application SQLAlchemy engine reads `DB_POOL_SIZE` (default 10), `DB_MAX_OVERFLOW` (10), `DB_POOL_TIMEOUT` (10 seconds), `DB_POOL_RECYCLE_SECONDS` (1800 seconds), `DB_STATEMENT_TIMEOUT_MS` (8000 ms) and `DB_LOCK_TIMEOUT_MS` (3000 ms). Values must be integers; pool size, pool timeout and database timeouts must be positive, overflow must be non-negative, and recycle must be positive or `-1` to disable recycling. Invalid values stop application startup with a setting-specific error. PostgreSQL cancels a statement after the statement timeout and fails lock waits after the lock timeout. These are below the default 10-second CLI HTTP timeout to leave time for API handling; they do not replace the HTTP timeout. A timeout aborts the current PostgreSQL transaction and the request dependency rolls it back. NKChain does not automatically retry database timeouts; an uncertain client outcome must be resolved using the same original idempotency reference. These limits apply per application process, not across the whole deployment. Estimate maximum application connections as `worker_count × (pool_size + max_overflow)` and leave capacity for Alembic, operator scripts, monitoring and other clients. Tune the values to the PostgreSQL connection budget rather than copying defaults blindly. Run Alembic migrations explicitly:

    alembic upgrade head

Current migration chain:
- 20261227_0001_schema_compat_and_integrity: explicitly defines the five foundational tables (users, accounts, assets, ledger_transactions and ledger_entries) using migration-owned DDL; adds missing compatibility fields to supported legacy schemas and installs the append-only ledger trigger. It does not import ORM models or create tables from live application metadata.
- 20261227_0002_admin_audit_and_sessions: adds audit-log and revoked-token structures and indexes.
- 20261227_0003_legacy_admin_role_compat: maps legacy administrator flags to the role model without silently granting verification or credentials.
- 20261228_0004_user_token_version: adds per-user session invalidation state.
- 20270101_0005_password_recovery_and_login_lockout: adds hashed recovery-phrase state, login and phrase-verification lockout fields, and password-recovery request/token storage.
- 20270101_0006_ip_rate_limits: adds persistent PostgreSQL-backed fixed-window IP rate-limit buckets.
- 20270101_0007_auth_attempt_throttling: adds persistent escalating authentication delays scoped by action, normalized username and source IP.
- 20270101_0008_operator_audit_and_throttle_cleanup: adds username-scoped throttle digests for complete operator cleanup and supports audit events attributed to trusted local operators.
- 20270101_0009_ledger_database_guards: protects transaction headers and both ledger tables from destructive mutation, and enforces completed-transaction completeness and per-asset balancing with deferred PostgreSQL constraint triggers.
- 20270101_0010_ledger_status_precision_and_index: rejects entries on PENDING/FAILED transactions, enforces per-asset decimal precision in PostgreSQL, ensures the legacy transaction-status check exists, widens the numeric columns without changing stored values so PostgreSQL can inspect incoming scale before coercion, enforces the original NUMERIC(38,18) range, and indexes ledger_entries.transaction_id.

The initial revision supports a fresh schema and selected existing-schema alignment; it is not a guarantee that every historical database layout can be migrated automatically. Read the database migration runbook before upgrading an existing deployment.

### Legacy migration verification

scripts/test_legacy_migration.py creates a representative legacy schema, seeds user/account/asset/transaction/entry records, runs Alembic and checks that IDs, references and financial values survive. CI also runs scripts/verify_ledger_database_guards.py against both fresh and populated migrated databases to exercise transaction immutability, TRUNCATE rejection and deferred per-asset balancing. The legacy harness requires LEGACY_TEST_DATABASE_URL to point to a dedicated empty database whose name ends in nkchain_legacy_test. Never point it at a valuable database.

## 13. Local development and testing

1. Create and activate a virtual environment.
2. Install requirements.txt and the editable project.
3. Configure private environment values in .env.
4. Create application and test databases separately.
5. Run alembic upgrade head against the intended application database.
6. Start the API with uvicorn app.main:app --reload.
7. Run python -m client.main to open the interactive dashboard.
8. Run python -m pytest -v with TEST_DATABASE_URL set to the dedicated test database.

The test connection module checks the expected test database name and compares it with the application URL. Fixtures create and drop test tables; never point the test URL at a database containing valuable records.

## 14. Operator utilities

- python -m scripts.provision_admin: break-glass local operator tooling to create or elevate a verified administrator using trusted database access. It is not an application API or administrator CLI capability; restrict execution to trusted server operators. It hashes the password, clears the affected username's authentication throttles and legacy lockout counters, increments token_version and writes an audit event. Creating the initial admin requires no existing-account confirmation; changing an existing account requires typing `yes` after the script explains the password replacement and privilege elevation.
- python -m scripts.set_user_password: trusted server-operator-only break-glass credential maintenance. It is not exposed in the administrator UI or API and must not be used for normal customer recovery; normal recovery uses the phrase-verified approval workflow. It clears all throttle buckets and legacy lockout counters for the target username, increments token_version and writes an audit event.
- The interactive System funding menu is the supported administrator entry point for the internal funding workflow. The root-level funding_smoke_test.py is a development-only low-level service test and is fail-closed: it requires DATABASE_URL to name exactly nkchain_demo, NKCHAIN_ENV=development, NKCHAIN_ENABLE_FUNDING_SMOKE_TEST=true, and interactive confirmation of the database name. It also checks PostgreSQL's actual current_database() before querying or posting. It refuses the application database, test databases and all other names.

To run this optional helper, first point DATABASE_URL at the disposable nkchain_demo database and set these PowerShell variables for the current terminal:

    $env:NKCHAIN_ENV = "development"
    $env:NKCHAIN_ENABLE_FUNDING_SMOKE_TEST = "true"
    python funding_smoke_test.py

This helper posts a real internal ledger transaction, not an external deposit. The supported administrator demonstration remains the interactive System funding workflow in docs/demo-runbook.md.

These are privileged operator actions. Run them only in the intended environment with protected database and signing-secret configuration. Their audit records use `actor_source = TRUSTED_LOCAL_OPERATOR` and a null user actor because the scripts execute outside an authenticated application session.

## 15. Operational safety

Before a schema change:
- Confirm environment, database identity and application release.
- Back up the database and validate the backup archive.
- Rehearse the exact migration on a restored copy.
- Stop or pause write-capable processes during the maintenance window.
- Apply Alembic revisions and verify the expected head.
- Validate data preservation, sampled balances, transaction balancing, authentication, audit records and append-only trigger behavior.
- Restore write traffic only after checks pass.

Do not use an Alembic downgrade as an automatic rollback. Some downgrade functions intentionally retain security data; downgrading 20261227_0001 or 20270101_0009 removes ledger-integrity protections and weakens financial controls. Review the migration runbook and prefer a validated forward fix where appropriate.

## 16. Scope and limitations

NKChain currently demonstrates an internal, database-backed ledger and settlement workflow. The repository does not establish public blockchain broadcasting, private-key custody, chain finality monitoring, custody-provider integration or a production external funding rail. Do not describe those capabilities as implemented unless the repository is extended and verified.

The health endpoint is a simple application response; it is not a complete dependency/readiness check for PostgreSQL or external systems.

## 17. Further references

- ../README.md
- database-migration-runbook.md
- demo-runbook.md — repeatable API/CLI demonstration and PostgreSQL verification.
- interview-walkthrough.md — engineering explanations and presentation structure.
- ../Invariants.txt
- ../NKChain Directory and File Reference.txt
- ../NKChain_Directory_Structure.txt


## Password recovery and login lockout

### Registration

Every new user must supply a password of at least 12 characters, a recovery phrase of at least 10 characters, and confirmation of the recovery phrase. Existing users can enroll a phrase from Profile and security after confirming their current password; the update invalidates their existing sessions. Use a long, unique multi-word phrase. Store it somewhere private and durable. NKChain stores only a slow hash. Administrators cannot retrieve or reset the phrase.

### Requesting a reset

From the guest welcome menu, open **Account recovery → Submit password recovery request** and enter the username and recovery phrase. The backend verifies the phrase before creating a request. A successful request returns a request ID and a private receipt. Keep the receipt secret; it proves control of the recovery request.

The user may poll the request while the administrator reviews it by sending `POST /auth/recovery-requests/{request_id}/status` with `{"receipt":"..."}` in the JSON request body. The receipt is deliberately not accepted in a URL query string, where URLs may be retained in browser history, proxy logs or monitoring systems. The administrator sees only request metadata and can approve or reject it. The administrator cannot see the phrase, receipt, old password, new password or reset token.

Pending requests expire 24 hours after submission. An administrator's approval remains valid for 15 minutes from the decision; after that, the request expires and cannot issue another reset token. During that window, the user polls using the receipt. Each poll rotates the random, single-use reset token, invalidating any previously delivered token; only the latest token is valid. It expires five minutes after delivery. The CLI stores the receipt in the OS credential manager where available, so the user can resume polling later. Enter and confirm the new password immediately. A successful password change consumes its own request and cancels all other pending or approved requests for that user. Changing the recovery phrase also cancels all open recovery requests. These rules apply to trusted operator password-provisioning scripts as well. Successful reset invalidates all existing sessions and clears login lockout state.

If the token response is lost or the five-minute token expires, poll again with the same receipt to rotate and retrieve a fresh token. If the receipt itself is lost, submit another recovery request after the 30-minute request-submission cooldown. Losing both the password and recovery phrase requires a separately verified operational recovery process; the administrator cannot bypass phrase verification through the normal API.

### Recovery and login limits

- One recovery request per user every 30 minutes.
- Three recovery requests maximum per user in any rolling 24-hour period.
- Login password failures, recovery-phrase verification failures and recovery-phrase-change password failures use independent escalating delays scoped to action, normalized username and source IP. The delay after consecutive failures is 0, 2, 5, 15, 30, 60, 120 and then 300 seconds maximum; subsequent failures remain capped at 300 seconds until a successful check resets that action/username/IP bucket.
- A successful login clears the login throttle bucket for that source IP. Attempts from another IP have a separate bucket and do not inherit the first IP's delay.
- The older account-wide lockout columns remain in the database for historical schema and operator-script compatibility; they do not control current login or recovery throttling.
- Per client IP, login and recovery-status polling allow 10 requests; registration, recovery submission, recovery-phrase enrollment and password-reset attempts allow five requests per fixed 15-minute window.

These are backend controls, not CLI-only checks. A lockout affects login only: it does not freeze the ledger account, block outgoing activity from an already-authorized session, or prevent eligible incoming transfers. A successful password reset increments the token version and invalidates all prior sessions.

### Administrator review

Verified administrators open Password recovery requests, inspect the request ID and username, and approve or reject. The API writes an audit event for the decision. Administrators do not receive or enter any recovery secret or password.
