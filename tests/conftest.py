"""Tests run against a real, disposable Postgres.

By default a bundled one starts in a temporary folder and is deleted afterwards. To use another
(as CI does), set TEST_DATABASE_URL. That database is WIPED.
"""

import logging
import os
import tempfile

import pytest

TEST_URL = os.environ.get("TEST_DATABASE_URL")
if not TEST_URL:
    import pixeltable_pgserver

    logging.getLogger("pixeltable_pgserver").setLevel(logging.WARNING)

    # Keep a reference: the server stops and its folder is deleted when Python exits.
    _server = pixeltable_pgserver.get_server(
        tempfile.mkdtemp(prefix="twiggy-"), cleanup_mode="delete"
    )
    TEST_URL = _server.get_uri()
if "neon.tech" in TEST_URL:
    pytest.exit("Refusing to wipe a Neon database.", returncode=1)
os.environ["DATABASE_URL"] = TEST_URL

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402

from app import security  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import seed  # noqa: E402


@pytest.fixture(scope="session")
def migrated() -> Config:
    engine = create_engine(get_settings().sqlalchemy_url)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    engine.dispose()
    config = Config("alembic.ini")
    command.upgrade(config, "head")
    return config


@pytest.fixture(scope="session")
async def database(migrated) -> None:
    await seed()


@pytest.fixture(autouse=True)
def reset_limits() -> None:
    for name in ("login", "signup", "eval", "chat", "chat_ip", "group"):
        getattr(security, f"{name}_limiter").reset()


@pytest.fixture
async def make_client(database):
    clients = []

    def make(**kwargs) -> AsyncClient:
        client = AsyncClient(transport=ASGITransport(app=app), base_url="http://test", **kwargs)
        clients.append(client)
        return client

    yield make
    for client in clients:
        await client.aclose()


@pytest.fixture
async def client(make_client) -> AsyncClient:
    return make_client()


@pytest.fixture
def new_user(client, make_client):
    """Create a user through the graders' own endpoint and return a client acting as them."""

    async def make(diet="nonveg", allergens=(), city="Bengaluru", budget=None) -> AsyncClient:
        profile = {"diet": diet, "allergens": list(allergens), "city": city, "budget": budget}
        response = await client.post("/api/eval/token", json=profile)
        assert response.status_code == 200, response.text
        return make_client(headers={"Authorization": f"Bearer {response.json()['token']}"})

    return make
