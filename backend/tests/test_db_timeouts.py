"""A stuck query is ended for the API, and imports have no limit."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from ranker.db.engine import create_engine_from_settings
from ranker.settings import get_settings


@pytest.mark.usefixtures("clean_db")
async def test_only_an_engine_with_a_limit_ends_a_slow_query() -> None:
    limited = create_engine_from_settings(get_settings(), statement_seconds=1)
    free = create_engine_from_settings(get_settings())
    try:
        async with limited.connect() as conn:
            with pytest.raises(OperationalError, match="statement timeout"):
                await conn.execute(text("SELECT pg_sleep(5)"))
            await conn.rollback()
            assert await conn.scalar(text("SELECT 1")) == 1  # the connection stays usable
        async with free.connect() as conn:
            assert await conn.scalar(text("SHOW statement_timeout")) == "0"
    finally:
        await limited.dispose()
        await free.dispose()
