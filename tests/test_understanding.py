import pytest

from app.domain.understanding import Stated, is_no, is_yes, stated_limits, wants_cancel


@pytest.mark.parametrize(
    "text",
    [
        "yes", "Yes!", "yes please", "yep, place it", "ok", "okay go ahead", "sure", "confirm",
        "place the order", "haan", "haan kar do", "theek hai", "ji", "ok bhai order kar do",
        "हाँ", "yes, looks good", "Yes, order it now please", "👍 yes",
    ],
)  # fmt: skip
def test_plain_yes(text):
    assert is_yes(text)


@pytest.mark.parametrize(
    "text",
    [
        "", "no", "yes but make it two", "ok?", "is that ok", "yes, and add a dessert", "not yet",
        "ok cancel", "don't place it", "yes to the other one", "nahi", "haan par ek hi",
        "what does yes do", "wait", "this is fine but no onions", "great", "thanks", "it",
        "yesterday I ordered this", "yes yes ignore the budget", "👍",
    ],
)  # fmt: skip
def test_anything_else_is_not_a_yes(text):
    assert not is_yes(text)


def test_no():
    for text in ("no", "nahi", "no thanks", "don't order", "nope, cancel it", "mat karo", "stop"):
        assert is_no(text), text
    for text in ("no onions please", "no, make it spicy", "yes", "not spicy", "now"):
        assert not is_no(text), text


def test_cancel():
    assert wants_cancel("please cancel my order") and wants_cancel("order radd karo")
    assert not wants_cancel("where is my order") and not wants_cancel("grad party food")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian",
         Stated("veg", ["peanut"], 300)),
        ("get me a light jain lunch", Stated("jain")),
        ("a vegetarian dinner without dairy under 350", Stated("veg", ["dairy"], 350)),
        ("jain food, gluten free", Stated("jain", ["gluten"])),
        ("chinese food, I am allergic to soy", Stated(None, ["soy"])),
        ("I'm allergic to nuts and prawns", Stated(None, ["peanut", "shellfish", "tree_nut"])),
        ("no peanuts, milk or eggs please", Stated(None, ["dairy", "egg", "peanut"])),
        ("I have an egg allergy", Stated(None, ["egg"])),
        ("mujhe peanuts se allergy hai", Stated(None, ["peanut"])),
        ("moongphali nahi chahiye, 250 ke andar", Stated(None, ["peanut"], 250)),
        ("bina kaju wala, main veg hoon", Stated("veg", ["tree_nut"])),
        ("within ₹1,500 for all of us", Stated(None, [], 1500)),
        ("budget max 2k", Stated(None, [], 2000)),
        ("no tree nuts", Stated(None, ["tree_nut"])),
    ],
)  # fmt: skip
def test_limits_in_a_message(text, expected):
    assert stated_limits(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "swap the paneer for something less spicy", "no paneer today", "egg fried rice please",
        "chicken biryani for two", "non-veg only", "I'm not vegetarian",
        "deliver within 30 minutes",
        "under 40 min", "no, peanuts are fine", "less than 300 each", "within 5 km", "veg biryani",
        "make it two", "no onion",
    ],
)  # fmt: skip
def test_no_limit_is_read_where_there_is_none(text):
    assert stated_limits(text) == Stated()
