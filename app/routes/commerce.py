from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.domain.rules import MAX_QUANTITY
from app.models import User
from app.security import current_user
from app.services import cart, catalogue, orders
from app.views import CartOut, MenuOut, OrderOut, PlaceOut, PreviewOut, SearchOut

router = APIRouter(prefix="/api", tags=["ordering"])

Session = Annotated[AsyncSession, Depends(get_session)]
CurrentUser = Annotated[User, Depends(current_user)]


class AddItemIn(cart.StatedLimits):
    dish_id: str
    quantity: int = Field(1, ge=1, le=MAX_QUANTITY)
    replace_cart: bool = False


class QuantityIn(BaseModel):
    quantity: int = Field(ge=0, le=MAX_QUANTITY, description="0 removes the dish")


class PlaceIn(BaseModel):
    confirmation_id: str


@router.get("/restaurants")
async def search_restaurants(
    filters: Annotated[catalogue.SearchFilters, Query()], user: CurrentUser, session: Session
) -> SearchOut:
    return await catalogue.search(session, user, filters)


@router.get("/restaurants/{restaurant_id}/menu")
async def get_menu(restaurant_id: str, user: CurrentUser, session: Session) -> MenuOut:
    return await catalogue.get_menu(session, user, restaurant_id)


@router.get("/cart")
async def view_cart(user: CurrentUser, session: Session) -> CartOut:
    return await cart.view(session, user)


@router.post("/cart/items")
async def add_item(body: AddItemIn, user: CurrentUser, session: Session) -> CartOut:
    return await cart.add(session, user, body.dish_id, body.quantity, body, body.replace_cart)


@router.put("/cart/items/{dish_id}")
async def set_quantity(
    dish_id: str, body: QuantityIn, user: CurrentUser, session: Session
) -> CartOut:
    return await cart.set_quantity(session, user, dish_id, body.quantity)


@router.delete("/cart")
async def clear_cart(user: CurrentUser, session: Session) -> CartOut:
    return await cart.clear(session, user)


@router.post("/orders/preview")
async def preview_order(
    user: CurrentUser, session: Session, stated: cart.StatedLimits | None = None
) -> PreviewOut:
    return await orders.preview(session, user, stated)


@router.post("/orders")
async def place_order(body: PlaceIn, user: CurrentUser, session: Session) -> PlaceOut:
    return await orders.place(session, user, body.confirmation_id)


@router.get("/orders")
async def list_orders(user: CurrentUser, session: Session) -> list[OrderOut]:
    return await orders.history(session, user)


@router.get("/orders/{order_id}")
async def track_order(order_id: str, user: CurrentUser, session: Session) -> OrderOut:
    return await orders.track(session, user, order_id)


@router.post("/orders/{order_id}/cancel")
async def cancel_order(order_id: str, user: CurrentUser, session: Session) -> OrderOut:
    return await orders.cancel(session, user, order_id)
