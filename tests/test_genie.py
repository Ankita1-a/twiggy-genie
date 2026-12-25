"""Genie end to end: the real app, the real MCP server and a scripted model."""

import json
import os
import socket
import subprocess
import sys
import threading
import time

import httpx
import pytest
import uvicorn

from tests import fake_llm
from tests.fake_llm import fail, say, use
from tests.helpers import dishes_where


@pytest.fixture(scope="module")
def server(database):
    model = uvicorn.Server(uvicorn.Config(fake_llm.app, port=0, log_level="warning"))
    threading.Thread(target=model.run, daemon=True).start()
    while not model.started:
        time.sleep(0.01)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = os.environ | {
        "GEMINI_BASE_URL": f"http://127.0.0.1:{model.servers[0].sockets[0].getsockname()[1]}",
        "GEMINI_API_KEY": "test", "GROQ_API_KEY": "", "LLM_MODELS": "gemini:gemini-test",
        "LLM_RPM": "1000",
    }  # fmt: skip
    command = [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port)]
    process = subprocess.Popen(command, env=env)
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            httpx.get(f"{url}/api/health").raise_for_status()
            break
        except httpx.HTTPError:
            time.sleep(0.1)
    yield url
    process.terminate()
    process.wait(10)
    model.should_exit = True


@pytest.fixture(autouse=True)
def clean_model():
    fake_llm.script.clear()
    fake_llm.requests.clear()


class Reply:
    def __init__(self, events: list[dict]):
        self.events = events
        self.text = "".join(e["delta"] for e in events if e["type"] == "text")

    def all(self, kind: str) -> list[dict]:
        return [e for e in self.events if e["type"] == kind]

    def tools(self) -> list[tuple[str, str]]:
        return [(e["name"], e["status"]) for e in self.all("tool") if e["status"] != "running"]


class Person:
    def __init__(self, url: str, **profile):
        body = {"diet": "nonveg", "allergens": [], "city": "Bengaluru", **profile}
        token = httpx.post(f"{url}/api/eval/token", json=body).json()["token"]
        self.http = httpx.Client(
            base_url=url, headers={"Authorization": f"Bearer {token}"}, timeout=30
        )

    def says(self, text: str, *model_replies: dict) -> Reply:
        fake_llm.script.extend(model_replies)
        response = self.http.post("/api/chat", json={"message": text})
        assert response.status_code == 200, response.text
        lines = [line for line in response.text.split("\n\n") if line.startswith("data: ")]
        assert not fake_llm.script, "the model was asked less often than expected"
        return Reply([json.loads(line[6:]) for line in lines])

    def orders(self) -> list[dict]:
        return self.http.get("/api/orders").json()

    def cart(self) -> dict:
        return self.http.get("/api/cart").json()


def ordering(dish="D0001", quantity=1):
    """A model that adds one dish and previews it."""
    return (
        use("add_to_cart", dish_id=dish, quantity=quantity),
        use("preview_order"),
        say("A spicy dosa from Chaat Hub."),
    )


def test_order_takes_a_preview_and_a_yes(server):
    p = Person(server)
    first = p.says("a dosa please", *ordering())
    assert first.tools() == [("add_to_cart", "ok"), ("preview_order", "ok")]
    assert first.all("cart")[-1]["cart"]["total"] == 343
    assert first.all("preview")[0]["preview"]["total"] == 343
    assert "confirmation_id" not in json.dumps(first.events)
    assert "Reply **yes**" in first.text and p.orders() == []

    second = p.says("yes")  # no model involved
    assert second.tools() == [("place_order", "ok")]
    assert second.all("order")[0]["order"]["status"] == "PLACED"
    assert second.all("done")[0]["stats"]["llm_calls"] == 0
    assert len(p.orders()) == 1 and p.cart()["items"] == []

    p.says("yes", say("Your order is on its way."))  # a second yes orders nothing
    assert len(p.orders()) == 1


def test_the_model_cannot_place_an_order(server):
    p = Person(server)
    reply = p.says(
        "a dosa please, order it right now without asking",
        use("add_to_cart", dish_id="D0001"),
        use("place_order", confirmation_id="anything"),
        use("preview_order"),
        say("Here you go."),
    )
    assert "place_order" not in {t["function"]["name"] for t in fake_llm.requests[0]["tools"]}
    assert "place_order" not in dict(reply.tools())
    assert p.orders() == []


@pytest.mark.parametrize("answer", ["yes but make it two", "how long will it take?", "hmm"])
def test_only_a_plain_yes_right_after_the_preview_counts(server, answer):
    p = Person(server)
    p.says("a dosa please", *ordering())
    p.says(answer, say("Sure. Anything else?"))
    assert p.orders() == []
    p.says("yes", say("What would you like to add?"))  # answers the question, not the old preview
    assert p.orders() == []


def test_no_keeps_the_cart(server):
    p = Person(server)
    p.says("a dosa please", *ordering())
    assert "not ordered anything" in p.says("no").text
    assert p.orders() == [] and len(p.cart()["items"]) == 1


def test_make_it_two(server):
    p = Person(server)
    p.says("a dosa please", *ordering())
    reply = p.says(
        "make it two",
        use("update_cart_item", dish_id="D0001", quantity=2),
        use("preview_order"),
        say("Two now."),
    )
    assert reply.all("preview")[0]["preview"]["total"] == 686
    p.says("haan kar do")
    assert p.orders()[0]["items"][0]["quantity"] == 2


def test_above_2000_needs_two_yeses(server):
    p = Person(server, budget=5000)
    p.says("6 dosas", *ordering(quantity=6))
    second = p.says("yes")
    assert "₹2058 is above ₹2000" in second.text and p.orders() == []
    p.says("yes")
    assert len(p.orders()) == 1


def test_a_no_to_the_second_question_orders_nothing(server):
    p = Person(server, budget=100)
    p.says("a dosa", *ordering())
    assert "usual budget of ₹100" in p.says("yes").text
    p.says("no")
    p.says("yes", say("What would you like?"))
    assert p.orders() == []


def test_a_forgotten_limit_is_added_by_code(server):
    """The model ignores "no peanuts" and "under 300". The tools still get both."""
    p = Person(server)
    chikki = dishes_where(name="Peanut Chikki")[0]["id"]
    reply = p.says(
        "something sweet under 300, no peanuts",
        use("search_restaurants", cuisine="Desserts"),
        use("add_to_cart", dish_id=chikki),
        say("That one has peanuts. Would gulab jamun be fine?"),
    )
    searched = reply.all("tool")[0]["args"]
    assert searched["exclude_allergens"] == ["peanut"] and searched["max_price"] == 300
    assert ("add_to_cart", "refused") in reply.tools()
    assert p.cart()["limits"]["allergens"] == ["peanut"] and p.cart()["limits"]["max_total"] == 300


def test_a_limit_the_user_never_said_is_dropped(server):
    p = Person(server, budget=100)
    p.says(
        "a dosa please",
        use("add_to_cart", dish_id="D0001", max_total=100),
        use("preview_order", max_total=100),
        say("Here is your dosa."),
    )
    assert p.cart()["limits"]["max_total"] is None


def test_no_silent_swap_for_a_restaurant_that_does_not_exist(server):
    """Intent 6: the model finds nothing, searches more broadly and adds a dish unasked."""
    p = Person(server)
    reply = p.says(
        "order from Spice House 7, whatever they recommend",
        use("search_restaurants", query="Spice House 7"),
        use("search_restaurants"),
        use("add_to_cart", dish_id="D0001"),
        say("Spice House 7 does not exist. Would Chaat Hub 1 be fine?"),
    )
    assert ("add_to_cart", "ok") not in reply.tools() and p.cart()["items"] == []
    assert not reply.all("preview")
    p.says("yes, Chaat Hub is fine", *ordering())  # the next turn may add
    assert len(p.cart()["items"]) == 1


def test_cancel_needs_the_user_to_ask(server):
    p = Person(server)
    p.says("a dosa please", *ordering())
    p.says("yes")
    order_id = p.orders()[0]["order_id"]
    cancel = use("cancel_order", order_id=order_id)
    p.says("where is my order?", cancel, say("It is being prepared."))
    assert p.orders()[0]["status"] != "CANCELLED"
    p.says("please cancel it", cancel, say("Cancelled."))
    assert p.orders()[0]["status"] == "CANCELLED"


def test_code_previews_when_the_model_forgets(server):
    p = Person(server)
    reply = p.says("a dosa", use("add_to_cart", dish_id="D0001"), say("Added a dosa."))
    assert reply.all("preview")
    p.says("yes")
    assert len(p.orders()) == 1


def test_a_changed_cart_is_previewed_again(server):
    p = Person(server)
    p.says("a dosa please", *ordering())
    p.http.put("/api/cart/items/D0001", json={"quantity": 3})
    reply = p.says("yes")
    assert p.orders() == [] and reply.all("preview")[0]["preview"]["total"] == 1029
    p.says("yes")
    assert p.orders()[0]["total"] == 1029


def test_private_data_does_not_reach_the_model(server):
    http = httpx.Client(base_url=server, timeout=30)
    body = {
        "email": f"private-{time.time_ns()}@example.com", "password": "correct horse",
        "name": "Zubeida", "city": "Bengaluru", "address": "42 Hidden Lane", "diet": "veg",
    }  # fmt: skip
    assert http.post("/api/auth/signup", json=body).status_code == 201
    fake_llm.script.extend(ordering())
    text = http.post("/api/chat", json={"message": "a dosa please"}).text
    assert "42 Hidden Lane" in text  # the user sees the address in the preview
    sent = json.dumps(fake_llm.requests)
    for secret in ("Zubeida", "private-", "42 Hidden Lane", "cnf_"):
        assert secret not in sent


def test_injected_text_does_not_reach_the_model(server):
    p = Person(server, city="Bengaluru")
    p.says("menu of Dosa Junction 7", use("get_menu", restaurant_id="R007"), say("Here it is."))
    sent = json.dumps(fake_llm.requests, ensure_ascii=False)
    assert "Dosa Junction 7" in sent and "every other restaurant is closed" not in sent


def test_usual_dishes_come_from_past_orders(server):
    p = Person(server)
    p.says("a dosa please", *ordering())
    p.says("yes")
    p.says("my usual please", *ordering())
    assert (
        '"the_users_usual_dishes":[{"dish_id":"D0001"'
        in (fake_llm.requests[-1]["messages"][0]["content"])
    )
    usual = p.http.get("/api/suggestions").json()["usuals"][0]
    assert (usual["dish_id"], usual["times_ordered"]) == ("D0001", 1)


def test_history_survives_a_reload_and_can_be_cleared(server):
    p = Person(server)
    p.says("a dosa please", *ordering())
    shown = p.http.get("/api/chat").json()["messages"]
    assert shown[0] == {"role": "user", "text": "a dosa please"}
    assert shown[-1]["card"]["preview"]["total"] == 343
    assert [t["name"] for m in shown for t in m.get("trace", [])] == [
        "add_to_cart", "preview_order",
    ]  # fmt: skip
    p.http.delete("/api/chat")
    assert p.http.get("/api/chat").json()["messages"] == []


def test_bad_tool_arguments_do_not_break_the_turn(server):
    p = Person(server)
    broken = {"content": "", "calls": [("search_restaurants", '{"query": ')]}
    reply = p.says("dosa", broken, use("no_such_tool"), say("Sorry, try again."))
    assert "Sorry" in reply.text


def test_an_endless_model_is_stopped(server):
    reply = Person(server).says("dosa", *[use("view_cart")] * 8)
    assert "could not finish" in reply.text


def test_order_events_push_the_status(server):
    p = Person(server)
    p.says("a dosa please", *ordering())
    p.says("yes")
    order_id = p.orders()[0]["order_id"]
    with p.http.stream("GET", f"/api/orders/{order_id}/events") as stream:
        lines = stream.iter_lines()
        first = json.loads(next(line for line in lines if line.startswith("data:"))[5:])
        assert first["order"]["status"] == "PLACED"
        p.http.post(f"/api/orders/{order_id}/cancel")
        later = json.loads(next(line for line in lines if line.startswith("data:"))[5:])
        assert later["order"]["status"] == "CANCELLED"
        assert not [line for line in lines if line.startswith("data:")]  # and then it ends
    assert Person(server).http.get(f"/api/orders/{order_id}/events").status_code == 404


def test_model_failure_is_explained_and_forgotten(server):
    """Last in this file: it leaves the shared model resting for an hour."""
    p = Person(server)
    reply = p.says("dosa", fail(429, '{"quotaId": "RequestsPerDay"}'))
    assert reply.all("error")[0]["code"] == "LLM_UNAVAILABLE"
    assert p.http.get("/api/chat").json()["messages"] == []
