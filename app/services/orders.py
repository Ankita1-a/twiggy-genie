import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import get_settings
from app.domain.lifecycle import CANCELLABLE, timeline
from app.domain.rules import check_dish, safe_name, second_yes_reasons
from app.errors import AppError
from app.models import Confirmation, Dish, Order, OrderItem, Restaurant, User
from app.services import cart as carts
from app.services.limits import limits_for
from app.views import OrderLine, OrderOut, PlaceOut, PreviewOut, StageOut, UsualOut

_ID_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"  # no look-alike characters


def _snapshot(loaded: carts.LoadedCart, user: User) -> dict:
    """Exactly what the user is agreeing to. Any difference later cancels the confirmation."""
    return {
        "restaurant_id": loaded.restaurant.id,
        "items": [line.model_dump() for line in loaded.lines_out()],
        "address": user.address,
        "location": [user.lat, user.lng],
    }


def _new_confirmation(
    session: AsyncSession, user: User, version: int, snapshot: dict, total: int, is_second: bool
) -> Confirmation:
    row = Confirmation(
        id=f"cnf_{secrets.token_urlsafe(18)}",
        user_id=user.id,
        cart_version=version,
        snapshot=snapshot,
        total=total,
        is_second=is_second,
        expires_at=datetime.now(UTC) + timedelta(minutes=get_settings().confirmation_minutes),
    )
    session.add(row)
    return row


async def preview(
    session: AsyncSession, user: User, stated: carts.StatedLimits | None = None
) -> PreviewOut:
    """Check the cart against every rule and issue a confirmation id for it."""
    cart = await carts.lock_cart(session, user)
    if stated and stated.model_fields_set:
        carts.state_limits(cart, stated)
    loaded = await carts.load(session, user, cart)
    if problems := loaded.problems(user):
        # Keep limits the user has just stated, even though this preview is refused.
        await session.commit()
        raise AppError(409, problems[0][0], " ".join(message for _, message in problems))

    reasons = second_yes_reasons(loaded.total, loaded.limits)
    row = _new_confirmation(
        session, user, cart.version, _snapshot(loaded, user), loaded.total, is_second=False
    )
    await session.commit()
    return PreviewOut(
        confirmation_id=row.id,
        expires_at=row.expires_at,
        restaurant_name=safe_name(loaded.restaurant.name),
        items=loaded.lines_out(),
        total=loaded.total,
        address=user.address,
        eta_minutes=loaded.eta(user),
        needs_second_confirmation=bool(reasons),
        reasons=reasons,
        unverified_allergens=loaded.limits.unverified_allergens,
        next_step="Show this to the user and wait for a clear yes before calling place_order.",
    )


async def place(session: AsyncSession, user: User, confirmation_id: str) -> PlaceOut:
    """Place the order the user agreed to. Nothing is trusted from the preview: every rule is
    checked again. The cart is locked first, so two calls at once cannot both succeed."""
    cart = await carts.lock_cart(session, user)
    await session.refresh(user)  # the profile may have changed while we waited
    row = await session.scalar(
        select(Confirmation).where(
            Confirmation.id == confirmation_id.strip(), Confirmation.user_id == user.id
        )
    )
    if row is None:
        raise AppError(
            409, "CONFIRMATION_INVALID", "Unknown confirmation id. Call preview_order first."
        )
    if row.used_at:
        order_id = await session.scalar(select(Order.id).where(Order.confirmation_id == row.id))
        detail = f"It placed order {order_id}." if order_id else "Call preview_order again."
        raise AppError(409, "CONFIRMATION_USED", f"This confirmation was already used. {detail}")
    if row.expires_at <= datetime.now(UTC):
        raise AppError(
            409, "CONFIRMATION_EXPIRED", "This confirmation has expired. Call preview_order again."
        )
    loaded = await carts.load(session, user, cart)
    if problems := loaded.problems(user):
        raise AppError(409, problems[0][0], " ".join(message for _, message in problems))
    if row.cart_version != cart.version or row.snapshot != _snapshot(loaded, user):
        raise AppError(
            409,
            "CART_CHANGED",
            "The cart, a price or the address changed after the preview. "
            "Call preview_order again and show the user the new version.",
        )

    row.used_at = datetime.now(UTC)
    reasons = second_yes_reasons(loaded.total, loaded.limits)
    if reasons and not row.is_second:
        again = _new_confirmation(
            session, user, cart.version, row.snapshot, loaded.total, is_second=True
        )
        await session.commit()
        return PlaceOut(
            status="NEEDS_RECONFIRMATION",
            message=(
                f"NOT ordered yet. {' '.join(reasons)} Tell the user this and ask again. Only "
                "after a second yes, call place_order with the new confirmation id."
            ),
            confirmation_id=again.id,
        )

    order = Order(
        id="TWG-" + "".join(secrets.choice(_ID_ALPHABET) for _ in range(8)),
        user_id=user.id,
        restaurant_id=loaded.restaurant.id,
        confirmation_id=row.id,
        total=loaded.total,
        address=user.address,
        eta_minutes=loaded.eta(user),
        placed_at=datetime.now(UTC),
        items=[
            OrderItem(
                dish_id=dish.id, name=dish.name, unit_price=dish.price, quantity=item.quantity
            )
            for item, dish in loaded.lines
        ],
    )
    session.add(order)
    await carts.reset(session, user, cart)
    await session.commit()
    return PlaceOut(
        status="PLACED",
        message=f"Order {order.id} is placed.",
        order=_order_out(order, loaded.restaurant),
    )


def _order_out(order: Order, restaurant: Restaurant) -> OrderOut:
    stages = timeline(
        order.placed_at,
        order.cancelled_at,
        datetime.now(UTC),
        get_settings().demo_delivery_seconds,
    )
    status = stages[-1][0]
    return OrderOut(
        order_id=order.id,
        status=status,
        restaurant_id=restaurant.id,
        restaurant_name=safe_name(restaurant.name),
        items=[
            OrderLine(
                dish_id=i.dish_id,
                name=safe_name(i.name),
                quantity=i.quantity,
                unit_price=i.unit_price,
            )
            for i in order.items
        ],
        total=order.total,
        address=order.address,
        eta_minutes=order.eta_minutes,
        placed_at=order.placed_at,
        can_cancel=status in CANCELLABLE,
        timeline=[StageOut(status=s, at=at) for s, at in stages],
    )


def _own_orders(user: User):
    return (
        select(Order, Restaurant)
        .join(Restaurant, Restaurant.id == Order.restaurant_id)
        .where(Order.user_id == user.id)
        .options(selectinload(Order.items))
    )


async def _find(
    session: AsyncSession, user: User, order_id: str | None, lock: bool = False
) -> tuple[Order, Restaurant]:
    """One of the user's own orders: the given one, or the latest."""
    query = _own_orders(user).order_by(Order.placed_at.desc()).limit(1)
    if order_id:
        query = query.where(Order.id == order_id.strip().upper())
    if lock:
        query = query.with_for_update(of=Order)
    row = (await session.execute(query)).first()
    if row is None:
        raise AppError(404, "NOT_FOUND", "The user has no such order.")
    return row[0], row[1]


async def track(session: AsyncSession, user: User, order_id: str | None = None) -> OrderOut:
    return _order_out(*await _find(session, user, order_id))


async def history(session: AsyncSession, user: User, limit: int = 20) -> list[OrderOut]:
    rows = await session.execute(_own_orders(user).order_by(Order.placed_at.desc()).limit(limit))
    return [_order_out(order, restaurant) for order, restaurant in rows]


async def favourites(session: AsyncSession, user: User, limit: int = 3) -> list[UsualOut]:
    """What the user orders most, leaving out anything they cannot order right now."""
    times = func.count().label("times")
    rows = await session.execute(
        select(Dish, Restaurant, times)
        .join(OrderItem, OrderItem.dish_id == Dish.id)
        .join(Order, Order.id == OrderItem.order_id)
        .join(Restaurant, Restaurant.id == Dish.restaurant_id)
        .where(Order.user_id == user.id, Order.cancelled_at.is_(None))
        .group_by(Dish.id, Restaurant.id)
        .order_by(times.desc(), func.max(Order.placed_at).desc())
        .limit(20)
    )
    limits = await limits_for(session, user)
    return [
        UsualOut(
            dish_id=dish.id,
            name=safe_name(dish.name),
            price=dish.price,
            restaurant_id=restaurant.id,
            restaurant_name=safe_name(restaurant.name),
            times_ordered=count,
        )
        for dish, restaurant, count in rows
        if check_dish(dish, limits) is None and not carts.restaurant_problems(restaurant, user)
    ][:limit]


async def cancel(session: AsyncSession, user: User, order_id: str) -> OrderOut:
    order, restaurant = await _find(session, user, order_id, lock=True)
    current = _order_out(order, restaurant)
    if not current.can_cancel:
        state = current.status.replace("_", " ").lower()
        raise AppError(409, "CANNOT_CANCEL", f"Order {order.id} is already {state}.")
    order.cancelled_at = datetime.now(UTC)
    await session.commit()
    return _order_out(order, restaurant)
