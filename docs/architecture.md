# NKChain architecture diagrams

These diagrams describe the current repository: one Rich interactive terminal
client, one HTTPX adapter, the FastAPI backend and PostgreSQL. There is no
direct-command CLI surface.

## System architecture

```mermaid
flowchart TB
    U[Customer or administrator] --> CLI[Rich interactive terminal<br/>client/main.py]
    CLI --> SESSION[OS credential manager<br/>keyring session]
    CLI --> HTTP[Shared HTTPX adapter<br/>client/api_client.py]
    HTTP -->|HTTP JSON + bearer token| API[FastAPI application]
    API --> AUTH[Authentication and authorization<br/>identity, verification, permissions]
    API --> SCHEMA[Pydantic request and response schemas]
    API --> SERVICE[Business services<br/>accounts, assets, transfers, ledger]
    SERVICE --> ORM[SQLAlchemy models and database session]
    ORM --> DB[(PostgreSQL)]
    MIG[Alembic migrations] --> DB
    TESTS[Automated tests] --> TESTDB[(Isolated test database)]
```

## Interactive CLI navigation

```mermaid
flowchart TD
    START([Start nkchain]) --> HEALTH[Check API health]
    HEALTH --> TOKEN{Stored session?}
    TOKEN -->|No| GUEST[Welcome menu]
    GUEST --> REGISTER[Register profile]
    GUEST --> LOGIN[Sign in]
    GUEST --> ABOUT[About NKChain]
    GUEST --> EXIT([Exit])
    REGISTER --> GUEST
    ABOUT --> GUEST
    LOGIN --> STORE[Store bearer token in OS credential manager]
    TOKEN -->|Yes| PROFILE[Load current profile and permissions]
    STORE --> PROFILE
    PROFILE --> VERIFIED{Verified?}
    VERIFIED -->|No| PENDING[Profile, verification refresh,<br/>public asset discovery]
    PENDING -->|Sign out| LOGOUT[Revoke token and clear local session]
    PENDING -->|Refresh| PROFILE
    VERIFIED -->|Yes| MENU[Build menu from current permissions]
    MENU --> CUSTOMER[Customer workflows:<br/>accounts, transfers, balances]
    MENU --> ADMIN[Administrator workflows:<br/>asset/user management, reversals, audit]
    CUSTOMER --> API[Call FastAPI through shared HTTPX adapter]
    ADMIN --> API
    API --> CHECK[Backend independently checks<br/>identity, verification, ownership and role]
    CHECK --> RESULT[Return result or structured error]
    RESULT --> MENU
    LOGOUT --> EXIT
```

## Architectural boundaries

- The terminal is a presentation and HTTP-client layer. It does not import
  backend services or connect directly to PostgreSQL.
- The API is the security and request transaction boundary. Hiding a menu
  item is usability behavior, not authorization.
- Services enforce business invariants and flush changes without committing.
  API handlers coordinate commit/rollback for atomic financial operations.
- PostgreSQL constraints and append-only protections provide defense in depth.
- Tests use a separate database; Alembic owns schema evolution.
