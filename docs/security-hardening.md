# NKChain security hardening

This document describes the HTTP and CLI protections added by the security-hardening phase. The FastAPI backend is the security boundary; hiding a CLI menu item is never authorization.

## Request boundary

- The ASGI boundary rejects request bodies larger than `NKCHAIN_MAX_REQUEST_BYTES` (default: 65,536 bytes), including chunked bodies without a trustworthy Content-Length.
- Mutating requests with a body must use `application/json`. Compressed request bodies are rejected to avoid decompression-bomb ambiguity.
- Request bodies are bounded before JSON parsing and Pydantic validation.
- Request schemas reject undeclared fields. Client-supplied privilege or ownership fields are not silently accepted.
- Financial amounts are bounded to PostgreSQL `NUMERIC(38,18)` capacity, must be finite and positive, and remain subject to asset-specific decimal validation in the financial service.
- Transaction references reject terminal/control characters and remain normalized before idempotency checks.

## Rate limiting

- Every API route other than `/health` receives a PostgreSQL-backed per-IP quota, grouped by HTTP method and first route segment. The default is 600 requests per 15-minute bucket.
- Authenticated account operations have an additional per-user quota (90 requests per 15 minutes).
- Transfers and transaction history have an additional per-user quota (30 per 15 minutes); transaction reversals are limited to 10 per user per 15 minutes.\n- Account creation is limited to five per user per 15 minutes; system funding and asset registration are each limited to 10 per user per 15 minutes.
- Administrative operations and asset/user administration have stricter per-user quotas.
- Existing login, registration and recovery-specific limits remain in place. These are additional controls, not replacements for the global and per-user quotas.
- Counters use HMAC-derived identifiers, PostgreSQL atomic upserts and fixed windows, so counters are shared across API workers. A 429 response includes Retry-After.
- Rate limiting is not a substitute for upstream network-level DDoS protection. Public deployments should also use a reverse proxy or gateway with connection, concurrency and volumetric limits.

## CLI output and credentials

- API-derived values displayed by Rich are rendered as literal text rather than interpreted as Rich markup.
- Password and recovery phrase prompts remain hidden.
- Session tokens and recovery receipts use the operating-system credential manager. Recovery status uses POST with the receipt in the JSON body, never a query parameter. Do not enable request-body or authorization-header logging. Credential-store read failures are surfaced as explicit local errors, not treated as absent credentials.
- Failed login, recovery-phrase and recovery-phrase-change checks are throttled by action, normalized username and source IP. The delay after consecutive failures is 0, 2, 5, 15, 30, 60, 120 and then 300 seconds maximum. A successful check clears only that source-IP/action bucket; another IP has an independent bucket. These controls do not set a global user lockout. The old account-wide lockout columns remain only for schema and operator-script compatibility. Unknown usernames receive dummy password-hash verification and generic responses.

- The API client uses a bounded request timeout. Before a transfer, funding or reversal request is sent, the CLI stores its exact payload and idempotency reference in the OS credential manager. Timeouts, connection loss and server errors leave the operation pending; the UI offers an exact retry with the same reference until the result is known. The backend returns an existing reversal when the same original transaction and reversal reference are submitted again. It does not create a replacement reference or allow another operation of the same type while one remains unresolved.

## Security monitoring

The ASGI boundary emits structured warning events for rejected oversized or unsupported requests, rate-limit denials, and HTTP 400/401/403/413/415/422/423/429 responses. Client identifiers in denial logs are HMAC-derived; raw IP addresses, passwords, JWTs, recovery phrases, receipts and reset tokens must not be logged.

Operators should collect these logs centrally, alert on sustained spikes, protect log access, and define retention. Administrative financial and identity changes continue to use the existing transactional audit log.

## Database and deployment

- The SQLAlchemy connection pool is bounded by validated `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, `DB_POOL_TIMEOUT` and `DB_POOL_RECYCLE_SECONDS` settings. PostgreSQL `DB_STATEMENT_TIMEOUT_MS` (default 8000 ms) and `DB_LOCK_TIMEOUT_MS` (default 3000 ms) bound query execution and lock waits. They are intentionally shorter than the default 10-second CLI HTTP timeout, leaving a small API response margin. PostgreSQL timeout errors abort the active transaction; the request-scoped database dependency rolls it back. The client must resolve any uncertain response using the same idempotency reference; there are no broad automatic database retries. Pool settings apply per worker process; size aggregate connections against PostgreSQL capacity. Invalid values fail startup.
- Use a dedicated PostgreSQL role for the application with only the privileges required by the schema. Use a separate, disposable role/database for tests and migrations where practical.
- Keep PostgreSQL off public interfaces. Restrict inbound traffic to the API and trusted operators.
- Trusted local password-provisioning scripts clear all per-username authentication throttle buckets and legacy lockout counters, invalidate prior token versions and write an audit event in the same database transaction. `provision_admin` refuses to modify an existing account unless the operator explicitly confirms the privilege and credential change. Bootstrap audit events use a null `actor_user_id` and `actor_source=TRUSTED_LOCAL_OPERATOR`, because no authenticated admin may exist yet.
- Use HTTPS whenever the API is accessed beyond loopback. Bind to `127.0.0.1` for local-only demonstrations.
- When deployed behind a reverse proxy, configure Uvicorn's forwarded-header handling with an explicit trusted-proxy allowlist. Never trust arbitrary `X-Forwarded-For` values; the rate limiter uses the ASGI client address.
- Set `NKCHAIN_API_IP_LIMIT` and `NKCHAIN_MAX_REQUEST_BYTES` deliberately for the expected deployment. The defaults are starting points, not universal capacity guarantees.
- Back up the database, rehearse restoration, keep `JWT_SECRET_KEY` private and stable, and rotate it deliberately.

## What this phase does not claim

This phase does not provide volumetric DDoS scrubbing, WAF inspection, endpoint detection on user machines, browser-specific XSS/CSRF/CSP protections, file-upload scanning or SSRF controls for features that do not exist. Those require deployment services or future product features.

## Verification

Run the complete PostgreSQL-backed suite:

```powershell
python -m pytest -v
```

The adversarial tests in `tests/test_security_hardening.py` cover request-size rejection, JSON content-type enforcement, unknown-field rejection, non-finite and out-of-capacity financial amounts, and authenticated-principal and source-IP rate limiting.

The hardening must not change the ledger's debit-minus-credit convention, per-asset balancing, append-only posting model, compensating reversal semantics, idempotency fingerprints, or ordered account locks. PostgreSQL independently enforces transaction-header immutability, ledger-table TRUNCATE protection, final status/entry consistency, per-asset balancing and asset-specific amount precision. The physical numeric columns are widened to unconstrained NUMERIC so the trigger can inspect the original scale; the trigger enforces the former NUMERIC(38,18) range. Transfer and funding request fingerprints are written in the initial transaction INSERT so immutable headers never need a follow-up UPDATE.
