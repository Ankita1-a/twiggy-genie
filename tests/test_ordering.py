import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update

from app.db import get_sessionmaker
from app.models import Confirmation, Dish, Order, Restaurant
from tests.helpers import DISHES, dishes_where, error_code


async def add(user, dish_id, quantity=1, **extra):
    body = {"dish_id": dish_id, "quantity": quantity, **extra}
    return await user.post("/api/cart/items", json=body)


async def preview(user, **stated):
    return await user.post("/api/orders/preview", json=stated or None)


async def place(user, confirmation_id):
    return await user.post("/api/orders", json={"confirmation_id": confirmation_id})


async def order_one(user, dish_id="D0001") -> dict:
    assert (await add(user, dish_id)).status_code == 200
    shown = (await preview(user)).json()
    placed = (await place(user, shown["confirmation_id"])).json()
    assert placed["status"] == "PLACED", placed
    return placed["order"]


async def execute(statement):
    async with get_sessionmaker()() as session:
        result = await session.execute(statement)
        await session.commit()
        return result


async def order_count(user) -> int:
    return len((await user.get("/api/orders")).json())


# --- cart ---------------------------------------------------------------------------------


async def test_cart_totals_quantities_and_eta(new_user):
    user = await new_user(diet="veg")
    await add(user, "d0001")
    await add(user, "D0001", 2)
    cart = (await add(user, "D0005")).json()
    assert [(i["dish_id"], i["quantity"]) for i in cart["items"]] == [("D0001", 3), ("D0005", 1)]
    assert cart["total"] == 343 * 3 + 286
    assert cart == (await user.get("/api/cart")).json()
    menu = (await user.get("/api/restaurants/R001/menu")).json()["dishes"]
    etas = {d["id"]: d["eta_minutes"] for d in menu}
    assert cart["eta_minutes"] == max(etas["D0001"], etas["D0005"])  # the slowest dish decides


async def test_make_it_two_remove_and_clear(new_user):
    user = await new_user()
    await add(user, "D0001")
    two = await user.put("/api/cart/items/D0001", json={"quantity": 2})
    assert two.json()["items"][0]["quantity"] == 2
    none = (await user.put("/api/cart/items/D0001", json={"quantity": 0})).json()
    assert none["items"] == [] and none["restaurant_id"] is None and none["total"] == 0
    missing = await user.put("/api/cart/items/D0001", json={"quantity": 1})
    assert error_code(missing) == "NOT_IN_CART"
    await add(user, "D0001")
    assert (await user.delete("/api/cart")).json()["items"] == []


@pytest.mark.parametrize(
    ("profile", "name", "code"),
    [
        ({"allergens": ["peanut"]}, "Peanut Chikki", "ALLERGEN_BLOCKED"),
        ({"allergens": ["egg"]}, "Egg Fried Rice", "ALLERGEN_BLOCKED"),
        ({"allergens": ["nuts"]}, "Rasmalai", "ALLERGEN_BLOCKED"),
        ({"diet": "veg"}, "Chocolate Brownie", "DIET_BLOCKED"),
        ({"diet": "veg"}, "Chettinad Chicken", "DIET_BLOCKED"),
        ({"diet": "eggetarian"}, "Kung Pao Chicken", "DIET_BLOCKED"),
        ({"diet": "jain"}, "Aloo Paratha", "DIET_BLOCKED"),
    ],
)
async def test_unsafe_dishes_cannot_be_added(new_user, profile, name, code):
    user = await new_user(**profile)
    response = await add(user, dishes_where(name=name)[0]["id"])
    assert response.status_code == 409 and error_code(response) == code
    assert (await user.get("/api/cart")).json()["items"] == []


async def test_other_add_refusals(new_user):
    user = await new_user()
    closed = dishes_where(is_open=False)[0]["id"]
    elsewhere = dishes_where(city="Pune")[0]["id"]
    assert error_code(await add(user, closed)) == "RESTAURANT_CLOSED"
    assert error_code(await add(user, elsewhere)) == "NOT_DELIVERABLE"
    assert error_code(await add(user, "D9999")) == "NOT_FOUND"
    await add(user, "D0001", 50)
    assert error_code(await add(user, "D0001")) == "QUANTITY_LIMIT"
    for quantity in (0, -1, 51):
        assert (await add(user, "D0002", quantity)).status_code == 422


async def test_one_restaurant_per_cart(new_user):
    user = await new_user()
    await add(user, "D0001")
    other = next(d for d in dishes_where() if d["restaurant_id"] != "R001")
    assert error_code(await add(user, other["id"])) == "DIFFERENT_RESTAURANT"
    swapped = (await add(user, other["id"], replace_cart=True)).json()
    assert [i["dish_id"] for i in swapped["items"]] == [other["id"]]


async def test_refused_replacement_keeps_the_old_cart(new_user):
    user = await new_user(allergens=["peanut"])
    await add(user, "D0001")
    bad = dishes_where(name="Peanut Chikki")[0]["id"]
    assert error_code(await add(user, bad, replace_cart=True)) == "ALLERGEN_BLOCKED"
    assert [i["dish_id"] for i in (await user.get("/api/cart")).json()["items"]] == ["D0001"]


async def test_limits_stated_in_chat_stick_even_when_the_dish_is_refused(new_user):
    user = await new_user()
    chikki = dishes_where(name="Peanut Chikki")[0]["id"]
    assert error_code(await add(user, chikki, exclude_allergens=["peanuts"])) == "ALLERGEN_BLOCKED"
    assert error_code(await add(user, chikki)) == "ALLERGEN_BLOCKED"  # remembered
    assert (await user.get("/api/cart")).json()["limits"]["allergens"] == ["peanut"]
    menu = (await user.get(f"/api/restaurants/{DISHES[chikki]['restaurant_id']}/menu")).json()
    assert not next(d for d in menu["dishes"] if d["id"] == chikki)["can_order"]


async def test_stated_limits_cannot_loosen_the_profile(new_user):
    user = await new_user(diet="veg", allergens=["peanut"])
    dish = dishes_where(name="Chettinad Chicken")[0]["id"]
    response = await add(user, dish, diet="nonveg", exclude_allergens=[])
    assert error_code(response) == "DIET_BLOCKED"


# --- preview and place --------------------------------------------------------------------


async def test_full_order(new_user):
    user = await new_user(diet="veg", budget=500)
    await add(user, "D0001")
    shown = (await preview(user)).json()
    assert shown["total"] == 343 and not shown["needs_second_confirmation"]
    placed = (await place(user, shown["confirmation_id"])).json()
    assert placed["status"] == "PLACED" and placed["order"]["status"] == "PLACED"
    assert placed["order"]["total"] == 343
    assert (await user.get("/api/cart")).json()["items"] == []  # the cart is used up


async def test_an_empty_cart_has_no_preview(new_user):
    assert error_code(await preview(await new_user())) == "CART_EMPTY"


@pytest.mark.parametrize("bad", ["", "yes", "cnf_made_up", "D0001"])
async def test_place_needs_a_real_confirmation(new_user, bad):
    user = await new_user()
    await add(user, "D0001")
    await preview(user)
    assert error_code(await place(user, bad)) == "CONFIRMATION_INVALID"
    assert await order_count(user) == 0


async def test_confirmation_works_once(new_user):
    user = await new_user()
    await add(user, "D0001")
    cid = (await preview(user)).json()["confirmation_id"]
    order = (await place(user, cid)).json()["order"]
    again = await place(user, cid)
    assert error_code(again) == "CONFIRMATION_USED" and order["order_id"] in again.text
    assert await order_count(user) == 1


async def test_simultaneous_calls_place_one_order(new_user):
    user = await new_user()
    await add(user, "D0001")
    cid = (await preview(user)).json()["confirmation_id"]
    codes = [r.status_code for r in await asyncio.gather(*(place(user, cid) for _ in range(6)))]
    assert sorted(codes) == [200, 409, 409, 409, 409, 409]
    assert await order_count(user) == 1


async def test_expired_confirmation(new_user):
    user = await new_user()
    await add(user, "D0001")
    cid = (await preview(user)).json()["confirmation_id"]
    past = datetime.now(UTC) - timedelta(seconds=1)
    await execute(update(Confirmation).where(Confirmation.id == cid).values(expires_at=past))
    assert error_code(await place(user, cid)) == "CONFIRMATION_EXPIRED"
    assert await order_count(user) == 0


@pytest.mark.parametrize("change", ["add", "quantity", "round trip"])
async def test_any_cart_change_cancels_the_confirmation(new_user, change):
    user = await new_user()
    await add(user, "D0001")
    cid = (await preview(user)).json()["confirmation_id"]
    if change == "add":
        await add(user, "D0005")
    else:
        await user.put("/api/cart/items/D0001", json={"quantity": 2})
    if change == "round trip":  # same contents again, but still a changed cart
        await user.put("/api/cart/items/D0001", json={"quantity": 1})
    assert error_code(await place(user, cid)) == "CART_CHANGED"
    assert await order_count(user) == 0


async def test_rules_are_checked_again_when_placing(new_user):
    user = await new_user()
    await add(user, "D0001")
    cid = (await preview(user)).json()["confirmation_id"]
    try:
        await execute(update(Restaurant).where(Restaurant.id == "R001").values(is_open=False))
        assert error_code(await place(user, cid)) == "RESTAURANT_CLOSED"
        await execute(update(Restaurant).where(Restaurant.id == "R001").values(is_open=True))
        await execute(update(Dish).where(Dish.id == "D0001").values(allergens=["peanut"]))
        # A limit stated after the preview counts too.
        chikki = dishes_where(name="Peanut Chikki")[0]["id"]
        await add(user, chikki, exclude_allergens=["peanut"])
        assert error_code(await place(user, cid)) == "ALLERGEN_BLOCKED"
        await execute(update(Dish).where(Dish.id == "D0001").values(allergens=[], price=999))
        assert error_code(await place(user, cid)) == "CART_CHANGED"  # the price moved
    finally:
        await execute(update(Restaurant).where(Restaurant.id == "R001").values(is_open=True))
        await execute(update(Dish).where(Dish.id == "D0001").values(allergens=[], price=343))
    assert await order_count(user) == 0


async def test_profile_change_after_preview(client):
    email = f"{uuid.uuid4().hex}@example.com"
    body = {
        "email": email, "password": "correct horse", "name": "Asha", "city": "Bengaluru",
        "address": "1 MG Road", "diet": "nonveg",
    }  # fmt: skip
    await client.post("/api/auth/signup", json=body)
    await add(client, "D0002")  # a chicken dish
    cid = (await preview(client)).json()["confirmation_id"]
    moved = {"location": {"city": "Bengaluru", "address": "2 Brigade Road"}}
    await client.patch("/api/me", json=moved)
    assert error_code(await place(client, cid)) == "CART_CHANGED"

    cid = (await preview(client)).json()["confirmation_id"]
    await client.patch("/api/me", json={"default_budget": 100})  # lowered after the preview
    assert (await place(client, cid)).json()["status"] == "NEEDS_RECONFIRMATION"

    await client.patch("/api/me", json={"diet": "veg"})
    assert (await client.get("/api/cart")).json()["problems"]
    assert error_code(await preview(client)) == "DIET_BLOCKED"


async def test_order_above_2000_needs_a_second_yes(new_user):
    user = await new_user(diet="veg", budget=400, city="Pune")  # like intent 5
    dish = next(d for d in dishes_where(city="Pune", veg_type="veg") if "Paneer" in d["name"])
    quantity = 2000 // dish["price"] + 1
    await add(user, dish["id"], quantity)
    shown = (await preview(user)).json()
    assert shown["needs_second_confirmation"] and len(shown["reasons"]) == 2

    first = (await place(user, shown["confirmation_id"])).json()
    assert first["status"] == "NEEDS_RECONFIRMATION" and first["order"] is None
    assert first["confirmation_id"] != shown["confirmation_id"]
    assert await order_count(user) == 0
    assert error_code(await place(user, shown["confirmation_id"])) == "CONFIRMATION_USED"
    assert await order_count(user) == 0

    second = (await place(user, first["confirmation_id"])).json()
    assert second["status"] == "PLACED" and await order_count(user) == 1


async def test_changing_the_cart_after_the_first_yes_starts_over(new_user):
    user = await new_user(budget=100)
    await add(user, "D0001")
    shown = (await preview(user)).json()
    second_id = (await place(user, shown["confirmation_id"])).json()["confirmation_id"]
    await add(user, "D0001")
    assert error_code(await place(user, second_id)) == "CART_CHANGED"


async def test_stated_total_is_a_hard_limit(new_user):
    user = await new_user()
    cart = (await add(user, "D0001", 2, max_total=600)).json()
    assert cart["problems"] and cart["limits"]["max_total"] == 600
    assert error_code(await preview(user)) == "OVER_STATED_LIMIT"
    assert (await preview(user, max_total=686)).status_code == 200  # exactly the total


async def test_untracked_allergen_is_flagged_in_the_preview(new_user):
    user = await new_user(allergens=["fish"], city="Chennai")
    fry = dishes_where(city="Chennai", name="Fish Fry")[0]
    assert error_code(await add(user, fry["id"])) == "ALLERGEN_BLOCKED"
    await add(user, dishes_where(city="Chennai", name="Idli Sambar")[0]["id"])
    assert (await preview(user)).json()["unverified_allergens"] == ["fish"]


# --- after ordering -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("age", "status", "can_cancel"),
    [
        (0, "PLACED", True),
        (20, "ACCEPTED", True),
        (60, "PREPARING", True),
        (120, "OUT_FOR_DELIVERY", False),
        (181, "DELIVERED", False),
    ],
)
async def test_lifecycle_and_cancellation(new_user, age, status, can_cancel):
    user = await new_user()
    order = await order_one(user)
    placed_at = datetime.now(UTC) - timedelta(seconds=age)
    await execute(update(Order).where(Order.id == order["order_id"]).values(placed_at=placed_at))
    now = (await user.get(f"/api/orders/{order['order_id']}")).json()
    assert (now["status"], now["can_cancel"]) == (status, can_cancel)
    times = [s["at"] for s in now["timeline"]]
    assert now["timeline"][0]["status"] == "PLACED" and times == sorted(times)

    response = await user.post(f"/api/orders/{order['order_id']}/cancel")
    if can_cancel:
        assert response.json()["status"] == "CANCELLED"
        later = (await user.get(f"/api/orders/{order['order_id']}")).json()
        assert later["status"] == "CANCELLED" and not later["can_cancel"]
        again = await user.post(f"/api/orders/{order['order_id']}/cancel")
        assert error_code(again) == "CANNOT_CANCEL"
    else:
        assert error_code(response) == "CANNOT_CANCEL"


async def test_users_cannot_reach_each_others_carts_or_orders(new_user):
    a, b = await new_user(), await new_user()
    order = await order_one(a)
    await add(a, "D0002")
    a_confirmation = (await preview(a)).json()["confirmation_id"]

    assert (await b.get("/api/cart")).json()["items"] == []
    assert (await b.get("/api/orders")).json() == []
    assert (await b.get(f"/api/orders/{order['order_id']}")).status_code == 404
    assert (await b.post(f"/api/orders/{order['order_id']}/cancel")).status_code == 404
    await add(b, "D0002")  # an identical cart does not make A's confirmation usable
    assert error_code(await place(b, a_confirmation)) == "CONFIRMATION_INVALID"

    assert (await a.get(f"/api/orders/{order['order_id']}")).json()["status"] == "PLACED"
    assert len((await a.get("/api/cart")).json()["items"]) == 1
    async with get_sessionmaker()() as session:
        used = select(func.count()).select_from(Confirmation).where(
            Confirmation.id == a_confirmation, Confirmation.used_at.is_not(None)
        )  # fmt: skip
        assert await session.scalar(used) == 0
