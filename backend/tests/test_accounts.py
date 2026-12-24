"""Accounts: registering keeps the guest's data, logging in merges it, old cookies die."""

import logging
from collections.abc import Callable
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.services import accounts, erasure
from ranker.services.interactions import Interaction, record
from tests.fixtures.search.jobs_seed import add_job
from tests.test_erase_guest import CONFIRM, ORIGIN, URL, guest, seed

pytestmark = pytest.mark.usefixtures("clean_db")
ME = "/api/auth/me"
EMAIL, PASSWORD = "asha@example.com", "correct horse battery"
CREDENTIALS = {"email": EMAIL, "password": PASSWORD}
Make = Callable[[dict[str, str]], TestClient]


def send(client: TestClient, action: str, headers: dict[str, str], **body: str):
    return client.post(f"/api/auth/{action}", json=body or None, headers=headers)


def enter(client: TestClient, action: str, headers: dict[str, str], **body: str):
    """Register or log in; returns the user and the new session's headers."""
    response = send(client, action, headers, **(body or CREDENTIALS))
    assert response.status_code == 200, response.text
    data = response.json()
    return UUID(data["user"]["id"]), {"Origin": ORIGIN, "X-CSRF-Token": data["csrf_token"]}


async def owners(engine: AsyncEngine) -> dict[str, set[UUID | None]]:
    out: dict[str, set[UUID | None]] = {}
    async with engine.connect() as conn:
        for table in erasure.OWNED_TABLES - {"users"}:
            statement = text(f"SELECT DISTINCT user_id FROM {table}")  # noqa: S608 - fixed registry
            out[table] = set((await conn.execute(statement)).scalars())
    return out


async def test_register_keeps_the_guest_and_replaces_its_session(
    engine: AsyncEngine, client: TestClient, caplog: pytest.LogCaptureFixture
):
    job = await add_job(engine, title="API")
    uid, h = guest(client)
    await seed(engine, uid, uuid4(), job)
    old = client.cookies["rk_session"]
    before = await owners(engine)
    with caplog.at_level(logging.DEBUG):
        response = send(client, "register", h, email=" Asha@Example.com ", password=PASSWORD)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["user"] == {"id": str(uid), "is_guest": False, "email": EMAIL}
    assert "Secure" in response.headers["set-cookie"]
    assert response.json()["csrf_token"] != h["X-CSRF-Token"]
    assert await owners(engine) == before
    assert client.get(ME).json() == response.json()
    async with engine.connect() as conn:
        stored = await conn.scalar(text("SELECT password_hash FROM users"))
    assert stored.startswith("$argon2id$")
    assert PASSWORD not in caplog.text and "xample.com" not in caplog.text
    new = client.cookies["rk_session"]
    client.cookies.clear()
    client.cookies.set("rk_session", old)
    assert client.get(ME).status_code == 401
    client.cookies.clear()
    client.cookies.set("rk_session", new)
    assert client.get(ME).is_success


async def test_register_refusals(client: TestClient):
    _, h = guest(client)
    for email in ("", "a", "a@b", "a b@c.co", "a@b..co", "a\x00@b.co", "x" * 250 + "@b.co"):
        assert send(client, "register", h, email=email, password=PASSWORD).status_code == 422
    for password in ("short pas", "x" * 129):
        response = send(client, "register", h, email=EMAIL, password=password)
        assert response.status_code == 422
        assert password not in response.text
    assert send(client, "register", {}, **CREDENTIALS).status_code == 403
    _, h = enter(client, "register", h)
    again = send(client, "register", h, email="b@example.com", password=PASSWORD)
    assert (again.status_code, again.json()["error"]["code"]) == (409, "already_signed_in")
    _, h = guest(client)
    taken = send(client, "register", h, email="ASHA@example.com", password=PASSWORD)
    assert (taken.status_code, taken.json()["error"]["code"]) == (409, "email_taken")
    assert client.get(ME).json()["user"]["is_guest"] is True


async def test_wrong_email_and_wrong_password_look_the_same(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    _, h = guest(client)
    enter(client, "register", h)
    _, h = guest(client)
    checked: list[str] = []
    matches = accounts._matches

    def spy(hashed: str, password: str) -> bool:
        checked.append(hashed)
        return matches(hashed, password)

    monkeypatch.setattr(accounts, "_matches", spy)
    wrong = send(client, "login", h, email=EMAIL, password="not the password")
    unknown = send(client, "login", h, email="nobody@example.com", password=PASSWORD)
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert len(checked) == 2  # the unknown email costs a hash as well
    assert client.get(ME).json()["user"]["is_guest"] is True


async def test_login_moves_everything_and_deletes_the_guest(
    engine: AsyncEngine, client: TestClient
):
    first, second = await add_job(engine, title="API"), await add_job(engine, title="Data")
    account, h = guest(client)
    await seed(engine, account, uuid4(), first)
    enter(client, "register", h)
    visitor, h = guest(client)
    await seed(engine, visitor, uuid4(), first)
    # The account saved the first job; as a guest, the same person skipped it later.
    skip = {"job_id": first, "action": "skip", "reason": "not_interested"}
    await record(engine, visitor, Interaction.model_validate(skip))
    await record(engine, visitor, Interaction(job_id=second, action="save"))
    async with engine.begin() as conn:
        await conn.execute(
            text("""UPDATE messages SET role='tool',tool_calls=jsonb_build_array(
                jsonb_build_object('type','lease','until',now()+interval '9 minutes'))
                WHERE user_id=:id"""),
            {"id": visitor},
        )
        await conn.execute(
            text("""INSERT INTO tasks(kind,payload,user_id) VALUES
                ('memory_extract',jsonb_build_object('owner',CAST(:id AS text)),
                 CAST(:id AS uuid))"""),
            {"id": str(visitor)},
        )
        rows = await conn.scalar(text("SELECT count(*) FROM interactions"))
    old = client.cookies["rk_session"]
    uid, h = enter(client, "login", h)
    assert uid == account
    for table, ids in (await owners(engine)).items():
        assert visitor not in ids, table
    async with engine.connect() as conn:
        assert (await conn.scalars(text("SELECT id FROM users"))).all() == [account]
        assert await conn.scalar(text("SELECT count(*) FROM interactions")) == rows
        state = {r.job_id: r.action for r in await conn.execute(text("SELECT * FROM job_state"))}
        assert state == {first: "skip", second: "save"}
        assert await conn.scalar(text("SELECT count(*) FROM user_memories")) == 2
        assert await conn.scalar(text("SELECT count(*) FROM messages WHERE tool_calls<>'[]'")) == 0
        # The one task without an owner was seeded that way and names its user in the payload.
        named = (
            "SELECT count(*) FROM tasks WHERE user_id IS NOT NULL AND strpos(payload::text,:v)>0"
        )
        assert await conn.scalar(text(named), {"v": str(visitor)}) == 0
        feedback = text("SELECT payload FROM tasks WHERE kind='feedback_recompute' ORDER BY id")
        version = await conn.scalar(text("SELECT feedback_version FROM user_profiles"))
        assert (await conn.scalars(feedback)).all()[-1] == {
            "user_id": str(account),
            "version": version,
        }
    client.cookies.clear()
    client.cookies.set("rk_session", old)
    assert client.get(ME).status_code == 401


async def test_merge_covers_every_table_with_an_owner(engine: AsyncEngine):
    async with engine.connect() as conn:
        tables = await conn.scalars(
            text("""SELECT table_name FROM information_schema.columns
                WHERE table_schema='public' AND column_name='user_id'""")
        )
        assert set(tables) == accounts.MOVED_TABLES | accounts.MERGED_TABLES


@pytest.mark.parametrize("own", [True, False])
async def test_the_accounts_own_profile_wins(engine: AsyncEngine, client: TestClient, own: bool):
    def profile(headline: str) -> dict[str, object]:
        fields = {"headline": headline, "seniority": "mid", "skills": ["Python"]}
        return {"profile": fields, "preferences": {"cities": [headline]}}

    _, h = guest(client)
    _, h = enter(client, "register", h)
    if own:
        assert client.put("/api/profile", json=profile("Pune"), headers=h).is_success
    _, h = guest(client)
    assert client.put("/api/profile", json=profile("Delhi"), headers=h).is_success
    hashed = client.get("/api/profile").json()["profile_hash"]
    enter(client, "login", h)
    kept = client.get("/api/profile").json()
    expected = "Pune" if own else "Delhi"
    assert kept["profile"]["headline"] == expected
    assert kept["preferences"]["cities"] == [expected]
    assert (kept["profile_hash"] == hashed) is not own


async def test_logout_ends_only_this_session(engine: AsyncEngine, client: TestClient):
    _, h = guest(client)
    refused = send(client, "logout", h)
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "not_signed_in")
    enter(client, "register", h)
    laptop = client.cookies["rk_session"]
    _, h = guest(client)
    _, h = enter(client, "login", h)
    phone = client.cookies["rk_session"]
    assert send(client, "logout", h).status_code == 204
    assert client.get(ME).status_code == 401
    for cookie, status in ((phone, 401), (laptop, 200)):
        client.cookies.clear()
        client.cookies.set("rk_session", cookie)
        assert client.get(ME).status_code == status


async def test_deleting_an_account_leaves_nothing(engine: AsyncEngine, client: TestClient):
    job = await add_job(engine, title="API")
    uid, h = guest(client)
    await seed(engine, uid, uuid4(), job)
    _, h = enter(client, "register", h)
    client.get("/api/jobs/search", params={"q": "api"})
    assert client.request("DELETE", URL, json=CONFIRM, headers=h).status_code == 204
    async with engine.connect() as conn:
        assert await conn.scalar(text("SELECT count(*) FROM users")) == 0
        buckets = await conn.scalars(text("SELECT bucket FROM rate_limit_counters"))
        assert not [b for b in buckets if str(uid) in b]
    for table, ids in (await owners(engine)).items():
        assert uid not in ids, table
    _, h = guest(client)
    assert send(client, "login", h, **CREDENTIALS).status_code == 401


async def test_login_and_sign_up_limits(make_client: Make, engine: AsyncEngine):
    client = make_client(
        {"RATE_LIMIT_LOGIN_PER_WINDOW": "2", "RATE_LIMIT_REGISTER_IP_PER_HOUR": "1"}
    )
    _, h = guest(client)
    _, h = enter(client, "register", h)
    _, h = guest(client)
    limited = send(client, "register", h, email="b@example.com", password=PASSWORD)
    assert limited.status_code == 429
    for status in (401, 401, 429):
        response = send(client, "login", h, email=EMAIL, password="not the password")
        assert response.status_code == status
    assert 0 < int(response.headers["retry-after"]) <= 900
    # The right password does not get past the limit, and another email is still allowed.
    assert send(client, "login", h, **CREDENTIALS).status_code == 429
    assert send(client, "login", h, email="c@example.com", password=PASSWORD).status_code == 401
    async with engine.connect() as conn:
        buckets = (await conn.scalars(text("SELECT bucket FROM rate_limit_counters"))).all()
    assert not [b for b in buckets if "@" in b or "testclient" in b]


async def test_one_address_cannot_lock_the_owner_out(make_client: Make):
    client = make_client(
        {
            "RATE_LIMIT_TRUST_XFF": "true",
            "RATE_LIMIT_LOGIN_PER_WINDOW": "2",
            "RATE_LIMIT_LOGIN_EMAIL_PER_WINDOW": "4",
        }
    )
    _, h = guest(client)
    enter(client, "register", h)
    _, h = guest(client)
    attacker = {**h, "X-Forwarded-For": "203.0.113.9"}
    statuses = [
        send(client, "login", attacker, email=EMAIL, password="a wrong password").status_code
        for _ in range(8)
    ]
    assert statuses == [401] * 2 + [429] * 6
    owner = {**h, "X-Forwarded-For": "198.51.100.7"}
    assert send(client, "login", owner, **CREDENTIALS).status_code == 200


async def test_accounts_have_their_own_search_allowance(make_client: Make):
    client = make_client({"RATE_LIMIT_GUEST_PER_HOUR": "1", "RATE_LIMIT_USER_PER_HOUR": "3"})
    _, h = guest(client)
    search = "/api/jobs/search?q=api"
    assert [client.get(search).status_code for _ in range(2)] == [200, 429]
    enter(client, "register", h)
    assert [client.get(search).status_code for _ in range(4)] == [200, 200, 200, 429]


async def test_a_guest_cannot_hold_credentials(engine: AsyncEngine):
    for values in ("(true,'a@b.co','x')", "(false,NULL,NULL)", "(false,'a@b.co',NULL)"):
        with pytest.raises(IntegrityError):
            async with engine.begin() as conn:
                statement = f"INSERT INTO users(is_guest,email,password_hash) VALUES {values}"  # noqa: S608
                await conn.execute(text(statement))
