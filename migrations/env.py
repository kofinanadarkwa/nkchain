# NKCHAIN FILE SUMMARY
# Purpose: Alembic runtime configuration and model metadata registration.
# Why this file matters: migrations use the configured database URL and complete ORM metadata so schema evolution remains explicit and reproducible.
# Keep this module within its layer; cross-layer policy belongs at the owning boundary.

"""Alembic environment using the application's configured PostgreSQL URL."""

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.database.connection import Base
from app import models  # noqa: F401 - registers every mapped table

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

url = os.getenv("DATABASE_URL")
if not url:
    raise RuntimeError("DATABASE_URL must be set before running migrations")
config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
target_metadata = Base.metadata


# Configures Alembic to emit migration SQL without opening a live database connection. This supports review and controlled offline deployment workflows.
def run_migrations_offline():
    context.configure(url=url, target_metadata=target_metadata, literal_binds=True,
                      dialect_opts={"paramstyle": "named"}, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


# Creates a live SQLAlchemy connection and runs Alembic revisions against the configured database. It is the executable migration path used to evolve deployed schemas.
def run_migrations_online():
    connectable = engine_from_config(
        config.get_section(config.config_ini_section), prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata,
                          compare_type=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
