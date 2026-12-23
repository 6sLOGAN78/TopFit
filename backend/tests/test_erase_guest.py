"""Verify owner isolation, inventory drift, rollback and in-flight reservations."""

from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from ranker.llm.client import LLMGateway
from ranker.llm.errors import LLMUnavailable
from ranker.llm.providers.fake import FakeProvider
from ranker.search import ratelimit
from ranker.services import erasure
from ranker.services.impressions import record_impressions
from ranker.services.interactions import Interaction, record
from ranker.services.rerank_cache import PostgresRerankCache
from ranker.settings import get_settings
from tests.fixtures.search.jobs_seed import add_job

pytestmark = pytest.mark.usefixtures("clean_db")
ORIGIN = "http://localhost:3000"
URL = "/api/auth/account"
CONFIRM = {"confirm": "DELETE"}


def guest(client: TestClient) -> tuple[UUID, dict[str, str]]:
    client.cookies.clear()
    data = client.post(
        "/api/auth/guest", headers={"Origin": ORIGIN, "X-Guest-Bootstrap": "1"}
    ).json()
    return UUID(data["user"]["id"]), {"Origin": ORIGIN, "X-CSRF-Token": data["csrf_token"]}


async def stores(conn: AsyncConnection) -> set[str]:
    # Include indirect references and explicitly inventory JSON stores without foreign keys.
    rows = await conn.execute(
        text("""
      WITH RECURSIVE owned(name) AS (
        SELECT table_name::text FROM information_schema.columns
        WHERE table_schema='public' AND
          (table_name='users' OR column_name IN ('user_id','guest_id','session_id','owner_id')
           OR data_type IN ('jsonb','json'))
        UNION
        SELECT child.relname::text FROM pg_constraint c
        JOIN pg_class child ON child.oid=c.conrelid
        JOIN pg_class parent ON parent.oid=c.confrelid
        JOIN owned ON owned.name=parent.relname
        WHERE c.contype='f'
      ) SELECT name FROM owned
    """)
    )
    return set(rows.scalars())


async def test_inventory(engine: AsyncEngine):
    async with engine.connect() as conn:
        expected = erasure.OWNED_TABLES | {"ingest_runs", "llm_enrichment_cache"}
        assert await stores(conn) == expected
        await conn.execute(text("CREATE TABLE missed (creator uuid REFERENCES users(id))"))
        assert await stores(conn) - expected == {"missed"}


async def seed(engine: AsyncEngine, uid: UUID, gid: UUID, job: int):
    await record(engine, uid, Interaction(job_id=job, action="save"))
    await PostgresRerankCache(engine).put_many(uid, {job: "a" * 64}, {job: 3})
    async with engine.begin() as conn:
        for sql in [
            "UPDATE user_profiles SET resume_text='private' WHERE user_id=:id",
            "INSERT INTO tasks(kind,user_id) VALUES ('test',:id)",
            """INSERT INTO tasks(kind,payload) VALUES ('nested',
                jsonb_build_object('args',jsonb_build_object('user_id',CAST(:id AS text))))""",
            """INSERT INTO search_logs(user_id,guest_id,pipeline_version,results,latency_ms)
            VALUES (:id,:gid,'v','[]',1),(NULL,:gid,'v','[]',1)""",
            """INSERT INTO llm_calls(user_id,purpose,model,cost_usd,success)
            VALUES (:id,'resume_parse','m',0.25,true)""",
            """INSERT INTO rate_limit_counters VALUES (:bucket,now(),1)""",
            """INSERT INTO rate_limit_counters VALUES ('chat:g:'||CAST(:id AS text),now(),1),
            ('chat:u:'||CAST(:id AS text),now(),1)""",
            "INSERT INTO conversations(id,user_id) VALUES (gen_random_uuid(),:id)",
            """INSERT INTO messages(conversation_id,user_id,role,content)
            SELECT id,user_id,'user','private' FROM conversations WHERE user_id=:id""",
            "INSERT INTO user_memories(user_id,kind,content) VALUES (:id,'fact','private')",
            """INSERT INTO memory_effects(memory_id,user_id,field,value_int,value_key)
            SELECT id,user_id,'min_salary_inr_annual',1,'1' FROM user_memories WHERE user_id=:id""",
            "INSERT INTO memory_source_guards(user_id,source_key) VALUES (:id,'k')",
            "INSERT INTO rate_limit_counters VALUES ('imp:u:'||CAST(:id AS text),now(),1)",
            "UPDATE search_logs SET ranked_ids=ARRAY[CAST(:job AS bigint)] WHERE user_id=:id",
        ]:
            await conn.execute(
                text(sql), {"id": uid, "gid": gid, "job": job, "bucket": f"search:g:{gid}"}
            )
        log = await conn.scalar(text("SELECT id FROM search_logs WHERE user_id=:id"), {"id": uid})
    await record_impressions(engine, uid, log, [job])
    for action in ("click", "apply_click"):
        event = {"job_id": job, "action": action, "search_log_id": log}
        await record(engine, uid, Interaction.model_validate(event))


async def test_erasure(engine: AsyncEngine, client: TestClient):
    job = await add_job(engine, title="API")
    b, _ = guest(client)
    gb = uuid4()
    await seed(engine, b, gb, job)
    a, h = guest(client)
    ga = uuid4()
    await seed(engine, a, ga, job)
    cookie = client.cookies["rk_session"]
    client.cookies.set("rk_gid", ratelimit._serializer(get_settings()).dumps({"gid": ga.hex}))
    for data, headers, status in [
        ({}, h, 422),
        ({"confirm": "delete"}, h, 422),
        (CONFIRM, h | {"Origin": "https://example.com"}, 403),
        (CONFIRM, {}, 403),
    ]:
        assert client.request("DELETE", URL, json=data, headers=headers).status_code == status
        assert client.get("/api/auth/me").is_success
    response = client.request("DELETE", URL, json=CONFIRM, headers=h)
    assert response.status_code == 204
    assert all(name + "=" in response.headers["set-cookie"] for name in ["rk_gid", "rk_session"])
    client.cookies.clear()
    client.cookies.set("rk_session", cookie)
    assert client.get("/api/auth/me").status_code == 401
    assert client.request("DELETE", URL, json=CONFIRM, headers=h).status_code == 403
    async with engine.connect() as conn:
        for table in erasure.OWNED_TABLES:
            column = "id" if table == "users" else "user_id"
            statement = text(f"SELECT {column} FROM {table}")  # noqa: S608 - fixed registry
            ids = (await conn.execute(statement)).scalars().all()
            assert set(ids) == ({b, None} if table in {"tasks", "search_logs"} else {b}), table
        assert await conn.scalar(text("SELECT count(*) FROM tasks")) == 3
        assert (
            await conn.scalar(
                text("SELECT count(*) FROM search_logs WHERE guest_id=:gid"), {"gid": ga}
            )
            == 0
        )
        buckets = set(await conn.scalars(text("SELECT bucket FROM rate_limit_counters")))
        assert buckets == {f"search:g:{gb}", f"chat:g:{b}", f"chat:u:{b}", f"imp:u:{b}"}
        assert await conn.scalar(text("SELECT sum(cost_usd) FROM llm_monthly_spend")) == Decimal(
            "0.25"
        )
        assert await conn.scalar(text("SELECT sum(cost_usd) FROM llm_calls")) == Decimal("0.25")


async def test_delayed_call(engine: AsyncEngine, client: TestClient):
    owner, h = guest(client)
    gateway = LLMGateway(engine, get_settings(), FakeProvider())

    async def reserve():
        return await gateway._reserve(
            user_id=owner,
            purpose="resume_parse",
            model=get_settings().llm_model_fast,
            est_input_tokens=100,
            max_tokens=100,
        )

    row, _ = await reserve()
    async with engine.connect() as conn:
        pending = await conn.scalar(text("SELECT cost_usd FROM llm_calls"))
    assert client.request("DELETE", URL, json=CONFIRM, headers=h).status_code == 204
    await gateway._record(
        row_id=row,
        user_id=owner,
        purpose="resume_parse",
        model="m",
        success=True,
        error=None,
        cost=Decimal("0.001"),
    )
    with pytest.raises(LLMUnavailable):
        await reserve()
    async with engine.connect() as conn:
        assert await conn.scalar(text("SELECT count(*) FROM llm_calls")) == 0
        assert await conn.scalar(text("SELECT cost_usd FROM llm_monthly_spend")) == pending


async def test_rollback(engine: AsyncEngine, client: TestClient):
    owner, h = guest(client)
    async with engine.begin() as conn:
        await conn.execute(
            text("INSERT INTO tasks(kind,user_id) VALUES ('example',:id)"), {"id": owner}
        )
        await conn.execute(text("CREATE TABLE prevent_delete(id uuid REFERENCES users(id))"))
        await conn.execute(text("INSERT INTO prevent_delete VALUES (:id)"), {"id": owner})
    try:
        assert client.request("DELETE", URL, json=CONFIRM, headers=h).status_code == 503
        assert client.get("/api/auth/me").is_success
        async with engine.connect() as conn:
            assert await conn.scalar(text("SELECT count(*) FROM tasks")) == 1
    finally:
        async with engine.begin() as conn:
            await conn.execute(text("DROP TABLE prevent_delete"))
