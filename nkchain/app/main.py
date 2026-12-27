"""FastAPI application composition and lifecycle management."""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.database.connection import Base, SessionLocal, engine
from app.database.initialization import initialize_system_accounts
from app.models import User, Account, Asset, LedgerTransaction, LedgerEntry
from app.api.auth import router as auth_router
from app.api.users import router as users_router
from app.api.accounts import router as accounts_router
from app.api.transfers import router as transfers_router
from app.api.assets import router as assets_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    # create_all remains a compatibility safety net for fresh/local setups;
    # production schema evolution is handled by additive Alembic migrations.
    database_engine = getattr(app.state, "database_engine", engine)
    session_factory = getattr(app.state, "session_factory", SessionLocal)
    Base.metadata.create_all(bind=database_engine)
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
app.include_router(auth_router)
app.include_router(users_router)
app.include_router(accounts_router)
app.include_router(transfers_router)
app.include_router(assets_router)


@app.get("/health")
def health_check():
    return {"status": "ok"}
