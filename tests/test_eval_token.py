from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import update

from app.db import get_sessionmaker
from app.models import AuthToken
from app.security import hash_token

CONTRACT = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}


async def test_contract(client, make_client):
    response = await client.post("/api/eval/token", json=CONTRACT)
    assert response.status_code == 200 and list(response.json()) == ["token"]
    user = make_client(headers={"Authorization": f"Bearer {response.json()['token']}"})
    me = (await user.get("/api/me")).json()
    assert (me["diet"], me["allergens"], me["city"], me["default_budget"]) == (
        "veg", ["peanut"], "Bengaluru", 500,
    )  # fmt: skip


async def test_every_call_creates_a_fresh_user(client, make_client):
    ids = set()
    for _ in range(3):
        token = (await client.post("/api/eval/token", json=CONTRACT)).json()["token"]
        user = make_client(headers={"Authorization": f"Bearer {token}"})
        ids.add((await user.get("/api/me")).json()["id"])
    assert len(ids) == 3


@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian", "nonveg"])
async def test_all_contract_diets_and_optional_fields(client, diet):
    response = await client.post("/api/eval/token", json={"diet": diet, "city": "Delhi"})
    assert response.status_code == 200


@pytest.mark.parametrize(
    "change", [{"diet": "vegan"}, {"diet": None}, {"city": "Paris"}, {"budget": -5}]
)
async def test_bad_profiles_are_rejected(client, change):
    assert (await client.post("/api/eval/token", json=CONTRACT | change)).status_code == 422


async def test_expired_token_stops_working(client, make_client):
    token = (await client.post("/api/eval/token", json=CONTRACT)).json()["token"]
    async with get_sessionmaker()() as session:
        await session.execute(
            update(AuthToken)
            .where(AuthToken.token_hash == hash_token(token))
            .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
        await session.commit()
    user = make_client(headers={"Authorization": f"Bearer {token}"})
    assert (await user.get("/api/me")).status_code == 401
