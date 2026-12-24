"""Authentication workflows and one-time administrator bootstrap."""

from __future__ import annotations

import re
import secrets
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.models import Permission, RefreshToken, Role, User

from .security import (
    create_access_token,
    hash_password,
    new_refresh_token,
    refresh_expiry,
    refresh_token_hash,
    verify_password,
)


ROLE_PERMISSIONS = {
    "administrator": {
        "users:manage", "roles:assign", "system:manage", "audit:read",
        "patients:manage", "reports:upload", "clinical:review", "benchmark:run", "shap:view",
    },
    "clinician": {"patients:manage", "reports:upload", "clinical:review", "benchmark:run", "shap:view"},
    "reviewer": {"patients:view", "reports:view", "clinical:review", "corrections:submit", "shap:view"},
}
ROLE_NAMES = tuple(ROLE_PERMISSIONS)
EMAIL_PATTERN = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


class AuthenticationError(ValueError):
    """Raised for intentionally generic authentication failures."""


class AuthorizationError(PermissionError):
    """Raised when a user lacks a required role or permission."""


def normalize_email(email: str) -> str:
    normalized = email.strip().lower()
    if not EMAIL_PATTERN.fullmatch(normalized):
        raise ValueError("A valid email address is required.")
    return normalized


def ensure_role_catalog(session: Session) -> dict[str, Role]:
    roles: dict[str, Role] = {}
    for role_name, permission_names in ROLE_PERMISSIONS.items():
        role = session.scalar(select(Role).where(Role.name == role_name))
        if role is None:
            role = Role(name=role_name, description=f"MaternalAI {role_name} role")
            session.add(role)
            session.flush()
        roles[role_name] = role
        for permission_name in permission_names:
            permission = session.scalar(select(Permission).where(Permission.name == permission_name))
            if permission is None:
                permission = Permission(name=permission_name)
                session.add(permission)
                session.flush()
            if permission not in role.permissions:
                role.permissions.append(permission)
    session.flush()
    return roles


def role_names(user: User) -> list[str]:
    return sorted(role.name for role in user.roles)


def register_user(session: Session, *, email: str, password: str, display_name: str | None = None) -> User:
    normalized_email = normalize_email(email)
    roles = ensure_role_catalog(session)
    user = User(email=normalized_email, password_hash=hash_password(password), display_name=display_name)
    user.roles.append(roles["reviewer"])
    session.add(user)
    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        raise AuthenticationError("Unable to create the account.") from exc
    return user


def issue_tokens(session: Session, user: User, *, family_id: str | None = None) -> dict[str, object]:
    access_token, access_expires = create_access_token(user.id)
    raw_refresh, hashed_refresh = new_refresh_token()
    refresh = RefreshToken(
        user_id=user.id,
        token_hash=hashed_refresh,
        family_id=family_id or str(uuid4()),
        expires_at=refresh_expiry(),
    )
    session.add(refresh)
    session.flush()
    return {
        "access_token": access_token,
        "refresh_token": raw_refresh,
        "token_type": "bearer",
        "expires_in": max(0, int((access_expires - datetime.now(timezone.utc)).total_seconds())),
    }


def authenticate_user(session: Session, *, email: str, password: str) -> User:
    normalized_email = normalize_email(email)
    user = session.scalar(select(User).options(selectinload(User.roles)).where(User.email == normalized_email))
    if user is None or not user.is_active or not verify_password(password, user.password_hash):
        raise AuthenticationError("Invalid email or password.")
    return user


def rotate_refresh_token(session: Session, raw_token: str) -> tuple[User, dict[str, object]]:
    token = session.scalar(
        select(RefreshToken)
        .options(selectinload(RefreshToken.user).selectinload(User.roles))
        .where(RefreshToken.token_hash == refresh_token_hash(raw_token))
        .with_for_update()
    )
    now = datetime.now(timezone.utc)
    if token is None or token.revoked_at is not None or _as_utc(token.expires_at) <= now or not token.user.is_active:
        raise AuthenticationError("Invalid or expired refresh token.")
    token.revoked_at = now
    user = token.user
    replacement = issue_tokens(session, user, family_id=token.family_id)
    replacement_record = session.scalar(select(RefreshToken).where(RefreshToken.token_hash == refresh_token_hash(replacement["refresh_token"])))
    token.replaced_by_id = replacement_record.id if replacement_record else None
    return user, replacement


def revoke_refresh_token(session: Session, raw_token: str) -> None:
    token = session.scalar(select(RefreshToken).where(RefreshToken.token_hash == refresh_token_hash(raw_token)))
    if token is not None and token.revoked_at is None:
        token.revoked_at = datetime.now(timezone.utc)


def bootstrap_admin(session: Session, *, email: str, password: str, display_name: str | None = None) -> User:
    if session.scalar(select(User.id).join(User.roles).where(Role.name == "administrator")):
        raise AuthenticationError("An administrator already exists.")
    roles = ensure_role_catalog(session)
    user = User(email=normalize_email(email), password_hash=hash_password(password), display_name=display_name)
    user.roles.append(roles["administrator"])
    session.add(user)
    session.flush()
    return user


def set_user_roles(session: Session, user: User, role_names_to_assign: list[str]) -> User:
    requested = set(role_names_to_assign)
    if not requested or not requested <= set(ROLE_NAMES):
        raise AuthorizationError("Only administrator, clinician and reviewer roles are supported.")
    if "administrator" not in requested:
        admin_count = session.scalar(select(User.id).join(User.roles).where(Role.name == "administrator").limit(2))
        if admin_count == user.id and len(session.scalars(select(User.id).join(User.roles).where(Role.name == "administrator")).all()) <= 1:
            raise AuthorizationError("The last administrator cannot be removed.")
    roles = ensure_role_catalog(session)
    user.roles = [roles[name] for name in sorted(requested)]
    session.flush()
    return user
