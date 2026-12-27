
"""
This module configures pytest and provides the database fixtures.

Every test receives a fresh database schema:

Test starts -> Create tables -> Open database session ->
Run test -> Close session -> Delete tables -> Test finished.

This isolation prevents one test from leaving database records
that could affect the results of another test.
"""

import pytest
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.database.connection import Base, get_db
from app.core.security import get_current_user
from app.database.test_connection import TestSessionLocal, test_engine

# Import all models so SQLAlchemy registers their tables
# before Base.metadata.create_all() is called.
from app.models import (
    User,
    Account,
    Asset,
    LedgerTransaction,
    LedgerEntry,
)

from app.main import app


@pytest.fixture
def db():
    # Create the test database schema before each test.
    Base.metadata.create_all(bind=test_engine)

    session = TestSessionLocal()

    try:
        yield session

    finally:
        session.close()

        # Remove the test tables so the next test starts cleanly.
        Base.metadata.drop_all(bind=test_engine)


@pytest.fixture
def client(db):
    """
    Provides a FastAPI test client connected to the test database.

    Configures the application lifespan to use the test database
    and overrides the application's database dependency.

    Previous application configuration is restored after the test
    so test settings cannot leak into subsequent tests.
    """

    # Preserve the application's previous database configuration.
    missing = object()

    previous_engine = getattr(app.state, "database_engine", missing)
    previous_session_factory = getattr(app.state, "session_factory", missing)

    # Preserve existing dependency overrides instead of clearing
    # overrides that may have been configured elsewhere.
    previous_overrides = app.dependency_overrides.copy()

    # Configure application startup to use the isolated test database.
    app.state.database_engine = test_engine
    app.state.session_factory = TestSessionLocal

    # Override the database dependency used by API endpoints.
    def override_get_db():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    # Tests inject a deterministic identity; production requests must present a signed token.
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=1, role="ADMIN", is_verified=True
    )

    try:
        # Entering the context starts the FastAPI lifespan.
        with TestClient(app) as test_client:
            yield test_client

    finally:
        # Restore the previous database configuration.
        if previous_engine is missing:
            if hasattr(app.state, "database_engine"):
                del app.state.database_engine
        else:
            app.state.database_engine = previous_engine

        if previous_session_factory is missing:
            if hasattr(app.state, "session_factory"):
                del app.state.session_factory
        else:
            app.state.session_factory = previous_session_factory

        # Restore the original dependency overrides.
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous_overrides)
