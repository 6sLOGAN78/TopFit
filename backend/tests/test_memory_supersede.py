"""Newer memories replace the ones they contradict, and the old rows stay for audit (MEM-04)."""

from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.services import memory
from tests.test_memory_effects import add, approve, forget, prefs, put
from tests.test_memory_tasks import extract, found, op, pref, say, scalar

pytestmark = pytest.mark.usefixtures("clean_db")
SALARY = "min_salary_inr_annual"


async def active(engine: AsyncEngine, owner: UUID) -> list[memory.MemoryView]:
    async with engine.connect() as conn:
        return await memory.list_memories(conn, owner)


async def successor(engine: AsyncEngine, memory_id: int | None) -> int | None:
    async with engine.connect() as conn:
        sql = text("SELECT superseded_by FROM user_memories WHERE id=:id")
        return await conn.scalar(sql, {"id": memory_id})


async def test_remote_only_then_hybrid_is_fine(client: TestClient, engine: AsyncEngine) -> None:
    owner, _ = approve(client)
    old = await add(engine, owner, ("remote_types", "remote"), ("cities", "Pune"))
    _, mid = await say(engine, owner, "Actually hybrid is fine too")
    # The chat tool stores what the message says before extraction runs.
    async with engine.begin() as conn:
        await memory.add_memory(
            conn,
            owner,
            kind="preference",
            content="Prefers hybrid work",
            source_message_id=mid,
            source_key="tool",
            effects=[memory.PreferenceEffect("remote_types", "hybrid")],
        )
    seen: list[Any] = []

    def respond(messages: list[Any]) -> Any:
        seen.append(messages[0]["content"])
        values = pref(remote_types=["remote", "hybrid"])
        return found(op("Remote or hybrid is fine", values, "preference", "update", old))

    assert await extract(engine, owner, mid, respond) == 1
    assert "Prefers hybrid work" not in seen[0]  # this message's own memory is not an older one
    (now,) = await active(engine, owner)
    # Pune was not contradicted, so the new memory takes it over and says so.
    assert now.content == "Remote or hybrid is fine; Prefers to work in Pune"
    assert prefs(client).remote_types == ["remote", "hybrid"]
    assert prefs(client).cities == ["Pune"]
    assert await successor(engine, old) == now.id
    assert await scalar(engine, "SELECT count(*) FROM user_memories") == 3
    assert await extract(engine, owner, mid, respond) == 0
    # Forgetting it forgets the whole chain.
    assert await forget(engine, owner, now.id)
    assert await scalar(engine, "SELECT count(*) FROM user_memories") == 0
    assert prefs(client).remote_types == prefs(client).cities == []


async def test_salary_and_industry_conflicts_need_no_model(
    client: TestClient, engine: AsyncEngine
) -> None:
    owner, _ = approve(client)
    first = await add(engine, owner, (SALARY, 1_000_000), ("cities", "Pune"))
    avoided = await add(engine, owner, ("exclude_industries", "fintech"))
    untouched = await add(engine, owner, ("must_have_skills", "Rust"))
    second = await add(engine, owner, (SALARY, 1_500_000), ("include_industries", "Fintech"))
    assert await successor(engine, first) == await successor(engine, avoided) == second
    assert {m.id for m in await active(engine, owner)} == {untouched, second}
    now = prefs(client)
    assert (now.min_salary_inr_annual, now.cities) == (1_500_000, ["Pune"])
    assert (now.include_industries, now.exclude_industries) == (["Fintech"], [])


async def test_a_dropped_wish_leaves_a_note_and_the_other_facts(
    client: TestClient, engine: AsyncEngine
) -> None:
    owner, _ = approve(client)
    old = await add(engine, owner, ("remote_types", "remote"), ("must_have_skills", "Rust"))
    _, mid = await say(engine, owner, "I no longer need remote")
    drop = op(
        "No longer needs remote work", pref(remote_types=["remote"]), "preference", "delete", old
    )
    # The patch repeats the dropped value, which must not bring it back.
    result = found(drop, patch=pref(remote_types=["remote"]))
    assert await extract(engine, owner, mid, result) == 1
    (now,) = await active(engine, owner)
    assert now.content == "No longer needs remote work; Wants to use Rust"
    assert (prefs(client).remote_types, prefs(client).must_have_skills) == ([], ["Rust"])
    assert await successor(engine, old) == now.id


async def test_careless_model_answers_lose_nothing(client: TestClient, engine: AsyncEngine) -> None:
    owner, _ = approve(client)
    old = await add(engine, owner, ("cities", "Pune"))
    _, mid = await say(engine, owner, "I moved")
    wrong = op("No longer wants Delhi", pref(cities=["Delhi"]), action="delete", memory_id=old)
    assert await extract(engine, owner, mid, found(wrong)) == 0
    _, mid = await say(engine, owner, "I moved again")
    bare = op("Moved house", action="update", memory_id=old)
    assert await extract(engine, owner, mid, found(bare)) == 1
    assert prefs(client).cities == ["Pune"]


async def test_at_most_three_memories_are_replaced(client: TestClient, engine: AsyncEngine) -> None:
    owner, _ = approve(client)
    cities = ["Pune", "Delhi", "Mumbai", "Chennai", "Jaipur"]
    old = [await add(engine, owner, ("cities", city)) for city in cities]
    _, mid = await say(engine, owner, "Forget all cities")
    drops = [op("No longer wants it", action="delete", memory_id=i) for i in old]
    assert await extract(engine, owner, mid, found(*drops)) == 3
    assert prefs(client).cities == ["Chennai", "Jaipur"]


async def test_memory_replaced_while_the_model_was_thinking(
    client: TestClient, engine: AsyncEngine
) -> None:
    owner, _ = approve(client)
    old = await add(engine, owner, (SALARY, 1_000_000))
    _, mid = await say(engine, owner, "At least 20 LPA now")
    assert old is not None
    newer = await add(engine, owner, (SALARY, 1_800_000))
    stale = op("Wants 20 LPA", pref(min_salary_inr_annual=2_000_000), "goal", "update", old)
    assert await extract(engine, owner, mid, found(stale)) == 1
    assert await successor(engine, old) == newer
    assert prefs(client).min_salary_inr_annual == 2_000_000


async def test_what_the_user_typed_or_removed_is_respected(
    client: TestClient, engine: AsyncEngine
) -> None:
    owner, headers = approve(client, {"cities": ["Goa"]})
    old = await add(engine, owner, ("cities", "Pune"), ("cities", "Delhi"), ("seniority", "mid"))
    put(client, headers, preferences={"cities": ["Goa", "Delhi"]})  # removes Pune
    _, mid = await say(engine, owner, "Open to senior roles")
    new = op("Mid or senior", pref(seniority=["mid", "senior"]), "goal", "update", old)
    assert await extract(engine, owner, mid, found(new)) == 1
    assert prefs(client).cities == ["Goa", "Delhi"]
    assert prefs(client).seniority == ["mid", "senior"]


async def test_memory_deleted_while_the_model_was_thinking_stays_deleted(
    client: TestClient, engine: AsyncEngine
) -> None:
    owner, headers = approve(client)
    old = await add(engine, owner, ("remote_types", "remote"))
    _, mid = await say(engine, owner, "Hybrid is fine too")
    calls: list[str] = []

    def respond(messages: list[Any]) -> Any:
        calls.append(messages[0]["content"])
        if len(calls) > 1:
            return found(op("Hybrid is fine", pref(remote_types=["hybrid"])))
        assert client.delete(f"/api/memory/{old}", headers=headers).status_code == 204
        both = pref(remote_types=["remote", "hybrid"])
        return found(op("Remote or hybrid", both, "preference", "update", old))

    assert await extract(engine, owner, mid, respond) == 1
    assert "remote" in calls[0] and '"memories": []' in calls[1]
    assert prefs(client).remote_types == ["hybrid"]
