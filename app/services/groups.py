"""Group orders: friends open a link and add dishes to the host's cart, without an account.

Everything a guest adds passes the same checks as the host's own dishes. Guests can only add. They
cannot see the host's address, remove dishes, preview or order.
"""

import secrets
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.rules import safe_name
from app.errors import AppError
from app.models import Cart, Dish, GroupItem, GroupOrder, Restaurant, User
from app.services import cart as carts
from app.services import catalogue
from app.views import DishOut, GroupItemOut, GroupOut

GROUP_HOURS = 6


async def start(session: AsyncSession, host: User) -> GroupOut:
    cart = await carts.lock_cart(session, host)
    if cart.restaurant_id is None:
        raise AppError(
            409, "CART_EMPTY", "Add one dish first, so your friends know which restaurant it is."
        )
    group = await _open_group(session, host)
    if group is None or group.restaurant_id != cart.restaurant_id:
        if group:
            group.closed_at = datetime.now(UTC)
        group = GroupOrder(
            id=secrets.token_urlsafe(12),
            host_id=host.id,
            restaurant_id=cart.restaurant_id,
            expires_at=datetime.now(UTC) + timedelta(hours=GROUP_HOURS),
        )
        session.add(group)
    await session.commit()
    return await _view(session, group, host)


async def current(session: AsyncSession, host: User) -> GroupOut | None:
    group = await _open_group(session, host)
    return await _view(session, group, host) if group else None


async def close(session: AsyncSession, host: User) -> None:
    if group := await _open_group(session, host):
        group.closed_at = datetime.now(UTC)
        await session.commit()


async def guest_view(session: AsyncSession, group_id: str) -> GroupOut:
    group, host = await _find(session, group_id)
    view = await _view(session, group, host)
    if view.is_open:
        menu = await catalogue.get_menu(session, host, group.restaurant_id)
        fields = set(DishOut.model_fields)
        view.dishes = [
            DishOut(**dish.model_dump(include=fields)) for dish in menu.dishes if dish.can_order
        ]
    return view


async def guest_add(
    session: AsyncSession, group_id: str, guest_name: str, dish_id: str, quantity: int
) -> GroupOut:
    group, host = await _find(session, group_id)
    if not await _is_open(session, group):
        raise AppError(409, "GROUP_CLOSED", "This group order has ended.")
    dish = await session.get(Dish, dish_id.strip().upper())
    if dish is None or dish.restaurant_id != group.restaurant_id:
        raise AppError(409, "WRONG_RESTAURANT", "Choose a dish from this restaurant's menu.")
    await carts.add(session, host, dish.id, quantity, carts.StatedLimits())
    session.add(
        GroupItem(
            id=uuid.uuid4(),
            group_id=group.id,
            guest_name=safe_name(guest_name),
            dish_id=dish.id,
            quantity=quantity,
        )
    )
    await session.commit()
    return await guest_view(session, group_id)


async def _open_group(session: AsyncSession, host: User) -> GroupOrder | None:
    group = await session.scalar(
        select(GroupOrder)
        .where(GroupOrder.host_id == host.id, GroupOrder.closed_at.is_(None))
        .order_by(GroupOrder.created_at.desc())
        .limit(1)
    )
    return group if group and await _is_open(session, group) else None


async def _is_open(session: AsyncSession, group: GroupOrder) -> bool:
    """It ends when the host closes it, orders, or empties the cart."""
    if group.closed_at or group.expires_at <= datetime.now(UTC):
        return False
    restaurant_id = await session.scalar(
        select(Cart.restaurant_id).where(Cart.user_id == group.host_id)
    )
    return restaurant_id == group.restaurant_id


async def _find(session: AsyncSession, group_id: str) -> tuple[GroupOrder, User]:
    row = (
        await session.execute(
            select(GroupOrder, User)
            .join(User, User.id == GroupOrder.host_id)
            .where(GroupOrder.id == group_id)
        )
    ).first()
    if row is None:
        raise AppError(404, "NOT_FOUND", "This group order link is not valid.")
    return row[0], row[1]


async def _view(session: AsyncSession, group: GroupOrder, host: User) -> GroupOut:
    rows = await session.execute(
        select(GroupItem, Dish.name)
        .join(Dish, Dish.id == GroupItem.dish_id)
        .where(GroupItem.group_id == group.id)
        .order_by(GroupItem.created_at)
    )
    return GroupOut(
        group_id=group.id,
        is_open=await _is_open(session, group),
        host_name=safe_name(host.name).split(" ")[0],
        restaurant=catalogue.restaurant_out(await session.get(Restaurant, group.restaurant_id)),
        items=[
            GroupItemOut(
                guest_name=item.guest_name, dish_name=safe_name(name), quantity=item.quantity
            )
            for item, name in rows
        ],
    )
