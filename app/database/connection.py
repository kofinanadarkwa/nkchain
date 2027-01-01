# NKCHAIN FILE SUMMARY
# Purpose: Application PostgreSQL engine and request-scoped sessions.
# Why this file matters: centralizes connection configuration and leaves commit/rollback decisions to the API orchestrator.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.


"""
This module configures NKChain's database connectivity.

It creates the SQLAlchemy engine, defines the shared declarative
base for database models, and provides a session factory.

The get_db dependency supplies database sessions to API requests.
"""

import os

from dotenv import load_dotenv

from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.database.pool_config import create_application_engine


# Load DATABASE_URL from the environment configuration.
load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")

if not DATABASE_URL:
    raise ValueError("DATABASE_URL is not configured")


# The engine manages database connectivity and connection pooling.
# Pre-ping helps detect stale connections before they are used.
engine = create_application_engine(DATABASE_URL)


class Base(DeclarativeBase):
    """
    Shared declarative base for NKChain's SQLAlchemy models.

    All models inherit from this class so their table definitions
    are registered in the same metadata collection.
    """
    pass


# Creates database sessions bound to the application engine.
SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
)


def get_db():
    """
    Provides a database session to an API request.

    Each request receives its own session. The session is closed
    after the request, regardless of whether the operation succeeds
    or raises an exception.

    The API layer is responsible for committing or rolling back
    database transactions.
    """

    db = SessionLocal()

    try:
        yield db

    except Exception:
        # Roll back any unfinished transaction if the request fails.
        db.rollback()
        raise

    finally:
        # Always release the session and its associated resources.
        db.close()
