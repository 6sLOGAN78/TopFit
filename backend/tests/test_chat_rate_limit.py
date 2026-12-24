"""POST /api/chat: rejections happen before anything is stored, reserved or sent (SEC-04)."""

import json
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
import time_machine
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, text

from ranker.api.errors import RateLimited
from ranker.search.ratelimit import check_chat_limit
from tests.chat_support import CHAT, Replying, bootstrap, events, send, use_provider

Make = Callable[[dict[str, str]], TestClient]


@pytest.fixture
def db(database_url: str) -> Iterator[Engine]:
    engine = create_engine(database_url)
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE users, llm_calls, rate_limit_counters, tasks CASCADE"))
    yield engine
    engine.dispose()


@pytest.fixture
def chat(client: TestClient, db: Engine) -> tuple[TestClient, Replying, dict[str, str]]:
    provider = Replying()
    use_provider(client.app, provider)
    return client, provider, bootstrap(client)


def scalar(db: Engine, sql: str, **params: Any) -> Any:
    with db.connect() as conn:
        return conn.scalar(text(sql), params)


def footprint(db: Engine) -> tuple[int, int, int]:
    return (
        scalar(db, "SELECT count(*) FROM llm_calls"),
        scalar(db, "SELECT count(*) FROM messages"),
        scalar(db, "SELECT count(*) FROM conversations"),
    )


def owner_of(db: Engine) -> UUID:
    return scalar(db, "SELECT user_id FROM sessions ORDER BY expires_at DESC LIMIT 1")


def add_conversation(db: Engine, owner: UUID, user_messages: int = 0) -> UUID:
    with db.begin() as conn:
        cid = conn.scalar(
            text("INSERT INTO conversations(user_id) VALUES (:o) RETURNING id"), {"o": owner}
        )
        conn.execute(
            text("""
            INSERT INTO messages(conversation_id,user_id,role,content,cited_job_ids,status)
            SELECT :c,:o,r.role,'x','{}','complete'
            FROM generate_series(1,:n) n, (VALUES ('user'),('assistant')) r(role)
        """),
            {"c": cid, "o": owner, "n": user_messages},
        )
    return cid


def post(client: TestClient, headers: dict[str, str], **body: Any) -> Any:
    body = {"message": "hi", "turn_key": str(uuid4()), **body}
    # Encoded here so that a lone surrogate reaches the server as the escape a client can send.
    headers = {**headers, "Content-Type": "application/json"}
    return client.post(CHAT, headers=headers, content=json.dumps(body))


def refused(response: Any, status: int, code: str) -> None:
    assert response.status_code == status, response.text
    assert response.headers["content-type"] == "application/json"
    assert response.json()["error"]["code"] == code


def test_guest_21st_message_429_no_llm_call(
    chat: tuple[TestClient, Replying, dict[str, str]], db: Engine
) -> None:
    client, provider, headers = chat
    for _ in range(20):
        assert post(client, headers).status_code == 200
    before, sent = footprint(db), len(provider.requests)
    response = post(client, headers)
    refused(response, 429, "rate_limited")
    retry = int(response.headers["Retry-After"])
    assert 1 <= retry <= 86400
    assert response.json()["error"]["details"]["retry_after"] == retry
    assert footprint(db) == before
    assert len(provider.requests) == sent


def test_first_refusal_leaves_no_llm_call_at_all(make_client: Make, db: Engine) -> None:
    client = make_client({"RATE_LIMIT_CHAT_GUEST_PER_DAY": "0"})
    provider = Replying()
    use_provider(client.app, provider)
    refused(post(client, bootstrap(client)), 429, "rate_limited")
    assert scalar(db, "SELECT count(*) FROM llm_calls") == 0
    assert footprint(db) == (0, 0, 0)
    assert provider.requests == []


def test_window_is_one_day(make_client: Make, db: Engine) -> None:
    client = make_client({"RATE_LIMIT_CHAT_GUEST_PER_DAY": "1"})
    use_provider(client.app, Replying())
    headers = bootstrap(client)
    assert post(client, headers).status_code == 200
    with time_machine.travel(datetime.now(UTC) + timedelta(days=1), tick=True):
        assert post(client, headers).status_code == 200


def test_ip_bucket_is_hashed_and_shared_by_guests(make_client: Make, db: Engine) -> None:
    client = make_client({"RATE_LIMIT_CHAT_IP_PER_DAY": "20"})
    use_provider(client.app, Replying())
    statuses: list[int] = []
    for _ in range(5):
        client.cookies.clear()
        headers = bootstrap(client)
        statuses += [post(client, headers).status_code for _ in range(5)]
    assert statuses == [200] * 20 + [429] * 5
    with db.connect() as conn:
        buckets = list(conn.scalars(text("SELECT bucket FROM rate_limit_counters")))
    assert [b for b in buckets if b.startswith("chat:ip:")]
    assert not any("testclient" in b or "127.0.0.1" in b for b in buckets)


def test_refused_requests_are_not_counted(make_client: Make, db: Engine) -> None:
    """A guest over their limit must not use up the address's allowance."""
    client = make_client({"RATE_LIMIT_CHAT_GUEST_PER_DAY": "2"})
    use_provider(client.app, Replying())
    headers = bootstrap(client)
    assert [post(client, headers).status_code for _ in range(6)] == [200, 200, 429, 429, 429, 429]
    with db.connect() as conn:
        counts = sorted(conn.scalars(text("SELECT count FROM rate_limit_counters")))
    assert counts == [2, 2]


def test_limit_holds_under_concurrent_requests(make_client: Make, db: Engine) -> None:
    client = make_client({"RATE_LIMIT_CHAT_GUEST_PER_DAY": "3"})
    use_provider(client.app, Replying())
    headers = bootstrap(client)
    with ThreadPoolExecutor(8) as pool:
        statuses = list(pool.map(lambda _: post(client, headers).status_code, range(12)))
    assert sorted(statuses) == [200] * 3 + [429] * 9
    assert scalar(db, "SELECT count(*) FROM messages WHERE role='user'") == 3


async def test_signed_in_user_gets_the_user_limit(database_url: str, db: Engine) -> None:
    from sqlalchemy.ext.asyncio import create_async_engine
    from starlette.requests import Request

    from ranker.settings import get_settings

    engine = create_async_engine(database_url)
    user = scalar(db, "SELECT gen_random_uuid()")
    with db.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO users(id,is_guest,email,password_hash) VALUES (:id,false,'a@b.co','x')"
            ),
            {"id": user},
        )

    class State:
        settings = get_settings()

    State.engine = engine  # pyright: ignore[reportAttributeAccessIssue]

    class App:
        state = State

    request = Request({"type": "http", "app": App, "headers": [], "client": ("10.0.0.1", 1)})
    try:
        for _ in range(100):
            await check_chat_limit(request, user)
        with pytest.raises(RateLimited):
            await check_chat_limit(request, user)
    finally:
        await engine.dispose()
    assert scalar(db, "SELECT count FROM rate_limit_counters WHERE bucket=:b", b=f"chat:u:{user}")


def test_disabled_limits_count_nothing(make_client: Make, db: Engine) -> None:
    client = make_client({"RATE_LIMIT_ENABLED": "false", "RATE_LIMIT_CHAT_GUEST_PER_DAY": "0"})
    use_provider(client.app, Replying())
    assert post(client, bootstrap(client)).status_code == 200
    assert scalar(db, "SELECT count(*) FROM rate_limit_counters") == 0


@pytest.mark.parametrize(
    "body",
    [
        {"message": "a" * 2001},
        {"message": ""},
        {"message": " \x00 "},
        {"message": "\ud800"},
        {"turn_key": "nope"},
        {"conversation_id": "nope"},
        {"extra": 1},
    ],
)
def test_invalid_body_422_no_llm_call(
    chat: tuple[TestClient, Replying, dict[str, str]], db: Engine, body: dict[str, Any]
) -> None:
    client, provider, headers = chat
    refused(post(client, headers, **body), 422, "validation_error")
    assert footprint(db) == (0, 0, 0)
    assert scalar(db, "SELECT count(*) FROM rate_limit_counters") == 0
    assert provider.requests == []


def test_2000_characters_accepted(chat: tuple[TestClient, Replying, dict[str, str]]) -> None:
    client, _, headers = chat
    assert post(client, headers, message="a" * 2000).status_code == 200


def test_message_limit_can_be_lowered(make_client: Make, db: Engine) -> None:
    client = make_client({"CHAT_MAX_MESSAGE_CHARS": "5"})
    use_provider(client.app, Replying())
    headers = bootstrap(client)
    refused(post(client, headers, message="abcdef"), 422, "validation_error")
    assert footprint(db) == (0, 0, 0)


def test_51st_user_message_409_no_llm_call(
    chat: tuple[TestClient, Replying, dict[str, str]], db: Engine
) -> None:
    client, provider, headers = chat
    cid = add_conversation(db, owner_of(db), 49)
    assert post(client, headers, conversation_id=str(cid)).status_code == 200
    before, sent = footprint(db), len(provider.requests)
    refused(post(client, headers, conversation_id=str(cid)), 409, "conversation_full")
    assert footprint(db) == before
    assert len(provider.requests) == sent
    assert scalar(db, "SELECT max(count) FROM rate_limit_counters") == 1


def test_missing_csrf_and_session_403(
    chat: tuple[TestClient, Replying, dict[str, str]], db: Engine
) -> None:
    client, provider, headers = chat
    refused(post(client, {"Origin": headers["Origin"]}), 403, "forbidden")
    client.cookies.clear()
    refused(post(client, headers), 403, "forbidden")
    assert footprint(db) == (0, 0, 0)
    assert provider.requests == []


def test_foreign_and_missing_conversation_look_the_same(
    chat: tuple[TestClient, Replying, dict[str, str]], db: Engine
) -> None:
    client, provider, headers = chat
    other = scalar(db, "SELECT gen_random_uuid()")
    with db.begin() as conn:
        conn.execute(text("INSERT INTO users(id) VALUES (:id)"), {"id": other})
    foreign = add_conversation(db, other, 50)
    before = footprint(db)
    a = post(client, headers, conversation_id=str(foreign))
    b = post(client, headers, conversation_id=str(uuid4()))
    refused(a, 404, "not_found")
    refused(b, 404, "not_found")
    assert a.json() == b.json()
    assert footprint(db) == before
    assert scalar(db, "SELECT count(*) FROM rate_limit_counters") == 0
    assert provider.requests == []


def test_replay_costs_no_allowance_and_works_when_exhausted(make_client: Make, db: Engine) -> None:
    client = make_client({"RATE_LIMIT_CHAT_GUEST_PER_DAY": "1"})
    provider = Replying()
    use_provider(client.app, provider)
    headers = bootstrap(client)
    first = send(client, headers, message="hi")
    key = first.turn_key
    before = footprint(db)
    for _ in range(3):
        again = post(client, headers, turn_key=key)
        assert again.status_code == 200
        assert events(again.text) == first.events
    refused(post(client, headers), 429, "rate_limited")
    assert footprint(db) == before
    assert len(provider.requests) == 1
    assert scalar(db, "SELECT max(count) FROM rate_limit_counters") == 1


def test_replay_works_in_a_full_conversation(
    chat: tuple[TestClient, Replying, dict[str, str]], db: Engine
) -> None:
    client, provider, headers = chat
    cid = str(add_conversation(db, owner_of(db), 49))
    first = send(client, headers, message="hi", conversation_id=cid)
    again = post(client, headers, turn_key=first.turn_key, conversation_id=cid)
    assert again.status_code == 200
    assert events(again.text) == first.events
    assert len(provider.requests) == 1
