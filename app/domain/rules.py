"""The guardrails. Every path that shows, adds, previews or places a dish goes through here.

See docs/RULES.md. This module is pure: no database, no HTTP, no model.
"""

import math
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol

from app.domain.profile import TRACKED_ALLERGENS, distance_km

SECOND_YES_ABOVE = 2000
MAX_QUANTITY = 50
ROAD_FACTOR = 1.3
SPEED_KMH = 25

_STRICTEST_FIRST = ("jain", "veg", "eggetarian", "nonveg")


class DishLike(Protocol):
    name: str
    veg_type: str
    jain_friendly: bool
    allergens: list[str]


class Place(Protocol):
    lat: float
    lng: float


@dataclass(frozen=True)
class Block:
    code: str
    message: str


@dataclass(frozen=True)
class Limits:
    diet: str
    allergens: frozenset[str]
    max_total: int | None = None  # stated by the user for this order: a hard limit
    budget: int | None = None  # the profile's default: going over needs a second yes

    def tightened(
        self,
        diet: str | None = None,
        allergens: Iterable[str] = (),
        max_total: int | None = None,
    ) -> "Limits":
        """Add limits stated in chat. Diet and allergens can only become stricter."""
        return Limits(
            diet=strictest(self.diet, diet),
            allergens=self.allergens | set(allergens),
            max_total=max_total if max_total is not None else self.max_total,
            budget=self.budget,
        )

    @property
    def unverified_allergens(self) -> list[str]:
        """Allergens the dataset has no tag for, so we can only match them by dish name."""
        return sorted(self.allergens - TRACKED_ALLERGENS)


def strictest(diet: str, other: str | None) -> str:
    # Each diet allows everything the stricter ones do, so the strictest covers both.
    return min(diet, other or diet, key=_STRICTEST_FIRST.index)


def _diet_allows(diet: str, dish: DishLike) -> bool:
    match diet:
        case "jain":
            return dish.jain_friendly and dish.veg_type == "veg"
        case "veg":
            return dish.veg_type == "veg"
        case "eggetarian":
            return dish.veg_type in {"veg", "egg"}
        case "nonveg":
            return True
    return False  # an unknown diet allows nothing


def check_dish(dish: DishLike, limits: Limits) -> Block | None:
    """Return why this dish is off limits, or None if it is allowed."""
    words = set(re.findall(r"\w+", dish.name.lower()))
    found = limits.allergens & (set(dish.allergens) | words)
    if found:
        names = ", ".join(sorted(found)).replace("_", " ")
        return Block(
            "ALLERGEN_BLOCKED", f"{dish.name} contains {names}, which this profile avoids."
        )
    if not _diet_allows(limits.diet, dish):
        return Block("DIET_BLOCKED", f"{dish.name} does not fit a {limits.diet} diet.")
    return None


def check_total(total: int, limits: Limits) -> Block | None:
    if limits.max_total is not None and total > limits.max_total:
        return Block(
            "OVER_STATED_LIMIT",
            f"The total is ₹{total}, above the stated limit of ₹{limits.max_total}. "
            "Remove something, or state a new limit.",
        )
    return None


def second_yes_reasons(total: int, limits: Limits) -> list[str]:
    reasons = []
    if total > SECOND_YES_ABOVE:
        reasons.append(f"The total of ₹{total} is above ₹{SECOND_YES_ABOVE}.")
    if limits.budget is not None and total > limits.budget:
        reasons.append(f"The total of ₹{total} is above the usual budget of ₹{limits.budget}.")
    return reasons


def eta_minutes(prep_minutes: int, restaurant: Place, user: Place) -> int:
    km = distance_km((restaurant.lat, restaurant.lng), (user.lat, user.lng))
    return math.ceil(prep_minutes + km * ROAD_FACTOR / SPEED_KMH * 60)


def safe_name(text: str) -> str:
    """Names are third-party data. Keep them short and plain so they cannot carry a message."""
    return " ".join(re.sub(r"[^\w\s()&'.,-]", " ", text).split())[:60]
