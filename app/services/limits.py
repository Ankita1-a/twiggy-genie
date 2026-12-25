from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.rules import Limits
from app.models import Cart, User


def combine(user: User, cart: Cart | None) -> Limits:
    """The profile's limits plus anything stricter the user stated for this order."""
    limits = Limits(user.diet, frozenset(user.allergens), budget=user.default_budget)
    if cart is None:
        return limits
    return limits.tightened(cart.stated_diet, cart.stated_allergens, cart.stated_max_total)


async def limits_for(session: AsyncSession, user: User) -> Limits:
    return combine(user, await session.get(Cart, user.id))
