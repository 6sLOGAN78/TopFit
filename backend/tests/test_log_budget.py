import hashlib
import json
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from structlog.testing import capture_logs
from typer.testing import CliRunner

from ranker import cli
from ranker.services import log_budget
from ranker.services.impressions import record_impressions
from ranker.services.log_budget import (
    GIB,
    LIVE_SQL,
    enforce_budget,
    guard_needed,
    measure_logs,
    project,
)
from ranker.worker.scheduler import prune_search_state
from tests.fixtures.search.jobs_seed import add_job


async def _log(engine: AsyncEngine, owner: UUID | None, results: list[dict[str, Any]]) -> UUID:
    async with engine.begin() as conn:
        return (
            await conn.execute(
                text(
                    "INSERT INTO search_logs(user_id,pipeline_version,results,latency_ms,"
                    "ranked_ids) VALUES (:owner,'v',CAST(:results AS jsonb),1,"
                    "CAST(:ranked AS bigint[])) RETURNING id"
                ),
                {
                    "owner": owner,
                    "results": json.dumps(results),
                    "ranked": [r["job_id"] for r in results],
                },
            )
        ).scalar_one()


async def _user(engine: AsyncEngine) -> UUID:
    async with engine.begin() as conn:
        return (await conn.execute(text("INSERT INTO users DEFAULT VALUES RETURNING id"))).scalar()  # pyright: ignore[reportReturnType]


def test_project_is_rows_times_bytes() -> None:
    assert project(100, 1_000, 90) == 9_000_000
    assert project(0, 1_000, 90) == 0
    assert project(1.5, 1, 1) == 2  # rounded up: a budget is never flattered


@pytest.mark.parametrize(
    ("bytes_per_row", "needed"),
    [
        (5 * GIB / (7_200 * 90), False),  # exactly 5 GiB for one IP at 300 searches an hour
        (5 * GIB / (7_200 * 90) + 0.01, True),
        (1, False),
        (GIB / (1_000 * 90) + 0.01, True),  # over 1 GiB at 1,000 a day
    ],
)
def test_guard_rule_at_its_boundary(bytes_per_row: float, needed: bool) -> None:
    assert guard_needed(bytes_per_row) is needed


@pytest.mark.usefixtures("clean_db")
async def test_empty_tables_have_no_row_size(engine: AsyncEngine) -> None:
    async with engine.connect() as conn:
        report = await measure_logs(conn)
    assert report["search_logs"]["rows"] == 0
    assert report["search_logs"]["guest"]["mean_bytes"] is None
    assert report["job_impressions"]["rows"] == 0


@pytest.mark.usefixtures("clean_db")
async def test_measures_both_kinds_and_every_byte(engine: AsyncEngine) -> None:
    owner = await _user(engine)
    jobs = [await add_job(engine, title=f"Job {i}") for i in range(3)]
    guest = [{"job_id": j, "rank": i} for i, j in enumerate(jobs, 1)]
    # Text that does not compress, long enough to leave the row for the TOAST table.
    noise = [hashlib.sha256(str(i).encode()).hexdigest() for i in range(500)]
    personal = [{**row, "evidence": {"reasons": noise}} for row in guest]
    for _ in range(4):
        await _log(engine, None, guest)
    log = await _log(engine, owner, personal)
    await record_impressions(engine, owner, log, jobs)

    async with engine.connect() as conn:
        report = await measure_logs(conn)
        total = await conn.scalar(text("SELECT pg_total_relation_size('search_logs')"))
    logs = report["search_logs"]
    assert (logs["rows"], logs["guest"]["rows"], logs["personal"]["rows"]) == (5, 4, 1)
    assert 0 < logs["guest"]["mean_bytes"] <= logs["guest"]["p95_bytes"] < 1_000
    # Most of a personal row sits in TOAST, which the size of the main table leaves out.
    assert logs["personal"]["mean_bytes"] > 10_000
    assert logs["toast_bytes"] > 10_000
    assert logs["total_bytes"] == total
    assert logs["total_bytes"] == logs["table_bytes"] + logs["toast_bytes"] + logs["index_bytes"]
    seen = report["job_impressions"]
    assert seen["rows"] == 3
    assert seen["total_bytes"] > 0


@pytest.mark.usefixtures("clean_db")
async def test_row_size_covers_every_column(engine: AsyncEngine) -> None:
    """A column added later must be added to the measurement too."""
    async with engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT table_name,column_name FROM information_schema.columns "
                "WHERE table_schema='public' AND table_name IN ('search_logs','job_impressions')"
            )
        )
        for table, column in rows:
            assert f"pg_column_size({column})" in log_budget.STORED_SQL[table], (table, column)


async def _aged(engine: AsyncEngine, *days: int) -> int:
    """One equal log per age in days. Returns the live size of one of them."""
    async with engine.begin() as conn:
        for age in days:
            await conn.execute(
                text(
                    "INSERT INTO search_logs(pipeline_version,results,latency_ms,created_at) "
                    "VALUES ('v','[]',1,now() - make_interval(days => :age))"
                ),
                {"age": age},
            )
        return int(await conn.scalar(LIVE_SQL)) // len(days)


async def _ages(engine: AsyncEngine) -> list[int]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text("SELECT extract(day FROM now() - created_at)::int FROM search_logs ORDER BY 1")
        )
        return [r[0] for r in rows]


@pytest.mark.usefixtures("clean_db")
async def test_guard_does_nothing_on_budget(engine: AsyncEngine) -> None:
    size = await _aged(engine, 1, 20, 40)
    async with engine.begin() as conn:
        assert await enforce_budget(conn, budget=3 * size) == 0
    assert await _ages(engine) == [1, 20, 40]


@pytest.mark.usefixtures("clean_db")
async def test_guard_deletes_the_oldest_until_on_budget(engine: AsyncEngine) -> None:
    size = await _aged(engine, 20, 1, 60, 40)
    with capture_logs() as logs:
        async with engine.begin() as conn:
            assert await enforce_budget(conn, budget=2 * size) == 2
    assert await _ages(engine) == [1, 20]
    assert [e["log_level"] for e in logs] == ["info"]
    # The files keep their size after a delete. The guard must not count that space and go on.
    async with engine.begin() as conn:
        assert await enforce_budget(conn, budget=2 * size) == 0


@pytest.mark.usefixtures("clean_db")
async def test_guard_keeps_the_last_seven_days_and_warns(engine: AsyncEngine) -> None:
    size = await _aged(engine, 1, 3, 6, 8, 30)
    with capture_logs() as logs:
        async with engine.begin() as conn:
            assert await enforce_budget(conn, budget=size) == 2
    assert await _ages(engine) == [1, 3, 6]
    (warning,) = [e for e in logs if e["log_level"] == "warning"]
    assert warning["event"] == "search_logs_over_budget"
    assert warning["live_bytes"] == 3 * size


@pytest.mark.usefixtures("clean_db")
async def test_daily_prune_runs_the_guard(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    size = await _aged(engine, 1, 20, 40, 91)
    monkeypatch.setattr(log_budget, "LIVE_BUDGET_BYTES", 2 * size)
    assert await prune_search_state(engine) == (0, 2)  # one by age, one by size
    assert await _ages(engine) == [1, 20]


@pytest.mark.usefixtures("clean_db")
def test_cli_prints_json(database_url: str) -> None:
    result = CliRunner().invoke(cli.app, ["logs-report", "--per-day", "10"])
    assert result.exit_code == 0, result.output
    out = json.loads(result.stdout.strip().splitlines()[-1])
    assert out["projection"]["per_day"] == 10
    assert out["projection"]["days"] == 90
