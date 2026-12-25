from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Restaurant, User
from app.services import orders
from app.views import SuggestionsOut

INDIA = ZoneInfo("Asia/Kolkata")

# (from hour, name of the meal, [(cuisine that must exist in the city, what to say)])
_MEALS: tuple[tuple[int, str, tuple[tuple[str, str], ...]], ...] = (
    (0, "late-night bite", (
        ("Desserts", "Something sweet for a late-night craving"),
        ("Biryani", "Biryani that arrives in 40 minutes"),
        ("Chinese", "Noodles, not too spicy"),
    )),
    (5, "breakfast", (
        ("South Indian", "Idli or dosa for breakfast"),
        ("Street Food", "A quick breakfast under ₹200"),
        ("Healthy", "A healthy start to the day"),
    )),
    (11, "lunch", (
        ("Healthy", "A light lunch under ₹300"),
        ("Biryani", "Biryani for lunch"),
        ("North Indian", "Dal and rice for lunch"),
    )),
    (16, "evening snack", (
        ("Street Food", "Chaat for an evening snack"),
        ("South Indian", "Hot vada in 30 minutes"),
        ("Desserts", "A dessert under ₹250"),
    )),
    (19, "dinner", (
        ("North Indian", "Something spicy for dinner under ₹400"),
        ("Biryani", "Dinner for two: biryani"),
        ("South Indian", "Masala dosa for dinner"),
        ("Chinese", "Chinese for dinner in 40 minutes"),
    )),
    (23, "late-night bite", (
        ("Desserts", "Something sweet for a late-night craving"),
        ("Biryani", "Biryani that arrives in 40 minutes"),
        ("Chinese", "Noodles, not too spicy"),
    )),
)  # fmt: skip


_GREETINGS = {
    "late-night bite": "In the mood for a late-night bite?",
    "evening snack": "Time for an evening snack?",
}


def meal_at(now: datetime) -> str:
    return next(name for hour, name, _ in reversed(_MEALS) if now.hour >= hour)


async def suggest(session: AsyncSession, user: User, now: datetime | None = None) -> SuggestionsOut:
    now = now or datetime.now(INDIA)
    cuisines = set(
        await session.scalars(
            select(Restaurant.cuisine).where(Restaurant.city == user.city, Restaurant.is_open)
        )
    )
    _, meal, ideas = next(m for m in reversed(_MEALS) if now.hour >= m[0])
    prompts = [text for cuisine, text in ideas if cuisine in cuisines][:3]
    return SuggestionsOut(
        greeting=_GREETINGS.get(meal, f"What would you like for {meal}?"),
        usuals=await orders.favourites(session, user),
        prompts=[*prompts, "Surprise me"][:4],
    )
