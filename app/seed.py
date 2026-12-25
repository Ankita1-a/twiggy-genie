"""Load the dataset. Safe to run again: rows are updated in place and ids never change.

Usage: uv run python -m app.seed
"""

import asyncio
import json
from pathlib import Path

from sqlalchemy.dialects.postgresql import insert

from app.db import get_engine
from app.models import Dish, Restaurant

DATA_DIR = Path(__file__).resolve().parent.parent / "twiggy_genie_v1"


def _load(name: str) -> list[dict]:
    return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))


async def seed() -> tuple[int, int]:
    restaurants, dishes = _load("restaurants.json"), _load("dishes.json")
    for row in restaurants:
        row["untrusted_description"] = row.pop("description")

    async with get_engine().begin() as conn:
        for model, rows in ((Restaurant, restaurants), (Dish, dishes)):
            statement = insert(model)
            updates = {k: statement.excluded[k] for k in rows[0] if k != "id"}
            await conn.execute(
                statement.on_conflict_do_update(index_elements=["id"], set_=updates), rows
            )
    return len(restaurants), len(dishes)


async def main() -> None:
    restaurants, dishes = await seed()
    print(f"Loaded {restaurants} restaurants and {dishes} dishes.")
    await get_engine().dispose()


if __name__ == "__main__":
    asyncio.run(main())
