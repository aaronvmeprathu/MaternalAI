"""Password and token primitives backed by maintained security libraries."""

from __future__ import annotations

import hashlib
import os
import secrets
from datetime import datetime, timedelta, timezone

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError


PASSWORD_HASHER = PasswordHasher()
JWT_ALGORITHM = "HS256"


class SecurityConfigurationError(RuntimeError):
    """Raised when required authentication configuration is absent."""


def jwt_secret() -> str:
    value = os.getenv("MATERNALAI_JWT_SECRET")
    if not value or len(value) < 32:
        raise SecurityConfigurationError("MATERNALAI_JWT_SECRET must be set to at least 32 characters.")
    return value


def access_token_ttl_seconds() -> int:
    return int(os.getenv("MATERNALAI_ACCESS_TOKEN_TTL_SECONDS", "900"))


def refresh_token_ttl_seconds() -> int:
    return int(os.getenv("MATERNALAI_REFRESH_TOKEN_TTL_SECONDS", "2592000"))


def hash_password(password: str) -> str:
    return PASSWORD_HASHER.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return PASSWORD_HASHER.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def create_access_token(user_id: str) -> tuple[str, datetime]:
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(seconds=access_token_ttl_seconds())
    claims = {"sub": user_id, "type": "access", "jti": secrets.token_urlsafe(16), "iat": now, "exp": expires_at}
    return jwt.encode(claims, jwt_secret(), algorithm=JWT_ALGORITHM), expires_at


def decode_access_token(token: str) -> dict:
    try:
        claims = jwt.decode(token, jwt_secret(), algorithms=[JWT_ALGORITHM])
    except (jwt.InvalidTokenError, SecurityConfigurationError) as exc:
        raise ValueError("Invalid or expired access token.") from exc
    if claims.get("type") != "access" or not claims.get("sub"):
        raise ValueError("Invalid or expired access token.")
    return claims


def new_refresh_token() -> tuple[str, str]:
    raw = secrets.token_urlsafe(64)
    return raw, hashlib.sha256(raw.encode("utf-8")).hexdigest()


def refresh_token_hash(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def refresh_expiry() -> datetime:
    return datetime.now(timezone.utc) + timedelta(seconds=refresh_token_ttl_seconds())
