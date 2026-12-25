import uuid

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.domain.profile import CITY_CENTRES
from app.models import User
from app.schemas import EvalProfileIn, EvalTokenOut
from app.security import client_ip, eval_limiter, issue_token

router = APIRouter(prefix="/api/eval", tags=["evaluation"])


@router.post("/token", response_model=EvalTokenOut)
async def eval_token(
    body: EvalProfileIn, request: Request, session: AsyncSession = Depends(get_session)
) -> EvalTokenOut:
    """Create a fresh user with this profile. It is public by contract, so the user it
    creates is always new, cannot log in, and can reach nobody else's data."""
    eval_limiter.check(client_ip(request))
    lat, lng = CITY_CENTRES[body.city]
    user = User(
        id=uuid.uuid4(),
        is_eval=True,
        name="Eval user",
        city=body.city,
        address=f"City centre, {body.city}",
        lat=lat,
        lng=lng,
        diet=body.diet,
        allergens=body.allergens,
        default_budget=body.budget,
    )
    session.add(user)
    await session.flush()
    token, _ = issue_token(session, user.id, "eval", "Eval", get_settings().eval_token_days)
    await session.commit()
    return EvalTokenOut(token=token)
