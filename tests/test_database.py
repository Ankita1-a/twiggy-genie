from alembic import command

from app.seed import seed


def test_models_match_migrations(migrated):
    command.check(migrated)  # raises if a model change has no migration


async def test_seed_can_run_twice(client):
    await seed()
    assert (await client.get("/api/health/db")).json() == {"restaurants": 120, "dishes": 3000}


async def test_health_does_not_need_the_database(client, monkeypatch):
    monkeypatch.setattr("app.db.get_sessionmaker", None)
    assert (await client.get("/api/health")).json()["status"] == "ok"
