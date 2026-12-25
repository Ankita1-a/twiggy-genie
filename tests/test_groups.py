from tests.helpers import dishes_where, error_code


async def add(user, dish_id, quantity=1):
    return await user.post("/api/cart/items", json={"dish_id": dish_id, "quantity": quantity})


async def guest_adds(guest, group_id, dish_id, name="Ravi", quantity=1):
    body = {"guest_name": name, "dish_id": dish_id, "quantity": quantity}
    return await guest.post(f"/api/groups/{group_id}/items", json=body)


async def test_friends_add_to_the_hosts_cart(new_user, make_client):
    host, guest = await new_user(allergens=["peanut"]), make_client()
    assert error_code(await host.post("/api/group")) == "CART_EMPTY"
    await add(host, "D0001")
    group = (await host.post("/api/group")).json()
    link = group["group_id"]
    assert (await host.post("/api/group")).json()["group_id"] == link  # one group at a time

    seen = (await guest.get(f"/api/groups/{link}")).json()
    assert seen["restaurant"]["id"] == "R001" and seen["host_name"] == "Eval"
    assert seen["dishes"] and "address" not in str(seen) and "City centre" not in str(seen)

    added = (await guest_adds(guest, link, "D0005", "Ravi <b>", 2)).json()
    assert added["items"] == [{"guest_name": "Ravi b", "dish_name": "Idli Sambar", "quantity": 2}]
    cart = (await host.get("/api/cart")).json()
    assert [(i["dish_id"], i["quantity"]) for i in cart["items"]] == [("D0001", 1), ("D0005", 2)]


async def test_guests_pass_the_same_guardrails(new_user, make_client):
    host, guest = await new_user(diet="veg", allergens=["tree_nut"]), make_client()
    await add(host, "D0001")
    link = (await host.post("/api/group")).json()["group_id"]
    menu = {d["id"] for d in (await guest.get(f"/api/groups/{link}")).json()["dishes"]}
    assert "D0002" not in menu and "D0003" not in menu
    assert error_code(await guest_adds(guest, link, "D0002")) == "DIET_BLOCKED"
    assert error_code(await guest_adds(guest, link, "D0003")) == "ALLERGEN_BLOCKED"
    elsewhere = next(d["id"] for d in dishes_where() if d["restaurant_id"] != "R001")
    assert error_code(await guest_adds(guest, link, elsewhere)) == "WRONG_RESTAURANT"
    assert (await guest_adds(guest, link, "D0001", quantity=11)).status_code == 422
    assert (await guest_adds(guest, "wrong-link", "D0001")).status_code == 404


async def test_a_guest_cancels_an_earlier_preview_and_ordering_ends_the_group(
    new_user, make_client
):
    host, guest = await new_user(), make_client()
    await add(host, "D0001")
    link = (await host.post("/api/group")).json()["group_id"]
    old = (await host.post("/api/orders/preview")).json()["confirmation_id"]
    await guest_adds(guest, link, "D0005")
    refused = await host.post("/api/orders", json={"confirmation_id": old})
    assert error_code(refused) == "CART_CHANGED"
    new = (await host.post("/api/orders/preview")).json()["confirmation_id"]
    placed = await host.post("/api/orders", json={"confirmation_id": new})
    assert placed.json()["status"] == "PLACED"

    assert error_code(await guest_adds(guest, link, "D0005")) == "GROUP_CLOSED"
    await add(host, "D0001")  # a new cart from the same restaurant does not reopen the link
    assert not (await guest.get(f"/api/groups/{link}")).json()["is_open"]
    assert (await host.get("/api/group")).json() is None


async def test_host_can_close_the_group(new_user, make_client):
    host, guest = await new_user(), make_client()
    await add(host, "D0001")
    link = (await host.post("/api/group")).json()["group_id"]
    assert (await host.delete("/api/group")).status_code == 204
    assert error_code(await guest_adds(guest, link, "D0005")) == "GROUP_CLOSED"
