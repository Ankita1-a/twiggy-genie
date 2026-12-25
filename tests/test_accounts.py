import uuid

import pytest
from sqlalchemy import select

from app.db import get_sessionmaker
from app.models import AuthToken, User
from app.security import SESSION_COOKIE


def signup_body(**changes) -> dict:
    body = {
        "email": f"{uuid.uuid4().hex}@example.com", "password": "correct horse", "name": "Asha",
        "city": "Pune", "address": "12 FC Road", "diet": "veg", "allergens": ["peanuts"],
        "default_budget": 400,
    }  # fmt: skip
    return body | changes


async def signed_up(client, **changes) -> dict:
    response = await client.post("/api/auth/signup", json=signup_body(**changes))
    assert response.status_code == 201, response.text
    return response.json()


async def test_signup_logs_in_and_stores_the_profile(client):
    created = await signed_up(client, email=f"{uuid.uuid4().hex}@Example.com")
    me = (await client.get("/api/me")).json()
    assert me == created
    assert me["diet"] == "veg" and me["allergens"] == ["peanut"] and me["default_budget"] == 400
    assert me["email"] == me["email"].lower()
    assert (me["lat"], me["lng"]) == (18.5204, 73.8567)
    assert "password" not in str(me)


async def test_secrets_are_not_stored_in_plain_text(client):
    me = await signed_up(client)
    cookie = client.cookies[SESSION_COOKIE]
    async with get_sessionmaker()() as session:
        user = await session.get(User, uuid.UUID(me["id"]))
        token = await session.scalar(select(AuthToken).where(AuthToken.user_id == user.id))
    assert user.password_hash.startswith("$argon2id$")
    assert cookie not in (token.token_hash, token.label)


async def test_session_cookie_flags(client):
    response = await client.post("/api/auth/signup", json=signup_body())
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie


async def test_duplicate_email_is_rejected_whatever_its_case(client, make_client):
    me = await signed_up(client)
    body = signup_body(email=me["email"].upper())
    response = await make_client().post("/api/auth/signup", json=body)
    assert response.status_code == 409


async def test_login_and_logout(client, make_client):
    me = await signed_up(client)
    other = make_client()
    wrong = await other.post("/api/auth/login", json={"email": me["email"], "password": "nope"})
    unknown = await other.post("/api/auth/login", json={"email": "no@example.com", "password": "x"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()  # does not reveal which accounts exist

    good = {"email": me["email"], "password": "correct horse"}
    assert (await other.post("/api/auth/login", json=good)).status_code == 200
    stolen = other.cookies[SESSION_COOKIE]
    assert (await other.post("/api/auth/logout")).status_code == 204
    replay = make_client(headers={"Authorization": f"Bearer {stolen}"})
    assert (await replay.get("/api/me")).status_code == 401  # revoked on the server
    assert (await client.get("/api/me")).status_code == 200  # other sessions unaffected


async def test_login_is_rate_limited(client):
    body = {"email": "x@example.com", "password": "guess"}
    codes = [(await client.post("/api/auth/login", json=body)).status_code for _ in range(12)]
    assert codes[:10] == [401] * 10 and codes[10:] == [429] * 2


async def test_invalid_input_is_not_echoed_back(client):
    response = await client.post("/api/auth/signup", json=signup_body(password="s3cret"))
    assert response.status_code == 422
    assert "s3cret" not in response.text and "password" in response.text


async def test_profile_update_changes_only_what_was_sent(client):
    await signed_up(client)
    response = await client.patch("/api/me", json={"diet": "jain", "default_budget": None})
    me = response.json()
    assert me["diet"] == "jain" and me["default_budget"] is None and me["allergens"] == ["peanut"]
    moved = await client.patch(
        "/api/me", json={"location": {"city": "Mumbai", "address": "Bandra West"}}
    )
    assert (moved.json()["city"], moved.json()["lat"]) == ("Mumbai", 19.076)


@pytest.mark.parametrize(
    "patch",
    [
        {"diet": None},
        {"allergens": None},
        {"default_budget": 0},
        {"is_eval": True},
        {"location": {"city": "Pune", "address": "Home", "lat": 28.6, "lng": 77.2}},
        {"location": {"city": "Pune", "address": "Home", "lat": 18.5}},
    ],
)
async def test_bad_profile_updates_are_rejected(client, patch):
    await signed_up(client)
    assert (await client.patch("/api/me", json=patch)).status_code == 422


async def test_cross_site_cookie_writes_are_blocked(client):
    await signed_up(client)
    evil = await client.patch(
        "/api/me", json={"diet": "nonveg"}, headers={"Origin": "https://evil.example"}
    )
    same = await client.patch("/api/me", json={"diet": "jain"}, headers={"Origin": "http://test"})
    assert evil.status_code == 403 and same.status_code == 200


async def test_mcp_token_lifecycle_and_isolation(client, make_client):
    a = await signed_up(client)
    b_client = make_client()
    b = await signed_up(b_client)
    created = (await client.post("/api/me/tokens", json={"label": "Cursor"})).json()
    agent = make_client(headers={"Authorization": f"Bearer {created['token']}"})
    assert (await agent.get("/api/me")).json()["id"] == a["id"] != b["id"]

    # An agent cannot loosen its user's limits or mint more tokens.
    assert (await agent.patch("/api/me", json={"allergens": []})).status_code == 403
    assert (await agent.post("/api/me/tokens", json={})).status_code == 403

    # User B can neither see nor revoke A's token.
    assert (await b_client.get("/api/me/tokens")).json() == []
    assert (await b_client.delete(f"/api/me/tokens/{created['id']}")).status_code == 404
    listed = (await client.get("/api/me/tokens")).text
    assert created["id"] in listed and created["token"] not in listed

    assert (await client.delete(f"/api/me/tokens/{created['id']}")).status_code == 204
    assert (await agent.get("/api/me")).status_code == 401


@pytest.mark.parametrize("header", ["", "Bearer", "Bearer x", "Basic abc", "Bearer twg_eval_1"])
async def test_bad_tokens_are_rejected(make_client, header):
    client = make_client(headers={"Authorization": header})
    assert (await client.get("/api/me")).status_code == 401
