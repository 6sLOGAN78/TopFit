"""Alembic environment (async).

The database URL comes from ``ranker.settings`` rather than alembic.ini, which avoids
configparser ``%`` interpolation problems with URL-encoded passwords. ``fileConfig`` is
deliberately not called: it would disable the application's loggers.
"""

import asyncio

from alembic import context
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from ranker.observability import configure_logging
from ranker.settings import get_settings

config = context.config
configure_logging(get_settings().log_level)

# Phase 2 adds ORM models and sets this to Base.metadata.
target_metadata = None


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode (emit SQL, no DB connection)."""
    context.configure(
        url=get_settings().database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    # One transaction each: a lock kept from one migration to the next deadlocked with imports.
    context.configure(
        connection=connection, target_metadata=target_metadata, transaction_per_migration=True
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    connectable = create_async_engine(
        get_settings().database_url,
        poolclass=NullPool,
        hide_parameters=True,
        # Fail and retry the deploy instead of queueing every request behind a waiting migration.
        connect_args={"options": "-c lock_timeout=10s"},
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
