"""Chat storage: migration shape, ownership, idempotency, reload cards and erasure."""

import re
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.services import conversations as svc
from ranker.services import erasure
from tests.conftest import BACKEND_DIR
from tests.fixtures.search.jobs_seed import add_job

ORIGIN = "http://localhost:3000"
NEW_TABLES = {
    "conversations",
    "messages",
    "user_memories",
    "memory_effects",
    "memory_source_guards",
}


def guest(client: TestClient) -> tuple[UUID, dict[str, str]]:
    client.cookies.clear()
    data = client.post(
        "/api/auth/guest", headers={"Origin": ORIGIN, "X-Guest-Bootstrap": "1"}
    ).json()
    return UUID(data["user"]["id"]), {"Origin": ORIGIN, "X-CSRF-Token": data["csrf_token"]}


def test_single_head_and_roundtrip(database_url: str) -> None:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    assert ScriptDirectory.from_config(cfg).get_heads() == ["0015"]
    command.downgrade(cfg, "0013")
    command.upgrade(cfg, "head")


@pytest.mark.usefixtures("clean_db")
async def test_duplicate_turn_key_stores_once(engine: AsyncEngine, client: TestClient) -> None:
    owner, _ = guest(client)
    key = uuid4()
    async with engine.begin() as conn:
        cid = await svc.create_conversation(conn, owner)
        first = await svc.append_message(conn, owner, cid, role="user", content="hi", turn_key=key)
        again = await svc.append_message(conn, owner, cid, role="user", content="hi", turn_key=key)
        await svc.append_message(conn, owner, cid, role="assistant", content="yo", turn_key=key)
    assert first == again
    async with engine.connect() as conn:
        assert await conn.scalar(text("SELECT count(*) FROM messages WHERE role='user'")) == 1
        assert await conn.scalar(text("SELECT count(*) FROM messages")) == 2
        assert await svc.count_user_messages(conn, owner, cid) == 1


@pytest.mark.usefixtures("clean_db")
async def test_memory_effect_field_check(engine: AsyncEngine, client: TestClient) -> None:
    owner, _ = guest(client)
    async with engine.begin() as conn:
        mid = await conn.scalar(
            text(
                "INSERT INTO user_memories(user_id,kind,content) "
                "VALUES (:o,'fact','x') RETURNING id"
            ),
            {"o": owner},
        )
    insert = text(
        "INSERT INTO memory_effects(memory_id,user_id,field,value_text,value_key) "
        "VALUES (:m,:o,:f,'a','a')"
    )
    async with engine.begin() as conn:
        await conn.execute(insert, {"m": mid, "o": owner, "f": "cities"})
    with pytest.raises(IntegrityError):
        async with engine.begin() as conn:
            await conn.execute(insert, {"m": mid, "o": owner, "f": "favourite_colour"})


async def _seed_owner(engine: AsyncEngine, owner: UUID) -> None:
    async with engine.begin() as conn:
        cid = await svc.create_conversation(conn, owner, "t")
        mid = await svc.append_message(
            conn, owner, cid, role="user", content="hello", turn_key=uuid4()
        )
        mem = await conn.scalar(
            text(
                "INSERT INTO user_memories(user_id,kind,content,source_message_id) "
                "VALUES (:o,'fact','x',:m) RETURNING id"
            ),
            {"o": owner, "m": mid},
        )
        await conn.execute(
            text(
                "INSERT INTO memory_effects(memory_id,user_id,field,value_int,value_key) "
                "VALUES (:mem,:o,'min_salary_inr_annual',1,'1')"
            ),
            {"mem": mem, "o": owner},
        )
        await conn.execute(
            text("INSERT INTO memory_source_guards(user_id,source_key) VALUES (:o,'h')"),
            {"o": owner},
        )


@pytest.mark.usefixtures("clean_db")
async def test_erase_clears_new_tables(engine: AsyncEngine, client: TestClient) -> None:
    a, _ = guest(client)
    b, _ = guest(client)
    await _seed_owner(engine, a)
    await _seed_owner(engine, b)
    assert NEW_TABLES <= erasure.OWNED_TABLES
    assert await erasure.erase(engine, a, uuid4())
    async with engine.connect() as conn:
        for table in NEW_TABLES:
            owners = (await conn.execute(text(f"SELECT user_id FROM {table}"))).scalars().all()  # noqa: S608
            assert owners == [b], table


@pytest.mark.usefixtures("clean_db")
async def test_two_guests_isolated(engine: AsyncEngine, client: TestClient) -> None:
    a, _ = guest(client)
    async with engine.begin() as conn:
        cid = await svc.create_conversation(conn, a, "mine")
    assert [c["id"] for c in client.get("/api/conversations").json()] == [str(cid)]
    _, hb = guest(client)
    assert client.get("/api/conversations").json() == []
    for r in (
        client.get(f"/api/conversations/{cid}"),
        client.delete(f"/api/conversations/{cid}", headers=hb),
    ):
        assert r.status_code == 404
        assert r.json()["error"]["code"] == "not_found"
    async with engine.connect() as conn:
        assert await svc.get_owned(conn, a, cid) is not None


@pytest.mark.usefixtures("clean_db")
async def test_list_newest_first(engine: AsyncEngine, client: TestClient) -> None:
    owner, _ = guest(client)
    async with engine.begin() as conn:
        old = await svc.create_conversation(conn, owner, "old")
    async with engine.begin() as conn:
        new = await svc.create_conversation(conn, owner, "new")
    async with engine.begin() as conn:
        await svc.append_message(conn, owner, old, role="user", content="bump", turn_key=uuid4())
    ids = [c["id"] for c in client.get("/api/conversations").json()]
    assert ids == [str(old), str(new)]


@pytest.mark.usefixtures("clean_db")
async def test_detail_resolves_markers_and_closed(engine: AsyncEngine, client: TestClient) -> None:
    owner, _ = guest(client)
    live = await add_job(engine, title="Live")
    dead = await add_job(engine, title="Dead")
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE jobs SET status='expired' WHERE id=:i"), {"i": dead})
        cid = await svc.create_conversation(conn, owner)
        key = uuid4()
        await svc.append_message(conn, owner, cid, role="user", content="find", turn_key=key)
        await svc.append_message(
            conn, owner, cid, role="tool", content="{}", turn_key=key, tool_calls={"name": "search"}
        )
        await svc.append_message(
            conn,
            owner,
            cid,
            role="assistant",
            content=f"Try [[job:{live}]] and [[job:{dead}]].",
            turn_key=key,
            cited_job_ids=[live, dead],
        )
    r = client.get(f"/api/conversations/{cid}")
    assert r.status_code == 200
    assert r.headers["cache-control"] == "private, no-store"
    body = r.json()
    assert [m["role"] for m in body["messages"]] == ["user", "assistant"]
    card_ids = {j["id"] for j in body["jobs"]}
    for m in body["messages"]:
        for marker in re.findall(r"\[\[job:(\d+)\]\]", m["content"]):
            assert int(marker) in card_ids
    assert body["closed_job_ids"] == [dead]
    assert {live, dead} == card_ids


@pytest.mark.usefixtures("clean_db")
async def test_delete_needs_csrf_and_cascades(engine: AsyncEngine, client: TestClient) -> None:
    owner, h = guest(client)
    async with engine.begin() as conn:
        cid = await svc.create_conversation(conn, owner)
        await svc.append_message(conn, owner, cid, role="user", content="x", turn_key=uuid4())
    url = f"/api/conversations/{cid}"
    assert client.delete(url, headers={"Origin": ORIGIN}).status_code == 403
    r = client.delete(url, headers=h)
    assert r.status_code == 204
    assert r.headers["cache-control"] == "private, no-store"
    async with engine.connect() as conn:
        assert await conn.scalar(text("SELECT count(*) FROM messages")) == 0
    assert client.get("/api/conversations").headers["cache-control"] == "private, no-store"
