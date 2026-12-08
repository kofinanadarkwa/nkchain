
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.database.connection import (
    Base,
    engine,
    SessionLocal,
)
from app.database.initialization import initialize_system_accounts

# Importing the models ensures they are registered with Base.metadata
# before SQLAlchemy attempts to create their database tables.
from app.models import (
    User,
    Account,
    LedgerTransaction,
    LedgerEntry,
)

# These imports connect the API routers to the FastAPI application.
from app.api.users import router as users_router
from app.api.accounts import router as accounts_router
from app.api.transfers import router as transfers_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Manages application startup and shutdown.

    Startup:
        1. Creates database tables that do not already exist.
        2. Initializes mandatory system accounts.
        3. Commits the database initialization transaction.

    Shutdown:
        Allows FastAPI to complete its application lifecycle.

    Database initialization must finish successfully before the
    application starts accepting requests.
    """

    # Use the configured database engine and session factory.
    # Normal application startup uses the default configuration.
    # Tests can supply their isolated test database through app.state.
    database_engine = getattr(app.state, "database_engine", engine)
    session_factory = getattr(app.state, "session_factory", SessionLocal)

    # Ensure all registered model tables exist before initializing
    # system accounts that depend on the accounts table.
    Base.metadata.create_all(bind=database_engine)

    # Create a dedicated database session for startup initialization.
    db = session_factory()

    try:
        initialize_system_accounts(db)

        # The lifespan owns the transaction boundary.
        # Commit only after all mandatory initialization succeeds.
        db.commit()

    except Exception:
        # Do not allow the application to start with incomplete
        # foundational accounting configuration.
        db.rollback()
        raise

    finally:
        db.close()

    yield

    # FastAPI continues with application shutdown after this point.


# This creates the central FastAPI application object.
# The lifespan parameter connects database initialization to its lifecycle.
app = FastAPI(
    title="nkchain",
    lifespan=lifespan,
)


# These routers organize API endpoints into separate modules.
app.include_router(users_router)
app.include_router(accounts_router)
app.include_router(transfers_router)


# This endpoint provides a basic application health check.
@app.get("/health")
def health_check():
    return {"status": "ok"}
