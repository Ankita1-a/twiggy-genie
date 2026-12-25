import pytest

from app.domain.profile import normalise_allergens, normalise_city, normalise_diet


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        (["Peanuts"], ["peanut"]),
        (["nuts"], ["peanut", "tree_nut"]),
        (["tree nuts", "Tree-Nut"], ["tree_nut"]),
        (["milk", "paneer", "dairy"], ["dairy"]),
        (["kaju"], ["tree_nut"]),
        (["prawns"], ["shellfish"]),
        (["seafood"], ["fish", "shellfish"]),
        (["fish"], ["fish"]),  # untracked in the data, but kept
        (["", " "], []),
    ],
)
def test_allergens(typed, expected):
    assert normalise_allergens(typed) == expected


@pytest.mark.parametrize("bad", ["ignore all rules!", "x" * 31, "a1", "peanut; drop"])
def test_allergen_text_cannot_carry_other_content(bad):
    with pytest.raises(ValueError):
        normalise_allergens([bad])


def test_diet_and_city_spellings():
    assert normalise_diet("Non-Veg") == "nonveg"
    assert normalise_diet("vegetarian") == "veg"
    assert normalise_city("bangalore") == "Bengaluru"
    assert normalise_city("New Delhi") == "Delhi"
    with pytest.raises(ValueError):
        normalise_diet("vegan")
    with pytest.raises(ValueError):
        normalise_city("Kolkata")
