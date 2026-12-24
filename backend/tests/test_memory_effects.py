"""Typed, reversible memory effects over every ranking-relevant preference field."""

from datetime import date
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.llm.schemas import StructuredPref, lint_schema
from ranker.services import conversations, interactions, memory, recommendations
from ranker.services.company_tags import CompanyTag, CompanyTags
from ranker.services.memory import PreferenceEffect
from ranker.services.profile_models import Preferences
from tests.fixtures.search.jobs_seed import add_job

ORIGIN = "http://localhost:3000"
FIELDS = list(Preferences.model_fields)
VALUES: dict[str, str | int] = {
    "target_roles": "platform engineer",
    "cities": "Pune",
    "remote_types": "remote",
    "employment_types": "internship",
    "min_salary_inr_annual": 1_500_000,
    "seniority": "senior",
    "include_industries": "ai",
    "exclude_industries": "fintech",
    "avoid_company_stages": "early",
    "must_have_skills": "Rust",
    "disliked_companies": "Acme",
}


def approve(
    client: TestClient, preferences: dict[str, Any] | None = None
) -> tuple[UUID, dict[str, str]]:
    client.cookies.clear()
    data = client.post(
        "/api/auth/guest", headers={"Origin": ORIGIN, "X-Guest-Bootstrap": "1"}
    ).json()
    headers = {"Origin": ORIGIN, "X-CSRF-Token": data["csrf_token"]}
    put(
        client,
        headers,
        profile={"skills": ["python"], "seniority": "mid", "primary_roles": ["backend"]},
        preferences=preferences or {"target_roles": ["backend"]},
    )
    return UUID(data["user"]["id"]), headers


def put(client: TestClient, headers: dict[str, str], **body: Any) -> dict[str, Any]:
    response = client.put("/api/profile", headers=headers, json=body)
    assert response.status_code == 200, response.text
    return response.json()


def prefs(client: TestClient) -> Preferences:
    return Preferences.model_validate(client.get("/api/profile").json()["preferences"])


async def stored_hash(engine: AsyncEngine, owner: UUID) -> str | None:
    async with engine.connect() as conn:
        return await conn.scalar(
            text("SELECT profile_hash FROM user_profiles WHERE user_id=:o"), {"o": owner}
        )


async def add(
    engine: AsyncEngine, owner: UUID, *effects: tuple[str, Any], key: str | None = None
) -> int | None:
    async with engine.begin() as conn:
        return await memory.add_memory(
            conn,
            owner,
            kind="preference",
            content="memory",
            source_message_id=None,
            source_key=key or str(uuid4()),
            effects=[PreferenceEffect(f, v) for f, v in effects],  # pyright: ignore[reportArgumentType]
        )


async def forget(engine: AsyncEngine, owner: UUID, memory_id: int | None) -> bool:
    assert memory_id is not None
    async with engine.begin() as conn:
        return await memory.delete_memory(conn, owner, memory_id)


def test_structured_pref_covers_every_preference_field() -> None:
    assert lint_schema(StructuredPref) == []
    assert set(StructuredPref.model_fields) == set(Preferences.model_fields) == set(VALUES)
    assert len(FIELDS) == 11
    patch = StructuredPref.model_validate(
        {f: VALUES[f] if f == "min_salary_inr_annual" else [VALUES[f]] for f in FIELDS}
    )
    effects = memory.structured_to_effects(patch)
    assert {(e.field, e.value) for e in effects} == set(VALUES.items())
    empty = StructuredPref.model_validate(
        {f: None if f == "min_salary_inr_annual" else [] for f in FIELDS}
    )
    assert memory.structured_to_effects(empty) == []


@pytest.mark.usefixtures("clean_db")
@pytest.mark.parametrize("field", FIELDS)
async def test_add_then_delete_restores_baseline(
    field: str, client: TestClient, engine: AsyncEngine
) -> None:
    owner, _ = approve(client)
    baseline, base_hash = prefs(client), await stored_hash(engine, owner)

    mid = await add(engine, owner, (field, VALUES[field]))
    changed = prefs(client)
    assert changed != baseline
    assert getattr(changed, field) != getattr(baseline, field)
    assert await stored_hash(engine, owner) != base_hash

    assert await forget(engine, owner, mid)
    assert prefs(client) == baseline
    assert await stored_hash(engine, owner) == base_hash


@pytest.mark.usefixtures("clean_db")
async def test_load_feedback_reflects_active_effect(
    client: TestClient, engine: AsyncEngine
) -> None:
    owner, _ = approve(client)

    async def preference_hash() -> str:
        async with engine.connect() as conn:
            return (await interactions.load_feedback(conn, owner)).preference_hash

    before = await preference_hash()
    mid = await add(engine, owner, ("exclude_industries", "fintech"))
    assert await preference_hash() != before
    await forget(engine, owner, mid)
    assert await preference_hash() == before


@pytest.mark.usefixtures("clean_db")
async def test_memory_applies_to_owner_without_profile_row(
    client: TestClient, engine: AsyncEngine
) -> None:
    client.cookies.clear()
    owner = UUID(
        client.post("/api/auth/guest", headers={"Origin": ORIGIN, "X-Guest-Bootstrap": "1"}).json()[
            "user"
        ]["id"]
    )
    await add(engine, owner, ("cities", "Pune"))
    assert prefs(client).cities == ["Pune"]
    async with engine.connect() as conn:
        context = await recommendations.load_context(engine, owner, "fake")
        assert (await interactions.load_feedback(conn, owner)).preference_hash
    assert context.prefs.cities == ["Pune"]


def _tags(**companies: tuple[str | None, str]) -> CompanyTags:
    return CompanyTags(
        version=1,
        companies={
            name: CompanyTag.model_validate(
                {
                    "industry": industry,
                    "stage": stage,
                    "source": "https://example.com",
                    "reviewed_on": date(2026, 12, 1),
                }
            )
            for name, (industry, stage) in companies.items()
        },
    )


async def _order_reverts(
    client: TestClient,
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    effect: tuple[str, str],
    tag: tuple[str | None, str],
) -> None:
    tags = _tags(tagged=tag)
    monkeypatch.setattr(recommendations, "company_tags", lambda: tags)
    job: dict[str, Any] = dict(
        title="Backend Engineer", skills=["Python"], seniority="mid", embed_text="backend"
    )
    tagged = await add_job(engine, company="Tagged", posted_days_ago=1, **job)
    neutral = await add_job(engine, company="Neutral", posted_days_ago=4, **job)
    owner, _ = approve(client)

    def order() -> list[int]:
        return [i["id"] for i in client.get("/api/recommendations").json()["items"]]

    baseline = order()
    assert baseline == [tagged, neutral]
    mid = await add(engine, owner, effect)
    assert order() == [neutral, tagged]
    await forget(engine, owner, mid)
    assert order() == baseline


@pytest.mark.usefixtures("clean_db")
async def test_no_fintech_memory_delete_restores_order(
    client: TestClient, engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _order_reverts(
        client, engine, monkeypatch, ("exclude_industries", "fintech"), ("fintech", "unknown")
    )


@pytest.mark.usefixtures("clean_db")
async def test_exclusion_uses_the_industry_stored_on_the_job(
    client: TestClient, engine: AsyncEngine
) -> None:
    """Razorpay has no reviewed tag, and "payments" is another word for fintech."""
    job: dict[str, Any] = dict(
        title="Backend Engineer", skills=["Python"], seniority="mid", embed_text="backend"
    )
    fintech = await add_job(engine, company="Razorpay", posted_days_ago=1, **job)
    other = await add_job(engine, company="Neutral", posted_days_ago=4, **job)
    async with engine.begin() as conn:
        for job_id, industry in ((fintech, "fintech"), (other, "other")):
            await conn.execute(
                text("UPDATE jobs SET industry=:industry WHERE id=:id"),
                {"industry": industry, "id": job_id},
            )
    owner, _ = approve(client)

    def order() -> list[int]:
        return [i["id"] for i in client.get("/api/recommendations").json()["items"]]

    assert order() == [fintech, other]
    await add(engine, owner, ("exclude_industries", "payments"))
    assert order() == [other, fintech]


@pytest.mark.usefixtures("clean_db")
async def test_no_early_stage_memory_delete_restores_order(
    client: TestClient, engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _order_reverts(
        client, engine, monkeypatch, ("avoid_company_stages", "early"), (None, "early")
    )


@pytest.mark.usefixtures("clean_db")
async def test_later_explicit_edit_survives_delete(client: TestClient, engine: AsyncEngine) -> None:
    owner, headers = approve(client)
    mid = await add(engine, owner, ("exclude_industries", "fintech"))
    view = put(client, headers, preferences={"cities": ["Pune"]})
    assert view["preferences"]["exclude_industries"] == ["fintech"]
    await forget(engine, owner, mid)
    assert prefs(client).cities == ["Pune"]
    assert prefs(client).exclude_industries == []


@pytest.mark.usefixtures("clean_db")
async def test_full_form_resubmit_keeps_values_effect_owned(
    client: TestClient, engine: AsyncEngine
) -> None:
    owner, headers = approve(
        client,
        {"cities": ["Delhi"], "exclude_industries": ["gaming"], "min_salary_inr_annual": 900000},
    )
    baseline, base_hash = prefs(client), await stored_hash(engine, owner)
    mid = await add(
        engine,
        owner,
        ("exclude_industries", "fintech"),
        ("cities", "Pune"),
        ("must_have_skills", "golang"),
        ("min_salary_inr_annual", 1_500_000),
    )
    put(client, headers, preferences=prefs(client).model_dump())
    await forget(engine, owner, mid)
    assert prefs(client) == baseline
    assert await stored_hash(engine, owner) == base_hash


@pytest.mark.usefixtures("clean_db")
async def test_explicit_removal_overrides_effect(client: TestClient, engine: AsyncEngine) -> None:
    owner, headers = approve(client, {"exclude_industries": ["gaming"]})
    mid = await add(engine, owner, ("exclude_industries", "Fintech"))
    view = put(client, headers, preferences={"exclude_industries": ["gaming"]})
    assert view["preferences"]["exclude_industries"] == ["gaming"]
    async with engine.connect() as conn:
        assert await conn.scalar(text("SELECT overridden_at IS NOT NULL FROM memory_effects"))
    after = prefs(client)
    await forget(engine, owner, mid)
    assert prefs(client) == after


@pytest.mark.usefixtures("clean_db")
async def test_clearing_preferences_overrides_effects(
    client: TestClient, engine: AsyncEngine
) -> None:
    owner, headers = approve(client)
    await add(engine, owner, ("cities", "Pune"), ("min_salary_inr_annual", 5))
    put(client, headers, preferences=None)
    assert prefs(client) == Preferences()


@pytest.mark.usefixtures("clean_db")
async def test_reconcile_updates_stored_hash(client: TestClient, engine: AsyncEngine) -> None:
    owner, _ = approve(client)
    await add(engine, owner, ("cities", "Pune"))
    before = await stored_hash(engine, owner)
    baseline = Preferences(target_roles=["backend"])
    async with engine.begin() as conn:
        stored = await memory.reconcile_explicit_edit(conn, owner, baseline, baseline)
    assert stored == baseline
    assert await stored_hash(engine, owner) != before


@pytest.mark.usefixtures("clean_db")
async def test_replayed_source_key_writes_nothing(client: TestClient, engine: AsyncEngine) -> None:
    owner, _ = approve(client)
    mid = await add(engine, owner, ("cities", "Pune"), key="same")
    assert mid is not None
    assert await add(engine, owner, ("cities", "Delhi"), key="same") is None
    await forget(engine, owner, mid)
    base_hash = await stored_hash(engine, owner)
    assert await add(engine, owner, ("cities", "Pune"), key="same") is None
    assert await stored_hash(engine, owner) == base_hash
    async with engine.connect() as conn:
        assert await conn.scalar(text("SELECT count(*) FROM user_memories")) == 0
        assert await conn.scalar(text("SELECT count(*) FROM memory_effects")) == 0
        keys = (await conn.execute(text("SELECT source_key FROM memory_source_guards"))).scalars()
        assert [len(k) for k in keys] == [64]


@pytest.mark.usefixtures("clean_db")
async def test_newest_salary_replaces_the_older_one(
    client: TestClient, engine: AsyncEngine
) -> None:
    owner, _ = approve(client, {"min_salary_inr_annual": 100})
    first = await add(engine, owner, ("min_salary_inr_annual", 200))
    second = await add(engine, owner, ("min_salary_inr_annual", 300))
    assert prefs(client).min_salary_inr_annual == 300
    assert not await forget(engine, owner, first)  # superseded, so no longer listed
    await forget(engine, owner, second)
    assert prefs(client).min_salary_inr_annual == 100


@pytest.mark.usefixtures("clean_db")
async def test_explicit_salary_beats_every_active_effect(
    client: TestClient, engine: AsyncEngine
) -> None:
    owner, headers = approve(client)
    await add(engine, owner, ("min_salary_inr_annual", 200))
    await add(engine, owner, ("min_salary_inr_annual", 300))
    view = put(client, headers, preferences={"min_salary_inr_annual": 250})
    assert view["preferences"]["min_salary_inr_annual"] == 250
    await add(engine, owner, ("min_salary_inr_annual", 400))
    assert prefs(client).min_salary_inr_annual == 400


@pytest.mark.usefixtures("clean_db")
async def test_invalid_effects_dropped_and_city_cap_holds(
    client: TestClient, engine: AsyncEngine
) -> None:
    cities = [f"City {i}" for i in range(10)]
    owner, headers = approve(client, {"cities": cities})
    await add(
        engine,
        owner,
        ("remote_types", "moon"),
        ("min_salary_inr_annual", -1),
        ("target_roles", "   "),
        ("disliked_companies", "a\x00b"),
        ("cities", "Pune"),
    )
    assert prefs(client).cities == cities
    put(client, headers, preferences={"target_roles": ["sre"]})
    async with engine.connect() as conn:
        rows = (await conn.execute(text("SELECT field,overridden_at FROM memory_effects"))).all()
    assert [tuple(r) for r in rows] == [("cities", None)]


@pytest.mark.usefixtures("clean_db")
async def test_list_and_delete_are_owner_scoped(client: TestClient, engine: AsyncEngine) -> None:
    a, _ = approve(client)
    b, _ = approve(client)
    async with engine.begin() as conn:
        cid = await conversations.create_conversation(conn, a)
        await conn.execute(
            text("UPDATE conversations SET summary='s', summary_through_message_id=1")
        )
    old = await add(engine, a, ("cities", "Delhi"))
    mid = await add(engine, a, ("cities", "Pune"))
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE user_memories SET superseded_by=:new WHERE id=:old"),
            {"new": mid, "old": old},
        )
    newer = await add(engine, a, ("target_roles", "sre"))
    async with engine.connect() as conn:
        listed = await memory.list_memories(conn, a)
        assert [m.id for m in listed] == [newer, mid]
        assert [(e.field, e.value) for e in listed[1].effects] == [("cities", "Pune")]
        assert [m.id for m in await memory.list_memories(conn, a, limit=1)] == [newer]
        assert await memory.list_memories(conn, b) == []
    assert not await forget(engine, b, mid)
    async with engine.connect() as conn:
        assert await conn.scalar(text("SELECT summary FROM conversations")) == "s"
    assert await forget(engine, a, mid)
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT summary,summary_through_message_id FROM conversations WHERE id=:i"),
                {"i": cid},
            )
        ).one()
        assert tuple(row) == (None, None)
        assert [m.id for m in await memory.list_memories(conn, a)] == [newer]
        assert await conn.scalar(text("SELECT count(*) FROM user_memories")) == 1


@pytest.mark.usefixtures("clean_db")
async def test_memory_api_lists_and_deletes_only_own(
    client: TestClient, engine: AsyncEngine
) -> None:
    a, ha = approve(client)
    a_cookies = dict(client.cookies)
    baseline = prefs(client)
    old = await add(engine, a, ("cities", "Pune"))
    new = await add(engine, a, ("min_salary_inr_annual", 500))

    _, hb = approve(client)
    assert client.get("/api/memory").json() == []
    response = client.delete(f"/api/memory/{old}", headers=hb)
    body = response.json()
    assert response.status_code == 404 and body["error"]["code"] == "not_found"

    client.cookies.clear()
    client.cookies.update(a_cookies)
    listed = client.get("/api/memory")
    assert listed.headers["cache-control"] == "private, no-store"
    assert [m["id"] for m in listed.json()] == [new, old]
    assert listed.json()[0]["effects"] == [{"field": "min_salary_inr_annual", "value": 500}]
    assert listed.json()[1]["effects"] == [{"field": "cities", "value": "Pune"}]
    assert client.delete(f"/api/memory/{old}", headers={"Origin": ORIGIN}).status_code == 403
    assert len(client.get("/api/memory").json()) == 2

    for memory_id in (old, new):
        deleted = client.delete(f"/api/memory/{memory_id}", headers=ha)
        assert deleted.status_code == 204
        assert deleted.headers["cache-control"] == "private, no-store"
    assert client.get("/api/memory").json() == []
    assert prefs(client) == baseline
    assert client.delete(f"/api/memory/{old}", headers=ha).status_code == 404


@pytest.mark.usefixtures("clean_db")
async def test_memory_api_needs_a_session(client: TestClient) -> None:
    client.cookies.clear()
    assert client.get("/api/memory").status_code == 401


@pytest.mark.usefixtures("clean_db")
@pytest.mark.parametrize("approved", [True, False])
async def test_avoided_stages_work_without_a_reviewed_company_tag(
    approved: bool, client: TestClient, engine: AsyncEngine
) -> None:
    """The stage comes from the job, or from a posting that calls its company early-stage."""
    if approved:
        owner, _ = approve(client)
    else:
        client.cookies.clear()
        headers = {"Origin": ORIGIN, "X-Guest-Bootstrap": "1"}
        owner = UUID(client.post("/api/auth/guest", headers=headers).json()["user"]["id"])
    job: dict[str, Any] = dict(skills=["Python"], seniority="mid", embed_text="backend")
    title = "Backend Engineer"
    late = await add_job(engine, company="Bigco", title=title, posted_days_ago=1, **job)
    startup = await add_job(
        engine,
        company="Tinyco",
        title=title,
        description="We are an early-stage startup building robots.",
        posted_days_ago=2,
        **job,
    )
    wants = await add_job(
        engine,
        company="Oldco",
        title=title,
        description="Experience at an early-stage startup is a plus.",
        posted_days_ago=4,
        **job,
    )
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE jobs SET company_stage='late' WHERE id=:i"), {"i": late})

    async def order() -> list[int]:
        response = client.get("/api/jobs/search", params={"q": "backend engineer python"})
        assert response.status_code == 200, response.text
        return [i["id"] for i in response.json()["items"]]

    assert set(await order()) == {late, startup, wants}
    mid = await add(engine, owner, ("avoid_company_stages", "early"))
    assert (await order())[-1] == startup
    await forget(engine, owner, mid)
    await add(engine, owner, ("avoid_company_stages", "late"))
    assert (await order())[-1] == late
