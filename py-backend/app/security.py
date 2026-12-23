import hashlib
import hmac
import os
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt

ACCESS_COOKIE_NAME = "access_token"
CSRF_COOKIE_NAME = "csrf_token"
ACCESS_TOKEN_LIFETIME = timedelta(hours=24)


class InvalidAuthToken(ValueError):
    pass


def _secret() -> str:
    secret = os.environ.get("AUTH_JWT_SECRET", "")
    if len(secret.encode("utf-8")) < 32:
        raise RuntimeError("AUTH_JWT_SECRET must contain at least 32 bytes")
    return secret


def cookie_is_secure() -> bool:
    value = os.environ.get("AUTH_COOKIE_SECURE", "true").lower()
    if value not in {"true", "false"}:
        raise RuntimeError("AUTH_COOKIE_SECURE must be true or false")
    return value == "true"


def create_access_token(user_id: UUID) -> str:
    now = datetime.now(UTC)
    return jwt.encode(
        {
            "sub": str(user_id),
            "iat": now,
            "exp": now + ACCESS_TOKEN_LIFETIME,
        },
        _secret(),
        algorithm="HS256",
    )


def access_token_user_id(token: str) -> UUID:
    try:
        claims = jwt.decode(
            token,
            _secret(),
            algorithms=["HS256"],
            options={"require": ["exp", "iat", "sub"]},
        )
        return UUID(claims["sub"])
    except (jwt.InvalidTokenError, TypeError, ValueError) as error:
        raise InvalidAuthToken from error


def create_csrf_token() -> str:
    nonce = secrets.token_urlsafe(32)
    signature = hmac.new(_csrf_key(), nonce.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{nonce}.{signature}"


def is_valid_csrf_token(token: str | None) -> bool:
    if not token:
        return False
    try:
        nonce, signature = token.rsplit(".", 1)
        nonce.encode("ascii")
    except UnicodeEncodeError, ValueError:
        return False
    if len(signature) != 64 or any(character not in "0123456789abcdef" for character in signature):
        return False
    expected = hmac.new(_csrf_key(), nonce.encode("ascii"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(signature, expected)


def _csrf_key() -> bytes:
    return hmac.new(_secret().encode("utf-8"), b"dubflow-csrf-v1", hashlib.sha256).digest()
