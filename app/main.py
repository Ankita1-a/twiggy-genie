import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.llm import close_llm
from app.db import get_engine, get_session
from app.errors import install_error_handlers
from app.mcp_server import build_mcp
from app.models import Dish, Restaurant
from app.routes import auth, chat, commerce, evaluation, groups
from app.web import install_web

mcp, mcp_endpoint = build_mcp()


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    async with mcp.session_manager.run():
        yield
    await close_llm()
    await get_engine().dispose()


app = FastAPI(title="Twiggy", version="0.1.0", lifespan=lifespan)
install_error_handlers(app)
app.include_router(auth.router)
app.include_router(evaluation.router)
app.include_router(commerce.router)
app.include_router(chat.router)
app.include_router(groups.router)
app.add_route("/mcp", mcp_endpoint, include_in_schema=False)
app.state.mcp_endpoint = mcp_endpoint


@app.get("/api/health", tags=["health"])
async def health() -> dict[str, str]:
    """For uptime pings. It must not touch the database, or Neon would never scale to zero."""
    return {"status": "ok", "commit": os.environ.get("RENDER_GIT_COMMIT", "local")[:7]}


@app.get("/api/health/db", tags=["health"])
async def health_db(session: AsyncSession = Depends(get_session)) -> dict[str, int]:
    return {
        "restaurants": await session.scalar(select(func.count()).select_from(Restaurant)),
        "dishes": await session.scalar(select(func.count()).select_from(Dish)),
    }


install_web(app)  # last, because it answers every other address
