# NKChain — current architecture

These diagrams describe the implementation on `main` after PR #5.
They describe the current **interactive-only Rich terminal**, FastAPI API,
SQLAlchemy service/model layers, and PostgreSQL persistence. They are
implementation diagrams, not target-state or historical designs.

## 1. System context and runtime components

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

## 5. Authentication, authorization and session lifecycle

```mermaid
flowchart TD
    CLI["CLI reads token from OS credential manager"]
    LOGIN["POST /auth/login<br/>username + password"]
    HASH["Verify password against stored hash"]
    ISSUE["Issue signed JWT<br/>sub · jti · token_version · iat · exp"]
    STORE["CLI stores access token<br/>in OS credential manager"]
    REQUEST["Protected HTTP request<br/>Authorization: Bearer token"]
    DECODE["Verify JWT signature and expiry"]
    REVOKED{"jti present in<br/>revoked_tokens?"}
    USER["Load user from database"]
    VERSION{"JWT token_version<br/>equals current user version?"}
    VERIFIED{"User verified?"}
    ADMIN{"Role is ADMIN?"}
    ALLOW["Allow operation according to<br/>route dependency and ownership rules"]
    DENY["Reject request"]
    LOGOUT["POST /auth/logout"]
    REVOKE["Persist jti + token expiry<br/>in revoked_tokens"]
    PASSWORD["Admin provisions password<br/>and increments token_version"]
    INVALIDATE["Previously issued tokens<br/>fail version check"]

    LOGIN --> HASH
    HASH -->|Valid| ISSUE
    HASH -->|Invalid| DENY
    ISSUE --> STORE
    CLI --> REQUEST
    STORE --> REQUEST
    REQUEST --> DECODE --> REVOKED
    REVOKED -->|Yes| DENY
    REVOKED -->|No| USER --> VERSION
    VERSION -->|No| DENY
    VERSION -->|Yes| VERIFIED
    VERIFIED -->|No| DENY
    VERIFIED -->|Yes| ADMIN
    ADMIN -->|Admin-only route and ADMIN| ALLOW
    ADMIN -->|Customer route| ALLOW
    ADMIN -->|Admin-only route and not ADMIN| DENY
    REQUEST --> LOGOUT --> REVOKE
    PASSWORD --> INVALIDATE

    NOTE["JWT role claim is not the authority.<br/>Current database role and verification state<br/>are used for authorization."]
    USER -.-> NOTE
```

- Passwords are stored as hashes, never plaintext.
- Access tokens expire after 30 minutes and carry a unique `jti` and the
  user's `token_version`.
- Logout persists the token identifier in `revoked_tokens`.
- Password provisioning increments `token_version`, invalidating all
  previously issued sessions for that user.
- Verified status is required for customer operations; privileged routes
  additionally require the current database role to be `ADMIN`.
- The CLI uses returned permissions to shape its menu, but the API repeats
  authorization checks on every protected request.

## 6. Administrator system funding lifecycle

```mermaid
flowchart TD
    UI["Admin selects System funding<br/>account · asset · amount · reference"]
    LIST["GET /admin/accounts<br/>List USER accounts for admin selection"]
    API["POST /admin/funding"]
    AUTH["Require verified administrator"]
    SCHEMA["Validate positive Decimal, account ID,<br/>asset symbol and stable reference"]
    SERVICE["funding_service.fund_user_account()"]
    LOCK["Acquire reference-scoped<br/>PostgreSQL advisory lock"]
    EXIST{"Reference already exists?"}
    MATCH{"Same account, asset and amount?"}
    RETURN["Return existing funding transaction"]
    LEDGER["ledger_service.fund_account()"]
    POST["Customer debit + EXTERNAL_FUNDING credit"]
    AUDIT["Add ACCOUNT_FUNDED audit event<br/>with actor and transaction details"]
    COMMIT["Commit ledger postings + audit atomically"]
    CONFLICT["Reject changed reference payload"]
    FAIL["Reject / rollback"]

    UI --> LIST --> API --> AUTH --> SCHEMA --> SERVICE --> LOCK --> EXIST
    EXIST -->|Yes| MATCH
    MATCH -->|Yes| RETURN
    MATCH -->|No| CONFLICT
    EXIST -->|No| LEDGER --> POST --> AUDIT --> COMMIT
    RETURN --> COMMIT
    AUTH -->|Not verified admin| FAIL
    SCHEMA -->|Invalid input| FAIL
```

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
    START([Run nkchain]) --> HEALTH["Check API health"]
    HEALTH --> SESSION{"Token available<br/>in OS credential manager?"}
    SESSION -->|No| GUEST["Welcome menu"]
    GUEST --> REGISTER["Create profile"]
    GUEST --> LOGIN["Sign in"]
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

The interactive Rich dashboard is the only supported CLI interface. The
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


## Password recovery and authentication throttling

The recovery path is separate from user administration and ledger operations.

Registration stores the password hash and recovery-phrase hash. The user submits a username and phrase; the API verifies the phrase, enforces rate limits, stores a pending request and returns a private receipt. A verified administrator can read request metadata and approve or reject. The administrator never receives the phrase, receipt, password or reset token. The user polls with the receipt; after approval each receipt-authenticated poll rotates the random one-time reset token, stores only its hash and delivers the latest token with a five-minute expiry; only the latest token is valid and it can be consumed once. The password-reset endpoint consumes the token atomically, replaces the password hash and increments token_version.

PostgreSQL row locks serialize recovery submissions and token consumption. Per-user request controls are one request every 30 minutes and three in a rolling 24 hours. Fixed 15-minute IP buckets additionally allow 10 login attempts and recovery-status polls, and five recovery submissions, phrase-enrollment attempts and password-reset attempts. The counters are updated with an atomic PostgreSQL upsert and store only a hash of the client address.

Login failures are counted under a locked user row. The fourth consecutive incorrect password sets a 30-minute locked_until. This state is checked only by the login endpoint: it is not consulted by account ownership, transfer validation, ledger posting or incoming-transfer processing. A successful password reset increments token_version, clearing the lockout and invalidating every previously issued session.

The sequence is: User registration → phrase verification → pending request → administrator decision → private receipt polling → one-time five-minute token → password change and session invalidation.
