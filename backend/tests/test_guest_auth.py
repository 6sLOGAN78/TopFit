from collections.abc import Callable
from typing import Annotated
from uuid import UUID

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.api.auth import require_user

URL = "/api/auth/guest"
ME = "/api/auth/me"
ORIGIN = "http://localhost:3000"
HEADERS = {"Origin": ORIGIN, "X-Guest-Bootstrap": "1"}


@pytest.mark.usefixtures("clean_db")
async def test_guest_lifecycle(client: TestClient, engine: AsyncEngine) -> None:
    assert client.get(ME).status_code == 401
    first = client.post(URL, headers=HEADERS)
    assert first.status_code == 200
    assert first.headers["cache-control"] == "no-store"
    cookie = first.headers["set-cookie"]
    assert all(v in cookie for v in ("Secure", "HttpOnly", "Path=/api", "SameSite=lax", "Max-Age"))
    assert "Domain=" not in cookie
    guest = first.json()
    assert client.get(ME).json() == guest == client.post(URL, headers=HEADERS).json()
    value = client.cookies["rk_session"]
    client.cookies.clear()
    client.cookies.set("rk_session", "x" + value)
    assert client.get(ME).status_code == 401
    client.cookies.clear()
    assert client.post(URL, headers=HEADERS).json()["user"] != guest["user"]
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE sessions SET expires_at=now()-interval '1 minute'"))
    assert client.get(ME).status_code == 401
    client.cookies.clear()
    client.post(URL, headers=HEADERS)
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM users"))
        assert (await conn.execute(text("SELECT count(*) FROM sessions"))).scalar() == 0
    assert client.get(ME).status_code == 401


def test_csrf(client: TestClient) -> None:
    for headers in ({}, {"Origin": ORIGIN}, {**HEADERS, "Origin": ORIGIN + ".evil"}):
        assert client.post(URL, headers=headers).status_code == 403
    token = client.post(URL, headers=HEADERS).json()["csrf_token"]
    write = "/api/test-mutation"
    assert isinstance(client.app, FastAPI)

    @client.app.delete(write)
    async def protected(user: Annotated[UUID, Depends(require_user)]) -> UUID:
        return user

    assert client.delete(write, headers={"Origin": ORIGIN}).status_code == 403
    good = {"Origin": ORIGIN, "X-CSRF-Token": token}
    assert client.delete(write, headers=good).json() == client.get(ME).json()["user"]["id"]
    assert (
        client.post(
            write, headers={**good, "Origin": "https://evil.example"}, files={"a": b"foo"}
        ).status_code
        == 403
    )
    client.cookies.clear()
    client.post(URL, headers=HEADERS)
    assert client.delete(write, headers=good).status_code == 403


def test_origin_and_security(
    database_url: str, make_client: Callable[[dict[str, str]], TestClient]
) -> None:
    client = make_client(
        {"APP_ENV": "production", "COOKIE_SECURE": "false", "WEB_ORIGIN": "https://app.test"}
    )
    headers = {
        "Origin": "https://app.test",
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "x-guest-bootstrap",
    }
    r = client.options(URL, headers=headers)
    assert r.headers["access-control-allow-origin"] == headers["Origin"]
    assert r.headers["access-control-allow-credentials"] == "true"
    assert client.options(URL, headers={**headers, "Origin": ORIGIN}).status_code == 400
    r = client.post(URL, headers={**HEADERS, "Origin": "https://app.test"})
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "max-age=" in r.headers["strict-transport-security"]
    assert "Secure" in r.headers["set-cookie"]


def test_default_origins(
    database_url: str, make_client: Callable[[dict[str, str]], TestClient]
) -> None:
    env = {"PUBLIC_HOSTNAME": "app.test", "WEB_ORIGIN": ""}
    local = make_client({**env, "APP_ENV": "development"})
    assert local.post(URL, headers=HEADERS).status_code == 200
    production = make_client({**env, "APP_ENV": "production"})
    assert production.post(URL, headers=HEADERS).status_code == 403
    headers = {**HEADERS, "Origin": "https://app.test"}
    assert production.post(URL, headers=headers).status_code == 200
