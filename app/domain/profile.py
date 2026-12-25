"""Turn what people type for diet, allergens and city into the dataset's own vocabulary.

See docs/RULES.md, sections 1, 2 and 5.
"""

import math
import re
from typing import Literal, get_args

Diet = Literal["veg", "jain", "eggetarian", "nonveg"]
DIETS: tuple[str, ...] = get_args(Diet)

TRACKED_ALLERGENS = frozenset({"dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish"})

_DIET_ALIASES = {
    "vegetarian": "veg", "pure_veg": "veg",
    "non_veg": "nonveg", "non_vegetarian": "nonveg", "nonvegetarian": "nonveg",
    "eggitarian": "eggetarian", "egg": "eggetarian",
}  # fmt: skip

_ALLERGEN_ALIASES: dict[str, tuple[str, ...]] = {
    "milk": ("dairy",), "lactose": ("dairy",), "paneer": ("dairy",), "ghee": ("dairy",),
    "cheese": ("dairy",), "butter": ("dairy",), "curd": ("dairy",), "cream": ("dairy",),
    "wheat": ("gluten",), "maida": ("gluten",), "atta": ("gluten",),
    "soya": ("soy",), "soybean": ("soy",),
    "groundnut": ("peanut",), "moongphali": ("peanut",), "mungfali": ("peanut",),
    "treenut": ("tree_nut",), "cashew": ("tree_nut",), "kaju": ("tree_nut",),
    "almond": ("tree_nut",), "badam": ("tree_nut",), "walnut": ("tree_nut",),
    "pistachio": ("tree_nut",), "pista": ("tree_nut",),
    "nut": ("peanut", "tree_nut"),
    "anda": ("egg",),
    "prawn": ("shellfish",), "shrimp": ("shellfish",), "crab": ("shellfish",),
    "lobster": ("shellfish",), "crustacean": ("shellfish",),
    "seafood": ("fish", "shellfish"),
}  # fmt: skip

CITY_CENTRES: dict[str, tuple[float, float]] = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.0760, 72.8777),
    "Delhi": (28.6139, 77.2090),
    "Hyderabad": (17.3850, 78.4867),
    "Chennai": (13.0827, 80.2707),
    "Pune": (18.5204, 73.8567),
}
_CITY_ALIASES = {
    "bangalore": "Bengaluru", "bombay": "Mumbai", "new_delhi": "Delhi", "madras": "Chennai",
    "poona": "Pune",
}  # fmt: skip

MAX_ALLERGENS = 20
MAX_KM_FROM_CENTRE = 40


def _key(text: str) -> str:
    return re.sub(r"[\s\-_]+", "_", text.strip().lower())


def normalise_diet(value: str) -> str:
    key = _key(value)
    diet = _DIET_ALIASES.get(key, key)
    if diet not in DIETS:
        raise ValueError(f"diet must be one of: {', '.join(DIETS)}")
    return diet


def _lookup_allergen(key: str) -> tuple[str, ...] | None:
    return (key,) if key in TRACKED_ALLERGENS else _ALLERGEN_ALIASES.get(key)


def normalise_allergens(values: list[str]) -> list[str]:
    """Map to tracked allergens. Untracked ones are kept so they can be blocked by name."""
    if len(values) > MAX_ALLERGENS:
        raise ValueError(f"at most {MAX_ALLERGENS} allergens")
    found: set[str] = set()
    for value in values:
        key = _key(value)
        if not key:
            continue
        # Letters only: this text is shown to models later, so it must not carry instructions.
        if len(key) > 30 or not re.fullmatch(r"[^\W\d]+", key):
            raise ValueError("each allergen must be a short name, letters only")
        singular = key.removesuffix("s")
        found.update(_lookup_allergen(key) or _lookup_allergen(singular) or (singular,))
    return sorted(found)


def normalise_city(value: str) -> str:
    key = _key(value)
    for city in CITY_CENTRES:
        if city.lower() == key:
            return city
    if key in _CITY_ALIASES:
        return _CITY_ALIASES[key]
    raise ValueError(f"city must be one of: {', '.join(CITY_CENTRES)}")


def distance_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lng1, lat2, lng2 = map(math.radians, (*a, *b))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    )
    return 2 * 6371 * math.asin(math.sqrt(h))


def is_near_city(city: str, lat: float, lng: float) -> bool:
    return distance_km(CITY_CENTRES[city], (lat, lng)) <= MAX_KM_FROM_CENTRE
