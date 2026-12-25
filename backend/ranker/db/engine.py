"""Async SQLAlchemy engine factory.

WR-04 / SEC-07: outside development the engine hides bound parameters, so DB exception text
(and anything that logs it) never contains bound values such as emails or resume text. The test
environment hides them too, so the suite exercises the production path.
"""

from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from ranker.settings import Settings

# A stuck query must not hold one of the few connections, and the user, for ever. It is far above
# the slowest normal request, because loading the search index during an import takes seconds.
API_STATEMENT_SECONDS = 30


def create_engine_from_settings(
    settings: Settings, *, statement_seconds: int | None = None
) -> AsyncEngine:
    """``statement_seconds`` is for the API only: imports and migrations may run for minutes."""
    options = f"-c statement_timeout={statement_seconds}s" if statement_seconds else None

    return create_async_engine(
        settings.database_url,
        pool_size=5,
        pool_pre_ping=True,
        pool_timeout=10,
        connect_args={"connect_timeout": 10} | ({"options": options} if options else {}),
        hide_parameters=settings.app_env != "development",
    )
