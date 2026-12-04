
"""
Test database configuration.

This module creates a dedicated SQLAlchemy engine and session factory
for running NKChain's automated tests against a test database.

A separate test database prevents test operations from modifying
production data and allows tests to run in an isolated environment.
"""

import os

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


# Load environment variables so the test database connection URL
# can be configured independently of the production database.
load_dotenv()

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")


# Create a separate engine for the test database.
# This keeps test database connections isolated from production.
test_engine = create_engine(TEST_DATABASE_URL)


# Configure a session factory for database operations during tests.
#
# autocommit=False:
# Changes must be explicitly committed, allowing tests to control
# when database transactions are persisted.
#
# autoflush=False:
# Prevents SQLAlchemy from automatically flushing pending changes
# before queries. Tests and application code must flush explicitly
# when database changes need to be sent to the database.
#
# Binding the factory to test_engine ensures sessions created here
# communicate with the test database rather than production.
TestSessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=test_engine
)
