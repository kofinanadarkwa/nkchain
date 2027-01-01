# NKCHAIN FILE SUMMARY
# Purpose: FastAPI application composition and lifespan initialization.
# Why this file matters: centralizes router wiring and startup setup while keeping schema evolution in Alembic rather than implicit startup.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""FastAPI application composition and lifecycle management."""
from contextlib import asynccontextmanager
from fastapi import FastAPI
from app.core.request_boundary import RequestBoundaryMiddleware
from app.database.connection import SessionLocal
from app.database.initialization import initialize_system_accounts
from app.models import User, Account, Asset, LedgerTransaction, LedgerEntry, AuditLog, RevokedToken
from app.api.auth import router as auth_router
from app.api.users import router as users_router
from app.api.accounts import router as accounts_router
from app.api.transfers import router as transfers_router
from app.api.assets import router as assets_router
from app.api.admin import router as admin_router


@asynccontextmanager
# Runs startup initialization using the application's configured session factory, commits or rolls back the system-account setup, and closes the session before serving requests. This guarantees required accounting infrastructure exists without silently creating or migrating the schema.
async def lifespan(app: FastAPI):
    # Schema changes are explicit Alembic operations; startup must not
    # silently mutate a live financial database.
    session_factory = getattr(app.state, "session_factory", SessionLocal)
    db = session_factory()
    try:
        initialize_system_accounts(db)
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
    yield


app = FastAPI(title="nkchain", lifespan=lifespan)
app.add_middleware(RequestBoundaryMiddleware)
app.include_router(auth_router)
app.include_router(users_router)
app.include_router(accounts_router)
app.include_router(transfers_router)
app.include_router(assets_router)
app.include_router(admin_router)


@app.get("/health")
# Provides a lightweight liveness endpoint for deployment and monitoring systems. It confirms the API process can answer requests without exposing internal configuration.
def health_check():
    return {"status": "ok"}
