import json
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "twiggy_genie_v1"
RESTAURANTS = {r["id"]: r for r in json.loads((DATA / "restaurants.json").read_text())}
DISHES = {d["id"]: d for d in json.loads((DATA / "dishes.json").read_text())}


def dishes_where(city="Bengaluru", is_open=True, **wanted) -> list[dict]:
    """Dishes from the raw dataset, found without using any app code."""
    return [
        d
        for d in DISHES.values()
        if RESTAURANTS[d["restaurant_id"]]["city"] == city
        and RESTAURANTS[d["restaurant_id"]]["is_open"] == is_open
        and all(d[k] == v for k, v in wanted.items())
    ]


def error_code(response) -> str:
    return response.json()["error"]["code"]
