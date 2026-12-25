import uuid

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.errors import AppError
from app.models import AuthToken, User
from app.schemas import (
    LoginIn,
    NewTokenOut,
    ProfileOut,
    ProfilePatch,
    SignupIn,
    TokenIn,
    TokenOut,
)
from app.security import (
    SESSION_COOKIE,
    client_ip,
    current_user,
    hash_password,
    issue_token,
    login_limiter,
    session_auth,
    signup_limiter,
    verify_password,
)

router = APIRouter(prefix="/api", tags=["account"])


async def _start_session(session: AsyncSession, response: Response, user: User) -> None:
    settings = get_settings()
    token, _ = issue_token(session, user.id, "session", "Web login", settings.session_days)
    await session.commit()
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=settings.session_days * 86400,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
    )


@router.post("/auth/signup", status_code=201, response_model=ProfileOut)
async def signup(
    body: SignupIn,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> User:
    signup_limiter.check(client_ip(request))
    lat, lng = body.coordinates
    user = User(
        id=uuid.uuid4(),
        password_hash=await hash_password(body.password),
        lat=lat,
        lng=lng,
        **body.model_dump(exclude={"password", "lat", "lng"}),
    )
    session.add(user)
    try:
        await session.flush()
    except IntegrityError:
        raise AppError(409, "EMAIL_TAKEN", "An account with this email already exists.") from None
    await _start_session(session, response, user)
    return user


@router.post("/auth/login", response_model=ProfileOut)
async def login(
    body: LoginIn,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> User:
    login_limiter.check(f"ip:{client_ip(request)}")
    login_limiter.check(f"email:{body.email}")
    user = await session.scalar(select(User).where(User.email == body.email))
    if not await verify_password(user.password_hash if user else None, body.password):
        raise AppError(401, "BAD_CREDENTIALS", "Wrong email or password.")
    await _start_session(session, response, user)
    return user


@router.post("/auth/logout", status_code=204)
async def logout(
    response: Response,
    auth: tuple[User, AuthToken] = Depends(session_auth),
    session: AsyncSession = Depends(get_session),
) -> None:
    await session.delete(auth[1])
    await session.commit()
    response.delete_cookie(SESSION_COOKIE)


@router.get("/me", response_model=ProfileOut)
async def me(user: User = Depends(current_user)) -> User:
    return user


@router.patch("/me", response_model=ProfileOut)
async def update_me(
    body: ProfilePatch,
    auth: tuple[User, AuthToken] = Depends(session_auth),
    session: AsyncSession = Depends(get_session),
) -> User:
    user = auth[0]
    for field in body.model_fields_set - {"location"}:
        setattr(user, field, getattr(body, field))
    if body.location:
        user.city, user.address = body.location.city, body.location.address
        user.lat, user.lng = body.location.coordinates
    await session.commit()
    return user


@router.post("/me/tokens", status_code=201, response_model=NewTokenOut)
async def create_token(
    body: TokenIn,
    auth: tuple[User, AuthToken] = Depends(session_auth),
    session: AsyncSession = Depends(get_session),
) -> NewTokenOut:
    """Create a bearer token for an MCP client. The token is shown only once."""
    token, row = issue_token(session, auth[0].id, "mcp", body.label, get_settings().mcp_token_days)
    await session.commit()
    return NewTokenOut(id=row.id, label=row.label, expires_at=row.expires_at, token=token)


@router.get("/me/tokens", response_model=list[TokenOut])
async def list_tokens(
    auth: tuple[User, AuthToken] = Depends(session_auth),
    session: AsyncSession = Depends(get_session),
) -> list[AuthToken]:
    query = select(AuthToken).where(AuthToken.user_id == auth[0].id, AuthToken.kind == "mcp")
    return list(await session.scalars(query.order_by(AuthToken.created_at.desc())))


@router.delete("/me/tokens/{token_id}", status_code=204)
async def revoke_token(
    token_id: uuid.UUID,
    auth: tuple[User, AuthToken] = Depends(session_auth),
    session: AsyncSession = Depends(get_session),
) -> None:
    result = await session.execute(
        delete(AuthToken).where(
            AuthToken.id == token_id, AuthToken.user_id == auth[0].id, AuthToken.kind == "mcp"
        )
    )
    if result.rowcount == 0:
        raise AppError(404, "NOT_FOUND", "No such token.")
    await session.commit()
