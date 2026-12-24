"""Comparison, saved jobs, recommendations and the profile in chat (AGENT-07, PROF-05)."""

import json
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.agent.events import Done, Jobs
from ranker.agent.intent import stated_profile, wants_profile
from ranker.agent.schemas import UpdateProfileArgs
from ranker.embeddings.embedder import FakeEmbedder
from ranker.services import conversations, profiles
from ranker.services.profile_models import ProfilePatch, ProfileUpdate
from tests.fixtures.search.jobs_seed import add_job
from tests.test_agent_turn import (
    Scripted,
    bengaluru_job,
    body,
    call,
    calls,
    cards,
    executor,
    failed,
    job_payloads,
    new_owner,
    one,
    rows,
    run,
    says,
    searching,
)
from tests.test_memory_effects import ORIGIN

pytestmark = pytest.mark.usefixtures("clean_db")


def facts(**values: Any) -> dict[str, Any]:
    empty = {"skills": [], "years_experience": None, "seniority": None, "primary_roles": []}
    return {**empty, "location": None, **values}


def stated(messages: str | list[str], **values: Any) -> dict[str, Any]:
    said = [messages] if isinstance(messages, str) else messages
    kept = stated_profile(UpdateProfileArgs.model_validate(facts(**values)), said)
    return {k: v for k, v in kept.model_dump().items() if v not in (None, [])}


# ---- what counts as stated ----


@pytest.mark.parametrize(
    ("said", "values"),
    [
        ("I know Python and SQL", {"skills": ["Python", "SQL"]}),
        ("Python, Django", {"skills": ["Python", "Django"]}),
        ("I'm a Python developer looking for remote roles", {"skills": ["Python"]}),
        ("can you build my profile? I know golang", {"skills": ["Go"]}),
        ("I know Python, can you build my profile?", {"skills": ["Python"]}),
        ("can you build my profile: I have 3 years in Python", {"years_experience": 3}),
        ("I want remote work, and I know Rust", {"skills": ["Rust"]}),
        ("3.5 yrs", {"years_experience": 3.5}),
        ("Go, Rust", {"skills": ["Go", "Rust"]}),
        ("4", {"years_experience": 4}),
        ("three years at a startup", {"years_experience": 3}),
        ("one and a half years", {"years_experience": 1.5}),
        ("18 months", {"years_experience": 1.5}),
        ("I'm a fresher", {"years_experience": 0, "seniority": "junior"}),
        ("I'm a senior backend engineer", {"seniority": "senior"}),
        ("my current role is backend developer", {"primary_roles": ["Backend Developer"]}),
        ("I live in Bangalore", {"location": "Bengaluru"}),
        ("Pune", {"location": "Pune"}),
    ],
)
def test_facts_the_user_stated(said: str, values: dict[str, Any]) -> None:
    assert stated(said, **values) == values


@pytest.mark.parametrize(
    ("said", "values"),
    [
        ("show me Python jobs", {"skills": ["Python"]}),
        ("remote Python jobs", {"skills": ["Python"]}),
        ("I want to learn Rust", {"skills": ["Rust"]}),
        (
            "I'm looking for backend roles in Pune",
            {"location": "Pune", "primary_roles": ["Backend"]},
        ),
        ("I go to college", {"skills": ["Go"]}),
        ("I don't know Java", {"skills": ["Java"]}),
        ("is Python enough?", {"skills": ["Python"]}),
        ("my friend knows Python", {"skills": ["Python"]}),
        ("I know Python, but don't save that to my profile", {"skills": ["Python"]}),
        ("I'm 25 years old", {"years_experience": 25}),
        ("jobs that need 3 years of experience", {"years_experience": 3}),
        ("3 years of Java and 2 years of Python", {"years_experience": 5}),
        ("I know Python", {"skills": ["Django"], "seniority": "senior", "years_experience": 5}),
    ],
)
def test_wishes_questions_and_guesses_are_not_facts(said: str, values: dict[str, Any]) -> None:
    assert stated(said, **values) == {}


def test_the_newest_statement_wins_and_a_wish_changes_nothing() -> None:
    said = [
        "I know Python and Java, 3 years",
        "Actually I don't know Java. 4 years",
        "find Python jobs",
    ]
    assert stated(said, skills=["Python", "Java"], years_experience=3) == {"skills": ["Python"]}
    assert stated(said, years_experience=4) == {"years_experience": 4}


def test_a_refusal_covers_everything_said_before_it() -> None:
    said = ["I know Python", "don't save that to my profile", "I know Django"]
    assert stated(said, skills=["Python", "Django"]) == {"skills": ["Django"]}
    assert stated(said[:2], skills=["Python"]) == {}


def test_wants_profile() -> None:
    assert wants_profile("Can you build my profile?") and wants_profile("I don't have a resume")
    assert not wants_profile("python jobs in Pune") and not wants_profile("save my job")


# ---- update_profile ----


async def test_profile_is_built_from_the_whole_chat_and_changes_the_feed(
    client: TestClient, engine: AsyncEngine
) -> None:
    client.post("/api/auth/guest", headers={"Origin": ORIGIN, "X-Guest-Bootstrap": "1"})
    owner = await one(engine, "SELECT id FROM users")
    assert isinstance(owner, UUID)
    python = await bengaluru_job(engine)
    await add_job(engine, title="Pastry Chef", skills=[])
    assert client.get("/api/recommendations").status_code == 409

    async def turn(message: str, args: dict[str, Any], conversation: UUID | None) -> Any:
        provider = Scripted(calls(("update_profile", facts(**args))), says("Noted."))
        events = await run(engine, provider, owner, message, conversation)
        done = events[-1]
        assert isinstance(done, Done)
        result = provider.requests[1]["messages"][-1]["content"][0]
        return done.conversation_id, result

    cid, result = await turn(
        "build my profile, I'm a backend developer", {"primary_roles": ["backend developer"]}, None
    )
    assert result["is_error"] and "years of experience" in result["content"]
    everything = {
        "primary_roles": ["backend developer"],
        "years_experience": 3,
        "skills": ["Python", "AWS"],
    }
    _, result = await turn("3 years, mostly Python", everything, cid)
    answer = json.loads(result["content"])
    assert answer["saved"]["skills"] == ["Python"] and answer["saved"]["seniority"] == "mid"
    assert "estimated" in answer["note"] and "skills" in answer["not_saved"]
    assert answer["missing"] == ["location"]

    shown = client.get("/api/profile").json()["profile"]
    assert (shown["skills"], shown["years_experience"]) == (["python"], 3)
    assert shown["primary_roles"] == ["backend developer"]
    assert client.get("/api/recommendations").json()["items"][0]["id"] == python


async def test_resume_profile_is_extended_never_cleared(engine: AsyncEngine) -> None:
    owner = await new_owner(engine)
    stored = ProfilePatch(
        full_name="Test Person",
        headline="Engineer",
        years_experience=5,
        seniority="senior",
        skills=["Python", "underwater basket weaving"],
        primary_roles=["Backend Engineer"],
        location="Pune",
    )
    ex = await executor(engine, owner, "I also know Django and falconry, and I live in Delhi")
    await profiles.update_profile(
        engine, owner, ProfileUpdate(profile=stored), FakeEmbedder(), "fake"
    )
    args = facts(skills=["Django", "falconry"], location="Delhi")
    outcome = await ex.execute(call("update_profile", args))
    assert outcome.wrote and "falconry" in json.loads(body(outcome))["unknown_skills"]
    view = await profiles.get_profile(engine, owner)
    assert view.profile is not None
    assert view.profile.skills == ["django", "python"]
    assert view.skills_unmapped == ["underwater basket weaving", "falconry"]
    assert view.profile.full_name == "Test Person" and view.profile.years_experience == 5
    assert view.profile.location == "Delhi" and view.profile.primary_roles == ["Backend Engineer"]


async def test_other_chats_and_bad_values_cannot_fill_a_profile(engine: AsyncEngine) -> None:
    owner = await new_owner(engine)
    await executor(engine, owner, "I know Python, 3 years")  # another conversation
    ex = await executor(engine, owner, "hello")
    outcome = await ex.execute(call("update_profile", facts(skills=["Python"], years_experience=3)))
    assert failed(outcome) and not outcome.wrote
    for bad in (facts(years_experience=99), facts(skills=["x" * 101]), facts(skills=["x"] * 41)):
        assert failed(await ex.execute(call("update_profile", bad)))
    assert await one(engine, "SELECT count(*) FROM user_profiles") == 0


async def test_an_old_message_cannot_undo_an_edit_on_the_profile_page(
    engine: AsyncEngine,
) -> None:
    owner = await new_owner(engine)
    provider = Scripted(
        calls(("update_profile", facts(skills=["Python", "Django"], years_experience=3))),
        says("Stored."),
        calls(("update_profile", facts(skills=["Django", "SQL"], years_experience=3))),
        says("Stored."),
    )
    events = await run(engine, provider, owner, "I know Python and Django, 3 years")
    done = events[-1]
    assert isinstance(done, Done)
    edit = ProfileUpdate(profile=ProfilePatch(skills=["Python"], years_experience=6))
    await profiles.update_profile(engine, owner, edit, FakeEmbedder(), "fake")
    await run(engine, provider, owner, "I also know SQL", done.conversation_id)
    view = await profiles.get_profile(engine, owner)
    assert view.profile is not None and view.profile.years_experience == 6
    assert sorted(view.profile.skills) == ["python", "sql"]


async def test_an_unrelated_message_starts_no_profile(engine: AsyncEngine) -> None:
    owner = await new_owner(engine)
    args = facts(skills=["Python"], years_experience=3)
    provider = Scripted(says("Noted."), calls(("update_profile", args)), says("Here."))
    events = await run(engine, provider, owner, "I know Python, 3 years")
    done = events[-1]
    assert isinstance(done, Done)
    await run(engine, provider, owner, "show me jobs in Pune", done.conversation_id)
    assert await one(engine, "SELECT count(*) FROM user_profiles") == 0


# ---- compare, saved, recommendations ----


async def test_comparison_is_live_replayed_and_stored(engine: AsyncEngine) -> None:
    owner = await new_owner(engine)
    first = await bengaluru_job(engine)
    second = await bengaluru_job(engine, "Python Developer")
    third = await bengaluru_job(engine, "Python Lead")
    provider = Scripted(
        calls(searching()),
        says(f"Found [[job:{first}]] [[job:{second}]] [[job:{third}]]"),
        calls(("compare_jobs", {"job_ids": [second, first]})),
        says("They pay the same."),
    )
    events = await run(engine, provider, owner, "python jobs")
    done = events[-1]
    assert isinstance(done, Done)
    assert next(e for e in events if isinstance(e, Jobs)).compared == []
    compared = await run(engine, provider, owner, "compare two", done.conversation_id)
    jobs = next(e for e in compared if isinstance(e, Jobs))
    # The reply names neither job, yet both have a card and the table keeps the asked order.
    assert jobs.compared == cards(compared) == [second, first]
    reply = compared[-1]
    assert isinstance(reply, Done)

    async with engine.connect() as conn:
        detail = await conversations.get_detail(conn, owner, done.conversation_id)
    assert detail is not None
    assert [m.compared_job_ids for m in detail.messages] == [[], [], [], [second, first]]
    key = (await rows(engine, "SELECT turn_key FROM messages ORDER BY id DESC LIMIT 1"))[0]
    again = await run(
        engine, provider, owner, "compare two", done.conversation_id, turn_key=key["turn_key"]
    )
    assert next(e for e in again if isinstance(e, Jobs)).compared == [second, first]


async def test_compare_needs_two_or_three_known_open_jobs(engine: AsyncEngine) -> None:
    owner = await new_owner(engine)
    ids = [await bengaluru_job(engine, f"Engineer {n}") for n in range(4)]
    closed = await bengaluru_job(engine, "Old Engineer")
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE jobs SET status='expired' WHERE id=:id"), {"id": closed})
    ex = await executor(engine, owner, "compare them", {*ids, closed})
    for bad in ([ids[0]], [ids[0], ids[0]], ids, [ids[0], 999_999], [ids[0], closed]):
        outcome = await ex.execute(call("compare_jobs", {"job_ids": bad}))
        assert failed(outcome) and not outcome.job_ids
    good = await ex.execute(call("compare_jobs", {"job_ids": ids[:3]}))
    assert list(job_payloads(body(good))) == ids[:3]
    # Later turns keep every fact but the posting text, so the model can still see its sources.
    now, later = job_payloads(body(good)), job_payloads(str(good.history_block["content"]))
    assert later == {
        i: {k: v for k, v in facts.items() if k != "description"} for i, facts in now.items()
    }
    assert "leaves out the posting texts" in str(good.history_block)
    typed = await executor(engine, owner, f"compare {ids[0]} and {ids[1]}")
    assert not failed(await typed.execute(call("compare_jobs", {"job_ids": ids[:2]})))


async def test_saved_jobs_are_the_owners_and_say_what_closed(engine: AsyncEngine) -> None:
    owner, other = await new_owner(engine), await new_owner(engine)
    first = await bengaluru_job(engine)
    second = await bengaluru_job(engine, "Python Developer")
    ex = await executor(engine, owner, "what have I saved?")
    assert "not saved any" in body(await ex.execute(call("get_saved_jobs", {})))
    saver = await executor(engine, owner, f"save job {first} and job {second}", {first, second})
    for job in (first, second):
        assert (await saver.execute(call("save_job", {"job_id": job}))).wrote
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE jobs SET status='expired' WHERE id=:id"), {"id": first})
    listed = await ex.execute(call("get_saved_jobs", {}))
    payloads = job_payloads(body(listed))
    assert [(i, p["status"]) for i, p in payloads.items()] == [(second, "open"), (first, "closed")]
    assert ex.allowed == {first, second}
    foreign = await executor(engine, other, "what have I saved?")
    assert "not saved any" in body(await foreign.execute(call("get_saved_jobs", {})))
    assert failed(await ex.execute(call("get_saved_jobs", {"user_id": str(other)})))


async def test_recommendations_need_a_profile_and_hide_saved_jobs(engine: AsyncEngine) -> None:
    owner = await new_owner(engine)
    first = await bengaluru_job(engine)
    second = await bengaluru_job(engine, "Python Developer")
    ex = await executor(engine, owner, f"I know Python, 3 years. Save job {first}", {first})
    refused = await ex.execute(call("get_recommendations", {}))
    assert failed(refused) and "no profile" in body(refused)
    profile = facts(skills=["Python"], years_experience=3)
    assert (await ex.execute(call("update_profile", profile))).wrote
    assert (await ex.execute(call("save_job", {"job_id": first}))).wrote
    outcome = await ex.execute(call("get_recommendations", {}))
    assert outcome.job_ids == [second] and not failed(outcome)


async def test_guided_questions_stop_after_four(engine: AsyncEngine) -> None:
    owner = await new_owner(engine)
    provider = Scripted(*[says(f"Question {n}?") for n in range(5)])
    conversation = None
    for message in ("build my profile", "um", "not sure", "hmm", "ok"):
        events = await run(engine, provider, owner, message, conversation)
        done = events[-1]
        assert isinstance(done, Done)
        conversation = done.conversation_id
    notes = [json.dumps(r["system"][1:]) for r in provider.requests]
    assert ["ask 4 more", "ask 3 more", "ask 2 more", "ask 1 more"] == [
        f"ask {n} more"
        for n, note in zip((4, 3, 2, 1), notes, strict=False)
        if f"ask {n} more" in note
    ]
    assert "already asked" in notes[4]
