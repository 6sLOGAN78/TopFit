"""UI-14 and EVAL-10: who may see the numbers, and that they are right on known data."""

import json
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.ext.asyncio import AsyncEngine
from typer.testing import CliRunner

from ranker import cli
from ranker.services import accounts, admin_stats
from ranker.services.admin_stats import IST, LAUNCH_DAYS
from tests.conftest import BACKEND_DIR
from tests.fixtures.search.jobs_seed import add_job
from tests.test_accounts import CREDENTIALS, EMAIL, enter, send
from tests.test_erase_guest import guest

pytestmark = pytest.mark.usefixtures("clean_db")
URL = "/api/admin/stats"
MakeClient = Callable[[dict[str, str]], TestClient]


async def _run(engine: AsyncEngine, sql: str, **params: Any) -> Any:
    async with engine.begin() as conn:
        result = await conn.execute(text(sql), params)
        return result.scalar() if result.returns_rows else None


async def _user(engine: AsyncEngine, role: str = "user") -> UUID:
    return await _run(engine, "INSERT INTO users(role) VALUES (:r) RETURNING id", r=role)


async def _search(engine: AsyncEngine, user: UUID, ago: str = "1 hour", **more: Any) -> UUID:
    return await _run(
        engine,
        """INSERT INTO search_logs(user_id,surface,pipeline_version,results,latency_ms,created_at)
        VALUES (:u,:s,'v','[]',1,now()-CAST(:ago AS interval)) RETURNING id""",
        u=user,
        ago=ago,
        s=more.get("surface", "search"),
    )


async def _see(engine: AsyncEngine, user: UUID, log: UUID, jobs: list[int], ago: str) -> None:
    for position, job in enumerate(jobs, 1):
        await _run(
            engine,
            """INSERT INTO job_impressions(search_log_id,job_id,user_id,position,seen_at)
            VALUES (:l,:j,:u,:p,now()-CAST(:ago AS interval))""",
            l=log,
            j=job,
            u=user,
            p=position,
            ago=ago,
        )


async def _act(
    engine: AsyncEngine, user: UUID, job: int, action: str, log: UUID | None = None, at: Any = None
) -> None:
    await _run(
        engine,
        """INSERT INTO interactions(user_id,job_id,action,reason,search_log_id,created_at)
        VALUES (:u,:j,:a,CASE WHEN :a='skip' THEN 'not_interested' END,:l,
            coalesce(CAST(:at AS timestamptz),now()))""",
        u=user,
        j=job,
        a=action,
        l=log,
        at=at,
    )


async def _online(engine: AsyncEngine, days: int = 7) -> admin_stats.Online:
    async with engine.connect() as conn:
        return await admin_stats.online(conn, days)


@pytest.fixture
async def jobs(engine: AsyncEngine) -> list[int]:
    return [await add_job(engine, title=f"Job {i}") for i in range(24)]


# --- numbers ------------------------------------------------------------------------------


async def test_rates_on_known_data(engine: AsyncEngine, jobs: list[int]) -> None:
    user = await _user(engine)
    log = await _search(engine, user)
    await _see(engine, user, log, jobs[:20], "1 hour")
    other = await _search(engine, user, "2 hours")
    await _see(engine, user, other, jobs[:10], "2 hours")
    for job, action in (
        (jobs[0], "click"),
        (jobs[0], "apply_click"),  # the same pair again
        (jobs[9], "click"),
        (jobs[10], "click"),  # below the top 10
        (jobs[1], "save"),
        (jobs[15], "save"),
        (jobs[2], "skip"),
        (jobs[22], "save"),  # never seen in this search
    ):
        await _act(engine, user, job, action, log)
    await _act(engine, user, jobs[0], "click", other)  # another search is another pair
    await _act(engine, user, jobs[3], "save")  # not from a search
    found = await _online(engine)
    assert found.ctr_at_10.model_dump() == {"count": 3, "seen": 20, "rate": 3 / 20}
    assert found.save_rate.model_dump() == {"count": 2, "seen": 30, "rate": 2 / 30}
    assert found.skip_rate.model_dump() == {"count": 1, "seen": 30, "rate": 1 / 30}


async def test_no_rate_under_twenty_seen(engine: AsyncEngine, jobs: list[int]) -> None:
    user = await _user(engine)
    log = await _search(engine, user)
    await _see(engine, user, log, jobs[:19], "1 hour")
    await _act(engine, user, jobs[0], "save", log)
    assert (await _online(engine)).save_rate.model_dump() == {"count": 1, "seen": 19, "rate": None}


async def test_a_session_ends_after_thirty_minutes(engine: AsyncEngine) -> None:
    user, other = await _user(engine), await _user(engine)
    for ago in ("100 minutes", "69 minutes", "40 minutes"):  # a 31 minute gap, then 29
        await _search(engine, user, ago)
    await _search(engine, other, "68 minutes")
    await _search(engine, user, "1 minute", surface="feed")
    found = await _online(engine)
    assert (found.searches, found.sessions, found.searches_per_session) == (4, 3, 4 / 3)
    assert (await _online(engine, 28)).searches == 4


async def test_windows_and_roles(engine: AsyncEngine, jobs: list[int]) -> None:
    user = await _user(engine)
    for ago in ("6 days 23 hours", "7 days 1 hour", "27 days 23 hours", "28 days 1 hour"):
        await _see(engine, user, await _search(engine, user, ago), jobs[:1], ago)
    for role in ("admin", "tester"):
        hidden = await _user(engine, role)
        log = await _search(engine, hidden)
        await _see(engine, hidden, log, jobs, "1 hour")
        await _act(engine, hidden, jobs[0], "save", log)
    week, month = await _online(engine, 7), await _online(engine, 28)
    assert (week.save_rate.seen, week.searches) == (1, 1)
    assert (month.save_rate.seen, month.searches) == (3, 3)
    assert week.save_rate.count == month.save_rate.count == 0


async def test_launch_counts_real_use_for_fourteen_days(
    engine: AsyncEngine, jobs: list[int]
) -> None:
    today = datetime.now(IST).replace(hour=0, minute=0, second=0, microsecond=0)
    first = today - timedelta(days=20)
    end = first + timedelta(days=LAUNCH_DAYS)
    second = timedelta(seconds=1)
    early, inside, late, tester = [
        await _user(engine, r) for r in ("user", "user", "user", "tester")
    ]
    await _act(engine, early, jobs[0], "save", at=first - second)
    await _act(engine, inside, jobs[0], "save", at=first)
    await _act(engine, inside, jobs[1], "click", at=end - second)
    await _act(engine, late, jobs[0], "save", at=end)
    await _act(engine, tester, jobs[0], "save", at=first)
    viewer = await _user(engine)
    await _see(engine, viewer, await _search(engine, viewer, "10 days"), jobs[:2], "10 days")
    await _search(engine, await _user(engine), "10 days")  # searching alone is not enough
    async with engine.connect() as conn:
        found = await admin_stats.launch(conn, first.date())
        waiting = await admin_stats.launch(conn, None)
    assert (found.real_users, found.interactions) == (2, 2)
    assert found.last_day == (end - second).date()
    assert (waiting.first_day, waiting.real_users, waiting.interactions) == (None, 0, 0)


# --- access and content -------------------------------------------------------------------


async def _admin(engine: AsyncEngine, client: TestClient) -> UUID:
    _, h = guest(client)
    user, _ = enter(client, "register", h)
    await accounts.set_role(engine, "admin", email=EMAIL, user_id=None)
    return user


async def test_only_an_admin_gets_an_answer(engine: AsyncEngine, client: TestClient) -> None:
    unknown = client.get("/api/no/such/address")
    answers = [client.get(URL), client.get(f"{URL}?days=9")]
    user, h = guest(client)
    answers.append(client.get(URL))
    await accounts.set_role(engine, "tester", email=None, user_id=user)
    answers.append(client.get(URL))
    await accounts.set_role(engine, "user", email=None, user_id=user)
    enter(client, "register", h)
    answers.append(client.get(URL))
    assert {r.status_code for r in answers} == {unknown.status_code} == {404}
    assert all(r.json() == unknown.json() for r in answers)
    await accounts.set_role(engine, "admin", email=EMAIL, user_id=None)
    allowed = client.get(URL)
    assert allowed.status_code == 200
    assert allowed.headers["cache-control"] == "no-store"
    assert client.get(f"{URL}?days=28").json()["days"] == 28
    assert client.get(f"{URL}?days=9").status_code == 422


async def test_the_answer_holds_totals_only(
    engine: AsyncEngine, make_client: MakeClient, jobs: list[int]
) -> None:
    client = make_client({"LAUNCH_DATE": datetime.now(IST).date().isoformat()})
    admin = await _admin(engine, client)
    user = await _user(engine)
    log = await _search(engine, user)
    await _run(engine, "UPDATE search_logs SET query_text='canaryquery'")
    await _see(engine, user, log, jobs[:3], "1 second")
    await _act(engine, user, jobs[0], "save", log)
    await _run(
        engine,
        """INSERT INTO ingest_runs(source,status,fetched,inserted,errors,notes)
        VALUES ('remotive','partial',5,2,'["canaryerror"]','{"x":"canarynote"}')""",
    )
    await _run(
        engine,
        """INSERT INTO llm_calls(user_id,purpose,model,cost_usd,success,error,created_at) VALUES
        (:u,'agent_chat','m',0.02,true,NULL,now()),(:u,'agent_chat','m',0.01,true,NULL,now()),
        (:u,'agent_chat','m',0,false,'budget_exceeded',now())""",
        u=user,
    )
    await _run(
        engine,
        """INSERT INTO llm_monthly_spend(month_start,cost_usd)
        VALUES (date_trunc('month',now() AT TIME ZONE 'UTC')::date,0.5)""",
    )
    response = client.get(URL)
    body = response.json()
    for secret in ("canary", EMAIL, str(user), str(admin), str(log)):
        assert secret not in response.text
    assert (body["launch"]["real_users"], body["launch"]["interactions"]) == (1, 1)
    assert body["llm"]["month_usd"] == pytest.approx(0.53)  # erased users' spend included
    [day] = body["llm"]["days"]
    assert (day["purpose"], day["calls"]) == ("agent_chat", 2)
    assert day["cost_usd"] == pytest.approx(0.03)
    assert {"source": "remotive", "status": "partial", "fetched": 5}.items() <= body["runs"][
        0
    ].items()
    assert sum(row["jobs"] for row in body["index"]) == len(jobs)


# --- roles --------------------------------------------------------------------------------


async def test_the_command_sets_a_role(
    engine: AsyncEngine, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    user, h = guest(client)

    def run(*args: str) -> Any:
        return CliRunner().invoke(cli.app, ["users", "set-role", *args])

    import anyio.to_thread

    async def role() -> str:
        return await _run(engine, "SELECT role FROM users WHERE id=:id", id=user)

    refused = await anyio.to_thread.run_sync(run, "admin", "--id", str(user))
    assert refused.exit_code != 0 and await role() == "user"
    enter(client, "register", h)
    for bad in (
        ("admin",),
        ("admin", "--id", str(user), "--email", EMAIL),
        ("owner", "--email", EMAIL),
        ("admin", "--email", "nobody@example.com"),
        ("admin", "--email", "not an email"),
    ):
        assert (await anyio.to_thread.run_sync(run, *bad)).exit_code != 0, bad
    assert await role() == "user"
    done = await anyio.to_thread.run_sync(run, "admin", "--email", EMAIL.upper())
    assert done.exit_code == 0 and await role() == "admin"
    assert json.loads(done.stdout.splitlines()[-1]) == {"id": str(user), "role": "admin"}
    assert "xample.com" not in done.output


async def test_nobody_can_register_as_admin(engine: AsyncEngine, client: TestClient) -> None:
    _, h = guest(client)
    assert send(client, "register", h, **CREDENTIALS, role="admin").status_code == 422
    enter(client, "register", h)
    assert await _run(engine, "SELECT role FROM users") == "user"


async def test_a_tester_guest_brings_no_activity(
    engine: AsyncEngine, client: TestClient, jobs: list[int]
) -> None:
    account, h = guest(client)
    enter(client, "register", h)
    log = await _search(engine, account)
    await _see(engine, account, log, jobs[:20], "1 hour")
    own = """INSERT INTO job_state(user_id,job_id,id,action,observed)
        SELECT user_id,job_id,id,'save','{}' FROM interactions WHERE user_id=:u"""
    await _act(engine, account, jobs[0], "save", log)
    await _run(engine, own, u=account)
    before = await _online(engine)

    visitor, h = guest(client)
    profile = {"headline": "Pune", "seniority": "mid", "skills": ["Python"]}
    body = {"profile": profile, "preferences": {}}
    assert client.put("/api/profile", json=body, headers=h).is_success
    await _run(
        engine,
        """INSERT INTO user_memories(user_id,kind,content)
        VALUES (:u,'preference','likes startups')""",
        u=visitor,
    )
    log = await _search(engine, visitor)
    await _see(engine, visitor, log, jobs[:20], "1 hour")
    await _act(engine, visitor, jobs[1], "save", log)
    await _run(engine, own, u=visitor)
    await accounts.set_role(engine, "tester", email=None, user_id=visitor)
    enter(client, "login", h)

    assert await _online(engine) == before
    assert await _run(engine, "SELECT string_agg(role,',') FROM users") == "user"
    saved = await _run(engine, "SELECT array_agg(job_id) FROM job_state")
    assert saved == [jobs[0]]
    assert await _run(engine, "SELECT count(*) FROM interactions") == 1
    assert client.get("/api/profile").json()["profile"]["headline"] == "Pune"
    assert await _run(engine, "SELECT count(*) FROM user_memories WHERE user_id=:u", u=account) == 1


def test_migration_gives_existing_users_the_plain_role(database_url: str) -> None:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    engine = create_engine(database_url)
    try:
        command.downgrade(config, "0017")
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO users DEFAULT VALUES"))
        command.upgrade(config, "head")
        with engine.connect() as conn:
            assert conn.execute(text("SELECT role FROM users")).scalars().all() == ["user"]
    finally:
        command.upgrade(config, "head")
        engine.dispose()
