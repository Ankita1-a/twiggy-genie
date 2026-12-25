import hashlib
import secrets
import time
import uuid
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.db import get_session
from app.errors import AppError
from app.models import AuthToken, User

SESSION_COOKIE = "twiggy_session"
_bearer = HTTPBearer(auto_error=False, description="From POST /api/eval/token")

# OWASP's low-memory Argon2id setting: safe, and it fits a small free server.
_hasher = PasswordHasher(time_cost=2, memory_cost=19 * 1024, parallelism=1)
_DUMMY_HASH = _hasher.hash(secrets.token_hex(16))


async def hash_password(password: str) -> str:
    return await run_in_threadpool(_hasher.hash, password)


async def verify_password(password_hash: str | None, password: str) -> bool:
    """Do the same work for an unknown user, so timing doesn't reveal who has an account."""

    def check() -> bool:
        try:
            return _hasher.verify(password_hash or _DUMMY_HASH, password)
        except (VerificationError, InvalidHashError):
            return False

    return await run_in_threadpool(check) and password_hash is not None


def hash_token(token: str) -> str:
    # The token is 256 random bits, so a fast unsalted hash is enough.
    return hashlib.sha256(token.encode()).hexdigest()


def issue_token(
    session: AsyncSession, user_id: uuid.UUID, kind: str, label: str, days: int
) -> tuple[str, AuthToken]:
    """Add a token to the session and return its plain text, which is never stored."""
    token = f"twg_{kind}_{secrets.token_urlsafe(32)}"
    row = AuthToken(
        id=uuid.uuid4(),
        user_id=user_id,
        token_hash=hash_token(token),
        kind=kind,
        label=label,
        expires_at=datetime.now(UTC) + timedelta(days=days),
    )
    session.add(row)
    return token, row


async def find_token(session: AsyncSession, token: str) -> tuple[User, AuthToken] | None:
    row = (
        await session.execute(
            select(User, AuthToken)
            .join(AuthToken, AuthToken.user_id == User.id)
            .where(
                AuthToken.token_hash == hash_token(token),
                AuthToken.expires_at > datetime.now(UTC),
            )
        )
    ).first()
    return (row[0], row[1]) if row else None


async def current_auth(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    session: AsyncSession = Depends(get_session),
) -> tuple[User, AuthToken]:
    token = credentials.credentials if credentials else None
    if token is None:
        token = request.cookies.get(SESSION_COOKIE)
        if token:
            _reject_cross_site(request)
    auth = await find_token(session, token) if token else None
    if auth is None:
        raise AppError(401, "UNAUTHENTICATED", "Log in, or send a valid bearer token.")
    request.state.token = token  # Genie calls the MCP server as this same user
    return auth


async def current_user(auth: tuple[User, AuthToken] = Depends(current_auth)) -> User:
    return auth[0]


async def session_auth(
    auth: tuple[User, AuthToken] = Depends(current_auth),
) -> tuple[User, AuthToken]:
    """Require a real login. An agent's token must not be able to loosen its user's limits."""
    if auth[1].kind != "session":
        raise AppError(403, "LOGIN_REQUIRED", "Only the logged-in user can do this.")
    return auth


def _reject_cross_site(request: Request) -> None:
    origin = request.headers.get("origin")
    if request.method in {"GET", "HEAD", "OPTIONS"} or origin is None:
        return
    if urlsplit(origin).netloc != request.headers.get("host"):
        raise AppError(403, "CROSS_SITE", "This request came from another site.")


class RateLimiter:
    """Sliding window in memory. Enough for a single process, which is how we deploy."""

    def __init__(self, limit: int, seconds: int):
        self.limit, self.seconds = limit, seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> None:
        now = time.monotonic()
        if len(self._hits) > 10_000:
            self._hits = defaultdict(
                deque, {k: q for k, q in self._hits.items() if q[-1] > now - self.seconds}
            )
        hits = self._hits[key]
        while hits and hits[0] <= now - self.seconds:
            hits.popleft()
        if len(hits) >= self.limit:
            raise AppError(429, "RATE_LIMITED", "Too many requests. Try again in a minute.")
        hits.append(now)

    def reset(self) -> None:
        self._hits.clear()


login_limiter = RateLimiter(limit=10, seconds=60)
signup_limiter = RateLimiter(limit=10, seconds=60)
eval_limiter = RateLimiter(limit=120, seconds=60)
chat_limiter = RateLimiter(limit=20, seconds=60)  # per user
chat_ip_limiter = RateLimiter(limit=60, seconds=60)
group_limiter = RateLimiter(limit=60, seconds=60)


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"
