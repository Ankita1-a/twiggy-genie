from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import User
from app.schemas import Name
from app.security import client_ip, current_user, group_limiter
from app.services import groups
from app.views import GroupOut

router = APIRouter(prefix="/api", tags=["group orders"])

Session = Annotated[AsyncSession, Depends(get_session)]
CurrentUser = Annotated[User, Depends(current_user)]


class GuestItemIn(BaseModel):
    guest_name: Name
    dish_id: str
    quantity: int = Field(1, ge=1, le=10)


@router.post("/group")
async def start_group(user: CurrentUser, session: Session) -> GroupOut:
    """Share the current cart. Friends open /g/{group_id} and add dishes to it."""
    return await groups.start(session, user)


@router.get("/group")
async def my_group(user: CurrentUser, session: Session) -> GroupOut | None:
    return await groups.current(session, user)


@router.delete("/group", status_code=204)
async def close_group(user: CurrentUser, session: Session) -> None:
    await groups.close(session, user)


@router.get("/groups/{group_id}")
async def guest_view(group_id: str, request: Request, session: Session) -> GroupOut:
    """For guests: no login, the link is the permission."""
    group_limiter.check(client_ip(request))
    return await groups.guest_view(session, group_id)


@router.post("/groups/{group_id}/items")
async def guest_add(
    group_id: str, body: GuestItemIn, request: Request, session: Session
) -> GroupOut:
    group_limiter.check(client_ip(request))
    return await groups.guest_add(session, group_id, body.guest_name, body.dish_id, body.quantity)
