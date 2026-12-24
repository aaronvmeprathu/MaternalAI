"""Authentication routes."""

from fastapi import APIRouter, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.auth.rate_limit import login_rate_limiter
from app.auth.security import SecurityConfigurationError
from app.auth.service import (
    AuthenticationError,
    authenticate_user,
    issue_tokens,
    normalize_email,
    register_user,
    revoke_refresh_token,
    role_names,
    rotate_refresh_token,
)
from app.auth.dependencies import current_user
from app.db.session import get_request_db_session
from app.models import User
from app.schemas.auth import LoginRequest, LogoutRequest, RefreshRequest, RegisterRequest, TokenResponse, UserResponse
from fastapi import Depends


router = APIRouter(prefix="/api/auth", tags=["authentication"])


def _user_response(user: User) -> UserResponse:
    return UserResponse(id=user.id, email=user.email, display_name=user.display_name, is_active=user.is_active, roles=role_names(user))


@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def register(request: RegisterRequest, session: Session = Depends(get_request_db_session)) -> UserResponse:
    try:
        user = register_user(session, email=request.email, password=request.password, display_name=request.display_name)
        session.commit()
        return _user_response(user)
    except (AuthenticationError, ValueError) as exc:
        session.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/login", response_model=TokenResponse)
def login(request: Request, body: LoginRequest, session: Session = Depends(get_request_db_session)) -> TokenResponse:
    try:
        email = normalize_email(body.email)
    except ValueError:
        email = body.email.strip().lower()
    key = f"{request.client.host if request.client else 'unknown'}:{email}"
    if not login_rate_limiter.allowed(key):
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Too many login attempts. Try again later.")
    try:
        user = authenticate_user(session, email=body.email, password=body.password)
        tokens = issue_tokens(session, user)
        session.commit()
        login_rate_limiter.reset(key)
        return TokenResponse(**tokens)
    except (AuthenticationError, ValueError, SecurityConfigurationError) as exc:
        session.rollback()
        login_rate_limiter.record_failure(key)
        detail = "Invalid email or password." if not isinstance(exc, SecurityConfigurationError) else "Authentication is not configured."
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=detail) from exc


@router.post("/refresh", response_model=TokenResponse)
def refresh(body: RefreshRequest, session: Session = Depends(get_request_db_session)) -> TokenResponse:
    try:
        _, tokens = rotate_refresh_token(session, body.refresh_token)
        session.commit()
        return TokenResponse(**tokens)
    except AuthenticationError as exc:
        session.rollback()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired refresh token.") from exc


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(body: LogoutRequest, session: Session = Depends(get_request_db_session)) -> None:
    revoke_refresh_token(session, body.refresh_token)
    session.commit()


@router.get("/me", response_model=UserResponse)
def me(user: User = Depends(current_user)) -> UserResponse:
    return _user_response(user)
