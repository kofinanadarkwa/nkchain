# NKCHAIN FILE SUMMARY
# Purpose: Shared database, API-client and authentication test fixtures.
# Why this file matters: centralizes setup/teardown and dependency overrides while directing destructive schema lifecycle to the dedicated test database.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Shared PostgreSQL test fixtures with isolated schema lifecycle."""
import pytest
from types import SimpleNamespace
from fastapi.testclient import TestClient
from app.database.connection import Base, get_db
from app.core.security import get_current_user, create_access_token
from app.database.test_connection import TestSessionLocal, test_engine
from app.models import User, Account, Asset, LedgerTransaction, LedgerEntry, AuditLog, RevokedToken
from app.main import app


@pytest.fixture
# Creates an isolated test database schema for the test session and drops it during teardown. This fixture prevents tests from sharing state with the application database or one another.
def db():
    Base.metadata.create_all(bind=test_engine)
    session = TestSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=test_engine)


@pytest.fixture
# Builds a FastAPI TestClient with the test database dependency override. It exercises the real HTTP routing and dependency stack while keeping persistence isolated.
def client(db):
    missing = object()
    previous_engine = getattr(app.state, "database_engine", missing)
    previous_session_factory = getattr(app.state, "session_factory", missing)
    previous_overrides = app.dependency_overrides.copy()
    app.state.database_engine = test_engine
    app.state.session_factory = TestSessionLocal

    # Yields a session from the dedicated test session factory for each API dependency call. This replaces production connectivity during tests.
    def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db
    # Existing service tests use a deterministic identity. Authentication
    # integration tests explicitly remove this override and exercise JWTs.
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=1, role="ADMIN", is_verified=True
    )
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        if previous_engine is missing:
            if hasattr(app.state, "database_engine"): del app.state.database_engine
        else:
            app.state.database_engine = previous_engine
        if previous_session_factory is missing:
            if hasattr(app.state, "session_factory"): del app.state.session_factory
        else:
            app.state.session_factory = previous_session_factory
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous_overrides)


@pytest.fixture
# Provides reusable bearer-authentication headers for tests that need a logged-in principal.
def auth_headers():
    # Creates a test user and returns an Authorization header for that user's token. It standardizes authenticated test setup.
    def build(user):
        return {"Authorization": f"Bearer {create_access_token(user)}"}
    return build
