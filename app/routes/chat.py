import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, StringConstraints
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.genie import run_turn, visible_history
from app.agent.llm import get_llm
from app.db import get_session, get_sessionmaker
from app.errors import AppError
from app.models import Chat, User
from app.security import chat_ip_limiter, chat_limiter, client_ip, current_user
from app.services import orders, suggestions
from app.views import SuggestionsOut

router = APIRouter(prefix="/api", tags=["genie"])

Session = Annotated[AsyncSession, Depends(get_session)]
CurrentUser = Annotated[User, Depends(current_user)]

SSE_HEADERS = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}
TRACK_EVERY_SECONDS = 4

_busy: set[uuid.UUID] = set()


class MessageIn(BaseModel):
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


def _sse(event: dict[str, Any]) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"


@router.post("/chat")
async def chat(body: MessageIn, request: Request, user: CurrentUser) -> StreamingResponse:
    """Send Genie a message. The answer is a stream of server-sent events: `text`, `tool`, `cart`,
    `preview`, `order`, `error`, and `done` at the end."""
    chat_ip_limiter.check(client_ip(request))
    chat_limiter.check(str(user.id))
    if user.id in _busy:
        raise AppError(409, "BUSY", "Genie is still answering your last message.")
    _busy.add(user.id)
    token, endpoint = request.state.token, request.app.state.mcp_endpoint

    async def events() -> AsyncIterator[str]:
        try:
            async for event in run_turn(user, token, body.message, endpoint, get_llm()):
                yield _sse(event)
        finally:
            _busy.discard(user.id)

    return StreamingResponse(events(), media_type="text/event-stream", headers=SSE_HEADERS)


@router.get("/chat")
async def get_chat(user: CurrentUser, session: Session) -> dict[str, list[dict]]:
    row = await session.get(Chat, user.id)
    return {"messages": visible_history(row.messages) if row else []}


@router.delete("/chat", status_code=204)
async def new_chat(user: CurrentUser, session: Session) -> None:
    """Forget the conversation. The cart and past orders stay."""
    await session.execute(delete(Chat).where(Chat.user_id == user.id))
    await session.commit()


@router.get("/suggestions")
async def get_suggestions(user: CurrentUser, session: Session) -> SuggestionsOut:
    return await suggestions.suggest(session, user)


@router.get("/orders/{order_id}/events")
async def order_events(order_id: str, user: CurrentUser, session: Session) -> StreamingResponse:
    """Push an order's status each time it changes, until it is delivered or cancelled."""
    first = await orders.track(session, user, order_id)  # a 404 here, before the stream starts

    async def events() -> AsyncIterator[str]:
        order, last = first, None
        while True:
            if order.status != last:
                last = order.status
                yield _sse({"type": "order", "order": order.model_dump(mode="json")})
            else:
                yield ": still here\n\n"
            if order.status in {"DELIVERED", "CANCELLED"}:
                return
            await asyncio.sleep(TRACK_EVERY_SECONDS)
            async with get_sessionmaker()() as fresh:
                order = await orders.track(fresh, user, order_id)

    return StreamingResponse(events(), media_type="text/event-stream", headers=SSE_HEADERS)
