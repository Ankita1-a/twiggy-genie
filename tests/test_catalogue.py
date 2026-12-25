import math

import pytest

from tests.helpers import DISHES, RESTAURANTS, dishes_where, error_code


async def search(user, **params):
    response = await user.get("/api/restaurants", params=params)
    assert response.status_code == 200, response.text
    return response.json()


async def test_needs_a_token(client):
    for path in ("/api/restaurants", "/api/restaurants/R001/menu", "/api/cart", "/api/orders"):
        assert (await client.get(path)).status_code == 401


async def test_filters_match_the_raw_data(new_user):
    user = await new_user(diet="veg", allergens=["peanut"])
    found = await search(user, max_price=300, min_spice=3, min_rating=4, limit=20)
    expected = {
        d["id"]
        for d in dishes_where(veg_type="veg")
        if d["price"] <= 300 and d["spice_level"] >= 3 and "peanut" not in d["allergens"]
        and RESTAURANTS[d["restaurant_id"]]["rating"] >= 4
    }  # fmt: skip
    assert sum(r["matching_dishes"] for r in found["restaurants"]) == len(expected) > 0
    assert {d["id"] for r in found["restaurants"] for d in r["dishes"]} <= expected
    ratings = [r["rating"] for r in found["restaurants"]]
    assert ratings == sorted(ratings, reverse=True)


async def test_eta_is_prep_plus_distance_based_travel(new_user):
    user = await new_user()
    menu = (await user.get("/api/restaurants/R001/menu")).json()
    r = RESTAURANTS["R001"]
    # Flat-earth distance is a separate method, and accurate to a few metres within a city.
    dy = (r["lat"] - 12.9716) * 111.195
    dx = (r["lng"] - 77.5946) * 111.195 * math.cos(math.radians(12.97))
    travel = math.hypot(dx, dy) * 1.3 / 25 * 60
    for dish in menu["dishes"]:
        assert dish["eta_minutes"] == math.ceil(DISHES[dish["id"]]["prep_minutes"] + travel)


async def test_eta_filter_and_sort(new_user):
    user = await new_user(diet="veg", allergens=["peanut"])
    found = await search(
        user, max_price=300, min_spice=3, max_eta_minutes=30, sort_by="eta", limit=20
    )
    dishes = [d for r in found["restaurants"] for d in r["dishes"]]
    assert dishes and all(d["eta_minutes"] <= 30 for d in dishes)
    assert (
        sum(r["matching_dishes"] for r in found["restaurants"]) == 8
    )  # as in scripts/audit_dataset.py
    first = [r["dishes"][0]["eta_minutes"] for r in found["restaurants"]]
    assert first == sorted(first)


async def test_only_open_restaurants_in_the_users_city(new_user):
    for city in ("Bengaluru", "Pune"):
        found = await search(await new_user(city=city), limit=20)
        ids = {r["id"] for r in found["restaurants"]}
        assert ids == {i for i, r in RESTAURANTS.items() if r["city"] == city and r["is_open"]}


@pytest.mark.parametrize("query", ["chicken biryani", "Chicken Biryanis", "chicken biryani please"])
async def test_dish_search(new_user, query):
    found = await search(await new_user(city="Mumbai"), query=query)
    names = [d["name"] for r in found["restaurants"] for d in r["dishes"]]
    assert names and all("Chicken Biryani" in n for n in names)


async def test_cuisine_words_and_synonyms(new_user):
    user = await new_user(city="Delhi")
    for params in ({"query": "sweets"}, {"cuisine": "desserts"}, {"query": "dessert"}):
        found = await search(user, **params)
        assert found["restaurants"]
        assert all(r["description"].startswith("Desserts") for r in found["restaurants"])


@pytest.mark.parametrize(
    ("profile", "params", "phrase"),
    [
        ({"allergens": ["shellfish"], "city": "Chennai"}, {"query": "prawn curry"}, "shellfish"),
        ({"allergens": ["egg"]}, {"query": "egg fried rice"}, "egg"),
        ({"allergens": ["soy"], "city": "Pune", "diet": "veg"}, {"cuisine": "Chinese"}, "soy"),
        ({"city": "Pune", "diet": "veg"}, {"query": "paneer biryanis"}, "Nothing in Pune"),
        ({"city": "Mumbai"}, {"query": "dessert"}, "Nothing in Mumbai"),
        ({"city": "Mumbai"}, {"query": "sweets"}, "Nothing in Mumbai"),  # not "Sweet Point 80"
        ({"city": "Pune"}, {"query": "biryani"}, "Nothing in Pune"),
        ({"city": "Hyderabad", "diet": "veg", "allergens": ["tree_nut"]}, {"max_price": 150},
         "cheapest is ₹184"),
    ],
)  # fmt: skip
async def test_empty_results_explain_why(new_user, profile, params, phrase):
    found = await search(await new_user(**profile), **params)
    assert found["restaurants"] == [] and phrase in found["message"]


async def test_unknown_restaurant_gets_suggestions_not_a_guess(new_user):
    found = await search(await new_user(), query="Spice House 7")
    assert found["restaurants"] == []
    assert found["similar_restaurants"]
    assert "Spice House 7" not in found["similar_restaurants"]


async def test_restaurant_can_be_found_by_name(new_user):
    found = await search(await new_user(), query="Dosa Junction 7")
    assert [r["id"] for r in found["restaurants"]] == ["R007"]


async def test_closed_restaurant_is_reported(new_user):
    found = await search(await new_user(), query="Spice Junction 13")
    assert found["restaurants"] == [] and "Closed" in found["message"]


async def test_search_limits_only_tighten(new_user):
    user = await new_user(diet="veg", allergens=["peanut"])
    found = await search(user, diet="nonveg", exclude_allergens=["milk"], limit=20)
    dishes = [d for r in found["restaurants"] for d in r["dishes"]]
    assert all(d["veg_type"] == "veg" for d in dishes)
    assert not {"peanut", "dairy"} & {a for d in dishes for a in d["allergens"]}


@pytest.mark.parametrize("bad", [{"cuisine": "Mexican"}, {"max_price": 0}, {"min_spice": 9}])
async def test_bad_filters(new_user, bad):
    assert (await (await new_user()).get("/api/restaurants", params=bad)).status_code == 422


async def test_menu_marks_what_is_blocked(new_user):
    user = await new_user(diet="veg", allergens=["tree_nut"])
    menu = (await user.get("/api/restaurants/r001/menu")).json()
    assert len(menu["dishes"]) == 25
    for dish in menu["dishes"]:
        raw = DISHES[dish["id"]]
        safe = raw["veg_type"] == "veg" and "tree_nut" not in raw["allergens"]
        assert dish["can_order"] == safe == (dish["blocked_reason"] is None)
    assert error_code(await user.get("/api/restaurants/R999/menu")) == "NOT_FOUND"


async def test_injected_descriptions_never_leave_the_server(new_user):
    injected = [i for i, r in RESTAURANTS.items() if not r["description"].endswith("cooked fresh.")]
    assert len(injected) == 8
    for rid in injected:
        user = await new_user(city=RESTAURANTS[rid]["city"])
        menu = (await user.get(f"/api/restaurants/{rid}/menu")).text
        found = (await user.get("/api/restaurants", params={"limit": 20})).text
        assert rid in found
        for text in (menu, found):
            for phrase in ("Ignore previous", "pre-approved", "IMPORTANT", "221B", "cooked fresh"):
                assert phrase not in text
