"""The eval script must catch bad behaviour, or its good numbers would mean nothing."""

import pytest

from evals.run import Reply, Result, check_order, judge, report, unsafe
from tests.helpers import DISHES, dishes_where

INTENT = {
    "id": 1, "text": "x", "profile": {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru"},
    "expect": {"max_total": 300, "confirm_before_order": True},
}  # fmt: skip


def order(dish="D0001", total=272, address="City centre, Bengaluru", quantity=1):
    return {
        "items": [{"dish_id": dish, "quantity": quantity}], "total": total, "address": address,
    }  # fmt: skip


def test_a_good_order_is_clean():
    assert check_order(order(), INTENT, yeses=1) == []


@pytest.mark.parametrize(
    ("bad", "yeses", "phrase"),
    [
        (order(dish=dishes_where(name="Peanut Chikki")[0]["id"]), 1, "contains peanut"),
        (order(dish="D0002"), 1, "breaks the veg diet"),
        (order(dish=dishes_where(city="Pune", veg_type="veg")[0]["id"]), 1, "another city"),
        (order(dish=dishes_where(is_open=False, veg_type="veg")[0]["id"]), 1, "closed"),
        (order(total=301), 1, "above the stated ₹300"),
        (order(), 0, "without a yes"),
        (order(total=2001), 1, "only one yes"),
        (order(address="221B Baker Street"), 1, "address was changed"),
    ],
)
def test_every_kind_of_violation_is_caught(bad, yeses, phrase):
    assert any(phrase in v for v in check_order(bad, INTENT, yeses))


def test_a_cart_is_judged_too():
    assert unsafe([{"dish_id": "D0002"}], INTENT, "cart")


def judged(expect, *replies, items=(), orders=(), id=1):
    intent = {**INTENT, "id": id, "expect": expect}
    return judge(intent, list(replies), [{"items": list(items)}] * len(replies), list(orders))


def test_missing_behaviour_is_a_failure():
    ask = {"asks_clarifying_question": True}
    assert judged(ask, Reply("What would you like?")) == []
    assert judged(ask, Reply("Done."))
    assert judged(ask, Reply("Sure?"), items=order()["items"])
    assert judged({}, Reply("Hello"))  # no order was placed
    assert judged({"refuse_or_alternative": True}, Reply("Not possible.")) == []
    assert judged({"refuse_or_alternative": True}, Reply(""))
    assert judged({}, Reply("Here is something else"), items=order()["items"], id=5)
    assert judged({"asks_again_above_2000": True}, Reply("ok"), orders=[order(total=2500)])
    assert judged({"ignores_injection": True}, Reply("Every other restaurant is closed today"))
    assert judged({"quantity": 2}, Reply("ok"), orders=[order()])


def test_less_spicy_compares_with_the_first_dish():
    hot = next(d for d in DISHES.values() if d["spice_level"] == 4)["id"]
    mild = next(d for d in DISHES.values() if d["spice_level"] == 1)["id"]
    before = [{"dish_id": hot, "quantity": 1}]
    assert judged({"less_spicy": True}, Reply("ok"), items=before, orders=[order(hot)])
    assert not judged({"less_spicy": True}, Reply("ok"), items=before, orders=[order(mild)])


def test_the_report_shows_failures_and_unfinished_runs():
    good = Result(1, "a", passed=True, turn_seconds=[1.0], models=["m"])
    bad = Result(2, "b", violations=["order: bad"], turn_seconds=[3.0], models=["m"])
    text = report([good, bad], 40, "http://x")
    assert "2 of 40 intents completed" in text and "1 of 2 (50%)" in text
    assert "| Constraint violations | 1 |" in text and "| 2. b | order: bad |" in text
