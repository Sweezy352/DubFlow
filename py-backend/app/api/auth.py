import hashlib
import os
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pwdlib import PasswordHash
from redis import Redis
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.problems import problem_responses
from app.schemas.auth import LoginRequest, RegisterRequest, UserResponse
from app.security import (
    ACCESS_COOKIE_NAME,
    ACCESS_TOKEN_LIFETIME,
    CSRF_COOKIE_NAME,
    InvalidAuthToken,
    access_token_user_id,
    cookie_is_secure,
    create_access_token,
    create_csrf_token,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])
password_hasher = PasswordHash.recommended()
_DUMMY_PASSWORD_HASH = password_hasher.hash("dubflow-invalid-account-placeholder")
LOGIN_ATTEMPT_LIMIT = 5
LOGIN_WINDOW_SECONDS = 15 * 60
AUTH_COOKIE_RESPONSE_HEADER = {
    "Set-Cookie": {
        "description": "Sets HttpOnly access_token and readable csrf_token cookies.",
        "schema": {"type": "string"},
    }
}

_RESERVE_LOGIN_ATTEMPT = """
local ip_count = tonumber(redis.call('GET', KEYS[1]) or '0')
local email_count = tonumber(redis.call('GET', KEYS[2]) or '0')
if ip_count >= tonumber(ARGV[1]) and email_count >= tonumber(ARGV[1]) then return 4 end
if ip_count >= tonumber(ARGV[1]) then return 2 end
if email_count >= tonumber(ARGV[1]) then return 3 end
for i = 1, 2 do
    local count = redis.call('INCR', KEYS[i])
    if count == 1 then
        redis.call('EXPIRE', KEYS[i], tonumber(ARGV[2]))
    end
end
return 1
"""


def get_redis():
    client = Redis.from_url(os.environ.get("REDIS_URL", "redis://localhost:6379/0"))
    try:
        yield client
    finally:
        client.close()


def _rate_limit_keys(ip_address: str, email: str) -> tuple[str, str]:
    ip_hash = hashlib.sha256(ip_address.encode("utf-8")).hexdigest()
    email_hash = hashlib.sha256(email.encode("utf-8")).hexdigest()
    return f"dubflow:auth:login:ip:{ip_hash}", f"dubflow:auth:login:email:{email_hash}"


def _reserve_login_attempt(redis_client: Redis, ip_address: str, email: str) -> int | None:
    keys = _rate_limit_keys(ip_address, email)
    result = int(
        redis_client.eval(
            _RESERVE_LOGIN_ATTEMPT,
            len(keys),
            *keys,
            LOGIN_ATTEMPT_LIMIT,
            LOGIN_WINDOW_SECONDS,
        )
    )
    if result == 1:
        return None
    if result == 2:
        limited_keys = keys[:1]
    elif result == 3:
        limited_keys = keys[1:]
    elif result == 4:
        limited_keys = keys
    else:
        raise RuntimeError("Unexpected login rate-limit result")
    retry_after = max(redis_client.ttl(key) for key in limited_keys)
    return max(1, retry_after)


def _set_auth_cookies(response: Response, user_id: UUID) -> None:
    secure = cookie_is_secure()
    response.set_cookie(
        ACCESS_COOKIE_NAME,
        create_access_token(user_id),
        max_age=int(ACCESS_TOKEN_LIFETIME.total_seconds()),
        httponly=True,
        secure=secure,
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        CSRF_COOKIE_NAME,
        create_csrf_token(),
        max_age=int(ACCESS_TOKEN_LIFETIME.total_seconds()),
        httponly=False,
        secure=secure,
        samesite="lax",
        path="/",
    )


def _user_response(user: User) -> UserResponse:
    return UserResponse(id=user.id, username=user.username, email=user.email)


def _ip_address(request: Request) -> str:
    if request.client is None:
        return "unknown"
    return request.client.host


def get_optional_user(
    request: Request,
    session: Annotated[Session, Depends(get_db)],
) -> User | None:
    token = request.cookies.get(ACCESS_COOKIE_NAME)
    if token is None:
        return None
    try:
        user_id = access_token_user_id(token)
    except InvalidAuthToken as error:
        raise HTTPException(status_code=401, detail="Authentication is required.") from error
    user = session.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication is required.")
    return user


def get_current_user(user: Annotated[User | None, Depends(get_optional_user)]) -> User:
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication is required.")
    return user


def get_current_admin(user: Annotated[User, Depends(get_current_user)]) -> User:
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Administrator access is required.")
    return user


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=201,
    responses={
        **problem_responses(403, 409, 422),
        201: {"headers": AUTH_COOKIE_RESPONSE_HEADER},
    },
)
def register(
    payload: RegisterRequest,
    response: Response,
    session: Annotated[Session, Depends(get_db)],
):
    user = User(
        username=payload.username,
        email=payload.email,
        password_hash=password_hasher.hash(payload.password),
    )
    try:
        with session.begin_nested():
            session.add(user)
            session.flush()
    except IntegrityError as error:
        diagnostic = getattr(error.orig, "diag", None)
        if getattr(diagnostic, "constraint_name", None) not in {
            "uq_users_username",
            "uq_users_email",
        }:
            raise
        raise HTTPException(
            status_code=409, detail="Username or email is already registered."
        ) from error
    session.commit()
    _set_auth_cookies(response, user.id)
    return _user_response(user)


@router.post(
    "/login",
    response_model=UserResponse,
    responses={
        **problem_responses(401, 403, 422, 429),
        200: {
            "description": "Authenticated user; sets HttpOnly access_token and csrf_token cookies.",
            "headers": AUTH_COOKIE_RESPONSE_HEADER,
        },
        429: {
            **problem_responses(429)[429],
            "headers": {
                "Retry-After": {
                    "description": "Seconds until another login attempt is accepted.",
                    "schema": {"type": "integer"},
                }
            },
        },
    },
)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    session: Annotated[Session, Depends(get_db)],
    redis_client: Annotated[Redis, Depends(get_redis)],
):
    retry_after = _reserve_login_attempt(redis_client, _ip_address(request), payload.email)
    if retry_after is not None:
        raise HTTPException(
            status_code=429,
            detail="Too many login attempts. Try again later.",
            headers={"Retry-After": str(retry_after)},
        )

    user = session.scalar(select(User).where(User.email == payload.email))
    encoded_password = user.password_hash if user is not None else _DUMMY_PASSWORD_HASH
    password_matches = password_hasher.verify(payload.password, encoded_password)
    if user is None or not password_matches:
        raise HTTPException(status_code=401, detail="Invalid email or password.")

    redis_client.delete(*_rate_limit_keys(_ip_address(request), payload.email))
    _set_auth_cookies(response, user.id)
    return _user_response(user)


@router.get(
    "/me",
    response_model=UserResponse,
    responses=problem_responses(401, 422),
    openapi_extra={"security": [{"accessTokenCookie": []}]},
)
def me(user: Annotated[User, Depends(get_current_user)]):
    return _user_response(user)
