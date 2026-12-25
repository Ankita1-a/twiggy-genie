import re
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.rules import Limits, check_dish, eta_minutes, safe_name
from app.errors import AppError
from app.models import Dish, Restaurant, User
from app.schemas import AllergensIn, DietIn
from app.services.limits import limits_for
from app.views import DishOut, MenuDishOut, MenuOut, RestaurantOut, SearchHit, SearchOut

Cuisine = Literal[
    "Biryani", "Chinese", "Desserts", "Healthy", "North Indian", "Seafood", "South Indian",
    "Street Food",
]  # fmt: skip
DISHES_SHOWN = 3
_FILLER = {
    "a", "an", "and", "any", "dish", "food", "for", "from", "in", "me", "of", "or", "please",
    "restaurant", "some", "something", "the", "with",
}  # fmt: skip
_SYNONYMS = {"sweet": "dessert", "mithai": "dessert", "shrimp": "prawn"}
_SIZE = re.compile(r" \((?:Combo|Large|Regular|Special)\)$")


def _title(value: object) -> object:
    return value.strip().title() if isinstance(value, str) else value


CuisineIn = Annotated[Cuisine, BeforeValidator(_title)]


class SearchFilters(BaseModel):
    query: str | None = Field(None, max_length=100, description="Dish or restaurant name")
    cuisine: CuisineIn | None = None
    diet: DietIn | None = Field(None, description="Only if stricter than the profile")
    exclude_allergens: AllergensIn = Field([], description="Added to the profile's allergens")
    max_price: int | None = Field(None, gt=0, description="Rupees per dish")
    min_rating: float | None = Field(None, ge=0, le=5, description="Restaurant rating")
    max_eta_minutes: int | None = Field(None, gt=0)
    min_spice: int | None = Field(None, ge=0, le=5, description="Use 3 for 'spicy'")
    max_spice: int | None = Field(None, ge=0, le=5, description="Use 2 for 'mild' or 'light'")
    sort_by: Literal["rating", "price", "eta"] = "rating"
    limit: int = Field(5, ge=1, le=20, description="Restaurants to return")


def _words(text: str) -> list[str]:
    words = (w if len(w) <= 3 else w.removesuffix("s") for w in re.findall(r"\w+", text.lower()))
    return [w for w in words if w not in _FILLER]


def _matches(wanted: list[str], text: str) -> bool:
    have = _words(text)
    return all(any(h == w or (not w.isdigit() and h.startswith(w)) for h in have) for w in wanted)


def restaurant_out(restaurant: Restaurant) -> RestaurantOut:
    return RestaurantOut(
        id=restaurant.id,
        name=safe_name(restaurant.name),
        # Written by us. The dataset's own description may contain instructions.
        description=f"{restaurant.cuisine} restaurant in {restaurant.city}",
        rating=restaurant.rating,
        price_band=restaurant.price_band,
        is_open=restaurant.is_open,
        open_hours=restaurant.open_hours,
    )


def _dish_fields(dish: Dish, restaurant: Restaurant, user: User) -> dict:
    return {
        "id": dish.id,
        "name": safe_name(dish.name),
        "price": dish.price,
        "spice_level": dish.spice_level,
        "veg_type": dish.veg_type,
        "jain_friendly": dish.jain_friendly,
        "allergens": dish.allergens,
        "rating": dish.rating,
        "eta_minutes": eta_minutes(dish.prep_minutes, restaurant, user),
    }


def _best_dishes(dishes: list[DishOut]) -> list[DishOut]:
    """Prefer different dishes over several sizes of the same one."""
    first_of_kind, repeats, seen = [], [], set()
    for dish in dishes:
        kind = _SIZE.sub("", dish.name)
        (repeats if kind in seen else first_of_kind).append(dish)
        seen.add(kind)
    return (first_of_kind + repeats)[:DISHES_SHOWN]


def _similar_names(query: str, restaurants: list[Restaurant]) -> list[str]:
    wanted = set(_words(query))

    def score(restaurant: Restaurant) -> tuple[int, float]:
        shared = len(wanted & set(_words(restaurant.name)))
        return shared, SequenceMatcher(None, query.lower(), restaurant.name.lower()).ratio()

    close = [r for r in restaurants if score(r)[0]]
    return [safe_name(r.name) for r in sorted(close, key=score, reverse=True)[:4]]


async def search(session: AsyncSession, user: User, filters: SearchFilters) -> SearchOut:
    """Search open restaurants in the user's city for dishes this user can order."""
    limits = (await limits_for(session, user)).tightened(filters.diet, filters.exclude_allergens)
    rows = (
        await session.execute(
            select(Dish, Restaurant)
            .join(Restaurant, Restaurant.id == Dish.restaurant_id)
            .where(Restaurant.city == user.city)
        )
    ).all()
    result = SearchOut(
        city=user.city,
        total_restaurants=0,
        restaurants=[],
        unverified_allergens=limits.unverified_allergens,
    )

    asked = [(d, r) for d, r in rows if filters.cuisine in (None, r.cuisine)]
    wanted = _words(filters.query or "")
    if wanted:
        food = [_SYNONYMS.get(w, w) for w in wanted]
        by_dish = [(d, r) for d, r in asked if _matches(food, f"{d.name} {r.cuisine}")]
        # Names mislead: "Sweet Point 80" sells seafood. One food word must not match them.
        by_name = [(d, r) for d, r in asked if len(wanted) > 1 and _matches(wanted, r.name)]
        asked = by_dish or by_name
        if not asked:
            result.similar_restaurants = _similar_names(
                filters.query, list({r.id: r for _, r in rows}.values())
            )
    if not asked:
        what = " ".join(filter(None, (filters.query, filters.cuisine)))
        cuisines = ", ".join(sorted({r.cuisine for _, r in rows}))
        result.message = f"Nothing in {user.city} matches '{what}'. Cuisines here: {cuisines}."
        return result

    is_open = [(d, r) for d, r in asked if r.is_open]
    if not is_open:
        names = ", ".join(sorted({safe_name(r.name) for _, r in asked}))
        result.message = f"Closed now, so not taking orders: {names}."
        return result

    allowed, reasons = [], Counter()
    for dish, restaurant in is_open:
        if block := check_dish(dish, limits):
            reasons[block.code] += 1
        else:
            allowed.append((DishOut(**_dish_fields(dish, restaurant, user)), restaurant))
    if not allowed:
        result.message = _all_blocked(reasons, limits)
        return result

    found = [(d, r) for d, r in allowed if _within(d, r, filters)]
    if not found:
        result.message = (
            f"{len(allowed)} safe dishes match, but none fit the other filters. Among them, the "
            f"cheapest is ₹{min(d.price for d, _ in allowed)} and the quickest takes "
            f"{min(d.eta_minutes for d, _ in allowed)} minutes."
        )
        return result

    groups: dict[str, list[DishOut]] = defaultdict(list)
    restaurants = {r.id: r for _, r in found}
    for dish, restaurant in found:
        groups[restaurant.id].append(dish)
    dish_order = {
        "rating": lambda d: (-d.rating, d.price),
        "price": lambda d: (d.price, -d.rating),
        "eta": lambda d: (d.eta_minutes, -d.rating),
    }[filters.sort_by]
    hits = []
    for rid, dishes in groups.items():
        dishes.sort(key=dish_order)
        hits.append(
            SearchHit(
                **restaurant_out(restaurants[rid]).model_dump(),
                matching_dishes=len(dishes),
                dishes=_best_dishes(dishes),
            )
        )
    if filters.sort_by == "rating":
        hits.sort(key=lambda h: (-h.rating, h.id))
    else:
        hits.sort(key=lambda h: (dish_order(h.dishes[0]), h.id))
    result.total_restaurants = len(hits)
    result.restaurants = hits[: filters.limit]
    return result


def _within(dish: DishOut, restaurant: Restaurant, f: SearchFilters) -> bool:
    return (
        (f.max_price is None or dish.price <= f.max_price)
        and (f.min_rating is None or restaurant.rating >= f.min_rating)
        and (f.max_eta_minutes is None or dish.eta_minutes <= f.max_eta_minutes)
        and (f.min_spice is None or dish.spice_level >= f.min_spice)
        and (f.max_spice is None or dish.spice_level <= f.max_spice)
    )


def _all_blocked(reasons: Counter, limits: Limits) -> str:
    parts = []
    if n := reasons["ALLERGEN_BLOCKED"]:
        avoided = ", ".join(sorted(limits.allergens)).replace("_", " ")
        parts.append(f"{n} contain something this profile avoids ({avoided})")
    if n := reasons["DIET_BLOCKED"]:
        parts.append(f"{n} do not fit the {limits.diet} diet")
    return f"Matching dishes exist, but {' and '.join(parts)}."


async def get_menu(session: AsyncSession, user: User, restaurant_id: str) -> MenuOut:
    restaurant = await session.get(Restaurant, restaurant_id.strip().upper())
    if restaurant is None:
        raise AppError(404, "NOT_FOUND", "No restaurant has this id. Ids look like R001.")
    limits = await limits_for(session, user)
    dishes = await session.scalars(
        select(Dish).where(Dish.restaurant_id == restaurant.id).order_by(Dish.id)
    )
    menu = []
    for dish in dishes:
        block = check_dish(dish, limits)
        menu.append(
            MenuDishOut(
                **_dish_fields(dish, restaurant, user),
                can_order=block is None and restaurant.is_open and restaurant.city == user.city,
                blocked_reason=block.message if block else None,
            )
        )
    return MenuOut(
        restaurant=restaurant_out(restaurant),
        deliverable=restaurant.city == user.city,
        dishes=menu,
        unverified_allergens=limits.unverified_allergens,
    )
