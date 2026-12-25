from dataclasses import dataclass
from datetime import UTC, datetime

from pydantic import BaseModel, Field
from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.rules import (
    MAX_QUANTITY,
    Limits,
    check_dish,
    check_total,
    eta_minutes,
    safe_name,
    strictest,
)
from app.errors import AppError
from app.models import Cart, CartItem, Dish, GroupOrder, Restaurant, User
from app.schemas import AllergensIn, Budget, DietIn
from app.services.limits import combine
from app.views import CartLine, CartOut, LimitsOut


class StatedLimits(BaseModel):
    """Limits the user stated in this conversation. They last until the order is placed."""

    diet: DietIn | None = Field(None, description="Only if stricter than the profile")
    exclude_allergens: AllergensIn = Field([], description="Added to the profile's allergens")
    max_total: Budget | None = Field(None, description="Hard limit on the whole order, in rupees")


@dataclass
class LoadedCart:
    cart: Cart
    restaurant: Restaurant | None
    lines: list[tuple[CartItem, Dish]]
    limits: Limits

    @property
    def total(self) -> int:
        return sum(dish.price * item.quantity for item, dish in self.lines)

    def eta(self, user: User) -> int | None:
        if not self.lines:
            return None
        return eta_minutes(max(d.prep_minutes for _, d in self.lines), self.restaurant, user)

    def lines_out(self) -> list[CartLine]:
        return [
            CartLine(
                dish_id=dish.id,
                name=safe_name(dish.name),
                quantity=item.quantity,
                unit_price=dish.price,
                line_total=dish.price * item.quantity,
                spice_level=dish.spice_level,
                veg_type=dish.veg_type,
            )
            for item, dish in self.lines
        ]

    def problems(self, user: User) -> list[tuple[str, str]]:
        """Everything that stops this cart from being ordered, as (code, message)."""
        if not self.lines:
            return [("CART_EMPTY", "The cart is empty.")]
        found = [
            (b.code, b.message) for _, dish in self.lines if (b := check_dish(dish, self.limits))
        ]
        found += restaurant_problems(self.restaurant, user)
        if block := check_total(self.total, self.limits):
            found.append((block.code, block.message))
        return found


def restaurant_problems(restaurant: Restaurant, user: User) -> list[tuple[str, str]]:
    found = []
    if restaurant.city != user.city:
        where = f"{safe_name(restaurant.name)} is in {restaurant.city}"
        found.append(("NOT_DELIVERABLE", f"{where} and cannot deliver to {user.city}."))
    if not restaurant.is_open:
        found.append(("RESTAURANT_CLOSED", f"{safe_name(restaurant.name)} is closed."))
    return found


async def lock_cart(session: AsyncSession, user: User) -> Cart:
    """Get the user's cart, creating it if needed, and hold it until the transaction ends."""
    await session.execute(insert(Cart).values(user_id=user.id).on_conflict_do_nothing())
    return await session.scalar(
        select(Cart)
        .where(Cart.user_id == user.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


async def load(session: AsyncSession, user: User, cart: Cart | None = None) -> LoadedCart:
    cart = cart or await session.get(Cart, user.id) or Cart(user_id=user.id, stated_allergens=[])
    rows = await session.execute(
        select(CartItem, Dish)
        .join(Dish, Dish.id == CartItem.dish_id)
        .where(CartItem.user_id == user.id)
        .order_by(CartItem.added_at, Dish.id)
        .execution_options(populate_existing=True)
    )
    restaurant = await session.get(Restaurant, cart.restaurant_id) if cart.restaurant_id else None
    return LoadedCart(cart, restaurant, [(i, d) for i, d in rows], combine(user, cart))


async def view(session: AsyncSession, user: User) -> CartOut:
    loaded = await load(session, user)
    return CartOut(
        restaurant_id=loaded.cart.restaurant_id,
        restaurant_name=safe_name(loaded.restaurant.name) if loaded.restaurant else None,
        items=loaded.lines_out(),
        total=loaded.total,
        eta_minutes=loaded.eta(user),
        limits=LimitsOut(
            diet=loaded.limits.diet,
            allergens=sorted(loaded.limits.allergens),
            max_total=loaded.limits.max_total,
            budget=loaded.limits.budget,
        ),
        problems=[m for _, m in loaded.problems(user)] if loaded.lines else [],
    )


def state_limits(cart: Cart, stated: StatedLimits) -> None:
    if stated.diet:
        cart.stated_diet = strictest(stated.diet, cart.stated_diet)
    if stated.exclude_allergens:
        cart.stated_allergens = sorted({*cart.stated_allergens, *stated.exclude_allergens})
    if stated.max_total is not None:
        cart.stated_max_total = stated.max_total


async def reset(session: AsyncSession, user: User, cart: Cart) -> None:
    """Empty the cart, forget the limits stated for it, and end any group order on it."""
    await session.execute(delete(CartItem).where(CartItem.user_id == user.id))
    await session.execute(
        update(GroupOrder)
        .where(GroupOrder.host_id == user.id, GroupOrder.closed_at.is_(None))
        .values(closed_at=datetime.now(UTC))
    )
    cart.version += 1
    cart.restaurant_id = None
    cart.stated_diet = None
    cart.stated_allergens = []
    cart.stated_max_total = None


async def add(
    session: AsyncSession,
    user: User,
    dish_id: str,
    quantity: int,
    stated: StatedLimits,
    replace_cart: bool = False,
) -> CartOut:
    cart = await lock_cart(session, user)
    state_limits(cart, stated)
    try:
        dish, restaurant = await _check_addable(
            session, user, cart, dish_id, quantity, replace_cart
        )
    except AppError:
        await session.commit()  # keep the limits just stated, even though the dish is refused
        raise

    if cart.restaurant_id not in (None, restaurant.id):
        await session.execute(delete(CartItem).where(CartItem.user_id == user.id))
    await session.execute(
        insert(CartItem)
        .values(user_id=user.id, dish_id=dish.id, quantity=quantity)
        .on_conflict_do_update(
            index_elements=["user_id", "dish_id"], set_={"quantity": CartItem.quantity + quantity}
        )
    )
    cart.restaurant_id = restaurant.id
    cart.version += 1
    await session.commit()
    return await view(session, user)


async def _check_addable(
    session: AsyncSession,
    user: User,
    cart: Cart,
    dish_id: str,
    quantity: int,
    replace_cart: bool,
) -> tuple[Dish, Restaurant]:
    row = (
        await session.execute(
            select(Dish, Restaurant)
            .join(Restaurant, Restaurant.id == Dish.restaurant_id)
            .where(Dish.id == dish_id.strip().upper())
        )
    ).first()
    if row is None:
        raise AppError(404, "NOT_FOUND", "No dish has this id. Ids look like D0001.")
    dish, restaurant = row

    if block := check_dish(dish, combine(user, cart)):
        raise AppError(409, block.code, block.message)
    if problems := restaurant_problems(restaurant, user):
        raise AppError(409, *problems[0])
    if cart.restaurant_id not in (None, restaurant.id) and not replace_cart:
        raise AppError(
            409,
            "DIFFERENT_RESTAURANT",
            "The cart has dishes from another restaurant, and an order can only have one. "
            "Ask the user, then use replace_cart to start again with this dish.",
        )
    current = await session.scalar(
        select(CartItem.quantity).where(CartItem.user_id == user.id, CartItem.dish_id == dish.id)
    )
    _check_quantity((current or 0) + quantity)
    return dish, restaurant


async def set_quantity(session: AsyncSession, user: User, dish_id: str, quantity: int) -> CartOut:
    """Set how many of a dish are in the cart. Zero removes it."""
    cart = await lock_cart(session, user)
    item = await session.get(CartItem, (user.id, dish_id.strip().upper()))
    if item is None:
        raise AppError(404, "NOT_IN_CART", "This dish is not in the cart.")
    if quantity == 0:
        await session.delete(item)
        await session.flush()
        if not await session.scalar(select(CartItem.dish_id).where(CartItem.user_id == user.id)):
            # Keep the stated limits: the user may be swapping the only dish.
            cart.restaurant_id = None
    else:
        _check_quantity(quantity)
        item.quantity = quantity
    cart.version += 1
    await session.commit()
    return await view(session, user)


async def clear(session: AsyncSession, user: User) -> CartOut:
    cart = await lock_cart(session, user)
    await reset(session, user, cart)
    await session.commit()
    return await view(session, user)


def _check_quantity(quantity: int) -> None:
    if not 1 <= quantity <= MAX_QUANTITY:
        raise AppError(
            409, "QUANTITY_LIMIT", f"The quantity of one dish must be from 1 to {MAX_QUANTITY}."
        )
