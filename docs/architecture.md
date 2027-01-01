# NKChain — current architecture

These diagrams describe the current implementation after PRs #8–#10, including administrator system funding, phrase-based password recovery, login protection and the security-hardening phase. They describe the **interactive-only Rich terminal**, FastAPI API, SQLAlchemy service/model layers, and PostgreSQL persistence. They are implementation diagrams, not target-state or historical designs.

## 1. System context and runtime components

### First-time bootstrap order

```mermaid
sequenceDiagram
    actor Operator as Trusted deployment operator
    participant DB as PostgreSQL
    participant Script as provision_admin utility
    participant API as FastAPI registration API
    actor Customer
    Operator->>DB: Configure database and apply Alembic migrations
    Operator->>Script: Provision initial administrator
    Script->>DB: Create verified ADMIN identity
    Operator->>API: Start application after provisioning
    API->>DB: Initialize separate EXTERNAL_FUNDING SYSTEM account
    Note over API,DB: Customer registration remains closed until a verified ADMIN exists
    Customer->>API: POST /auth/register or POST /users/
    API->>DB: Check for verified ADMIN
    alt Initial administrator exists
        API->>DB: Create unverified CUSTOMER
        API-->>Customer: 201 Created
    else No verified administrator
        API-->>Customer: 403 Forbidden
    end
```

The initial administrator is the first human identity on a fresh deployment. The `EXTERNAL_FUNDING` account is a separate system-owned ledger account, initialized by application startup; it is not a user and cannot sign in.

```mermaid
flowchart TB
    ACTOR[Customer or administrator]
    subgraph CLIENT["Interactive terminal client"]
      UI["Rich dashboard<br/>client/main.py"]
      SESSION["OS credential manager<br/>client/session.py"]
      ADAPTER["Shared HTTPX adapter<br/>client/api_client.py"]
      UI <--> SESSION
      UI --> ADAPTER
    end

    subgraph SERVER["FastAPI application"]
      ROUTERS["HTTP routers<br/>auth · users · accounts<br/>transfers · assets · admin"]
      SECURITY["Security dependencies<br/>JWT validation · current user<br/>verification · administrator role"]
      CONTRACTS["Pydantic request/response schemas"]
      SERVICES["Domain services<br/>user · account · asset<br/>transfer · ledger"]
      MODELS["SQLAlchemy models<br/>users · accounts · assets<br/>transactions · entries · audit · revoked tokens"]
      ROUTERS --> SECURITY
      ROUTERS --> CONTRACTS
      ROUTERS --> SERVICES
      ROUTERS --> MODELS
      SERVICES --> MODELS
      MODELS --> DBSESSION["SQLAlchemy request session"]
    end

    DB[(PostgreSQL)]
    MIG["Alembic migrations"]
    STARTUP["FastAPI lifespan<br/>initialize required system accounts"]
    TESTS["Pytest suite"]
    TESTDB[(Isolated test PostgreSQL database)]

    ACTOR --> UI
    ADAPTER -->|"HTTP / JSON<br/>Bearer token when authenticated"| ROUTERS
    DBSESSION --> DB
    STARTUP -->|"startup transaction"| DB
    MIG -->|"explicit schema changes"| DB
    TESTS --> TESTDB

    classDef client fill:#e8f1ff,stroke:#3569a8,color:#142b45
    classDef api fill:#eaf7ef,stroke:#38865b,color:#173b28
    classDef data fill:#fff3df,stroke:#b77b22,color:#4c3210
    class UI,SESSION,ADAPTER client
    class ROUTERS,SECURITY,CONTRACTS,SERVICES,MODELS api
    class DB,DBSESSION,TESTDB data
```

**Boundary rules**

- The terminal stores the bearer token in the operating-system credential
  manager and sends requests through one HTTPX adapter.
- The terminal does not import backend services or connect to PostgreSQL.
- The API authenticates requests, enforces authorization and owns HTTP
  transaction completion.
- Services implement domain rules and flush; they do not commit or roll back.
- SQLAlchemy models describe persisted state. PostgreSQL constraints and
  triggers provide additional integrity enforcement.
- Alembic performs schema changes explicitly. Startup initializes required
  system-account data; it does not create or migrate the schema.
- Tests use a separate PostgreSQL database.

## 2. Backend layers and transaction ownership

```mermaid
flowchart TB
    CLIENT["Rich CLI<br/>presentation + HTTPX"]
    subgraph API["FastAPI request boundary"]
      ROUTER["Routers<br/>parse request · resolve identity<br/>ownership/role checks · map errors"]
      SCHEMA["Pydantic contracts<br/>validate input · shape output"]
      UOW["Unit-of-work coordination<br/>commit on success<br/>rollback on failure"]
    end
    subgraph DOMAIN["Domain/service layer"]
      USER["user_service"]
      ACCOUNT["account_service"]
      ASSET["asset_service"]
      TRANSFER["transfer_service<br/>request fingerprint + idempotency lock"]
      LEDGER["ledger_service<br/>posting · balance · funding · reversal"]
    end
    ORM["SQLAlchemy models + Session"]
    PG[(PostgreSQL)]

    CLIENT -->|"HTTP JSON"| ROUTER
    ROUTER <--> SCHEMA
    ROUTER --> USER
    ROUTER --> ACCOUNT
    ROUTER --> ASSET
    ROUTER --> TRANSFER
    TRANSFER --> LEDGER
    ROUTER --> LEDGER
    USER --> ORM
    ACCOUNT --> ORM
    ASSET --> ORM
    TRANSFER --> ORM
    LEDGER --> ORM
    ORM --> PG
    ROUTER --> UOW
    UOW -->|"commit / rollback"| ORM

    NOTE["Services may add, update and flush records.<br/>The API combines related writes into one DB transaction."]
    UOW -.-> NOTE
```

The diagram intentionally separates the transfer service from the ledger
service: `transfer_service` owns idempotency and request identity;
`ledger_service` owns financial validation and postings.

## 3. Customer transfer lifecycle: idempotency, locking and commit

```mermaid
flowchart TD
    START([POST /transfers/]) --> AUTH["Authenticate current user<br/>require verified customer"]
    AUTH --> OWNER{"Sender account belongs<br/>to caller and is USER?"}
    OWNER -->|No| DENY["404 sender not found"]
    OWNER -->|Yes| API["API calls transfer_funds()"]
    API --> NORMALIZE["Normalize reference and request payload<br/>compute SHA-256 request fingerprint"]
    NORMALIZE --> ADVISORY["Acquire PostgreSQL transaction-scoped<br/>advisory lock for reference"]
    ADVISORY --> LOOKUP{"Reference already exists?"}
    LOOKUP -->|Yes| MATCH{"Stored fingerprint<br/>matches request?"}
    MATCH -->|No| CONFLICT["409 idempotency conflict"]
    MATCH -->|Yes| EXISTING["Return existing transaction"]
    LOOKUP -->|No| ASSET["Resolve active registered asset<br/>validate Decimal, positivity and precision"]
    ASSET --> ROWLOCK["Lock sender and receiver rows<br/>in ascending account-ID order"]
    ROWLOCK --> CHECK["Verify both accounts exist and are USER<br/>derive sender balance from ledger"]
    CHECK --> FUNDS{"Sufficient balance?"}
    FUNDS -->|No| INVALID["Reject request"]
    FUNDS -->|Yes| POST["Create transaction header"]
    POST --> ENTRIES["Write sender credit + receiver debit"]
    ENTRIES --> BALANCE["Verify debits equal credits<br/>for each asset"]
    BALANCE --> FLUSH["Flush pending writes"]
    FLUSH --> COMMIT["API commits DB transaction"]
    EXISTING --> RESPONSE["Return transaction response"]
    COMMIT --> RESPONSE
    DENY --> END([Request ends])
    CONFLICT --> ROLLBACK["API rolls back"]
    INVALID --> ROLLBACK
    ROLLBACK --> END
    RESPONSE --> END

    DBNOTE["Database unique reference constraint is the final duplicate guard.<br/>Advisory lock serializes requests using the same reference."]
    ADVISORY -.-> DBNOTE
```

**Important semantics**

- The public transfer endpoint requires a caller-supplied reference.
- A retry with the same reference and same normalized payload returns the
  existing transaction; reusing the reference with a different payload is
  rejected.
- The advisory lock is transaction-scoped and releases on commit or rollback.
- Account row locks are acquired in ascending ID order before the balance
  check, preventing concurrent spending from racing past the check.
- The sender is credited (balance decreases); the receiver is debited
  (balance increases) under NKChain's debit-minus-credit convention.
- Transaction header and postings are committed together by the API.

## 4. Ledger model and balance derivation

```mermaid
erDiagram
    USERS ||--o{ ACCOUNTS : owns
    ACCOUNTS ||--o{ LEDGER_ENTRIES : receives
    ASSETS ||--o{ LEDGER_ENTRIES : denominates
    LEDGER_TRANSACTIONS ||--|{ LEDGER_ENTRIES : groups
    LEDGER_TRANSACTIONS o|--o| LEDGER_TRANSACTIONS : reverses

    USERS {
      int id PK
      string username UK
      string password_hash
      string role
      boolean is_verified
      int token_version
    }
    ACCOUNTS {
      int id PK
      int user_id FK "nullable for SYSTEM"
      string account_type "USER or SYSTEM"
      string code "SYSTEM account identifier"
    }
    ASSETS {
      int id PK
      string symbol UK
      string name
      int decimal_places
      boolean is_active
    }
    LEDGER_TRANSACTIONS {
      int id PK
      string reference UK
      string request_hash
      int reversal_of_id FK "unique nullable"
      string status
      datetime created_at
    }
    LEDGER_ENTRIES {
      int id PK
      int transaction_id FK
      int account_id FK
      int asset_id FK
      decimal debit "NUMERIC(38,18)"
      decimal credit "NUMERIC(38,18)"
    }
```

**Accounting rules**

- A USER account belongs to a user; a SYSTEM account has no user and has a
  unique system code (for example, `EXTERNAL_FUNDING`).
- The administrator is a human `User` identity, not the owner of the
  `EXTERNAL_FUNDING` account. The system account has `user_id = NULL` and is
  identified by its system code; it has no login credentials or interactive
  session.
- A verified administrator is authorized to initiate the funding workflow,
  but this is operational permission, not ownership or unrestricted direct
  access to the system account. The API resolves the reserved account inside
  the ledger service. The administrator cannot act as that account or choose
  an arbitrary SYSTEM account as the funding source. The audit event records
  the administrator as the actor separately from the ledger account used.

- Accounts do not hold mutable per-asset balance columns. Balances are derived
  from ledger entries: **balance = total debits − total credits**.
- Every entry has non-negative amounts and exactly one positive side:
  debit or credit.
- A transaction must balance independently for every asset represented in
  that transaction. Unlike assets are never netted against each other.
- Amounts use Python `Decimal` and PostgreSQL `NUMERIC(38,18)`; the asset
  registry supplies each asset's permitted fractional precision.
- Deactivating an asset blocks new customer transfers and funding but does not erase its metadata or historical balance visibility. A compensating reversal may still reuse the original registered asset, even when inactive.
- Ledger entries are protected against updates/deletes by a PostgreSQL
  append-only trigger. Corrections are represented by new transactions.

## 5. Authentication, recovery, lockout and session lifecycle

```mermaid
flowchart TD
    GUEST["Guest CLI"]
    REGISTER["POST /auth/register<br/>username · password · confirmed recovery phrase"]
    HASH["Hash password and phrase<br/>persist hashes only"]
    LOGIN["POST /auth/login"]
    IPLOGIN["IP limit: 10 login attempts<br/>per fixed 15-minute window"]
    LOOKUP["Find user and lock row"]
    ACTIVELOCK{"Login lock still active?"}
    WAIT["Reject login until 30-minute lock expires"]
    VERIFY["Verify password hash"]
    BAD["Increment consecutive failed-login counter"]
    FOURTH{"Fourth consecutive failure?"}
    LOCK["Set 30-minute login lock<br/>write LOGIN_LOCKOUT_TRIGGERED audit event"]
    DENY["Return generic authentication failure"]
    RESETCOUNT["Clear failed-login counter and expired lock"]
    JWT["Issue signed 30-minute JWT<br/>sub · jti · token_version · iat · exp"]
    SESSION["CLI stores token in OS credential manager"]
    REQUEST["Protected API request"]
    VALIDATE["Verify JWT signature, expiry and revocation<br/>load current user from PostgreSQL"]
    VERSION{"Token version matches current user?"}
    POLICY["Apply this route's current database policy:<br/>verification · role · permission · ownership"]
    ALLOW["Authorize request"]
    LOGOUT["POST /auth/logout"]
    REVOKE["Persist jti in revoked_tokens"]

    RECOVER["POST /auth/recovery-requests<br/>username · private recovery phrase"]
    RECIP["IP limit: 5 recovery submissions<br/>per fixed 15-minute window"]
    PHRASE["Verify stored recovery-phrase hash"]
    PHRASEFAIL["Count incorrect phrase attempts"]
    PHRASELOCK{"Fifth incorrect phrase attempt?"}
    PHRASEWAIT["Apply 30-minute phrase-verification cooldown"]
    QUOTA["Per-user request limits<br/>1 per 30 minutes · 3 per rolling 24 hours"]
    PENDING["Create pending request<br/>24-hour request lifetime<br/>return private receipt once"]
    ADMIN["Verified administrator sees<br/>request metadata only"]
    DECISION{"Approve or reject?"}
    APPROVE["Approve and audit decision"]
    REJECT["Reject and audit decision"]
    POLL["GET /auth/recovery-requests/{id}/status<br/>receipt-authenticated"]
    ROTATE["Issue random reset token<br/>store only hash · 5-minute expiry<br/>each poll invalidates prior token"]
    CHANGE["POST /auth/password-reset<br/>submit latest token + new password"]
    CONSUME["Consume token once; replace password hash"]
    INVALIDATE["Increment token_version<br/>clear login lockout and failures<br/>audit password reset"]
    PHRASEUPDATE["Authenticated phrase update<br/>confirm current password"]
    PHRASESTORE["Store new phrase hash<br/>increment token_version"]

    GUEST --> REGISTER --> HASH
    GUEST --> LOGIN --> IPLOGIN --> LOOKUP --> ACTIVELOCK
    ACTIVELOCK -->|Yes| WAIT
    ACTIVELOCK -->|No| VERIFY
    VERIFY -->|Invalid| BAD --> FOURTH
    FOURTH -->|Yes| LOCK
    FOURTH -->|No| DENY
    VERIFY -->|Valid| RESETCOUNT --> JWT --> SESSION
    SESSION --> REQUEST --> VALIDATE --> VERSION
    VERSION -->|No| DENY
    VERSION -->|Yes| POLICY
    POLICY -->|Allowed| ALLOW
    POLICY -->|Denied| DENY
    REQUEST --> LOGOUT --> REVOKE

    GUEST --> RECOVER --> RECIP --> PHRASE
    PHRASE -->|Invalid| PHRASEFAIL --> PHRASELOCK
    PHRASELOCK -->|Yes| PHRASEWAIT
    PHRASELOCK -->|No| DENY
    PHRASE -->|Valid| QUOTA --> PENDING --> ADMIN --> DECISION
    DECISION -->|Approve| APPROVE --> POLL --> ROTATE --> CHANGE --> CONSUME --> INVALIDATE
    DECISION -->|Reject| REJECT
    SESSION --> PHRASEUPDATE --> PHRASESTORE

    NOTE["Login lockout gates new logins only.<br/>It does not revoke existing sessions,<br/>freeze accounts or block eligible incoming transfers."]
    LOCK -.-> NOTE
```

**Authentication and authorization semantics**

- Registration requires a password of at least 12 characters and a confirmed recovery phrase of at least 10 characters. Passwords and recovery phrases are stored as slow password hashes; plaintext secrets are not persisted.
- Login is limited to 10 attempts per client IP per fixed 15-minute window. Four consecutive incorrect passwords trigger a 30-minute login lock. A successful login clears the failure counter; an expired lock is cleared on the next login attempt.
- Unknown usernames and incorrect recovery phrases receive the same generic recovery response. Five incorrect phrase checks trigger a 30-minute phrase-verification cooldown.
- A recovery request is created only after phrase verification. Each user may submit one request every 30 minutes and no more than three in a rolling 24-hour period. Requests expire after 24 hours. Recovery submissions are limited to five per client IP per fixed 15-minute window.
- A verified administrator may inspect request metadata and approve or reject a request. The administrator never receives the recovery phrase, receipt, reset token or either password. Decisions are audit-logged.
- The requester receives a private receipt. After approval, receipt-authenticated status polling issues a random reset token; each poll rotates it, only its latest hash is valid, and it expires after five minutes. The token is single-use.
- Password replacement, reset-token consumption, login-lockout clearing and token-version increment commit together. Password reset invalidates all previously issued sessions. Updating a recovery phrase also requires the current password and increments token_version.
- Access tokens expire after 30 minutes and carry a unique jti and token_version. Logout records the jti in revoked_tokens. Every protected request resolves the current user and checks current database verification and role state; a JWT role snapshot is not the authorization authority.
- The normal administrator API and CLI do not provide customer password provisioning. Trusted local operator scripts are separate break-glass tooling and must remain restricted to server operators.
- Login lockout affects new authentication attempts only. It does not freeze a ledger account, block eligible incoming transfers or revoke an already-issued session. A completed password reset does invalidate old sessions.
- The CLI uses the permissions response to shape its menu, but the API independently enforces authentication, verification, role, permission and ownership checks on every protected request.

## 6. Administrator system funding lifecycle

The administrator identity and the funding ledger account are separate
entities. The administrator is the authenticated actor who requests the
operation; `EXTERNAL_FUNDING` is an NKChain-owned SYSTEM account used as the
accounting counterparty. The administrator is authorized to initiate the
workflow, not to own, log into or directly operate that system account.

```mermaid
flowchart TD
    ADMIN["Verified administrator identity<br/>User row · ADMIN role"]
    UI["Interactive System funding menu<br/>choose customer account · asset · amount · reference"]
    LIST["GET /admin/accounts<br/>List eligible USER accounts"]
    API["POST /admin/funding"]
    AUTH["API verifies current identity<br/>and verified ADMIN role"]
    SCHEMA["Validate customer account ID,<br/>positive Decimal, asset and reference"]
    SERVICE["funding_service.fund_user_account()"]
    LOCK["Acquire reference-scoped<br/>PostgreSQL advisory lock"]
    EXIST{"Reference already exists?"}
    MATCH{"Same account, asset and amount?"}
    RETURN["Return existing funding transaction"]
    LEDGER["ledger_service.fund_account()<br/>resolves EXTERNAL_FUNDING internally"]
    POST["Create balanced postings:<br/>customer debit + system credit"]
    CUSTOMER["Customer USER account<br/>owned by customer"]
    SYSTEM["EXTERNAL_FUNDING SYSTEM account<br/>NKChain-owned · user_id = NULL"]
    AUDIT["ACCOUNT_FUNDED audit event<br/>actor_user_id = administrator"]
    COMMIT["Commit ledger postings + audit atomically"]
    CONFLICT["Reject changed reference payload"]
    FAIL["Reject / rollback"]

    ADMIN --> UI --> LIST --> API --> AUTH --> SCHEMA --> SERVICE --> LOCK --> EXIST
    EXIST -->|Yes| MATCH
    MATCH -->|Yes| RETURN
    MATCH -->|No| CONFLICT
    EXIST -->|No| LEDGER --> POST
    POST --> CUSTOMER
    POST --> SYSTEM
    CUSTOMER --> AUDIT
    SYSTEM --> AUDIT
    AUDIT --> COMMIT
    RETURN --> COMMIT
    AUTH -->|Not verified admin| FAIL
    SCHEMA -->|Invalid input| FAIL
```

The API accepts the customer USER account as the target; the caller does not
supply the system funding account as an account ID. The ledger service resolves
the reserved `EXTERNAL_FUNDING` account internally and posts the equal
counter-entry. The administrator's identity is stored as the audit actor
(`actor_user_id`), while the ledger entries reference the customer and system
accounts. This keeps authorization and accountability separate from
accounting ownership.

A funding request is an internal ledger credit, not an external deposit. The
customer receives a debit and the reserved system account receives an equal
credit. The stable reference is fingerprint-bound to the target account,
asset and amount; the API also records an `ACCOUNT_FUNDED` audit event in the
same commit as the postings.

## 7. Administrator reversal and audit lifecycle

```mermaid
flowchart TD
    REQUEST["POST /transfers/{id}/reverse<br/>reference"]
    AUTH["Require authenticated,<br/>verified administrator"]
    SERVICE["ledger_service.reverse_transaction()"]
    LOCKTX["Lock original transaction row"]
    EXIST{"Reversal already exists?"}
    SAME{"Same reversal reference?"}
    RETURN["Return existing reversal"]
    STATUS{"Original status is COMPLETED<br/>and has ledger entries?"}
    READ["Read original postings"]
    LOCKACCT["Lock affected accounts<br/>in ascending account-ID order"]
    CHECK["Aggregate original debits by<br/>USER account + asset; check balance"]
    CREATE["Create reversal transaction<br/>with reversal_of_id"]
    SWAP["Create equal-and-opposite entries<br/>debit becomes credit; credit becomes debit"]
    BALANCE["Verify reversal balances<br/>per asset"]
    AUDIT["Add TRANSACTION_REVERSED audit event<br/>if not already recorded"]
    COMMIT["API commits reversal + audit<br/>in one database transaction"]
    RESPONSE["Return reversal transaction"]
    FAIL["Reject / rollback"]
    UNIQUE["Unique reversal_of_id constraint<br/>prevents a second reversal"]

    REQUEST --> AUTH --> SERVICE --> LOCKTX --> EXIST
    EXIST -->|Yes| SAME
    SAME -->|Yes| RETURN
    SAME -->|No| FAIL
    EXIST -->|No| STATUS
    STATUS -->|No| FAIL
    STATUS -->|Yes| READ --> LOCKACCT --> CHECK
    CHECK -->|Insufficient balance| FAIL
    CHECK -->|Valid| CREATE --> SWAP --> BALANCE --> AUDIT --> COMMIT --> RESPONSE
    CREATE -.-> UNIQUE
    RETURN --> AUDIT
```

A reversal does not edit or delete the original transaction's ledger entries.
It creates a new completed transaction linked through `reversal_of_id`,
with every original debit and credit swapped. The API writes the
`TRANSACTION_REVERSED` audit event in the same commit. The ledger records
monetary movements; the audit log records who performed the privileged
operation and why it is attributable.

## 8. Interactive terminal journey

```mermaid
flowchart TD
    OPERATOR["Trusted deployment operator"] --> BOOTSTRAP["python -m scripts.provision_admin"]\n    BOOTSTRAP --> ADMIN_DB["Create / elevate verified ADMIN in configured database"]\n    START([Run nkchain]) --> HEALTH["Check API health"]
    HEALTH --> SESSION{"Token available<br/>in OS credential manager?"}
    SESSION -->|No| GUEST["Welcome menu"]
    GUEST --> REGISTER_MENU["Create account submenu"]\n    REGISTER_MENU -->|Create a normal user account| REGISTER["Register unverified customer"]\n    REGISTER_MENU -->|Back| GUEST
    GUEST --> LOGIN["Sign in"]
    GUEST --> RECOVERY["Account recovery"]
    RECOVERY --> RECOVER["Submit password recovery request"]
    RECOVERY --> STATUS["Check recovery request status"]
    RECOVERY -->|Back| GUEST
    GUEST --> ABOUT["About NKChain"]
    GUEST --> EXIT([Exit])
    REGISTER --> GUEST
    ABOUT --> GUEST
    LOGIN --> STORE["Save returned bearer token"]
    SESSION -->|Yes| LOAD["Load /auth/me and /auth/permissions"]
    STORE --> LOAD
    LOAD --> VALID{"Session valid?"}
    VALID -->|No| CLEAR["Clear local token"] --> GUEST
    VALID -->|Yes| VERIFY{"Verified?"}
    VERIFY -->|No| PENDING["Pending-verification menu<br/>profile · refresh status · asset discovery"]
    PENDING -->|Sign out| LOGOUT["Request server-side logout<br/>then clear local token"]
    VERIFY -->|Yes| MENU["Build interactive menu<br/>from current permission list"]
    MENU --> CUSTOMER["Customer workflows<br/>accounts · transfers · balances"]
    MENU --> ADMIN["Admin workflows when permitted<br/>asset/user administration<br/>system funding · reversal · audit log"]
    CUSTOMER --> API["Shared HTTPX adapter"]
    ADMIN --> API
    API --> BACKEND["FastAPI independently checks<br/>identity, verification, ownership and role"]
    BACKEND --> RESULT["Render result or API error"]
    RESULT --> MENU
    LOGOUT --> EXIT
```

The first administrator is provisioned out-of-band by a trusted deployment operator using `python -m scripts.provision_admin`; public self-registration is customer-only and cannot assign ADMIN. The interactive Rich dashboard is the only supported CLI interface. The
former direct-command/headless interface is not part of the current design.

## Related implementation references

- `app/main.py` — application composition, routers and startup initialization.
- `app/api/` — HTTP routes, authentication dependencies and commit boundaries.
- `app/core/security.py` — password hashing, JWT validation and authorization.
- `app/services/transfer_service.py` — transfer request fingerprinting and idempotency.
- `app/services/funding_service.py` — administrator funding idempotency and retry safety.
- `app/services/ledger_service.py` — postings, balances, funding and reversals.
- `app/models/ledger/` — transaction and entry persistence constraints.
- `client/main.py`, `client/api_client.py`, `client/session.py` — interactive
  terminal, HTTP adapter and local token storage.
- `migrations/` — explicit Alembic schema history.

## 9. Administrative authorization trade-off: maker-checker is future work

The current implementation uses verified-administrator role authorization
for internal funding. It does not implement a separate fine-grained
`funding.initiate` permission or a maker-checker approval workflow. This was
a deliberate scope decision: the initial design keeps authorization
role-based while prioritizing the underlying ledger correctness, idempotency,
concurrency protection and auditability.

A production settlement platform should consider the concentration-of-
authority risk created when one administrator can independently initiate a
financial operation. A future extension would introduce fine-grained
permissions and maker-checker approval, where one administrator initiates a
funding request and a different administrator approves it before execution.

That workflow must itself preserve transaction atomicity, prevent
self-approval and guarantee that an approved funding request executes only
once. It would need a persisted approval lifecycle and appropriate
authorization, concurrency, idempotency and audit controls. These are future
design requirements, not current NKChain capabilities.
